import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.exceptions import AppException, EntityNotFoundException, ForbiddenException
from app.modules.match_requests.models import MatchRequest, MatchRequestStatus
from app.modules.match_requests.schemas import (
    MatchRequestCreate,
    MatchRequestRead,
    MatchRequestResponse,
    MatchRequestSendResult,
    PlayerCard,
    SkippedPlayer,
)
from app.modules.matches.models import Match, MatchParticipant, MatchStatus, ParticipantStatus
from app.modules.matches.service import MatchService
from app.modules.notifications.models import NotificationType
from app.modules.notifications.service import NotificationService
from app.modules.stats.models import PlayerMatchStats
from app.modules.stats.rating import career_rating
from app.modules.users.models import PlayerProfile, PlayerSportPreference, User, UserRole
from app.modules.venues.service import haversine_distance_km

# Matches are local games in India (no daylight saving), so "morning"/"weekend" use IST
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))
REQUEST_TTL = timedelta(hours=24)
REQUEST_CUTOFF = timedelta(minutes=30)  # no new requests (and expiry) this close to kick-off
MIN_PENDING_CAP = 5
MAX_REQUESTS_PER_DAY = 30
CANDIDATE_LIMIT = 200
RESULT_LIMIT = 50
NEARBY_KM = 25  # beyond this, someone with a location in another city isn't "nearby"
ACTIVE_PARTICIPANT = (ParticipantStatus.CONFIRMED, ParticipantStatus.WAITLIST)


def _aware(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; they are stored as UTC
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def availability_slot(start: datetime) -> str:
    """Which availability box a match time falls in, e.g. WEEKEND_MORNING."""
    local = _aware(start).astimezone(LOCAL_TZ)
    day = "WEEKEND" if local.weekday() >= 5 else "WEEKDAY"
    part = "MORNING" if local.hour < 12 else "EVENING"
    return f"{day}_{part}"


def distance_band(km: Optional[float]) -> Optional[str]:
    """Distances are only ever shown in bands, never exactly."""
    if km is None:
        return None
    if km < 2:
        return "<2 km"
    if km < 5:
        return "2-5 km"
    if km < 10:
        return "5-10 km"
    return "10+ km"


def _distance_points(km: Optional[float]) -> float:
    if km is None:
        return 0.0
    return 3.0 if km < 2 else 2.0 if km < 5 else 1.0 if km < 10 else 0.0


class MatchRequestService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.match_service = MatchService(session)
        self.notif_service = NotificationService(session)

    # --- Helpers ---
    async def _organizer_match(self, user: User, match_id: uuid.UUID) -> Match:
        match = await self.match_service.get_match_or_404(match_id)
        if match.creator_id != user.id and user.role != UserRole.ADMIN:
            raise ForbiddenException("Only the match organizer can find players and send requests.")
        return match

    @staticmethod
    def _check_recruiting(match: Match) -> None:
        if match.status != MatchStatus.OPEN:
            raise AppException(400, "MATCH_NOT_OPEN", "Requests can only be sent while the match has open spots.")
        if _aware(match.scheduled_start_time) - _now() < REQUEST_CUTOFF:
            raise AppException(400, "MATCH_STARTING", "This match starts too soon to send requests.")

    @staticmethod
    def _expire_if_due(req: MatchRequest, now: datetime) -> bool:
        """Requests expire when read rather than by a background job. Returns True if it changed."""
        if req.status != MatchRequestStatus.PENDING:
            return False
        match_over = req.match is not None and req.match.status not in (MatchStatus.OPEN, MatchStatus.FULL)
        if _aware(req.expires_at) <= now or match_over:
            req.status = MatchRequestStatus.EXPIRED
            return True
        return False

    @staticmethod
    def _to_read(req: MatchRequest) -> MatchRequestRead:
        match = req.match
        return MatchRequestRead(
            id=req.id,
            match_id=req.match_id,
            organizer_id=req.organizer_id,
            organizer_name=req.organizer.full_name,
            player_id=req.player_id,
            player_name=req.player.full_name,
            message=req.message,
            status=req.status,
            decline_reason=req.decline_reason,
            resulting_participant_status=req.resulting_participant_status,
            expires_at=req.expires_at,
            created_at=req.created_at,
            responded_at=req.responded_at,
            match_title=match.title,
            match_format=match.match_format,
            sport_slug=match.sport.slug if match.sport else None,
            venue_name=match.venue_name,
            city=match.city,
            scheduled_start_time=match.scheduled_start_time,
            available_slots=match.available_slots,
        )

    async def _get_requests(self, *conditions) -> List[MatchRequest]:
        stmt = select(MatchRequest).where(*conditions).order_by(MatchRequest.created_at.desc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def _expire_and_save(self, requests: List[MatchRequest]) -> None:
        now = _now()
        if any([self._expire_if_due(r, now) for r in requests]):
            await self.session.commit()

    # --- Find players ---
    async def find_players(
        self,
        user: User,
        match_id: uuid.UUID,
        tags: Optional[List[str]] = None,
        skill_level: Optional[str] = None,
        max_distance_km: Optional[float] = None,
        played_with_me: bool = False,
        available_only: bool = False,
        min_rating: Optional[float] = None,
    ) -> List[PlayerCard]:
        match = await self._organizer_match(user, match_id)
        self._check_recruiting(match)
        sport_slug = match.sport.slug if match.sport else ""

        excluded = {p.user_id for p in match.participants if p.status in ACTIVE_PARTICIPANT} | {user.id}
        stmt = (
            select(User, PlayerProfile, PlayerSportPreference)
            .join(PlayerProfile, PlayerProfile.user_id == User.id)
            .join(
                PlayerSportPreference,
                and_(
                    PlayerSportPreference.profile_id == PlayerProfile.id,
                    PlayerSportPreference.sport_id == match.sport_id,
                ),
            )
            .where(
                PlayerProfile.is_discoverable.is_(True),
                PlayerProfile.accepts_match_requests.is_(True),
                User.is_active.is_(True),
                User.is_guest.is_(False),
                User.id.not_in(excluded),
            )
            .limit(CANDIDATE_LIMIT)
        )
        if match.city:
            # Same city, or a saved location we can measure from
            stmt = stmt.where(
                or_(func.lower(PlayerProfile.city) == match.city.strip().lower(), PlayerProfile.home_lat.is_not(None))
            )
        rows = (await self.session.execute(stmt)).all()

        candidates = []
        for player, profile, pref in rows:
            km = None
            if None not in (match.latitude, match.longitude, profile.home_lat, profile.home_lng):
                km = haversine_distance_km(match.latitude, match.longitude, profile.home_lat, profile.home_lng)
            same_city = bool(
                match.city and profile.city and profile.city.strip().lower() == match.city.strip().lower()
            )
            if match.city and not same_city and (km is None or km > NEARBY_KM):
                continue
            if max_distance_km is not None and (km is None or km > max_distance_km):
                continue
            candidates.append((player, profile, pref, km))

        ids = [c[0].id for c in candidates]
        if not ids:
            return []

        stat_rows: Dict[uuid.UUID, List[PlayerMatchStats]] = defaultdict(list)
        for r in (
            await self.session.execute(
                select(PlayerMatchStats)
                .where(PlayerMatchStats.user_id.in_(ids), PlayerMatchStats.sport_slug == sport_slug)
                .order_by(PlayerMatchStats.match_date.desc())
            )
        ).scalars():
            stat_rows[r.user_id].append(r)

        me, them = aliased(MatchParticipant), aliased(MatchParticipant)
        played_together = dict(
            (
                await self.session.execute(
                    select(them.user_id, func.count())
                    .join(me, me.match_id == them.match_id)
                    .join(Match, Match.id == them.match_id)
                    .where(
                        me.user_id == user.id,
                        them.user_id.in_(ids),
                        me.status == ParticipantStatus.CONFIRMED,
                        them.status == ParticipantStatus.CONFIRMED,
                        Match.status == MatchStatus.COMPLETED,
                    )
                    .group_by(them.user_id)
                )
            ).all()
        )

        existing = await self._get_requests(MatchRequest.match_id == match_id, MatchRequest.player_id.in_(ids))
        await self._expire_and_save(existing)
        request_status = {r.player_id: r.status for r in existing}

        slot = availability_slot(match.scheduled_start_time)
        wanted = set(tags or [])
        scored = []
        for player, profile, pref, km in candidates:
            player_tags = list(pref.strength_tags or [])
            matching = wanted & set(player_tags)
            if wanted and not matching:
                continue
            pref_skill = pref.skill_level.value if pref.skill_level else None
            if skill_level and pref_skill != skill_level:
                continue
            available = slot in (profile.availability or [])
            if available_only and not available:
                continue
            played = played_together.get(player.id, 0)
            if played_with_me and not played:
                continue
            rating, _ = career_rating(stat_rows[player.id])
            if min_rating is not None and (rating is None or rating < min_rating):
                continue

            score = (
                3 * len(matching)
                + (2 if match.skill_level == pref_skill else 0)
                + (2 if available else 0)
                + (2 if played else 0)
                + _distance_points(km)
                + ((rating - 5) * 0.6 if rating is not None else 0)
            )
            card = PlayerCard(
                user_id=player.id,
                full_name=player.full_name,
                avatar_url=profile.avatar_url,
                area_label=profile.area_label,
                city=profile.city,
                distance_band=distance_band(km),
                skill_level=pref_skill,
                primary_position=pref.primary_position,
                strength_tags=player_tags,
                matches_played=len(stat_rows[player.id]),
                rating=rating,
                played_with_you=played,
                available_at_match_time=available,
                request_status=request_status.get(player.id),
            )
            scored.append((score, card))

        scored.sort(key=lambda sc: (-sc[0], -sc[1].matches_played, sc[1].full_name))
        return [card for _, card in scored[:RESULT_LIMIT]]

    # --- Organizer: send / list / cancel ---
    async def send_requests(
        self, user: User, match_id: uuid.UUID, payload: MatchRequestCreate
    ) -> MatchRequestSendResult:
        match = await self._organizer_match(user, match_id)
        self._check_recruiting(match)
        now = _now()

        existing = {r.player_id: r for r in await self._get_requests(MatchRequest.match_id == match_id)}
        for r in existing.values():
            self._expire_if_due(r, now)
        pending = sum(1 for r in existing.values() if r.status == MatchRequestStatus.PENDING)
        pending_cap = max(MIN_PENDING_CAP, 2 * match.available_slots)

        recent = (
            await self.session.execute(
                select(MatchRequest.created_at)
                .where(MatchRequest.organizer_id == user.id)
                .order_by(MatchRequest.created_at.desc())
                .limit(MAX_REQUESTS_PER_DAY)
            )
        ).scalars().all()
        sent_today = sum(1 for created in recent if now - _aware(created) < timedelta(days=1))

        participants = {p.user_id: p.status for p in match.participants}
        players = {
            u.id: u
            for u in (await self.session.execute(select(User).where(User.id.in_(payload.player_ids)))).scalars()
        }
        expires_at = min(now + REQUEST_TTL, _aware(match.scheduled_start_time) - REQUEST_CUTOFF)

        result = MatchRequestSendResult()
        to_notify: List[MatchRequest] = []
        for player_id in dict.fromkeys(payload.player_ids):
            player = players.get(player_id)
            prev = existing.get(player_id)
            reason = None
            if player is None:
                reason = "Player not found"
            elif player_id == user.id:
                reason = "You are the organizer"
            elif participants.get(player_id) in ACTIVE_PARTICIPANT:
                reason = "Already in this match"
            elif (
                player.is_guest
                or not player.is_active
                or not player.profile
                or not player.profile.is_discoverable
                or not player.profile.accepts_match_requests
            ):
                reason = "Not accepting match requests"
            elif prev and prev.status == MatchRequestStatus.PENDING:
                reason = "Already requested"
            elif prev and prev.status == MatchRequestStatus.DECLINED:
                reason = "Already declined this match"
            elif prev and prev.status == MatchRequestStatus.ACCEPTED:
                reason = "Already accepted"
            elif pending >= pending_cap:
                reason = f"Too many pending requests for this match (max {pending_cap})"
            elif sent_today >= MAX_REQUESTS_PER_DAY:
                reason = f"Daily limit of {MAX_REQUESTS_PER_DAY} requests reached"
            if reason:
                result.skipped.append(SkippedPlayer(player_id=player_id, reason=reason))
                continue

            if prev:  # cancelled or expired before: ask again on the same row
                req = prev
                req.organizer_id = user.id
                req.decline_reason = None
                req.resulting_participant_status = None
                req.responded_at = None
                req.created_at = now
            else:
                req = MatchRequest(match_id=match_id, player_id=player_id, organizer_id=user.id)
                self.session.add(req)
            req.status = MatchRequestStatus.PENDING
            req.message = payload.message
            req.expires_at = expires_at
            pending += 1
            sent_today += 1
            to_notify.append(req)

        await self.session.flush()
        when = _aware(match.scheduled_start_time).astimezone(LOCAL_TZ).strftime("%a %d %b, %I:%M %p")
        for req in to_notify:
            await self.session.refresh(req, ["match", "organizer", "player"])
            await self.notif_service.send_notification(
                user_id=req.player_id,
                notification_type=NotificationType.MATCH_REQUEST,
                title=f"{user.full_name} wants you for {match.title}",
                message=f"{when} at {match.venue_name}. {match.available_slots} spots left."
                + (f' "{payload.message}"' if payload.message else ""),
                data={"match_id": str(match_id), "request_id": str(req.id)},
            )
            result.sent.append(self._to_read(req))
        await self.session.commit()
        return result

    async def list_for_match(self, user: User, match_id: uuid.UUID) -> List[MatchRequestRead]:
        await self._organizer_match(user, match_id)
        requests = await self._get_requests(MatchRequest.match_id == match_id)
        await self._expire_and_save(requests)
        return [self._to_read(r) for r in requests]

    async def cancel(self, user: User, match_id: uuid.UUID, request_id: uuid.UUID) -> None:
        await self._organizer_match(user, match_id)
        req = await self.session.get(MatchRequest, request_id)
        if not req or req.match_id != match_id:
            raise EntityNotFoundException("MatchRequest", request_id)
        self._expire_if_due(req, _now())
        if req.status != MatchRequestStatus.PENDING:
            await self.session.commit()
            raise AppException(400, "REQUEST_NOT_PENDING", f"This request is already {req.status.value.lower()}.")
        req.status = MatchRequestStatus.CANCELLED
        req.responded_at = _now()
        await self.session.commit()

    # --- Player: list / respond ---
    async def my_requests(
        self, user: User, status: Optional[MatchRequestStatus] = None
    ) -> List[MatchRequestRead]:
        requests = await self._get_requests(MatchRequest.player_id == user.id)
        await self._expire_and_save(requests)
        if status:
            requests = [r for r in requests if r.status == status]
        return [self._to_read(r) for r in requests[:RESULT_LIMIT]]

    async def respond(
        self, user: User, request_id: uuid.UUID, payload: MatchRequestResponse
    ) -> MatchRequestRead:
        req = await self.session.get(MatchRequest, request_id)
        if not req or req.player_id != user.id:
            raise EntityNotFoundException("MatchRequest", request_id)
        now = _now()
        self._expire_if_due(req, now)
        if req.status != MatchRequestStatus.PENDING:
            await self.session.commit()
            raise AppException(400, "REQUEST_NOT_PENDING", f"This request is {req.status.value.lower()}.")

        req.responded_at = now
        if payload.status == MatchRequestStatus.DECLINED:
            req.status = MatchRequestStatus.DECLINED
            req.decline_reason = payload.decline_reason
            await self.notif_service.send_notification(
                user_id=req.organizer_id,
                notification_type=NotificationType.MATCH_REQUEST_DECLINED,
                title=f"{user.full_name} can't make {req.match.title}",
                message="They declined your request" + (f" ({payload.decline_reason.value.replace('_', ' ').lower()})." if payload.decline_reason else "."),
                data={"match_id": str(req.match_id), "request_id": str(req.id)},
            )
            await self.session.commit()
            return self._to_read(req)

        # Accept: join through the normal path, so locking and the waitlist apply
        req.status = MatchRequestStatus.ACCEPTED
        participant = next(
            (p for p in req.match.participants if p.user_id == user.id and p.status in ACTIVE_PARTICIPANT), None
        )
        if participant:  # already joined another way, e.g. from a WhatsApp link
            req.resulting_participant_status = participant.status.value
        else:
            joined = await self.match_service.join_match(user, req.match_id)
            req.resulting_participant_status = joined.participant.status.value

        on_waitlist = req.resulting_participant_status == ParticipantStatus.WAITLIST.value
        await self.notif_service.send_notification(
            user_id=req.organizer_id,
            notification_type=NotificationType.MATCH_REQUEST_ACCEPTED,
            title=f"{user.full_name} is in for {req.match.title}" + (" (waitlist)" if on_waitlist else ""),
            message="The match filled up, so they're on the waitlist." if on_waitlist else "They accepted your request.",
            data={"match_id": str(req.match_id), "request_id": str(req.id)},
        )
        await self.session.commit()
        await self.session.refresh(req, ["match"])
        return self._to_read(req)
