import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import AppException, EntityNotFoundException, ForbiddenException
from app.core.security import create_claim_token
from app.modules.auth.service import AuthService
from app.modules.notifications.models import NotificationType
from app.modules.notifications.service import NotificationService
from app.modules.tournaments.fixture_service import has_fixtures, sync_team_rosters
from app.modules.tournaments.models import (
    Tournament,
    TournamentPlayer,
    TournamentStatus,
    TournamentTeam,
    TournamentTeamStatus,
)
from app.modules.tournaments.schemas import (
    ClaimLink,
    PlayerRead,
    PlayersAdd,
    PlayersAddResult,
    PlayerUpdate,
    TeamCounts,
    TeamRead,
    TeamRegister,
    TeamStatusChange,
    TournamentCreate,
    TournamentRead,
    TournamentStatusChange,
    TournamentUpdate,
)
from app.modules.users.models import Sport, User, UserRole

CLAIM_LINK_DAYS = 30
MAX_LINES_PER_PASTE = 40
# Rosters and team decisions are open until the tournament starts
EDITABLE = (TournamentStatus.DRAFT, TournamentStatus.REGISTRATION_OPEN, TournamentStatus.REGISTRATION_CLOSED)
STATUS_MOVES = {
    TournamentStatus.DRAFT: {TournamentStatus.REGISTRATION_OPEN, TournamentStatus.CANCELLED},
    TournamentStatus.REGISTRATION_OPEN: {TournamentStatus.REGISTRATION_CLOSED, TournamentStatus.CANCELLED},
    TournamentStatus.REGISTRATION_CLOSED: {
        TournamentStatus.REGISTRATION_OPEN,
        TournamentStatus.IN_PROGRESS,  # once fixtures are out
        TournamentStatus.CANCELLED,
    },
    TournamentStatus.IN_PROGRESS: {TournamentStatus.CANCELLED},
}
# Teams that hold a place in the tournament (and so keep their players to themselves)
ACTIVE_TEAM = (TournamentTeamStatus.PENDING, TournamentTeamStatus.APPROVED, TournamentTeamStatus.WAITLIST)
PHONE_RE = re.compile(r"^\+?\d{7,15}$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; they are stored as UTC
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_phone(raw: str) -> Optional[str]:
    """
    One form per number, so the same player typed two ways still matches:
    '+91 98765-43210', '98765 43210' and '098765 43210' -> '+919876543210'.
    Numbers without a country code are taken as Indian (+91). None if it isn't a phone number.
    """
    cleaned = re.sub(r"[\s\-().]", "", raw)
    if not PHONE_RE.match(cleaned):
        return None
    if cleaned.startswith("+"):
        return cleaned
    if len(cleaned) == 10:
        return "+91" + cleaned
    if len(cleaned) == 11 and cleaned.startswith("0"):
        return "+91" + cleaned[1:]
    if len(cleaned) == 12 and cleaned.startswith("91"):
        return "+" + cleaned
    return "+" + cleaned


def parse_player_line(line: str) -> Tuple[str, Optional[str], Optional[str]]:
    """'Ravi Kumar, 98765 43210' -> (name, phone, error). Name and phone are split on a comma or tab."""
    parts = re.split(r"[,\t]", line, maxsplit=1)
    name = " ".join(parts[0].split())
    rest = parts[1].strip() if len(parts) > 1 else ""
    phone = None
    if rest:
        phone = normalize_phone(rest)
        if phone is None:
            return name, None, f"'{line.strip()}': couldn't read the phone number"
    if not 2 <= len(name) <= 64:
        return name, None, f"'{line.strip()}': name must be 2-64 characters"
    return name, phone, None


class TournamentService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.notifications = NotificationService(session)

    # --- Loading and permissions ---
    async def get_or_404(self, tournament_id: uuid.UUID) -> Tournament:
        # Load teams, rosters and captains up front (and refresh them after a commit), so nothing
        # is lazy-loaded later outside the async context
        stmt = (
            select(Tournament)
            .where(Tournament.id == tournament_id)
            .options(
                selectinload(Tournament.teams).selectinload(TournamentTeam.players).selectinload(TournamentPlayer.user),
                selectinload(Tournament.teams).selectinload(TournamentTeam.captain),
            )
            .execution_options(populate_existing=True)
        )
        tournament = (await self.session.execute(stmt)).scalars().first()
        if not tournament:
            raise EntityNotFoundException("Tournament", tournament_id)
        return tournament

    @staticmethod
    def is_organizer(tournament: Tournament, user: Optional[User]) -> bool:
        return bool(user and (tournament.organizer_id == user.id or user.role == UserRole.ADMIN))

    def require_organizer(self, tournament: Tournament, user: User) -> None:
        if not self.is_organizer(tournament, user):
            raise ForbiddenException("Only the tournament organizer can do this.")

    @staticmethod
    def require_editable(tournament: Tournament) -> None:
        if tournament.status not in EDITABLE:
            raise AppException(400, "TOURNAMENT_LOCKED", "Teams and rosters can't change once the tournament has started.")

    async def get_team_or_404(self, tournament: Tournament, team_id: uuid.UUID) -> TournamentTeam:
        team = await self.session.get(TournamentTeam, team_id)
        if not team or team.tournament_id != tournament.id:
            raise EntityNotFoundException("Team", team_id)
        return team

    def require_team_manager(self, tournament: Tournament, team: TournamentTeam, user: User) -> None:
        if team.captain_id != user.id and not self.is_organizer(tournament, user):
            raise ForbiddenException("Only the team's captain or the organizer can change this team.")

    # --- Reads ---
    @staticmethod
    def counts(tournament: Tournament) -> TeamCounts:
        teams = tournament.teams
        return TeamCounts(
            approved=sum(t.status == TournamentTeamStatus.APPROVED for t in teams),
            pending=sum(t.status == TournamentTeamStatus.PENDING for t in teams),
            waitlist=sum(t.status == TournamentTeamStatus.WAITLIST for t in teams),
        )

    @staticmethod
    def registration_open(tournament: Tournament) -> bool:
        closes = tournament.registration_closes_at
        return tournament.status == TournamentStatus.REGISTRATION_OPEN and (closes is None or _now() < _aware(closes))

    def to_read(self, tournament: Tournament, viewer: Optional[User] = None) -> TournamentRead:
        counts = self.counts(tournament)
        mine = None
        if viewer:
            mine = next(
                (t.id for t in tournament.teams if t.status in ACTIVE_TEAM and any(p.user_id == viewer.id for p in t.players)),
                None,
            )
        return TournamentRead(
            **{f: getattr(tournament, f) for f in TournamentCreate.model_fields},
            id=tournament.id,
            organizer_id=tournament.organizer_id,
            organizer_name=tournament.organizer.full_name,
            status=tournament.status,
            sport=tournament.sport,
            counts=counts,
            spots_left=max(0, tournament.team_cap - counts.approved),
            registration_open=self.registration_open(tournament),
            created_at=tournament.created_at,
            first_match_time=tournament.first_match_time,
            slot_minutes=tournament.slot_minutes,
            is_organizer=self.is_organizer(tournament, viewer),
            my_team_id=mine,
        )

    def team_read(self, tournament: Tournament, team: TournamentTeam, viewer: Optional[User], with_players: bool) -> TeamRead:
        sees_phones = bool(viewer and (team.captain_id == viewer.id or self.is_organizer(tournament, viewer)))
        position = None
        if team.status == TournamentTeamStatus.WAITLIST:
            line = sorted(
                (t for t in tournament.teams if t.status == TournamentTeamStatus.WAITLIST),
                key=lambda t: _aware(t.status_changed_at),
            )
            position = next(i for i, t in enumerate(line, 1) if t.id == team.id)
        players = None
        if with_players:
            players = [
                PlayerRead(
                    id=p.id,
                    user_id=p.user_id,
                    display_name=p.display_name,
                    phone=p.phone if sees_phones else None,
                    jersey_number=p.jersey_number,
                    is_captain=p.is_captain,
                    is_vice_captain=p.is_vice_captain,
                    claimed=not p.user.is_guest,
                )
                for p in team.players
            ]
        return TeamRead(
            id=team.id,
            tournament_id=team.tournament_id,
            name=team.name,
            status=team.status,
            captain_id=team.captain_id,
            captain_name=team.captain.full_name,
            registered_at=team.registered_at,
            player_count=len(team.players),
            roster_complete=len(team.players) >= tournament.roster_min,
            waitlist_position=position,
            pool=team.pool if team.status == TournamentTeamStatus.APPROVED else None,
            players=players,
        )

    async def list_public(self, city: Optional[str] = None, sport_id: Optional[uuid.UUID] = None) -> List[Tournament]:
        stmt = (
            select(Tournament)
            .where(Tournament.status.in_([
                TournamentStatus.REGISTRATION_OPEN,
                TournamentStatus.REGISTRATION_CLOSED,
                TournamentStatus.IN_PROGRESS,
            ]))
            .order_by(Tournament.start_date)
            .limit(50)
        )
        if city:
            stmt = stmt.where(Tournament.city.ilike(city.strip()))
        if sport_id:
            stmt = stmt.where(Tournament.sport_id == sport_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_mine(self, user: User) -> List[Tournament]:
        """Tournaments I organize or play in (as captain or on a roster), drafts included."""
        playing = select(TournamentPlayer.tournament_id).where(TournamentPlayer.user_id == user.id)
        stmt = (
            select(Tournament)
            .where(or_(Tournament.organizer_id == user.id, Tournament.id.in_(playing)))
            .order_by(Tournament.start_date.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    def visible_teams(self, tournament: Tournament, viewer: Optional[User]) -> List[TournamentTeam]:
        """Organizers see every team; others see approved and waitlisted teams, plus their own."""
        if self.is_organizer(tournament, viewer):
            teams = list(tournament.teams)
        else:
            teams = [
                t for t in tournament.teams
                if t.status in (TournamentTeamStatus.APPROVED, TournamentTeamStatus.WAITLIST)
                or (viewer and t.captain_id == viewer.id)
            ]
        order = {s: i for i, s in enumerate(TournamentTeamStatus)}
        return sorted(teams, key=lambda t: (order[t.status], _aware(t.status_changed_at)))

    # --- Setup ---
    async def create(self, user: User, payload: TournamentCreate) -> Tournament:
        if user.is_guest:
            raise AppException(400, "ACCOUNT_REQUIRED", "Save your account with an email and password to organize a tournament.")
        if not await self.session.get(Sport, payload.sport_id):
            raise EntityNotFoundException("Sport", payload.sport_id)
        tournament = Tournament(**payload.model_dump(), organizer_id=user.id)
        self.session.add(tournament)
        await self.session.commit()
        return await self.get_or_404(tournament.id)

    async def update(self, user: User, tournament_id: uuid.UUID, payload: TournamentUpdate) -> Tournament:
        tournament = await self.get_or_404(tournament_id)
        self.require_organizer(tournament, user)
        if tournament.status not in EDITABLE:
            raise AppException(400, "TOURNAMENT_LOCKED", "A tournament can't be edited once it has started.")

        # Re-validate the merged settings with the same rules as creation
        merged = {f: getattr(tournament, f) for f in TournamentCreate.model_fields}
        merged.update(payload.model_dump(exclude_unset=True))
        try:
            checked = TournamentCreate.model_validate(merged)
        except ValidationError as exc:
            reasons = "; ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors())
            raise AppException(422, "INVALID_SETTINGS", reasons)

        approved = self.counts(tournament).approved
        if checked.team_cap < approved:
            raise AppException(
                400, "CAP_BELOW_APPROVED", f"{approved} teams are already approved; the cap can't go below that."
            )
        largest = max((len(t.players) for t in tournament.teams if t.status in ACTIVE_TEAM), default=0)
        if checked.roster_max < largest:
            raise AppException(
                400, "ROSTER_MAX_TOO_LOW", f"A team already has {largest} players; the roster maximum can't go below that."
            )
        for field, value in checked.model_dump().items():
            setattr(tournament, field, value)
        await self._fill_from_waitlist(tournament)  # a raised cap lets waiting teams in
        await self.session.commit()
        return await self.get_or_404(tournament.id)

    async def change_status(self, user: User, tournament_id: uuid.UUID, payload: TournamentStatusChange) -> Tournament:
        tournament = await self.get_or_404(tournament_id)
        self.require_organizer(tournament, user)
        if payload.status not in STATUS_MOVES.get(tournament.status, set()):
            raise AppException(
                400,
                "INVALID_STATUS_CHANGE",
                f"Can't go from {tournament.status.value.lower()} to {payload.status.value.lower()}.",
            )
        made = await has_fixtures(self.session, tournament.id)
        if payload.status == TournamentStatus.IN_PROGRESS and not made:
            raise AppException(400, "NO_FIXTURES", "Make the fixtures before starting the tournament.")
        if payload.status == TournamentStatus.REGISTRATION_OPEN and made:
            raise AppException(409, "FIXTURES_MADE", "Fixtures are out. Clear them before reopening registration.")
        tournament.status = payload.status
        await self.session.commit()
        return await self.get_or_404(tournament.id)

    async def require_no_fixtures(self, tournament: Tournament) -> None:
        """Which teams are in is fixed once fixtures are made (they'd point at a team that left)."""
        if await has_fixtures(self.session, tournament.id):
            raise AppException(
                409, "FIXTURES_MADE", "Fixtures are out, so teams can't change. Clear the fixtures first."
            )

    # --- Teams ---
    async def register_team(self, user: User, tournament_id: uuid.UUID, payload: TeamRegister) -> Tuple[TournamentTeam, PlayersAddResult]:
        tournament = await self.get_or_404(tournament_id)
        if not self.registration_open(tournament):
            raise AppException(400, "REGISTRATION_CLOSED", "Registration for this tournament is not open.")
        if user.is_guest:
            raise AppException(
                400, "CAPTAIN_ACCOUNT_REQUIRED", "Captains need an account: save yours with an email and password first."
            )
        if any(p.user_id == user.id for t in tournament.teams if t.status in ACTIVE_TEAM for p in t.players):
            raise AppException(409, "ALREADY_IN_TOURNAMENT", "You're already in a team in this tournament.")
        if any(t.captain_id == user.id for t in tournament.teams):
            # A withdrawn or rejected captain row still holds the unique (tournament, captain) pair
            raise AppException(409, "ALREADY_REGISTERED", "You've already registered a team for this tournament.")
        taken = {t.name.lower() for t in tournament.teams if t.status in ACTIVE_TEAM}
        if payload.name.lower() in taken:
            raise AppException(409, "TEAM_NAME_TAKEN", f"A team called '{payload.name}' is already registered.")

        team = TournamentTeam(tournament_id=tournament.id, captain_id=user.id, name=payload.name)
        team.players.append(
            TournamentPlayer(tournament_id=tournament.id, user_id=user.id, display_name=user.full_name, is_captain=True)
        )
        tournament.teams.append(team)
        await self.session.flush()

        result = PlayersAddResult()
        if payload.players:
            result = await self._add_players(tournament, team, payload.players)

        if tournament.auto_approve:
            self._place(tournament, team)
            await self._notify_captain(tournament, team)
        else:
            await self.notifications.send_notification(
                user_id=tournament.organizer_id,
                notification_type=NotificationType.TOURNAMENT_TEAM_REGISTERED,
                title=f"New team for {tournament.name}: {team.name}",
                message=f"{user.full_name} registered {team.name}. Approve or reject it.",
                data={"tournament_id": str(tournament.id), "team_id": str(team.id)},
            )
        await self.session.commit()
        return team, result

    def _place(self, tournament: Tournament, team: TournamentTeam) -> None:
        """Approve into a free spot, or onto the waitlist when the cap is reached."""
        approved = sum(t.status == TournamentTeamStatus.APPROVED and t.id != team.id for t in tournament.teams)
        team.status = TournamentTeamStatus.APPROVED if approved < tournament.team_cap else TournamentTeamStatus.WAITLIST
        team.status_changed_at = _now()

    async def _fill_from_waitlist(self, tournament: Tournament) -> None:
        """Move waiting teams in, first come first served, while there are free spots."""
        waiting = sorted(
            (t for t in tournament.teams if t.status == TournamentTeamStatus.WAITLIST),
            key=lambda t: _aware(t.status_changed_at),
        )
        for team in waiting:
            if self.counts(tournament).approved >= tournament.team_cap:
                break
            team.status = TournamentTeamStatus.APPROVED
            team.status_changed_at = _now()
            await self._notify_captain(tournament, team, promoted=True)

    async def _notify_captain(self, tournament: Tournament, team: TournamentTeam, promoted: bool = False) -> None:
        text = {
            TournamentTeamStatus.APPROVED: "is in" + (" (moved up from the waitlist)" if promoted else ""),
            TournamentTeamStatus.WAITLIST: "is on the waitlist; you'll move up if a team drops out",
            TournamentTeamStatus.REJECTED: "was not accepted",
        }.get(team.status)
        if not text:
            return
        await self.notifications.send_notification(
            user_id=team.captain_id,
            notification_type=NotificationType.TOURNAMENT_TEAM_STATUS,
            title=f"{team.name} {text.split(';')[0]} for {tournament.name}",
            message=f"Your team {team.name} {text}.",
            data={"tournament_id": str(tournament.id), "team_id": str(team.id)},
        )

    async def set_team_status(
        self, user: User, tournament_id: uuid.UUID, team_id: uuid.UUID, payload: TeamStatusChange
    ) -> TournamentTeam:
        tournament = await self.get_or_404(tournament_id)
        self.require_organizer(tournament, user)
        self.require_editable(tournament)
        team = await self.get_team_or_404(tournament, team_id)
        if team.status == TournamentTeamStatus.WITHDRAWN:
            raise AppException(400, "TEAM_WITHDRAWN", "This team has withdrawn.")
        await self.require_no_fixtures(tournament)

        was_approved = team.status == TournamentTeamStatus.APPROVED
        if payload.status == TournamentTeamStatus.APPROVED:
            if was_approved:
                return team
            self._place(tournament, team)
        else:
            team.status = TournamentTeamStatus.REJECTED
            team.status_changed_at = _now()
            team.pool = None
            if was_approved:
                await self._fill_from_waitlist(tournament)
        await self._notify_captain(tournament, team)
        await self.session.commit()
        return team

    async def withdraw_team(self, user: User, tournament_id: uuid.UUID, team_id: uuid.UUID) -> TournamentTeam:
        tournament = await self.get_or_404(tournament_id)
        team = await self.get_team_or_404(tournament, team_id)
        self.require_team_manager(tournament, team, user)
        self.require_editable(tournament)
        if team.status == TournamentTeamStatus.WITHDRAWN:
            return team
        await self.require_no_fixtures(tournament)
        was_approved = team.status == TournamentTeamStatus.APPROVED
        team.status = TournamentTeamStatus.WITHDRAWN
        team.status_changed_at = _now()
        team.pool = None
        # Free the players so they can join another team; the captain row stays as the team's owner
        for p in [p for p in team.players if not p.is_captain]:
            team.players.remove(p)
        if was_approved:
            await self._fill_from_waitlist(tournament)
        await self.session.commit()
        return team

    # --- Rosters ---
    async def add_players(
        self, user: User, tournament_id: uuid.UUID, team_id: uuid.UUID, payload: PlayersAdd
    ) -> PlayersAddResult:
        tournament = await self.get_or_404(tournament_id)
        team = await self.get_team_or_404(tournament, team_id)
        self.require_team_manager(tournament, team, user)
        self.require_editable(tournament)
        if team.status not in ACTIVE_TEAM:
            raise AppException(400, "TEAM_NOT_ACTIVE", "Players can only be added to a team that is still in the tournament.")
        result = await self._add_players(tournament, team, payload.text)
        await sync_team_rosters(self.session, team)  # new players go into the team's upcoming fixtures
        await self.session.commit()
        return result

    async def _add_players(self, tournament: Tournament, team: TournamentTeam, text: str) -> PlayersAddResult:
        result = PlayersAddResult()
        lines = [line for line in text.splitlines() if line.strip()]
        if len(lines) > MAX_LINES_PER_PASTE:
            result.skipped.append(f"Only the first {MAX_LINES_PER_PASTE} lines were read.")
            lines = lines[:MAX_LINES_PER_PASTE]

        # Who is already in this tournament (one team per player; a rejected team keeps its roster)
        others = {p.user_id: t for t in tournament.teams for p in t.players}
        phones = {
            p.phone: t for t in tournament.teams if t.status in ACTIVE_TEAM for p in t.players if p.phone
        }
        other_names = {
            p.display_name.lower(): t.name
            for t in tournament.teams
            if t.status in ACTIVE_TEAM and t.id != team.id
            for p in t.players
        }
        auth = AuthService(self.session)

        for line in lines:
            name, phone, error = parse_player_line(line)
            if error:
                result.skipped.append(error)
                continue
            if len(team.players) >= tournament.roster_max:
                result.skipped.append(f"{name}: roster is full (max {tournament.roster_max})")
                continue
            if any(p.display_name.lower() == name.lower() for p in team.players):
                result.skipped.append(f"{name}: already in this team")
                continue
            if phone and phone in phones:
                result.skipped.append(f"{name}: that phone number is already in {phones[phone].name}")
                continue

            user = None
            if phone:
                # Someone who already uses the app with this number joins as themselves
                # Profiles store phones as typed, so match on the last digits, then compare properly
                candidates = (
                    await self.session.execute(
                        select(User).where(
                            User.phone.like(f"%{phone[-4:]}"), User.is_guest.is_(False), User.is_active.is_(True)
                        )
                    )
                ).scalars().all()
                user = next((u for u in candidates if normalize_phone(u.phone or "") == phone), None)
                if user and user.id in others:
                    result.skipped.append(f"{name}: already plays for {others[user.id].name}")
                    continue
            if user is None:
                user = await auth.create_guest(name, phone)

            player = TournamentPlayer(
                tournament_id=tournament.id, team_id=team.id, user_id=user.id, display_name=name, phone=phone
            )
            team.players.append(player)
            await self.session.flush()
            await self.session.refresh(player, ["user"])
            others[user.id] = team
            if phone:
                phones[phone] = team
            if name.lower() in other_names:
                result.warnings.append(f"{name}: a player with the same name is in {other_names[name.lower()]}")
            result.added.append(
                PlayerRead(
                    id=player.id,
                    user_id=user.id,
                    display_name=name,
                    phone=phone,
                    jersey_number=None,
                    is_captain=False,
                    is_vice_captain=False,
                    claimed=not user.is_guest,
                )
            )
        return result

    async def _player_or_404(self, team: TournamentTeam, player_id: uuid.UUID) -> TournamentPlayer:
        player = next((p for p in team.players if p.id == player_id), None)
        if not player:
            raise EntityNotFoundException("Player", player_id)
        return player

    async def update_player(
        self, user: User, tournament_id: uuid.UUID, team_id: uuid.UUID, player_id: uuid.UUID, payload: PlayerUpdate
    ) -> TournamentTeam:
        tournament = await self.get_or_404(tournament_id)
        team = await self.get_team_or_404(tournament, team_id)
        self.require_team_manager(tournament, team, user)
        player = await self._player_or_404(team, player_id)
        if payload.jersey_number is not None:
            player.jersey_number = payload.jersey_number
        if payload.is_vice_captain is not None:
            if payload.is_vice_captain:
                for p in team.players:  # one vice-captain per team
                    p.is_vice_captain = False
            player.is_vice_captain = payload.is_vice_captain and not player.is_captain
        await self.session.commit()
        return team

    async def remove_player(self, user: User, tournament_id: uuid.UUID, team_id: uuid.UUID, player_id: uuid.UUID) -> None:
        tournament = await self.get_or_404(tournament_id)
        team = await self.get_team_or_404(tournament, team_id)
        self.require_team_manager(tournament, team, user)
        if tournament.status not in EDITABLE and not self.is_organizer(tournament, user):
            raise AppException(400, "ROSTER_LOCKED", "The roster is locked; ask the organizer to change it.")
        player = await self._player_or_404(team, player_id)
        if player.is_captain:
            raise AppException(400, "CANNOT_REMOVE_CAPTAIN", "The captain can't be removed from the team.")
        team.players.remove(player)
        await sync_team_rosters(self.session, team)
        await self.session.commit()

    async def claim_link(self, user: User, tournament_id: uuid.UUID, team_id: uuid.UUID, player_id: uuid.UUID) -> ClaimLink:
        """A link the captain sends a player so they can claim their profile and stats."""
        tournament = await self.get_or_404(tournament_id)
        team = await self.get_team_or_404(tournament, team_id)
        self.require_team_manager(tournament, team, user)
        player = await self._player_or_404(team, player_id)
        if not player.user.is_guest:
            raise AppException(400, "ALREADY_CLAIMED", f"{player.display_name} already has their own account.")
        return ClaimLink(
            token=create_claim_token(player.user_id, days=CLAIM_LINK_DAYS),
            expires_at=_now() + timedelta(days=CLAIM_LINK_DAYS),
        )
