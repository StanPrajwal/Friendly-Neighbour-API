import uuid
import asyncio
from collections import defaultdict
from typing import Dict, List, Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession

# Concurrency lock per match to guarantee authoritative serial score updates
_cricket_match_locks: Dict[uuid.UUID, asyncio.Lock] = defaultdict(asyncio.Lock)

from app.core.exceptions import (
    AppException,
    EntityNotFoundException,
    ForbiddenException,
)
from app.modules.cricket.models import (
    CricketMatchConfig,
    CricketInnings,
    CricketBallEvent,
    TossDecision,
    ExtrasType,
    DismissalType,
)
from app.modules.cricket.repository import CricketRepository
from app.modules.cricket.schemas import (
    CricketMatchConfigCreate,
    CricketBallEventCreate,
    CricketInningsStart,
    CricketBowlerChange,
    CricketLiveScoreRead,
    CricketLiveBatsman,
    CricketLiveBowler,
    CricketDeliveryBadge,
    CricketFullScorecardRead,
    CricketInningsScorecardRead,
    CricketBattingScorecardEntry,
    CricketBowlingScorecardEntry,
)
from app.modules.matches.models import Match, MatchStatus, ParticipantStatus
from app.modules.matches.repository import MatchRepository
from app.modules.notifications.models import NotificationType
from app.modules.stats.service import sync_match_stats
from app.modules.notifications.service import NotificationService
from app.modules.users.models import User, UserRole
from app.modules.users.repository import UserRepository


# Dismissals that are possible off each kind of extra (MCC Laws 21.18, 22.1.1, 24, 25)
_ALLOWED_DISMISSALS_ON_EXTRA: Dict[ExtrasType, set] = {
    ExtrasType.WIDE: {DismissalType.STUMPED, DismissalType.RUN_OUT, DismissalType.HIT_WICKET, DismissalType.RETIRED_HURT},
    ExtrasType.NO_BALL: {DismissalType.RUN_OUT, DismissalType.RETIRED_HURT},
    ExtrasType.BYE: {DismissalType.RUN_OUT, DismissalType.RETIRED_HURT},
    ExtrasType.LEG_BYE: {DismissalType.RUN_OUT, DismissalType.RETIRED_HURT},
}

# Extras that are not charged to the bowler's figures
_NON_BOWLER_EXTRAS = {ExtrasType.BYE, ExtrasType.LEG_BYE, ExtrasType.PENALTY}


def _counts_as_wicket(ball) -> bool:
    """Retired hurt removes a batsman without costing the side a wicket."""
    return ball.is_wicket and ball.dismissal_type != DismissalType.RETIRED_HURT


def _runs_conceded_by_bowler(ball) -> int:
    if ball.extras_type in _NON_BOWLER_EXTRAS:
        return ball.runs_off_bat
    return ball.runs_off_bat + ball.extras_runs


def _dismissal_text(ball) -> str:
    if ball.dismissal_type == DismissalType.RUN_OUT:
        return "run out"
    if ball.dismissal_type == DismissalType.RETIRED_HURT:
        return "retired hurt"
    dtype = ball.dismissal_type.value.lower().replace("_", " ") if ball.dismissal_type else "out"
    return f"{dtype} b {ball.bowler.full_name}"


class CricketScoringService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.cricket_repo = CricketRepository(session)
        self.match_repo = MatchRepository(session)
        self.user_repo = UserRepository(session)
        self.notif_service = NotificationService(session)

    async def verify_scorekeeper(self, match: Match, user: User, config: Optional[CricketMatchConfig] = None) -> None:
        """Verify if current user is authorized to submit scoring events."""
        if user.role == UserRole.ADMIN or match.creator_id == user.id:
            return

        if config and config.allowed_scorekeeper_ids:
            if str(user.id) in config.allowed_scorekeeper_ids:
                return
            raise ForbiddenException("You are not an authorized scorekeeper for this match.")

        # Default rule: Confirmed match participants can score
        participant = next((p for p in match.participants if p.user_id == user.id and p.status == ParticipantStatus.CONFIRMED), None)
        if not participant:
            raise ForbiddenException("Only confirmed match participants or the organizer can score.")

    async def setup_match_config(
        self,
        match_id: uuid.UUID,
        user: User,
        payload: CricketMatchConfigCreate,
    ) -> CricketMatchConfig:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        # Only match creator or admin can configure match settings
        if match.creator_id != user.id and user.role != UserRole.ADMIN:
            raise ForbiddenException("Only the match creator can configure cricket match settings.")

        config = await self.cricket_repo.create_or_update_config(
            match_id=match_id,
            overs_per_innings=payload.overs_per_innings,
            wickets_per_innings=payload.wickets_per_innings,
            total_innings=payload.total_innings,
            toss_winner_team_id=payload.toss_winner_team_id,
            toss_decision=payload.toss_decision,
            allowed_scorekeeper_ids=payload.allowed_scorekeeper_ids,
            wide_penalty_runs=payload.wide_penalty_runs,
            no_ball_penalty_runs=payload.no_ball_penalty_runs,
            reball_on_wide=payload.reball_on_wide,
            reball_on_no_ball=payload.reball_on_no_ball,
        )

        # Check if first innings already exists; if not, create Innings 1
        current_innings = await self.cricket_repo.get_current_innings(match_id)
        if not current_innings:
            all_innings = await self.cricket_repo.get_all_innings(match_id)
            if not all_innings:
                batting_team_id, bowling_team_id = self._resolve_first_innings_teams(match, payload)
                await self.cricket_repo.create_innings(
                    match_id=match_id,
                    innings_number=1,
                    batting_team_id=batting_team_id,
                    bowling_team_id=bowling_team_id,
                    striker_id=payload.opening_striker_id,
                    non_striker_id=payload.opening_non_striker_id,
                    bowler_id=payload.opening_bowler_id,
                )
                match.status = MatchStatus.LIVE

        await self.session.commit()
        return config

    @staticmethod
    def _resolve_first_innings_teams(
        match: Match, payload: CricketMatchConfigCreate
    ) -> Tuple[Optional[uuid.UUID], Optional[uuid.UUID]]:
        """Work out which side bats first: explicit choice, then the toss, then the host team."""
        sides = [t for t in (match.host_team_id, match.opposing_team_id) if t]

        def other(team_id: Optional[uuid.UUID]) -> Optional[uuid.UUID]:
            return next((t for t in sides if t != team_id), None)

        for team_id in (payload.batting_team_id, payload.bowling_team_id, payload.toss_winner_team_id):
            if team_id and sides and team_id not in sides:
                raise AppException(400, "INVALID_TEAM", "Teams must be the host or opposing team of this match.")

        if payload.batting_team_id:
            return payload.batting_team_id, payload.bowling_team_id or other(payload.batting_team_id)
        if payload.bowling_team_id:
            return other(payload.bowling_team_id), payload.bowling_team_id
        if payload.toss_winner_team_id and payload.toss_decision:
            winner = payload.toss_winner_team_id
            if payload.toss_decision == TossDecision.BAT:
                return winner, other(winner)
            return other(winner), winner
        if len(sides) == 2:
            return match.host_team_id, match.opposing_team_id
        return None, None

    async def record_ball_delivery(
        self,
        match_id: uuid.UUID,
        user: User,
        payload: CricketBallEventCreate,
    ) -> CricketLiveScoreRead:
        async with _cricket_match_locks[match_id]:
            match = await self.match_repo.get_by_id(match_id)
            if not match:
                raise EntityNotFoundException("Match", match_id)

            config = await self.cricket_repo.get_config(match_id)
            if not config:
                raise AppException(400, "CONFIG_REQUIRED", "Cricket match configuration must be initialized before scoring.")

            await self.verify_scorekeeper(match, user, config)

            innings = await self.cricket_repo.get_current_innings(match_id)
            if not innings:
                raise AppException(400, "NO_ACTIVE_INNINGS", "There is no active innings to record deliveries for.")

            if innings.is_completed:
                raise AppException(400, "INNINGS_COMPLETED", "Current innings is already completed.")

            if not innings.current_striker_id or not innings.current_non_striker_id or not innings.current_bowler_id:
                raise AppException(400, "MISSING_PLAYERS", "Active striker, non-striker, and bowler must be set.")

            self._validate_delivery(payload, config)

            # Determine delivery legality based on standard rules vs casual re-ball settings
            is_legal = True
            if payload.extras_type == ExtrasType.WIDE:
                is_legal = not getattr(config, "reball_on_wide", True)
            elif payload.extras_type == ExtrasType.NO_BALL:
                is_legal = not getattr(config, "reball_on_no_ball", True)

            total_runs_this_ball = payload.runs_off_bat + payload.extras_runs

            # Calculate over & ball indices
            current_legal_balls = innings.total_legal_balls
            over_number = current_legal_balls // 6
            ball_in_over = (current_legal_balls % 6) + 1 if is_legal else (current_legal_balls % 6)

            # Get last sequence number
            last_ball = await self.cricket_repo.get_last_active_ball(innings.id)
            next_seq = (last_ball.sequence_number + 1) if last_ball else 1

            # Create ball event
            ball_event = CricketBallEvent(
                innings_id=innings.id,
                match_id=match_id,
                sequence_number=next_seq,
                over_number=over_number,
                ball_in_over=ball_in_over,
                is_legal_delivery=is_legal,
                striker_id=innings.current_striker_id,
                non_striker_id=innings.current_non_striker_id,
                bowler_id=innings.current_bowler_id,
                runs_off_bat=payload.runs_off_bat,
                extras_type=payload.extras_type,
                extras_runs=payload.extras_runs,
                is_wicket=payload.is_wicket,
                dismissal_type=payload.dismissal_type if payload.is_wicket else None,
                dismissed_player_id=payload.dismissed_player_id if payload.is_wicket else None,
                fielder_id=payload.fielder_id if payload.is_wicket else None,
                scorekeeper_id=user.id,
            )
            self.session.add(ball_event)

            # Update innings aggregates
            innings.total_runs += total_runs_this_ball
            if is_legal:
                innings.total_legal_balls += 1

            # Extras breakdown
            if payload.extras_type == ExtrasType.WIDE:
                innings.extras_wides += payload.extras_runs
            elif payload.extras_type == ExtrasType.NO_BALL:
                innings.extras_no_balls += payload.extras_runs
            elif payload.extras_type == ExtrasType.BYE:
                innings.extras_byes += payload.extras_runs
            elif payload.extras_type == ExtrasType.LEG_BYE:
                innings.extras_leg_byes += payload.extras_runs
            elif payload.extras_type == ExtrasType.PENALTY:
                innings.extras_penalty += payload.extras_runs

            # Handle Wickets & incoming batsman
            if payload.is_wicket:
                if _counts_as_wicket(payload):
                    innings.total_wickets += 1
                dismissed_id = payload.dismissed_player_id or innings.current_striker_id
                
                # If not all out, incoming batsman replaces dismissed batsman
                if innings.total_wickets < config.wickets_per_innings:
                    if not payload.incoming_batsman_id:
                        raise AppException(400, "BATSMAN_REQUIRED", "An incoming batsman must be selected when a wicket falls.")
                    if dismissed_id == innings.current_striker_id:
                        innings.current_striker_id = payload.incoming_batsman_id
                    else:
                        innings.current_non_striker_id = payload.incoming_batsman_id

            # Strike rotation: odd runs physically run between the wickets swap ends
            if self._runs_run_between_wickets(payload, config) % 2 != 0:
                innings.current_striker_id, innings.current_non_striker_id = (
                    innings.current_non_striker_id,
                    innings.current_striker_id,
                )

            # Over completion: after 6 legal deliveries
            over_completed = is_legal and (innings.total_legal_balls % 6 == 0)
            if over_completed:
                # Swap ends at end of over
                innings.current_striker_id, innings.current_non_striker_id = (
                    innings.current_non_striker_id,
                    innings.current_striker_id,
                )
                if payload.next_bowler_id:
                    innings.current_bowler_id = payload.next_bowler_id

            # Check Innings Completion conditions:
            is_all_out = innings.total_wickets >= config.wickets_per_innings
            is_overs_finished = innings.total_legal_balls >= (config.overs_per_innings * 6)
            is_target_chased = innings.target_runs is not None and innings.total_runs >= innings.target_runs

            if is_all_out or is_overs_finished or is_target_chased:
                innings.is_completed = True

                # If more innings remain, the scorer starts the next one explicitly via
                # start_next_innings() with the new batting side's openers and bowler.
                if innings.innings_number >= config.total_innings or is_target_chased:
                    # Match is officially completed!
                    match.status = MatchStatus.COMPLETED
                    confirmed_user_ids = [p.user_id for p in match.participants if p.status == ParticipantStatus.CONFIRMED]
                    if confirmed_user_ids:
                        await self.notif_service.notify_users(
                            user_ids=confirmed_user_ids,
                            notification_type=NotificationType.MATCH_COMPLETED,
                            title=f"Match Concluded: {match.title}",
                            message=f"The cricket match '{match.title}' has concluded!",
                            data={"match_id": str(match.id)},
                        )

            if match.status == MatchStatus.COMPLETED:
                await sync_match_stats(self.session, match)
            await self.session.commit()
            return await self.get_live_scoreboard(match_id)

    @staticmethod
    def _validate_delivery(payload: CricketBallEventCreate, config: CricketMatchConfig) -> None:
        if payload.extras_type == ExtrasType.WIDE and payload.extras_runs < config.wide_penalty_runs:
            raise AppException(
                400, "INVALID_EXTRAS", f"A wide is worth at least {config.wide_penalty_runs} run(s) in this match."
            )
        if payload.extras_type == ExtrasType.NO_BALL and payload.extras_runs < config.no_ball_penalty_runs:
            raise AppException(
                400, "INVALID_EXTRAS", f"A no-ball is worth at least {config.no_ball_penalty_runs} run(s) in this match."
            )
        if payload.is_wicket and payload.dismissal_type:
            allowed = _ALLOWED_DISMISSALS_ON_EXTRA.get(payload.extras_type)
            if allowed is not None and payload.dismissal_type not in allowed:
                extra = payload.extras_type.value.replace("_", "-").lower()
                dismissal = payload.dismissal_type.value.replace("_", " ").lower()
                raise AppException(400, "INVALID_DISMISSAL", f"A batsman cannot be out {dismissal} off a {extra}.")

    @staticmethod
    def _runs_run_between_wickets(payload: CricketBallEventCreate, config: CricketMatchConfig) -> int:
        """Runs the batsmen actually ran, excluding the wide/no-ball penalty run.

        `extras_runs` on a wide or no-ball includes the configured penalty, so only
        the remainder was run. Byes and leg-byes are entirely run; penalty extras never are.
        """
        if payload.extras_type == ExtrasType.WIDE:
            return max(0, payload.extras_runs - config.wide_penalty_runs)
        if payload.extras_type == ExtrasType.NO_BALL:
            return payload.runs_off_bat + max(0, payload.extras_runs - config.no_ball_penalty_runs)
        if payload.extras_type in (ExtrasType.BYE, ExtrasType.LEG_BYE):
            return payload.runs_off_bat + payload.extras_runs
        if payload.extras_type == ExtrasType.PENALTY:
            return payload.runs_off_bat
        return payload.runs_off_bat

    async def start_next_innings(
        self,
        match_id: uuid.UUID,
        user: User,
        payload: CricketInningsStart,
    ) -> CricketLiveScoreRead:
        async with _cricket_match_locks[match_id]:
            match = await self.match_repo.get_by_id(match_id)
            if not match:
                raise EntityNotFoundException("Match", match_id)

            config = await self.cricket_repo.get_config(match_id)
            if not config:
                raise AppException(400, "CONFIG_REQUIRED", "Cricket match configuration must be initialized before scoring.")

            await self.verify_scorekeeper(match, user, config)

            if match.status == MatchStatus.COMPLETED:
                raise AppException(400, "MATCH_COMPLETED", "This match has already concluded.")

            all_innings = await self.cricket_repo.get_all_innings(match_id)
            if not all_innings:
                raise AppException(400, "NO_INNINGS", "The first innings has not been started yet.")

            previous = all_innings[-1]
            if not previous.is_completed:
                raise AppException(400, "INNINGS_IN_PROGRESS", "The current innings must be completed before starting the next one.")

            next_number = previous.innings_number + 1
            if next_number > config.total_innings:
                raise AppException(400, "NO_MORE_INNINGS", "All innings for this match have already been played.")

            if payload.striker_id == payload.non_striker_id:
                raise AppException(400, "INVALID_OPENERS", "Striker and non-striker must be different players.")

            await self.cricket_repo.create_innings(
                match_id=match_id,
                innings_number=next_number,
                batting_team_id=previous.bowling_team_id,
                bowling_team_id=previous.batting_team_id,
                striker_id=payload.striker_id,
                non_striker_id=payload.non_striker_id,
                bowler_id=payload.bowler_id,
                # Chasing side needs one more than the side that batted first
                target_runs=previous.total_runs + 1 if next_number == config.total_innings else None,
            )
            await self.session.commit()
            return await self.get_live_scoreboard(match_id)

    async def change_bowler(
        self,
        match_id: uuid.UUID,
        user: User,
        payload: CricketBowlerChange,
    ) -> CricketLiveScoreRead:
        async with _cricket_match_locks[match_id]:
            match = await self.match_repo.get_by_id(match_id)
            if not match:
                raise EntityNotFoundException("Match", match_id)

            config = await self.cricket_repo.get_config(match_id)
            await self.verify_scorekeeper(match, user, config)

            innings = await self.cricket_repo.get_current_innings(match_id)
            if not innings or innings.is_completed:
                raise AppException(400, "NO_ACTIVE_INNINGS", "There is no active innings to change the bowler for.")

            if payload.bowler_id in (innings.current_striker_id, innings.current_non_striker_id):
                raise AppException(400, "INVALID_BOWLER", "A batsman at the crease cannot bowl.")

            innings.current_bowler_id = payload.bowler_id
            await self.session.commit()
            return await self.get_live_scoreboard(match_id)

    async def undo_last_delivery(self, match_id: uuid.UUID, user: User) -> CricketLiveScoreRead:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        config = await self.cricket_repo.get_config(match_id)
        await self.verify_scorekeeper(match, user, config)

        # Get latest active innings
        all_innings = await self.cricket_repo.get_all_innings(match_id)
        if not all_innings:
            raise AppException(400, "NO_INNINGS", "No innings to undo.")

        # Pick the current or most recent innings
        target_innings = next((inn for inn in reversed(all_innings) if not inn.is_completed), all_innings[-1])

        last_ball = await self.cricket_repo.get_last_active_ball(target_innings.id)
        if not last_ball:
            raise AppException(400, "NO_DELIVERIES", "No deliveries to undo in this innings.")

        # Mark as undone
        last_ball.is_undone = True
        await self.session.flush()

        # Recompute innings state from remaining active deliveries for 100% precision
        active_balls = await self.cricket_repo.get_active_ball_events(target_innings.id)


        total_runs = 0
        total_wickets = 0
        legal_balls = 0
        wides = 0
        no_balls = 0
        byes = 0
        leg_byes = 0
        penalties = 0

        for b in active_balls:
            total_runs += (b.runs_off_bat + b.extras_runs)
            if b.is_legal_delivery:
                legal_balls += 1
            if _counts_as_wicket(b):
                total_wickets += 1
            if b.extras_type == ExtrasType.WIDE:
                wides += b.extras_runs
            elif b.extras_type == ExtrasType.NO_BALL:
                no_balls += b.extras_runs
            elif b.extras_type == ExtrasType.BYE:
                byes += b.extras_runs
            elif b.extras_type == ExtrasType.LEG_BYE:
                leg_byes += b.extras_runs
            elif b.extras_type == ExtrasType.PENALTY:
                penalties += b.extras_runs

        target_innings.total_runs = total_runs
        target_innings.total_wickets = total_wickets
        target_innings.total_legal_balls = legal_balls
        target_innings.extras_wides = wides
        target_innings.extras_no_balls = no_balls
        target_innings.extras_byes = byes
        target_innings.extras_leg_byes = leg_byes
        target_innings.extras_penalty = penalties

        # Restore striker/non-striker/bowler from the ball that was undone
        target_innings.current_striker_id = last_ball.striker_id
        target_innings.current_non_striker_id = last_ball.non_striker_id
        target_innings.current_bowler_id = last_ball.bowler_id

        # Reopen innings and match if previously completed
        target_innings.is_completed = False
        if match.status == MatchStatus.COMPLETED:
            match.status = MatchStatus.LIVE
            # The match is open again, so its stats no longer stand
            await sync_match_stats(self.session, match)

        await self.session.commit()
        return await self.get_live_scoreboard(match_id)

    async def get_live_scoreboard(self, match_id: uuid.UUID) -> CricketLiveScoreRead:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        config = await self.cricket_repo.get_config(match_id)
        max_overs = config.overs_per_innings if config else 20
        max_wickets = config.wickets_per_innings if config else 10

        all_innings = await self.cricket_repo.get_all_innings(match_id)
        if not all_innings:
            # Uninitialized match
            return CricketLiveScoreRead(
                match_id=match_id,
                is_configured=config is not None,
                innings_number=1,
                total_runs=0,
                total_wickets=0,
                overs_completed="0.0",
                legal_balls_bowled=0,
                max_overs=max_overs,
                max_wickets=max_wickets,
                current_run_rate=0.0,
                is_innings_completed=False,
                is_match_completed=False,
            )

        active_innings = next((inn for inn in all_innings if not inn.is_completed), all_innings[-1])
        active_balls = await self.cricket_repo.get_active_ball_events(active_innings.id)

        # Compute over string (e.g. "12.4")
        overs_str = f"{active_innings.total_legal_balls // 6}.{active_innings.total_legal_balls % 6}"
        overs_float = (active_innings.total_legal_balls // 6) + (active_innings.total_legal_balls % 6) / 6.0
        crr = round(active_innings.total_runs / overs_float, 2) if overs_float > 0 else 0.0

        # Required run rate calculation in chase
        rrr: Optional[float] = None
        if active_innings.target_runs is not None:
            remaining_runs = max(0, active_innings.target_runs - active_innings.total_runs)
            total_balls = max_overs * 6
            remaining_balls = max(0, total_balls - active_innings.total_legal_balls)
            if remaining_balls > 0:
                rrr = round((remaining_runs / (remaining_balls / 6.0)), 2)

        # Compute live stats for current striker and non-striker
        striker_user = await self.user_repo.get_by_id(active_innings.current_striker_id) if active_innings.current_striker_id else None
        non_striker_user = await self.user_repo.get_by_id(active_innings.current_non_striker_id) if active_innings.current_non_striker_id else None
        bowler_user = await self.user_repo.get_by_id(active_innings.current_bowler_id) if active_innings.current_bowler_id else None

        striker_stats: Optional[CricketLiveBatsman] = None
        non_striker_stats: Optional[CricketLiveBatsman] = None

        if striker_user:
            s_runs, s_balls, s_4s, s_6s = 0, 0, 0, 0
            for b in active_balls:
                if b.striker_id == striker_user.id:
                    s_runs += b.runs_off_bat
                    if b.extras_type != ExtrasType.WIDE:
                        s_balls += 1
                    if b.runs_off_bat == 4:
                        s_4s += 1
                    elif b.runs_off_bat == 6:
                        s_6s += 1
            sr = round((s_runs / s_balls) * 100, 1) if s_balls > 0 else 0.0
            striker_stats = CricketLiveBatsman(
                user_id=striker_user.id,
                name=striker_user.full_name,
                runs=s_runs,
                balls=s_balls,
                fours=s_4s,
                sixes=s_6s,
                strike_rate=sr,
                is_striker=True,
            )

        if non_striker_user:
            ns_runs, ns_balls, ns_4s, ns_6s = 0, 0, 0, 0
            for b in active_balls:
                if b.striker_id == non_striker_user.id:
                    ns_runs += b.runs_off_bat
                    if b.extras_type != ExtrasType.WIDE:
                        ns_balls += 1
                    if b.runs_off_bat == 4:
                        ns_4s += 1
                    elif b.runs_off_bat == 6:
                        ns_6s += 1
            sr_ns = round((ns_runs / ns_balls) * 100, 1) if ns_balls > 0 else 0.0
            non_striker_stats = CricketLiveBatsman(
                user_id=non_striker_user.id,
                name=non_striker_user.full_name,
                runs=ns_runs,
                balls=ns_balls,
                fours=ns_4s,
                sixes=ns_6s,
                strike_rate=sr_ns,
                is_striker=False,
            )

        # Compute current bowler stats
        bowler_stats: Optional[CricketLiveBowler] = None
        if bowler_user:
            b_legal, b_runs, b_wkts = 0, 0, 0
            for b in active_balls:
                if b.bowler_id == bowler_user.id:
                    b_runs += _runs_conceded_by_bowler(b)
                    if b.is_legal_delivery:
                        b_legal += 1
                    if b.is_wicket and b.dismissal_type not in [DismissalType.RUN_OUT, DismissalType.RETIRED_HURT]:
                        b_wkts += 1

            b_ov_float = (b_legal // 6) + (b_legal % 6) / 6.0
            econ = round(b_runs / b_ov_float, 2) if b_ov_float > 0 else 0.0
            bowler_stats = CricketLiveBowler(
                user_id=bowler_user.id,
                name=bowler_user.full_name,
                overs=f"{b_legal // 6}.{b_legal % 6}",
                maidens=0,
                runs_conceded=b_runs,
                wickets=b_wkts,
                economy=econ,
            )


        # Recent 12 deliveries badge list
        recent_badges: List[CricketDeliveryBadge] = []
        for b in active_balls[-12:]:
            label = str(b.runs_off_bat)
            if b.is_wicket:
                label = "W"
            elif b.extras_type == ExtrasType.WIDE:
                label = f"{b.extras_runs}Wd" if b.extras_runs > 1 else "Wd"
            elif b.extras_type == ExtrasType.NO_BALL:
                label = f"{b.runs_off_bat}Nb" if b.runs_off_bat > 0 else "Nb"
            elif b.extras_type == ExtrasType.BYE:
                label = f"{b.extras_runs}B"
            elif b.extras_type == ExtrasType.LEG_BYE:
                label = f"{b.extras_runs}Lb"

            recent_badges.append(
                CricketDeliveryBadge(
                    sequence=b.sequence_number,
                    over=b.over_number,
                    ball=b.ball_in_over,
                    label=label,
                    runs=b.runs_off_bat + b.extras_runs,
                    is_wicket=b.is_wicket,
                    is_extra=b.extras_type != ExtrasType.NONE,
                )
            )

        # Match result determination if complete
        match_result: Optional[str] = None
        is_match_done = match.status == MatchStatus.COMPLETED

        # Scorer prompts: next innings to start, or a new bowler after an over ends
        awaiting_next_innings = (
            active_innings.is_completed
            and not is_match_done
            and config is not None
            and active_innings.innings_number < config.total_innings
        )
        last_ball = active_balls[-1] if active_balls else None
        awaiting_next_bowler = (
            not active_innings.is_completed
            and last_ball is not None
            and last_ball.is_legal_delivery
            and active_innings.total_legal_balls > 0
            and active_innings.total_legal_balls % 6 == 0
            and last_ball.bowler_id == active_innings.current_bowler_id
        )

        if is_match_done and len(all_innings) >= 2:
            inn2 = all_innings[1]
            if inn2.total_runs >= inn2.target_runs:
                wkts_left = max_wickets - inn2.total_wickets
                team_name = self._team_name(match, inn2.batting_team_id) or "Chasing Team"
                match_result = f"{team_name} won by {wkts_left} {'wicket' if wkts_left == 1 else 'wickets'}"
            elif inn2.total_runs < (inn2.target_runs - 1):
                run_diff = (inn2.target_runs - 1) - inn2.total_runs
                team_name = self._team_name(match, inn2.bowling_team_id) or "Defending Team"
                match_result = f"{team_name} won by {run_diff} {'run' if run_diff == 1 else 'runs'}"
            else:
                match_result = "Match Tied"

        return CricketLiveScoreRead(
            match_id=match_id,
            innings_number=active_innings.innings_number,
            batting_team_name=self._team_name(match, active_innings.batting_team_id),
            bowling_team_name=self._team_name(match, active_innings.bowling_team_id),
            total_runs=active_innings.total_runs,
            total_wickets=active_innings.total_wickets,
            overs_completed=overs_str,
            legal_balls_bowled=active_innings.total_legal_balls,
            max_overs=max_overs,
            max_wickets=max_wickets,
            current_run_rate=crr,
            target_runs=active_innings.target_runs,
            required_run_rate=rrr,
            striker=striker_stats,
            non_striker=non_striker_stats,
            current_bowler=bowler_stats,
            recent_deliveries=recent_badges,
            is_innings_completed=active_innings.is_completed,
            is_match_completed=is_match_done,
            match_result=match_result,
            is_configured=config is not None,
            wide_penalty_runs=config.wide_penalty_runs if config else 1,
            no_ball_penalty_runs=config.no_ball_penalty_runs if config else 1,
            awaiting_next_innings=awaiting_next_innings,
            awaiting_next_bowler=awaiting_next_bowler,
        )

    @staticmethod
    def _team_name(match: Match, team_id: Optional[uuid.UUID]) -> Optional[str]:
        for team in (match.host_team, match.opposing_team):
            if team and team.id == team_id:
                return team.name
        return None

    async def get_full_scorecard(self, match_id: uuid.UUID) -> CricketFullScorecardRead:
        match = await self.match_repo.get_by_id(match_id)
        if not match:
            raise EntityNotFoundException("Match", match_id)

        all_innings = await self.cricket_repo.get_all_innings(match_id)
        live_snap = await self.get_live_scoreboard(match_id)

        innings_cards: List[CricketInningsScorecardRead] = []

        for inn in all_innings:
            active_balls = await self.cricket_repo.get_active_ball_events(inn.id)

            # Batting card compilation
            batsman_map: Dict[uuid.UUID, dict] = {}
            for b in active_balls:
                for b_user, is_facing in [(b.striker, True), (b.non_striker, False)]:
                    if b_user and b_user.id not in batsman_map:
                        batsman_map[b_user.id] = {
                            "user_id": b_user.id,
                            "name": b_user.full_name,
                            "runs": 0,
                            "balls": 0,
                            "fours": 0,
                            "sixes": 0,
                            "dismissal": "not out",
                        }

                if b.striker_id in batsman_map:
                    batsman_map[b.striker_id]["runs"] += b.runs_off_bat
                    if b.extras_type != ExtrasType.WIDE:
                        batsman_map[b.striker_id]["balls"] += 1
                    if b.runs_off_bat == 4:
                        batsman_map[b.striker_id]["fours"] += 1
                    elif b.runs_off_bat == 6:
                        batsman_map[b.striker_id]["sixes"] += 1

                if b.is_wicket:
                    d_id = b.dismissed_player_id or b.striker_id
                    if d_id in batsman_map:
                        batsman_map[d_id]["dismissal"] = _dismissal_text(b)

            batting_entries = [
                CricketBattingScorecardEntry(
                    user_id=val["user_id"],
                    name=val["name"],
                    runs=val["runs"],
                    balls=val["balls"],
                    fours=val["fours"],
                    sixes=val["sixes"],
                    strike_rate=round((val["runs"] / val["balls"]) * 100, 1) if val["balls"] > 0 else 0.0,
                    dismissal=val["dismissal"],
                )
                for val in batsman_map.values()
            ]

            # Bowling card compilation
            bowler_map: Dict[uuid.UUID, dict] = {}
            for b in active_balls:
                if b.bowler and b.bowler.id not in bowler_map:
                    bowler_map[b.bowler.id] = {
                        "user_id": b.bowler.id,
                        "name": b.bowler.full_name,
                        "legal_balls": 0,
                        "runs": 0,
                        "wickets": 0,
                        "wides": 0,
                        "no_balls": 0,
                    }

                if b.bowler_id in bowler_map:
                    bowler_map[b.bowler_id]["runs"] += _runs_conceded_by_bowler(b)
                    if b.is_legal_delivery:
                        bowler_map[b.bowler_id]["legal_balls"] += 1
                    if b.is_wicket and b.dismissal_type not in [DismissalType.RUN_OUT, DismissalType.RETIRED_HURT]:
                        bowler_map[b.bowler_id]["wickets"] += 1
                    if b.extras_type == ExtrasType.WIDE:
                        bowler_map[b.bowler_id]["wides"] += b.extras_runs
                    elif b.extras_type == ExtrasType.NO_BALL:
                        bowler_map[b.bowler_id]["no_balls"] += b.extras_runs

            bowling_entries = [
                CricketBowlingScorecardEntry(
                    user_id=val["user_id"],
                    name=val["name"],
                    overs=f"{val['legal_balls'] // 6}.{val['legal_balls'] % 6}",
                    maidens=0,
                    runs=val["runs"],
                    wickets=val["wickets"],
                    wides=val["wides"],
                    no_balls=val["no_balls"],
                    economy=round(val["runs"] / ((val["legal_balls"] // 6) + (val["legal_balls"] % 6) / 6.0), 2)
                    if val["legal_balls"] > 0 else 0.0,
                )
                for val in bowler_map.values()
            ]

            innings_cards.append(
                CricketInningsScorecardRead(
                    innings_number=inn.innings_number,
                    batting_team_name=self._team_name(match, inn.batting_team_id),
                    bowling_team_name=self._team_name(match, inn.bowling_team_id),
                    total_runs=inn.total_runs,
                    total_wickets=inn.total_wickets,
                    overs=f"{inn.total_legal_balls // 6}.{inn.total_legal_balls % 6}",
                    extras={
                        "total": inn.extras_wides + inn.extras_no_balls + inn.extras_byes + inn.extras_leg_byes + inn.extras_penalty,
                        "wides": inn.extras_wides,
                        "no_balls": inn.extras_no_balls,
                        "byes": inn.extras_byes,
                        "leg_byes": inn.extras_leg_byes,
                        "penalty": inn.extras_penalty,
                    },
                    batting=batting_entries,
                    bowling=bowling_entries,
                )
            )

        return CricketFullScorecardRead(
            match_id=match_id,
            match_title=match.title,
            match_result=live_snap.match_result,
            innings=innings_cards,
        )
