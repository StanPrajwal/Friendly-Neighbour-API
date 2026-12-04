import asyncio
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Dict
from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AppException,
    EntityAlreadyExistsException,
    EntityNotFoundException,
    ForbiddenException,
)
from app.modules.matches.models import (
    Match,
    MatchParticipant,
    MatchChallenge,
    MatchStatus,
    MatchType,
    ParticipantStatus,
    ChallengeStatus,
    RuleMode,
)
from app.modules.matches.repository import (
    MatchRepository,
    MatchParticipantRepository,
    MatchChallengeRepository,
)
from app.modules.matches.schemas import (
    MatchCreate,
    MatchUpdate,
    MatchRulesUpdate,
    MatchJoinResponse,
    MatchParticipantRead,
    MatchChallengeCreate,
    GuestJoinRequest,
    GuestJoinResponse,
)
from app.modules.auth.service import AuthService, issue_tokens
from app.modules.match_requests.models import MatchRequest, MatchRequestStatus
from app.modules.notifications.models import NotificationType
from app.modules.notifications.service import NotificationService
from app.modules.stats.service import sync_match_stats
from app.modules.users.models import User, UserRole
from app.modules.users.repository import SportRepository
from app.modules.teams.repository import TeamRepository

# Per-match async locks for in-process concurrency protection
_match_locks: Dict[uuid.UUID, asyncio.Lock] = {}


def get_match_lock(match_id: uuid.UUID) -> asyncio.Lock:
    if match_id not in _match_locks:
        _match_locks[match_id] = asyncio.Lock()
    return _match_locks[match_id]


class MatchService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.match_repo = MatchRepository(session)
        self.participant_repo = MatchParticipantRepository(session)
        self.challenge_repo = MatchChallengeRepository(session)
        self.sport_repo = SportRepository(session)
        self.team_repo = TeamRepository(session)
        self.notif_service = NotificationService(session)

    async def get_match_or_404(self, match_id: uuid.UUID, for_update: bool = False) -> Match:
        match = await self.match_repo.get_by_id(match_id, for_update=for_update)
        if not match:
            raise EntityNotFoundException("Match", match_id)
        return match

    async def verify_match_creator(self, match: Match, user: User) -> None:
        if match.creator_id != user.id and user.role != UserRole.ADMIN:
            raise ForbiddenException("Only the match creator/captain can manage this match.")

    async def create_match(self, user: User, payload: MatchCreate) -> Match:
        # Validate sport exists
        sport = await self.sport_repo.get_by_id(payload.sport_id)

        if not sport:
            raise EntityNotFoundException("Sport", payload.sport_id)

        # If host team is provided, verify user is captain of host team
        if payload.host_team_id:
            team = await self.team_repo.get_by_id(payload.host_team_id)
            if not team:
                raise EntityNotFoundException("Team", payload.host_team_id)
            if team.captain_id != user.id and user.role != UserRole.ADMIN:
                raise ForbiddenException("You are not the captain of the specified host team.")

        match_data = payload.model_dump()
        match_data["creator_id"] = user.id
        match_data["status"] = MatchStatus.OPEN
        match_data["available_slots"] = payload.total_slots

        match = await self.match_repo.create(match_data)

        # Automatically join the creating captain as a confirmed participant
        creator_participant = MatchParticipant(
            match_id=match.id,
            user_id=user.id,
            team_side="TEAM_A" if payload.host_team_id else "UNASSIGNED",
            status=ParticipantStatus.CONFIRMED,
        )
        self.session.add(creator_participant)
        match.participants.append(creator_participant)

        # Decrement slot for creator
        match.available_slots = match.total_slots - 1
        if match.available_slots <= 0:
            match.status = MatchStatus.FULL

        await self.session.commit()
        await self.session.refresh(match)
        match.participant_count = 1
        return match

    async def _reject_tournament_match(self, match_id: uuid.UUID) -> None:
        """Tournament games are played by the team rosters; players are added by their captain."""
        from app.modules.tournaments.models import TournamentFixture

        if (await self.session.execute(select(exists().where(TournamentFixture.match_id == match_id)))).scalar():
            raise AppException(
                400, "TOURNAMENT_MATCH", "This is a tournament game. Players are added to it by their team captain."
            )

    async def get_match(self, match_id: uuid.UUID) -> Match:
        match = await self.get_match_or_404(match_id)
        match.participant_count = len([p for p in match.participants if p.status == ParticipantStatus.CONFIRMED])
        match.tournament = await self._tournament_ref(match_id)
        return match

    async def _tournament_ref(self, match_id: uuid.UUID) -> Optional[dict]:
        from app.modules.tournaments.models import Tournament, TournamentFixture

        row = (
            await self.session.execute(
                select(TournamentFixture, Tournament.name)
                .join(Tournament, Tournament.id == TournamentFixture.tournament_id)
                .where(TournamentFixture.match_id == match_id)
            )
        ).first()
        if not row:
            return None
        fixture, name = row
        return {
            "id": fixture.tournament_id,
            "name": name,
            "fixture_number": fixture.number,
            "pool": fixture.pool,
            "stage": fixture.stage.value,
        }

    async def list_matches(
        self,
        sport_id: Optional[uuid.UUID] = None,
        city: Optional[str] = None,
        date_str: Optional[str] = None,
        available_slots_only: bool = False,
        match_type: Optional[MatchType] = None,
        skill_level: Optional[str] = None,
        rule_mode: Optional[RuleMode] = None,
        statuses: Optional[List[MatchStatus]] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 50,
    ) -> List[Match]:
        matches = await self.match_repo.list_matches(
            sport_id=sport_id,
            city=city,
            date_str=date_str,
            available_slots_only=available_slots_only,
            match_type=match_type,
            skill_level=skill_level,
            rule_mode=rule_mode,
            statuses=statuses,
            search=search,
            skip=skip,
            limit=limit,
        )
        for m in matches:
            m.participant_count = len([p for p in m.participants if p.status == ParticipantStatus.CONFIRMED])
        return matches

    async def update_match(self, user: User, match_id: uuid.UUID, payload: MatchUpdate) -> Match:
        match = await self.get_match_or_404(match_id)
        await self.verify_match_creator(match, user)

        if match.status in [MatchStatus.COMPLETED, MatchStatus.CANCELLED]:
            raise AppException(400, "CANNOT_MODIFY", f"Cannot modify match with status '{match.status}'.")

        updated = await self.match_repo.update(match, payload.model_dump(exclude_unset=True))
        # The organizer can mark a match completed by hand; its stats follow the status
        await sync_match_stats(self.session, updated)
        confirmed_user_ids = [p.user_id for p in match.participants if p.status == ParticipantStatus.CONFIRMED and p.user_id != user.id]
        if confirmed_user_ids:
            await self.notif_service.notify_users(
                user_ids=confirmed_user_ids,
                notification_type=NotificationType.MATCH_DETAILS_UPDATED,
                title=f"Match Details Updated: {match.title}",
                message=f"The match details for '{match.title}' have been updated.",
                data={"match_id": str(match.id)},
            )
        await self.session.commit()
        return updated

    async def update_match_rules(
        self, user: User, match_id: uuid.UUID, payload: MatchRulesUpdate
    ) -> Match:
        match = await self.get_match_or_404(match_id)
        await self.verify_match_creator(match, user)

        if match.status not in [MatchStatus.DRAFT, MatchStatus.OPEN, MatchStatus.FULL]:
            raise AppException(400, "CANNOT_MODIFY_RULES", "Match rules can only be modified before the game starts.")

        update_dict = payload.model_dump(exclude_unset=True)
        if "total_slots" in update_dict and update_dict["total_slots"] is not None:
            confirmed_count = await self.participant_repo.count_confirmed(match_id)
            if update_dict["total_slots"] < confirmed_count:
                raise AppException(
                    400,
                    "INVALID_TOTAL_SLOTS",
                    f"Total slots cannot be less than confirmed player count ({confirmed_count}).",
                )
            update_dict["available_slots"] = update_dict["total_slots"] - confirmed_count
            if update_dict["available_slots"] == 0:
                update_dict["status"] = MatchStatus.FULL
            elif match.status == MatchStatus.FULL and update_dict["available_slots"] > 0:
                update_dict["status"] = MatchStatus.OPEN

        updated = await self.match_repo.update(match, update_dict)
        await self.session.commit()
        await self.session.refresh(updated)
        updated.participant_count = len([p for p in updated.participants if p.status == ParticipantStatus.CONFIRMED])
        return updated

    # --- Automatic Joining with Concurrency / Transaction Control ---
    async def join_match(
        self, user: User, match_id: uuid.UUID, team_side: str = "UNASSIGNED"
    ) -> MatchJoinResponse:
        """
        Atomic join operation using database row locking to guarantee zero overbooking.
        """
        async with get_match_lock(match_id):
            # 1. Lock match record for concurrency protection
            match = await self.get_match_or_404(match_id, for_update=True)

            # 2. Validate match status
            if match.status in [MatchStatus.CANCELLED, MatchStatus.COMPLETED]:
                raise AppException(400, "MATCH_CLOSED", f"Cannot join match with status '{match.status}'.")
            await self._reject_tournament_match(match_id)

            # 3. Validate duplicate participation
            existing_participant = await self.participant_repo.get_participant(match_id, user.id)
            if existing_participant:
                if existing_participant.status == ParticipantStatus.CONFIRMED:
                    raise AppException(409, "ALREADY_JOINED", "You are already a confirmed participant in this match.")
                elif existing_participant.status == ParticipantStatus.WAITLIST:
                    raise AppException(409, "ON_WAITLIST", "You are already on the waitlist for this match.")

            # 4. Check capacity atomically
            confirmed_count = await self.participant_repo.count_confirmed(match_id)

            if confirmed_count >= match.total_slots or match.status == MatchStatus.FULL or match.available_slots <= 0:
                # Match is full -> Place on waitlist
                waitlist_participant = await self.participant_repo.add_participant(
                    match_id=match_id,
                    user_id=user.id,
                    team_side=team_side,
                    status=ParticipantStatus.WAITLIST,
                )
                match.available_slots = 0
                match.status = MatchStatus.FULL
                await self.session.commit()

                return MatchJoinResponse(
                    message="Match is currently full. You have been added to the waitlist.",
                    match_id=match_id,
                    participant=MatchParticipantRead.model_validate(waitlist_participant),
                    remaining_slots=0,
                    match_status=MatchStatus.FULL,
                )

            # 5. Slot available -> Confirm participant
            new_participant = await self.participant_repo.add_participant(
                match_id=match_id,
                user_id=user.id,
                team_side=team_side,
                status=ParticipantStatus.CONFIRMED,
            )

            new_confirmed_count = confirmed_count + 1
            match.available_slots = max(0, match.total_slots - new_confirmed_count)

            if match.available_slots == 0:
                match.status = MatchStatus.FULL

            await self.session.commit()

            return MatchJoinResponse(
                message="Successfully joined match!",
                match_id=match_id,
                participant=MatchParticipantRead.model_validate(new_participant),
                remaining_slots=match.available_slots,
                match_status=match.status,
            )

    async def guest_join(
        self, match_id: uuid.UUID, payload: GuestJoinRequest, team_side: str = "UNASSIGNED"
    ) -> GuestJoinResponse:
        """
        Join from a shared link without signing up: creates a guest account and joins it
        in one transaction, so a failed join leaves no guest behind.
        """
        # Fail fast before creating anyone; join_match re-checks under the lock
        match = await self.get_match_or_404(match_id)
        if match.status in [MatchStatus.CANCELLED, MatchStatus.COMPLETED]:
            raise AppException(400, "MATCH_CLOSED", f"Cannot join match with status '{match.status}'.")
        await self._reject_tournament_match(match_id)

        guest = await AuthService(self.session).create_guest(payload.full_name, payload.phone)
        join = await self.join_match(guest, match_id, team_side=team_side)
        return GuestJoinResponse(join=join, tokens=issue_tokens(guest))

    async def withdraw_from_match(self, user: User, match_id: uuid.UUID) -> None:
        """
        Withdraw from match with slot re-allocation and waitlist auto-promotion.
        """
        async with get_match_lock(match_id):
            match = await self.get_match_or_404(match_id, for_update=True)

            participant = await self.participant_repo.get_participant(match_id, user.id)
            if not participant:
                raise AppException(400, "NOT_PARTICIPANT", "You are not registered in this match.")

            was_confirmed = participant.status == ParticipantStatus.CONFIRMED
            await self.participant_repo.remove(participant)

            if was_confirmed:
                # Check if someone is on waitlist
                waitlisted = await self.participant_repo.get_first_waitlisted(match_id)
                if waitlisted:
                    # Auto-promote waitlisted player
                    waitlisted.status = ParticipantStatus.CONFIRMED
                else:
                    match.available_slots = min(match.total_slots, match.available_slots + 1)
                    if match.status == MatchStatus.FULL:
                        match.status = MatchStatus.OPEN

            await self.session.commit()

    async def remove_participant(
        self, user: User, match_id: uuid.UUID, target_user_id: uuid.UUID
    ) -> None:
        """
        Captain-managed participant removal.
        """
        async with get_match_lock(match_id):
            match = await self.get_match_or_404(match_id, for_update=True)
            await self.verify_match_creator(match, user)

            if target_user_id == match.creator_id:
                raise AppException(400, "CANNOT_REMOVE_CREATOR", "Cannot remove the match creator/captain.")

            participant = await self.participant_repo.get_participant(match_id, target_user_id)
            if not participant:
                raise EntityNotFoundException("MatchParticipant", target_user_id)

            was_confirmed = participant.status == ParticipantStatus.CONFIRMED
            await self.participant_repo.remove(participant)

            if was_confirmed:
                waitlisted = await self.participant_repo.get_first_waitlisted(match_id)
                if waitlisted:
                    waitlisted.status = ParticipantStatus.CONFIRMED
                else:
                    match.available_slots = min(match.total_slots, match.available_slots + 1)
                    if match.status == MatchStatus.FULL:
                        match.status = MatchStatus.OPEN

            await self.session.commit()

    async def cancel_match(self, user: User, match_id: uuid.UUID) -> Match:
        match = await self.get_match_or_404(match_id)
        await self.verify_match_creator(match, user)

        match.status = MatchStatus.CANCELLED
        await sync_match_stats(self.session, match)
        # Nobody should accept an invite to a cancelled match
        await self.session.execute(
            update(MatchRequest)
            .where(MatchRequest.match_id == match.id, MatchRequest.status == MatchRequestStatus.PENDING)
            .values(status=MatchRequestStatus.CANCELLED, responded_at=datetime.now(timezone.utc))
        )
        confirmed_user_ids = [p.user_id for p in match.participants if p.status == ParticipantStatus.CONFIRMED and p.user_id != user.id]
        if confirmed_user_ids:
            await self.notif_service.notify_users(
                user_ids=confirmed_user_ids,
                notification_type=NotificationType.MATCH_CANCELLATION,
                title=f"Match Cancelled: {match.title}",
                message=f"The match '{match.title}' has been cancelled by the organizer.",
                data={"match_id": str(match.id)},
            )
        await self.session.commit()
        return match

    # --- Opponent Workflow (Challenges) ---
    async def send_challenge(
        self, user: User, match_id: uuid.UUID, payload: MatchChallengeCreate
    ) -> MatchChallenge:
        match = await self.get_match_or_404(match_id)
        await self.verify_match_creator(match, user)

        if not match.host_team_id:
            raise AppException(400, "NOT_A_TEAM_MATCH", "Challenges can only be sent for team matches.")

        if match.host_team_id == payload.challenged_team_id:
            raise AppException(400, "CANNOT_CHALLENGE_SELF", "A team cannot challenge itself.")

        challenged = await self.team_repo.get_by_id(payload.challenged_team_id)
        if not challenged:
            raise EntityNotFoundException("Challenged Team", payload.challenged_team_id)

        pending = await self.challenge_repo.get_pending(match_id, payload.challenged_team_id)
        if pending:
            raise AppException(409, "CHALLENGE_PENDING", "A challenge is already pending with this team.")

        challenge = await self.challenge_repo.create(
            match_id=match_id,
            challenger_team_id=match.host_team_id,
            challenged_team_id=payload.challenged_team_id,
            message=payload.message,
        )
        if challenged.captain_id and challenged.captain_id != user.id:
            await self.notif_service.send_notification(
                user_id=challenged.captain_id,
                notification_type=NotificationType.MATCH_CHALLENGE,
                title=f"Match Challenge: {match.title}",
                message=f"Your team '{challenged.name}' has received a match challenge for '{match.title}'.",
                data={"match_id": str(match.id), "challenge_id": str(challenge.id)},
            )
        await self.session.commit()
        return challenge

    async def respond_to_challenge(
        self, user: User, challenge_id: uuid.UUID, status: ChallengeStatus
    ) -> MatchChallenge:
        challenge = await self.challenge_repo.get_by_id(challenge_id)
        if not challenge:
            raise EntityNotFoundException("MatchChallenge", challenge_id)

        # Verify responding user is captain of challenged team
        challenged_team = await self.team_repo.get_by_id(challenge.challenged_team_id)
        if not challenged_team or (challenged_team.captain_id != user.id and user.role != UserRole.ADMIN):
            raise ForbiddenException("Only the captain of the challenged team can respond.")

        if challenge.status != ChallengeStatus.SENT:
            raise AppException(400, "ALREADY_RESPONDED", "This challenge is no longer pending.")

        match = await self.get_match_or_404(challenge.match_id)
        if status == ChallengeStatus.ACCEPTED:
            match.opposing_team_id = challenge.challenged_team_id

        updated = await self.challenge_repo.update_status(challenge, status)

        challenger_team = await self.team_repo.get_by_id(challenge.challenger_team_id)
        if challenger_team and challenger_team.captain_id:
            await self.notif_service.send_notification(
                user_id=challenger_team.captain_id,
                notification_type=NotificationType.MATCH_ACCEPTANCE,
                title=f"Match Challenge {status.value.capitalize()}",
                message=f"Team '{challenged_team.name}' has {status.value.lower()} your challenge for match '{match.title}'.",
                data={"match_id": str(challenge.match_id)},
            )
        await self.session.commit()
        return updated
