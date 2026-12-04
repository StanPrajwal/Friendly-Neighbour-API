"""
T1 week 2: pool draw, round-robin fixtures and points tables.

Every fixture is an ordinary match (host = home team, opposing = away team, both rosters as
participants), so the existing scorers, scorecards, player stats and ratings work unchanged.
Results and tables are worked out from those matches on read, so an undo in the scorer is
reflected straight away.
"""
import random
import uuid
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, EntityNotFoundException
from app.modules.cricket.models import CricketInnings, CricketMatchConfig
from app.modules.football.models import FootballEventType, FootballMatchEvent, TeamSide
from app.modules.matches.models import Match, MatchParticipant, MatchStatus, MatchType, ParticipantStatus
from app.modules.stats.models import PlayerMatchStats
from app.modules.stats.rating import career_rating
from app.modules.teams.models import Team
from app.modules.teams.service import slugify
from app.modules.tournaments.fixtures import draw_pools, interleave_pools, pool_names, round_robin_rounds, schedule
from app.modules.tournaments.models import (
    FixtureStage,
    Tournament,
    TournamentFixture,
    TournamentFormat,
    TournamentStatus,
    TournamentTeam,
    TournamentTeamStatus,
)
from app.modules.tournaments.planner import pool_sizes
from app.modules.tournaments.schemas import (
    FixtureRead,
    FixtureSide,
    FixturesCreate,
    FixturesRead,
    FixtureUpdate,
    PoolDraw,
    PoolRead,
    PoolsRead,
    PoolStandings,
    PoolTeam,
    StandingRow,
    StandingsRead,
)
from app.modules.tournaments.standings import GameResult, rank
from app.modules.users.models import User

LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))  # India; same as match requests
NOT_STARTED = (MatchStatus.DRAFT, MatchStatus.OPEN, MatchStatus.FULL)
GOALS = (FootballEventType.GOAL, FootballEventType.PENALTY_GOAL)


def as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    # SQLite hands back naive datetimes (stored as UTC); Postgres returns aware ones
    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


def overs_text(balls: int) -> str:
    """75 balls -> "12.3", 36 -> "6"."""
    return f"{balls // 6}.{balls % 6}" if balls % 6 else str(balls // 6)


def approved_teams(tournament: Tournament) -> List[TournamentTeam]:
    return sorted(
        (t for t in tournament.teams if t.status == TournamentTeamStatus.APPROVED),
        key=lambda t: (t.seed is None, t.seed or 0, t.name.lower()),
    )


def effective_pool_count(tournament: Tournament, teams: int) -> int:
    if tournament.format == TournamentFormat.LEAGUE:
        return 1
    return max(1, min(tournament.pool_count or 1, teams))


async def has_fixtures(session: AsyncSession, tournament_id: uuid.UUID) -> bool:
    stmt = select(exists().where(TournamentFixture.tournament_id == tournament_id))
    return bool((await session.execute(stmt)).scalar())


async def is_tournament_match(session: AsyncSession, match_id: uuid.UUID) -> bool:
    stmt = select(exists().where(TournamentFixture.match_id == match_id))
    return bool((await session.execute(stmt)).scalar())


async def sync_team_rosters(session: AsyncSession, team: TournamentTeam) -> None:
    """Keep a team's upcoming fixture matches in step with its roster (players added or removed)."""
    rows = (
        await session.execute(
            select(TournamentFixture, Match)
            .join(Match, Match.id == TournamentFixture.match_id)
            .where(
                (TournamentFixture.home_team_id == team.id) | (TournamentFixture.away_team_id == team.id),
                Match.status.in_(NOT_STARTED),
            )
        )
    ).all()
    roster = {p.user_id for p in team.players}
    for fixture, match in rows:
        side = "TEAM_A" if fixture.home_team_id == team.id else "TEAM_B"
        current = {p.user_id: p for p in match.participants if p.team_side == side}
        for user_id in roster - current.keys():
            match.participants.append(
                MatchParticipant(user_id=user_id, team_side=side, status=ParticipantStatus.CONFIRMED)
            )
        for user_id in current.keys() - roster:
            match.participants.remove(current[user_id])
        match.total_slots = len(match.participants)
        match.available_slots = 0


class FixtureService:
    def __init__(self, session: AsyncSession):
        self.session = session

    # --- Pools ---
    async def _team_ratings(self, tournament: Tournament, teams: Sequence[TournamentTeam]) -> Dict[uuid.UUID, Optional[float]]:
        """Average career rating of each team's rated players (None if nobody has one yet)."""
        user_ids = {p.user_id for t in teams for p in t.players}
        if not user_ids:
            return {t.id: None for t in teams}
        rows = (
            await self.session.execute(
                select(PlayerMatchStats)
                .where(
                    PlayerMatchStats.user_id.in_(user_ids),
                    PlayerMatchStats.sport_slug == tournament.sport.slug,
                    PlayerMatchStats.performance_rating.is_not(None),
                )
                .order_by(PlayerMatchStats.match_date.desc())
            )
        ).scalars().all()
        by_user: Dict[uuid.UUID, list] = defaultdict(list)
        for r in rows:
            by_user[r.user_id].append(r)
        player_rating = {u: career_rating(rs)[0] for u, rs in by_user.items()}
        result = {}
        for t in teams:
            values = [player_rating[p.user_id] for p in t.players if player_rating.get(p.user_id) is not None]
            result[t.id] = round(sum(values) / len(values), 1) if values else None
        return result

    async def pools(self, tournament: Tournament, is_organizer: bool) -> PoolsRead:
        teams = approved_teams(tournament)
        ratings = await self._team_ratings(tournament, teams)
        made = await has_fixtures(self.session, tournament.id)

        def entry(t: TournamentTeam) -> PoolTeam:
            return PoolTeam(id=t.id, name=t.name, seed=t.seed, rating=ratings.get(t.id))

        grouped: Dict[str, List[PoolTeam]] = defaultdict(list)
        unassigned = []
        for t in teams:
            if t.pool:
                grouped[t.pool].append(entry(t))
            else:
                unassigned.append(entry(t))
        return PoolsRead(
            pools=[PoolRead(name=name, teams=grouped[name]) for name in sorted(grouped)],
            unassigned=unassigned,
            can_draw=bool(
                is_organizer
                and tournament.format != TournamentFormat.KNOCKOUT
                and tournament.status == TournamentStatus.REGISTRATION_CLOSED
                and not made
            ),
            fixtures_made=made,
        )

    async def draw(self, tournament: Tournament, payload: PoolDraw) -> None:
        if tournament.format == TournamentFormat.KNOCKOUT:
            raise AppException(400, "NO_POOLS", "A knockout tournament has no pools; the bracket is drawn for the knockout.")
        if tournament.status != TournamentStatus.REGISTRATION_CLOSED:
            raise AppException(400, "CLOSE_REGISTRATION_FIRST", "Close registration before drawing the pools.")
        if await has_fixtures(self.session, tournament.id):
            raise AppException(409, "FIXTURES_MADE", "Fixtures are already out. Clear them to redraw the pools.")
        teams = approved_teams(tournament)
        if len(teams) < 2:
            raise AppException(400, "NOT_ENOUGH_TEAMS", "At least 2 approved teams are needed.")

        count = effective_pool_count(tournament, len(teams))
        sizes = pool_sizes(len(teams), count)
        if min(sizes) < 2:
            raise AppException(
                400, "TOO_MANY_POOLS", f"{len(teams)} teams can't fill {count} pools of 2 or more; use fewer pools."
            )
        by_id = {t.id: t for t in teams}

        if payload.method == "MANUAL":
            assigned = self._check_manual(payload.assignments or {}, by_id, pool_names(count), tournament)
        else:
            if payload.method == "SEEDED":
                for team_id, seed in (payload.seeds or {}).items():
                    if team_id not in by_id:
                        raise AppException(400, "UNKNOWN_TEAM", "A seeded team is not an approved team in this tournament.")
                    by_id[team_id].seed = seed
                ratings = await self._team_ratings(tournament, teams)
                order = sorted(
                    teams,
                    key=lambda t: (
                        t.seed is None,
                        t.seed or 0,
                        -(ratings.get(t.id) or 0),
                        random.random(),  # unrated, unseeded teams in random order
                    ),
                )
                assigned = draw_pools([t.id for t in order], count, seeded=True)
            else:
                assigned = draw_pools([t.id for t in teams], count, seeded=False, rng=random.SystemRandom())

        for t in tournament.teams:
            t.pool = assigned.get(t.id) if t.status == TournamentTeamStatus.APPROVED else None
        await self.session.commit()

    @staticmethod
    def _check_manual(
        assignments: Dict[uuid.UUID, str], by_id: Dict[uuid.UUID, TournamentTeam], names: List[str], tournament: Tournament
    ) -> Dict[uuid.UUID, str]:
        missing = [t.name for tid, t in by_id.items() if tid not in assignments]
        if missing:
            raise AppException(400, "TEAMS_NOT_PLACED", f"Put every team in a pool. Missing: {', '.join(missing)}.")
        cleaned = {}
        for team_id, pool in assignments.items():
            if team_id not in by_id:
                raise AppException(400, "UNKNOWN_TEAM", "A team in the draw is not an approved team in this tournament.")
            pool = pool.strip().upper()
            if pool not in names:
                raise AppException(400, "UNKNOWN_POOL", f"Pools are {', '.join(names)}.")
            cleaned[team_id] = pool
        sizes = {n: sum(1 for p in cleaned.values() if p == n) for n in names}
        small = [n for n, size in sizes.items() if size < 2]
        if small:
            raise AppException(400, "POOL_TOO_SMALL", f"Every pool needs at least 2 teams (pool {', '.join(small)}).")
        advance = tournament.advance_per_pool or 0
        if tournament.format == TournamentFormat.POOLS_KNOCKOUT and advance > min(sizes.values()):
            raise AppException(
                400, "POOL_TOO_SMALL", f"Top {advance} go through from each pool, so every pool needs at least {advance} teams."
            )
        return cleaned

    # --- Fixtures ---
    async def _fixtures(self, tournament_id: uuid.UUID) -> List[TournamentFixture]:
        stmt = (
            select(TournamentFixture)
            .where(TournamentFixture.tournament_id == tournament_id)
            .order_by(TournamentFixture.number)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def _ensure_app_team(self, tournament: Tournament, entry: TournamentTeam) -> None:
        """Give a tournament team an app team so matches, scorecards and team history work as usual."""
        if entry.team_id:
            return
        # The captain's own team of the same name, if they already have one
        own = (
            await self.session.execute(
                select(Team).where(
                    Team.captain_id == entry.captain_id,
                    Team.sport_id == tournament.sport_id,
                    func.lower(Team.name) == entry.name.lower(),
                )
            )
        ).scalars().first()
        if own:
            entry.team_id = own.id
            return
        # Team names are unique across the app; fall back to a tournament-qualified name
        name = entry.name
        for candidate in (entry.name, f"{entry.name} ({tournament.name})"[:128], f"{entry.name} {uuid.uuid4().hex[:4]}"):
            taken = (await self.session.execute(select(exists().where(func.lower(Team.name) == candidate.lower())))).scalar()
            if not taken:
                name = candidate
                break
        team = Team(
            name=name,
            slug=f"{slugify(name)}-{uuid.uuid4().hex[:6]}",
            description=f"Playing in {tournament.name}",
            sport_id=tournament.sport_id,
            captain_id=entry.captain_id,
            city=tournament.city,
            is_recruiting=False,
        )
        self.session.add(team)
        await self.session.flush()
        entry.team_id = team.id

    async def create_fixtures(self, tournament: Tournament, payload: FixturesCreate) -> List[str]:
        """Round-robin fixtures for every pool, scheduled into the slots. Returns warnings for the organizer."""
        if tournament.format == TournamentFormat.KNOCKOUT:
            raise AppException(400, "KNOCKOUT_ONLY", "Knockout fixtures are made from the bracket, which comes with the knockout stage.")
        if tournament.status != TournamentStatus.REGISTRATION_CLOSED:
            raise AppException(400, "CLOSE_REGISTRATION_FIRST", "Close registration and draw the pools first.")
        if await has_fixtures(self.session, tournament.id):
            raise AppException(409, "FIXTURES_MADE", "Fixtures are already out. Clear them first to make new ones.")
        teams = approved_teams(tournament)
        unplaced = [t.name for t in teams if not t.pool]
        if not teams or unplaced:
            raise AppException(
                400,
                "DRAW_POOLS_FIRST",
                f"Draw the pools first; not in a pool yet: {', '.join(unplaced)}." if unplaced else "Draw the pools first.",
            )

        warnings = []
        short = [f"{t.name} ({len(t.players)}/{tournament.roster_min})" for t in teams if len(t.players) < tournament.roster_min]
        if short:
            warnings.append(f"Rosters below the minimum: {', '.join(short)}. Captains can still add players.")

        by_pool: Dict[str, List[TournamentTeam]] = defaultdict(list)
        for t in teams:
            by_pool[t.pool].append(t)
            await self._ensure_app_team(tournament, t)
        games = interleave_pools({pool: round_robin_rounds(members) for pool, members in by_pool.items()})
        slots = schedule([pair for _, _, pair in games], payload.grounds, payload.slots_per_day)

        hours, minutes = map(int, payload.first_match_time.split(":"))
        first = time(hours, minutes)
        last_day = tournament.start_date
        for number, ((pool, round_no, (home, away)), slot) in enumerate(zip(games, slots), start=1):
            day = tournament.start_date + timedelta(days=slot.day)
            last_day = max(last_day, day)
            local = datetime.combine(day, first, tzinfo=LOCAL_TZ) + timedelta(minutes=slot.slot * payload.slot_minutes)
            starts = local.astimezone(timezone.utc)
            match = self._new_match(tournament, home, away, pool, number, slot.ground, payload.grounds, starts, payload.slot_minutes)
            self.session.add(match)
            await self.session.flush()
            self.session.add(
                TournamentFixture(
                    tournament_id=tournament.id,
                    stage=FixtureStage.POOL,
                    pool=pool,
                    round=round_no,
                    number=number,
                    home_team_id=home.id,
                    away_team_id=away.id,
                    match_id=match.id,
                    ground=slot.ground,
                    scheduled_at=starts,
                )
            )

        if last_day > tournament.end_date:
            warnings.append(
                f"Pool games run until {last_day:%d %b}, past the end date ({tournament.end_date:%d %b}). "
                "Add grounds or slots per day, or move the end date."
            )
        tournament.first_match_time = payload.first_match_time
        tournament.slot_minutes = payload.slot_minutes
        tournament.grounds = payload.grounds
        tournament.slots_per_day = payload.slots_per_day
        await self.session.commit()
        return warnings

    @staticmethod
    def _new_match(
        tournament: Tournament,
        home: TournamentTeam,
        away: TournamentTeam,
        pool: str,
        number: int,
        ground: int,
        grounds: int,
        starts: datetime,
        slot_minutes: int,
    ) -> Match:
        venue = tournament.venue_name or tournament.name
        if grounds > 1:
            venue = f"{venue} · Ground {ground}"
        stage = "League" if tournament.format == TournamentFormat.LEAGUE else f"Pool {pool}"
        match = Match(
            title=f"{home.name} vs {away.name}",
            sport_id=tournament.sport_id,
            creator_id=tournament.organizer_id,
            host_team_id=home.team_id,
            opposing_team_id=away.team_id,
            match_type=MatchType.OPEN_COMMUNITY,
            status=MatchStatus.FULL,  # rosters only; nobody joins from the match page
            match_format=tournament.match_format,
            team_size=tournament.roster_max,
            venue_name=venue[:255],
            city=tournament.city,
            scheduled_start_time=starts,
            scheduled_end_time=starts + timedelta(minutes=slot_minutes),
            rules_or_notes=f"{tournament.name} · {stage} · Match {number}",
        )
        for side, team in (("TEAM_A", home), ("TEAM_B", away)):
            for p in team.players:
                match.participants.append(
                    MatchParticipant(user_id=p.user_id, team_side=side, status=ParticipantStatus.CONFIRMED)
                )
        match.total_slots = len(match.participants)
        match.available_slots = 0
        return match

    async def clear_fixtures(self, tournament: Tournament) -> None:
        if tournament.status != TournamentStatus.REGISTRATION_CLOSED:
            raise AppException(400, "TOURNAMENT_STARTED", "Fixtures can't be cleared once the tournament has started.")
        fixtures = await self._fixtures(tournament.id)
        match_ids = [f.match_id for f in fixtures if f.match_id]
        if match_ids:
            started = (
                await self.session.execute(
                    select(func.count()).select_from(Match).where(Match.id.in_(match_ids), Match.status.not_in(NOT_STARTED))
                )
            ).scalar()
            if started:
                raise AppException(409, "MATCHES_STARTED", "Some fixtures have been played; they can't be cleared.")
        await self.session.execute(delete(TournamentFixture).where(TournamentFixture.tournament_id == tournament.id))
        if match_ids:
            for match in (await self.session.execute(select(Match).where(Match.id.in_(match_ids)))).scalars():
                await self.session.delete(match)
        await self.session.commit()

    async def update_fixture(self, tournament: Tournament, fixture_id: uuid.UUID, payload: FixtureUpdate) -> None:
        fixture = await self.session.get(TournamentFixture, fixture_id)
        if not fixture or fixture.tournament_id != tournament.id:
            raise EntityNotFoundException("Fixture", fixture_id)
        match = await self.session.get(Match, fixture.match_id) if fixture.match_id else None
        if match and match.status not in NOT_STARTED:
            raise AppException(400, "MATCH_STARTED", "This game has already started, so it can't be moved.")
        if payload.scheduled_at:
            starts = payload.scheduled_at if payload.scheduled_at.tzinfo else payload.scheduled_at.replace(tzinfo=LOCAL_TZ)
            starts = starts.astimezone(timezone.utc)  # stored as UTC (SQLite would drop the offset)
            fixture.scheduled_at = starts
            if match:
                length = (match.scheduled_end_time - match.scheduled_start_time) if match.scheduled_end_time else None
                match.scheduled_start_time = starts
                match.scheduled_end_time = starts + length if length else None
        if payload.ground:
            fixture.ground = payload.ground
            if match:
                venue = tournament.venue_name or tournament.name
                match.venue_name = f"{venue} · Ground {payload.ground}"[:255]
        await self.session.commit()

    # --- Results ---
    async def _results(
        self, tournament: Tournament, fixtures: Sequence[TournamentFixture]
    ) -> Dict[uuid.UUID, Tuple[Optional[GameResult], Optional[str], Optional[str], Optional[str], Optional[str]]]:
        """
        Per fixture: (GameResult for the table or None if not finished, home score, away score, result line, match status).
        """
        match_ids = [f.match_id for f in fixtures if f.match_id]
        if not match_ids:
            return {}
        matches = {
            m.id: m
            for m in (
                await self.session.execute(
                    select(Match.id, Match.status, Match.host_team_id, Match.opposing_team_id).where(Match.id.in_(match_ids))
                )
            ).all()
        }
        cricket = tournament.sport.slug != "football"
        innings: Dict[uuid.UUID, Dict[int, CricketInnings]] = defaultdict(dict)
        configs: Dict[uuid.UUID, CricketMatchConfig] = {}
        goals: Dict[uuid.UUID, List[int]] = defaultdict(lambda: [0, 0])
        if cricket:
            for inn in (
                await self.session.execute(
                    select(CricketInnings).where(CricketInnings.match_id.in_(match_ids), CricketInnings.innings_number <= 2)
                )
            ).scalars():
                innings[inn.match_id][inn.innings_number] = inn
            for cfg in (
                await self.session.execute(select(CricketMatchConfig).where(CricketMatchConfig.match_id.in_(match_ids)))
            ).scalars():
                configs[cfg.match_id] = cfg
        else:
            events = (
                await self.session.execute(
                    select(FootballMatchEvent.match_id, FootballMatchEvent.event_type, FootballMatchEvent.team_side).where(
                        FootballMatchEvent.match_id.in_(match_ids),
                        FootballMatchEvent.is_undone.is_(False),
                        FootballMatchEvent.is_shootout.is_(False),
                        FootballMatchEvent.event_type.in_(GOALS + (FootballEventType.OWN_GOAL,)),
                    )
                )
            ).all()
            for match_id, kind, side in events:
                a_scores = (side == TeamSide.TEAM_A) == (kind != FootballEventType.OWN_GOAL)
                goals[match_id][0 if a_scores else 1] += 1

        names = {t.id: t.name for t in tournament.teams}
        out = {}
        for f in fixtures:
            m = matches.get(f.match_id)
            if not m:
                continue
            status = m.status.value
            if cricket:
                out[f.id] = (*self._cricket_result(f, m, innings.get(m.id, {}), configs.get(m.id), names), status)
            else:
                out[f.id] = (*self._football_result(f, m, goals.get(m.id), names), status)
        return out

    @staticmethod
    def _cricket_result(f: TournamentFixture, m, inns: Dict[int, CricketInnings], cfg: Optional[CricketMatchConfig], names):
        def side_of(inn: CricketInnings) -> str:
            # Innings record the app team; the host is the home side
            if inn.batting_team_id and inn.batting_team_id == m.opposing_team_id:
                return "away"
            if inn.batting_team_id and inn.batting_team_id == m.host_team_id:
                return "home"
            return "home" if inn.innings_number == 1 else "away"

        score = {"home": None, "away": None}
        for inn in inns.values():
            score[side_of(inn)] = f"{inn.total_runs}/{inn.total_wickets} ({overs_text(inn.total_legal_balls)})"

        if m.status == MatchStatus.CANCELLED:
            return GameResult(f.home_team_id, f.away_team_id, played=False), score["home"], score["away"], "Called off, no result"
        if m.status != MatchStatus.COMPLETED:
            return None, score["home"], score["away"], None
        first, second = inns.get(1), inns.get(2)
        if not first or not second or (not second.is_completed and second.total_runs <= first.total_runs):
            return GameResult(f.home_team_id, f.away_team_id, played=False), score["home"], score["away"], "No result"

        quota = (cfg.overs_per_innings * 6) if cfg else None
        max_wickets = cfg.wickets_per_innings if cfg else 10

        def balls(inn: CricketInnings) -> int:
            # Bowled out counts as facing the full quota (standard net run rate rule)
            return quota if quota and inn.total_wickets >= max_wickets else inn.total_legal_balls

        g = GameResult(f.home_team_id, f.away_team_id, played=True)
        for inn in (first, second):
            if side_of(inn) == "home":
                g.home_score, g.home_balls, g.home_wickets = inn.total_runs, balls(inn), inn.total_wickets
            else:
                g.away_score, g.away_balls, g.away_wickets = inn.total_runs, balls(inn), inn.total_wickets
        first_team = f.home_team_id if side_of(first) == "home" else f.away_team_id
        second_team = f.away_team_id if first_team == f.home_team_id else f.home_team_id
        if second.total_runs > first.total_runs:
            g.winner = second_team
            left = max_wickets - second.total_wickets
            line = f"{names.get(second_team, 'Chasing side')} won by {left} wicket{'s' if left != 1 else ''}"
        elif second.total_runs < first.total_runs:
            g.winner = first_team
            margin = first.total_runs - second.total_runs
            line = f"{names.get(first_team, 'Defending side')} won by {margin} run{'s' if margin != 1 else ''}"
        else:
            line = "Tied"
        return g, score["home"], score["away"], line

    @staticmethod
    def _football_result(f: TournamentFixture, m, score: Optional[List[int]], names):
        a, b = score or [0, 0]
        started = m.status not in NOT_STARTED
        home_s, away_s = (str(a), str(b)) if started and m.status != MatchStatus.CANCELLED else (None, None)
        if m.status == MatchStatus.CANCELLED:
            return GameResult(f.home_team_id, f.away_team_id, played=False), None, None, "Called off, no result"
        if m.status != MatchStatus.COMPLETED:
            return None, home_s, away_s, None
        g = GameResult(f.home_team_id, f.away_team_id, played=True, home_score=a, away_score=b)
        if a == b:
            return g, home_s, away_s, f"Draw {a}-{b}"
        g.winner = f.home_team_id if a > b else f.away_team_id
        return g, home_s, away_s, f"{names.get(g.winner, 'Winner')} won {max(a, b)}-{min(a, b)}"

    async def list_fixtures(self, tournament: Tournament) -> FixturesRead:
        fixtures = await self._fixtures(tournament.id)
        results = await self._results(tournament, fixtures)
        out = []
        for f in fixtures:
            game, home_score, away_score, line, status = results.get(f.id, (None, None, None, None, None))
            out.append(
                FixtureRead(
                    id=f.id,
                    number=f.number,
                    stage=f.stage,
                    pool=f.pool,
                    round=f.round,
                    home=FixtureSide(
                        team_id=f.home_team_id, name=f.home_team.name if f.home_team else None, source=f.home_source, score=home_score
                    ),
                    away=FixtureSide(
                        team_id=f.away_team_id, name=f.away_team.name if f.away_team else None, source=f.away_source, score=away_score
                    ),
                    match_id=f.match_id,
                    match_status=status,
                    scheduled_at=as_utc(f.scheduled_at),
                    ground=f.ground,
                    winner_team_id=game.winner if game else None,
                    result=line,
                )
            )
        return FixturesRead(fixtures=out)

    async def standings(self, tournament: Tournament) -> StandingsRead:
        sport = "football" if tournament.sport.slug == "football" else "cricket"
        fixtures = [f for f in await self._fixtures(tournament.id) if f.stage == FixtureStage.POOL]
        results = await self._results(tournament, fixtures)
        teams = approved_teams(tournament)
        names = {t.id: t.name for t in tournament.teams}
        advance = 2 if tournament.format == TournamentFormat.LEAGUE else (tournament.advance_per_pool or 0)

        pools = []
        for pool in sorted({t.pool for t in teams if t.pool}):
            members = [t.id for t in teams if t.pool == pool]
            pool_fixtures = [f for f in fixtures if f.pool == pool]
            games = [results[f.id][0] for f in pool_fixtures if f.id in results and results[f.id][0] is not None]
            ranked = rank(members, games, sport, salt=str(tournament.id), name_of=lambda tid: names.get(tid, ""))
            pools.append(
                PoolStandings(
                    pool=pool,
                    rows=[
                        StandingRow(
                            team_id=r.team,
                            team_name=names.get(r.team, ""),
                            position=r.position,
                            played=r.played,
                            won=r.won,
                            lost=r.lost,
                            tied=r.tied,
                            no_result=r.no_result,
                            points=r.points,
                            scored=r.scored,
                            conceded=r.conceded,
                            net_run_rate=r.net_run_rate if sport == "cricket" else None,
                            goal_difference=r.goal_difference,
                            form=r.form[-5:],
                            note=r.note,
                            in_qualifying_place=r.position <= advance,
                        )
                        for r in ranked
                    ],
                    played=len(games),
                    total=len(pool_fixtures),
                    complete=bool(pool_fixtures) and len(games) == len(pool_fixtures),
                    advance=advance,
                )
            )
        return StandingsRead(sport=sport, pools=pools)
