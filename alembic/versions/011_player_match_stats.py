"""player_match_stats

Revision ID: 011_player_stats
Revises: 010_guest_users
Create Date: 2026-10-23 12:00:00.000000

After upgrading, run `python backfill_player_stats.py` once to build rows for
matches that were completed before this table existed.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "011_player_stats"
down_revision: Union[str, None] = "010_guest_users"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COUNTERS = [
    "runs", "balls_faced", "fours", "sixes", "dots_faced",
    "balls_bowled", "runs_conceded", "wickets", "maidens", "dots_bowled", "wides", "no_balls",
    "catches", "run_outs", "stumpings",
    "goals", "penalty_goals", "own_goals", "assists", "yellow_cards", "red_cards",
]


def upgrade() -> None:
    op.create_table(
        "player_match_stats",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sport_slug", sa.String(64), nullable=False),
        sa.Column("match_format", sa.String(64), nullable=False),
        sa.Column("match_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("batted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_out", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("dismissal_type", sa.String(32), nullable=True),
        sa.Column("subbed_on", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("subbed_off", sa.Boolean(), nullable=False, server_default=sa.false()),
        *[sa.Column(name, sa.Integer(), nullable=False, server_default="0") for name in COUNTERS],
        sa.Column("performance_rating", sa.Float(), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("match_id", "user_id", name="uq_player_match_stats"),
    )
    op.create_index("ix_player_match_stats_match_id", "player_match_stats", ["match_id"])
    op.create_index("ix_player_match_stats_user_id", "player_match_stats", ["user_id"])
    op.create_index("ix_player_match_stats_sport_slug", "player_match_stats", ["sport_slug"])


def downgrade() -> None:
    op.drop_index("ix_player_match_stats_sport_slug", table_name="player_match_stats")
    op.drop_index("ix_player_match_stats_user_id", table_name="player_match_stats")
    op.drop_index("ix_player_match_stats_match_id", table_name="player_match_stats")
    op.drop_table("player_match_stats")
