"""football_scoring_engine

Revision ID: 007_football
Revises: 006_casual_rules
Create Date: 2026-09-30 11:55:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "007_football"
down_revision: Union[str, None] = "006_casual_rules"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Football Match Configs
    op.create_table(
        "football_match_configs",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), unique=True, nullable=False),
        sa.Column("half_duration_minutes", sa.Integer(), nullable=False, server_default="45"),
        sa.Column("halves_count", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("extra_time_enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("extra_time_half_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("penalty_shootout_enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("max_substitutions", sa.Integer(), nullable=True),
        sa.Column("team_a_name", sa.String(64), nullable=False, server_default="Team A"),
        sa.Column("team_b_name", sa.String(64), nullable=False, server_default="Team B"),
        sa.Column("allowed_scorekeeper_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 2. Football Match Clocks
    op.create_table(
        "football_match_clocks",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), unique=True, nullable=False),
        sa.Column("period", sa.String(32), nullable=False, server_default="PRE_MATCH"),
        sa.Column("status", sa.String(32), nullable=False, server_default="STOPPED"),
        sa.Column("running_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("elapsed_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stoppage_time_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 3. Football Match Events
    op.create_table(
        "football_match_events",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("period", sa.String(32), nullable=False),
        sa.Column("team_side", sa.String(16), nullable=True),
        sa.Column("match_minute", sa.Integer(), nullable=False),
        sa.Column("stoppage_minute", sa.Integer(), nullable=True),
        sa.Column("player_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("secondary_player_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("is_shootout", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("shootout_scored", sa.Boolean(), nullable=True),
        sa.Column("is_undone", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("scorekeeper_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("match_id", "sequence_number", name="uq_football_match_event_sequence"),
    )
    op.create_index("ix_football_match_events_match_id", "football_match_events", ["match_id"])


def downgrade() -> None:
    op.drop_index("ix_football_match_events_match_id", table_name="football_match_events")
    op.drop_table("football_match_events")
    op.drop_table("football_match_clocks")
    op.drop_table("football_match_configs")
