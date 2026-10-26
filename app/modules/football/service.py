import uuid
from datetime import datetime, timezone
import math
from typing import List, Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AppException,
    EntityNotFoundException,
    ForbiddenException,
)
from app.modules.football.models import (
    FootballMatchConfig,
    FootballMatchClock,
    FootballMatchEvent,
    MatchPeriod,
    ClockStatus,
    FootballEventType,
    TeamSide,
)
from app.modules.football.repository import FootballRepository
from app.modules.football.schemas import (
    FootballMatchConfigCreate,
    FootballMatchClockAction,
    FootballMatchEventCreate,
    FootballEventRead,
    FootballClockRead,
    FootballLiveScoreRead,
)
from app.modules.matches.models import Match, MatchStatus, ParticipantStatus
from app.modules.matches.repository import MatchRepository, MatchParticipantRepository
from app.modules.notifications.models import NotificationType
from app.modules.notifications.service import NotificationService
from app.modules.stats.service import sync_match_stats
from app.modules.users.models import User, UserRole
from app.modules.users.repository import UserRepository


class FootballScoringService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.football_repo = FootballRepository(session)
        self.match_repo = MatchRepository(session)
        self.participant_repo = MatchParticipantRepository(session)
        self.user_repo = UserRepository(session)
        self.notif_service = NotificationService(session)

    async def verify_scorekeeper(
        self, match: Match, user: User, config: FootballMatchConfig
    ) -> None:
        if user.role == UserRole.ADMIN or match.creator_id == user.id:
            return

        if config.allowed_scorekeeper_ids and len(config.allowed_scorekeeper_ids) > 0:
            if str(user.id) not in config.allowed_scorekeeper_ids:
                raise ForbiddenException("Scoring is restricted to designated scorekeepers.")
            return

        participant = await self.participant_repo.get_participant(match.id, user.id)
        if not participant or participant.status != ParticipantStatus.CONFIRMED:
            raise ForbiddenException("Only confirmed match participants may update football scores.")

    async def setup_match_config(
        self, match_id: uuid.UUID, user: User, payload: FootballMatchConfigCreate
    ) -> FootballMatchConfig:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        if match.creator_id != user.id and user.role != UserRole.ADMIN:
            raise ForbiddenException("Only the match creator can configure football match settings.")

        config = await self.football_repo.create_or_update_config(
            match_id=match_id,
            half_duration_minutes=payload.half_duration_minutes,
            halves_count=payload.halves_count,
            extra_time_enabled=payload.extra_time_enabled,
            extra_time_half_minutes=payload.extra_time_half_minutes,
            penalty_shootout_enabled=payload.penalty_shootout_enabled,
            max_substitutions=payload.max_substitutions,
            team_a_name=payload.team_a_name,
            team_b_name=payload.team_b_name,
            allowed_scorekeeper_ids=payload.allowed_scorekeeper_ids,
        )

        # Initialize match clock if not yet created
        await self.football_repo.get_or_create_clock(match_id)

        await self.session.commit()
        return config

    def calculate_current_clock_seconds(self, clock: FootballMatchClock) -> int:
        seconds = clock.elapsed_seconds
        if clock.status == ClockStatus.RUNNING and clock.running_since:
            now = datetime.now(timezone.utc)
            running_since = clock.running_since
            if running_since.tzinfo is None:
                running_since = running_since.replace(tzinfo=timezone.utc)
            delta = (now - running_since).total_seconds()
            seconds += max(0, int(delta))
        return seconds

    async def handle_clock_action(
        self, match_id: uuid.UUID, user: User, action_data: FootballMatchClockAction
    ) -> FootballLiveScoreRead:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        config = await self.football_repo.get_config(match_id)
        if not config:
            raise AppException(400, "CONFIG_REQUIRED", "Football match configuration must be initialized.")

        await self.verify_scorekeeper(match, user, config)
        clock = await self.football_repo.get_or_create_clock(match_id)

        action = action_data.action.upper()
        now = datetime.now(timezone.utc)

        if action == "START":
            if clock.period == MatchPeriod.PRE_MATCH:
                clock.period = MatchPeriod.FIRST_HALF
                clock.status = ClockStatus.RUNNING
                clock.running_since = now
                clock.elapsed_seconds = 0
                match.status = MatchStatus.LIVE
                await self._record_internal_event(
                    match_id, user, FootballEventType.PERIOD_TRANSITION, clock.period, 0, notes="First Half Kickoff"
                )

        elif action == "PAUSE":
            if clock.status == ClockStatus.RUNNING and clock.running_since:
                running_since = clock.running_since
                if running_since.tzinfo is None:
                    running_since = running_since.replace(tzinfo=timezone.utc)
                delta = (now - running_since).total_seconds()
                clock.elapsed_seconds += max(0, int(delta))
                clock.status = ClockStatus.PAUSED
                clock.running_since = None

        elif action == "RESUME":
            if clock.status == ClockStatus.PAUSED:
                clock.status = ClockStatus.RUNNING
                clock.running_since = now

        elif action == "END_PERIOD":
            # Conclude period and lock elapsed time
            if clock.period == MatchPeriod.FIRST_HALF:
                clock.period = MatchPeriod.HALF_TIME
                clock.status = ClockStatus.STOPPED
                clock.elapsed_seconds = config.half_duration_minutes * 60
                clock.running_since = None
                await self._record_internal_event(
                    match_id, user, FootballEventType.PERIOD_TRANSITION, clock.period, config.half_duration_minutes, notes="Half Time Whistle"
                )
            elif clock.period == MatchPeriod.SECOND_HALF:
                full_reg_seconds = config.half_duration_minutes * config.halves_count * 60
                clock.elapsed_seconds = full_reg_seconds
                clock.running_since = None

                # Check if extra time should trigger
                score_a, score_b = await self._calculate_current_scores(match_id)
                if config.extra_time_enabled and score_a == score_b:
                    clock.period = MatchPeriod.EXTRA_TIME_1
                    clock.status = ClockStatus.PAUSED
                    await self._record_internal_event(
                        match_id, user, FootballEventType.PERIOD_TRANSITION, clock.period, full_reg_seconds // 60, notes="End of Regulation - Extra Time"
                    )
                else:
                    clock.period = MatchPeriod.FULL_TIME
                    clock.status = ClockStatus.STOPPED
                    match.status = MatchStatus.COMPLETED
                    await self._record_internal_event(
                        match_id, user, FootballEventType.PERIOD_TRANSITION, clock.period, full_reg_seconds // 60, notes="Full Time Whistle"
                    )
            elif clock.period == MatchPeriod.EXTRA_TIME_1:
                clock.period = MatchPeriod.EXTRA_TIME_BREAK
                clock.status = ClockStatus.STOPPED
                reg_secs = config.half_duration_minutes * config.halves_count * 60
                clock.elapsed_seconds = reg_secs + (config.extra_time_half_minutes * 60)
                clock.running_since = None
            elif clock.period == MatchPeriod.EXTRA_TIME_2:
                reg_secs = config.half_duration_minutes * config.halves_count * 60
                total_et_seconds = reg_secs + (config.extra_time_half_minutes * 2 * 60)
                clock.elapsed_seconds = total_et_seconds
                clock.running_since = None
                score_a, score_b = await self._calculate_current_scores(match_id)
                if config.penalty_shootout_enabled and score_a == score_b:
                    clock.period = MatchPeriod.PENALTY_SHOOTOUT
                    clock.status = ClockStatus.STOPPED
                    await self._record_internal_event(
                        match_id, user, FootballEventType.PERIOD_TRANSITION, clock.period, total_et_seconds // 60, notes="Extra Time Ended - Penalty Shootout"
                    )
                else:
                    clock.period = MatchPeriod.FULL_TIME
                    clock.status = ClockStatus.STOPPED
                    match.status = MatchStatus.COMPLETED

        elif action == "START_NEXT_PERIOD":
            if clock.period == MatchPeriod.HALF_TIME:
                clock.period = MatchPeriod.SECOND_HALF
                clock.status = ClockStatus.RUNNING
                clock.running_since = now
                clock.elapsed_seconds = config.half_duration_minutes * 60
                await self._record_internal_event(
                    match_id, user, FootballEventType.PERIOD_TRANSITION, clock.period, config.half_duration_minutes, notes="Second Half Kickoff"
                )
            elif clock.period == MatchPeriod.EXTRA_TIME_1:
                clock.status = ClockStatus.RUNNING
                clock.running_since = now
            elif clock.period == MatchPeriod.EXTRA_TIME_BREAK:
                clock.period = MatchPeriod.EXTRA_TIME_2
                clock.status = ClockStatus.RUNNING
                clock.running_since = now
                reg_secs = config.half_duration_minutes * config.halves_count * 60
                clock.elapsed_seconds = reg_secs + (config.extra_time_half_minutes * 60)
            elif clock.period == MatchPeriod.PENALTY_SHOOTOUT:
                clock.status = ClockStatus.STOPPED

        elif action == "FULL_TIME":
            clock.period = MatchPeriod.FULL_TIME
            clock.status = ClockStatus.STOPPED
            clock.running_since = None
            match.status = MatchStatus.COMPLETED
            current_minute = self.calculate_current_clock_seconds(clock) // 60
            await self._record_internal_event(
                match_id, user, FootballEventType.PERIOD_TRANSITION, clock.period, current_minute, notes="Match Concluded"
            )
            confirmed_user_ids = [p.user_id for p in match.participants if p.status == ParticipantStatus.CONFIRMED]
            if confirmed_user_ids:
                await self.notif_service.notify_users(
                    user_ids=confirmed_user_ids,
                    notification_type=NotificationType.MATCH_COMPLETED,
                    title=f"Full Time: {match.title}",
                    message=f"The football match '{match.title}' has concluded!",
                    data={"match_id": str(match.id)},
                )

        elif action == "ADJUST_TIME":
            if action_data.adjust_minute is not None:
                clock.elapsed_seconds = action_data.adjust_minute * 60
                clock.running_since = now if clock.status == ClockStatus.RUNNING else None
            if action_data.stoppage_time_minutes is not None:
                clock.stoppage_time_minutes = action_data.stoppage_time_minutes

        if match.status == MatchStatus.COMPLETED:
            await sync_match_stats(self.session, match)
        await self.session.commit()
        return await self.get_live_scoreboard(match_id)

    async def _record_internal_event(
        self,
        match_id: uuid.UUID,
        user: User,
        event_type: FootballEventType,
        period: MatchPeriod,
        match_minute: int,
        notes: Optional[str] = None,
    ) -> FootballMatchEvent:
        last_event = await self.football_repo.get_last_active_event(match_id)
        next_seq = (last_event.sequence_number + 1) if last_event else 1
        event = FootballMatchEvent(
            match_id=match_id,
            sequence_number=next_seq,
            event_type=event_type,
            period=period,
            match_minute=match_minute,
            notes=notes,
            scorekeeper_id=user.id,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def record_event(
        self, match_id: uuid.UUID, user: User, payload: FootballMatchEventCreate
    ) -> FootballLiveScoreRead:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        config = await self.football_repo.get_config(match_id)
        if not config:
            raise AppException(400, "CONFIG_REQUIRED", "Football match configuration must be initialized.")

        await self.verify_scorekeeper(match, user, config)
        clock = await self.football_repo.get_or_create_clock(match_id)

        if clock.period == MatchPeriod.FULL_TIME:
            raise AppException(400, "MATCH_COMPLETED", "Cannot record events after full-time.")

        current_seconds = self.calculate_current_clock_seconds(clock)
        match_minute = max(1, math.ceil(current_seconds / 60))

        # Check for substitution limit
        if payload.event_type == FootballEventType.SUBSTITUTION and payload.team_side:
            if config.max_substitutions is not None:
                current_subs = await self.football_repo.count_substitutions(match_id, payload.team_side)
                if current_subs >= config.max_substitutions:
                    raise AppException(
                        400,
                        "SUBSTITUTION_LIMIT_EXCEEDED",
                        f"Team has already used all {config.max_substitutions} allowed substitutions.",
                    )

        # Check for second yellow card
        auto_red_card = False
        if payload.event_type == FootballEventType.YELLOW_CARD and payload.player_id:
            yellow_count = await self.football_repo.count_player_yellow_cards(match_id, payload.player_id)
            if yellow_count >= 1:
                auto_red_card = True

        last_event = await self.football_repo.get_last_active_event(match_id)
        next_seq = (last_event.sequence_number + 1) if last_event else 1

        event = FootballMatchEvent(
            match_id=match_id,
            sequence_number=next_seq,
            event_type=payload.event_type,
            period=clock.period,
            team_side=payload.team_side,
            match_minute=match_minute,
            player_id=payload.player_id,
            secondary_player_id=payload.secondary_player_id,
            notes=payload.notes,
            is_shootout=payload.is_shootout,
            shootout_scored=payload.shootout_scored,
            scorekeeper_id=user.id,
        )
        self.session.add(event)

        # If second yellow card, automatically emit subsequent red card event
        if auto_red_card:
            red_event = FootballMatchEvent(
                match_id=match_id,
                sequence_number=next_seq + 1,
                event_type=FootballEventType.RED_CARD,
                period=clock.period,
                team_side=payload.team_side,
                match_minute=match_minute,
                player_id=payload.player_id,
                notes="Second Yellow Card",
                scorekeeper_id=user.id,
            )
            self.session.add(red_event)

        await self.session.commit()
        return await self.get_live_scoreboard(match_id)

    async def undo_last_event(self, match_id: uuid.UUID, user: User) -> FootballLiveScoreRead:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        config = await self.football_repo.get_config(match_id)
        if not config:
            raise AppException(400, "CONFIG_REQUIRED", "Football match configuration must be initialized.")

        await self.verify_scorekeeper(match, user, config)

        last_event = await self.football_repo.get_last_active_event(match_id)
        if not last_event:
            raise AppException(400, "NO_EVENTS_TO_UNDO", "No active football events found to undo.")

        last_event.is_undone = True
        # Fixing a mistake after full time must also fix the players' stats
        if match.status == MatchStatus.COMPLETED:
            await sync_match_stats(self.session, match)
        await self.session.commit()
        return await self.get_live_scoreboard(match_id)

    async def _calculate_current_scores(self, match_id: uuid.UUID) -> Tuple[int, int]:
        events = await self.football_repo.get_events(match_id, include_undone=False)
        score_a = 0
        score_b = 0
        for ev in events:
            if ev.is_shootout:
                continue
            if ev.event_type in [FootballEventType.GOAL, FootballEventType.PENALTY_GOAL]:
                if ev.team_side == TeamSide.TEAM_A:
                    score_a += 1
                elif ev.team_side == TeamSide.TEAM_B:
                    score_b += 1
            elif ev.event_type == FootballEventType.OWN_GOAL:
                # Own goal increments opposing team score
                if ev.team_side == TeamSide.TEAM_A:
                    score_b += 1
                elif ev.team_side == TeamSide.TEAM_B:
                    score_a += 1
        return score_a, score_b

    async def get_live_scoreboard(self, match_id: uuid.UUID) -> FootballLiveScoreRead:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        config = await self.football_repo.get_config(match_id)
        if not config:
            # Return default placeholder state if not initialized
            return FootballLiveScoreRead(
                match_id=match_id,
                match_title=match.title,
                team_a_name="Team A",
                team_b_name="Team B",
                team_a_score=0,
                team_b_score=0,
                team_a_shootout_score=0,
                team_b_shootout_score=0,
                clock=FootballClockRead(
                    period=MatchPeriod.PRE_MATCH,
                    status=ClockStatus.STOPPED,
                    current_seconds=0,
                    current_minute=0,
                    display_time="00:00",
                    is_running=False,
                    stoppage_time_minutes=0,
                ),
                recent_events=[],
                team_a_events=[],
                team_b_events=[],
                is_match_completed=(match.status == MatchStatus.COMPLETED),
                is_configured=False,
            )

        clock = await self.football_repo.get_or_create_clock(match_id)
        current_seconds = self.calculate_current_clock_seconds(clock)
        current_minute = current_seconds // 60
        mins_str = f"{current_minute:02d}"
        secs_str = f"{(current_seconds % 60):02d}"
        display_time = f"{mins_str}:{secs_str}"

        events = await self.football_repo.get_events(match_id, include_undone=False)

        score_a = 0
        score_b = 0
        shootout_a = 0
        shootout_b = 0
        event_reads: List[FootballEventRead] = []

        for ev in events:
            # Score accumulation
            if ev.is_shootout:
                if ev.shootout_scored:
                    if ev.team_side == TeamSide.TEAM_A:
                        shootout_a += 1
                    elif ev.team_side == TeamSide.TEAM_B:
                        shootout_b += 1
            else:
                if ev.event_type in [FootballEventType.GOAL, FootballEventType.PENALTY_GOAL]:
                    if ev.team_side == TeamSide.TEAM_A:
                        score_a += 1
                    elif ev.team_side == TeamSide.TEAM_B:
                        score_b += 1
                elif ev.event_type == FootballEventType.OWN_GOAL:
                    if ev.team_side == TeamSide.TEAM_A:
                        score_b += 1
                    elif ev.team_side == TeamSide.TEAM_B:
                        score_a += 1

            disp_min = f"{ev.match_minute}'"
            if ev.stoppage_minute:
                disp_min = f"{ev.match_minute}+{ev.stoppage_minute}'"

            event_reads.append(
                FootballEventRead(
                    id=ev.id,
                    sequence_number=ev.sequence_number,
                    event_type=ev.event_type,
                    period=ev.period,
                    team_side=ev.team_side,
                    match_minute=ev.match_minute,
                    stoppage_minute=ev.stoppage_minute,
                    display_minute=disp_min,
                    player_id=ev.player_id,
                    player_name=ev.player.full_name if ev.player else None,
                    secondary_player_id=ev.secondary_player_id,
                    secondary_player_name=ev.secondary_player.full_name if ev.secondary_player else None,
                    notes=ev.notes,
                    is_shootout=ev.is_shootout,
                    shootout_scored=ev.shootout_scored,
                    is_undone=ev.is_undone,
                    scorekeeper_id=ev.scorekeeper_id,
                    created_at=ev.created_at,
                )
            )

        team_a_events = [e for e in event_reads if e.team_side == TeamSide.TEAM_A]
        team_b_events = [e for e in event_reads if e.team_side == TeamSide.TEAM_B]

        # Calculate result text
        final_result = None
        if clock.period == MatchPeriod.FULL_TIME:
            if shootout_a > 0 or shootout_b > 0:
                if shootout_a > shootout_b:
                    final_result = f"{config.team_a_name} won {shootout_a}-{shootout_b} on penalties ({score_a}-{score_b})"
                else:
                    final_result = f"{config.team_b_name} won {shootout_b}-{shootout_a} on penalties ({score_a}-{score_b})"
            else:
                if score_a > score_b:
                    final_result = f"{config.team_a_name} won {score_a}-{score_b}"
                elif score_b > score_a:
                    final_result = f"{config.team_b_name} won {score_b}-{score_a}"
                else:
                    final_result = f"Match Drawn {score_a}-{score_b}"

        return FootballLiveScoreRead(
            match_id=match_id,
            match_title=match.title,
            team_a_name=config.team_a_name,
            team_b_name=config.team_b_name,
            team_a_score=score_a,
            team_b_score=score_b,
            team_a_shootout_score=shootout_a,
            team_b_shootout_score=shootout_b,
            clock=FootballClockRead(
                period=clock.period,
                status=clock.status,
                current_seconds=current_seconds,
                current_minute=current_minute,
                display_time=display_time,
                is_running=(clock.status == ClockStatus.RUNNING),
                stoppage_time_minutes=clock.stoppage_time_minutes,
            ),
            recent_events=list(reversed(event_reads)),
            team_a_events=team_a_events,
            team_b_events=team_b_events,
            is_match_completed=(clock.period == MatchPeriod.FULL_TIME or match.status == MatchStatus.COMPLETED),
            final_result=final_result,
        )
