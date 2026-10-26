"""Build per-player stat rows for matches completed before the stats table existed.

New matches get their rows automatically when they finish. Run this once after
upgrading (from Friendly_Neigbour_API/); it is safe to run again:

    python -m scripts.backfill_player_stats
"""
import asyncio

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
import app.modules.users.models  # noqa
import app.modules.teams.models  # noqa
import app.modules.venues.models  # noqa
import app.modules.cricket.models  # noqa
import app.modules.football.models  # noqa
from app.modules.matches.models import Match, MatchStatus
from app.modules.stats.service import sync_match_stats


async def backfill_player_stats(session_factory=AsyncSessionLocal) -> int:
    """Rebuild stats for every completed match. Returns how many matches were processed."""
    async with session_factory() as session:
        matches = (
            await session.execute(select(Match).where(Match.status == MatchStatus.COMPLETED))
        ).scalars().all()
        for match in matches:
            await sync_match_stats(session, match)
        await session.commit()
        return len(matches)


if __name__ == "__main__":
    count = asyncio.run(backfill_player_stats())
    print(f"Rebuilt player stats for {count} completed match(es).")
