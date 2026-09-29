"""cricket_scoring_engine

Revision ID: 005_cricket
Revises: 004_venues
Create Date: 2026-09-29 15:35:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "005_cricket"
down_revision: Union[str, None] = "004_venues"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Cricket Match Configs
    op.create_table(
        "cricket_match_configs",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), unique=True, nullable=False),
        sa.Column("overs_per_innings", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("wickets_per_innings", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("total_innings", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("toss_winner_team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("toss_decision", sa.String(16), nullable=True),
        sa.Column("allowed_scorekeeper_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 2. Cricket Innings
    op.create_table(
        "cricket_innings",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("innings_number", sa.Integer(), nullable=False),
        sa.Column("batting_team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("bowling_team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("total_runs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_wickets", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_legal_balls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extras_wides", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extras_no_balls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extras_byes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extras_leg_byes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extras_penalty", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("target_runs", sa.Integer(), nullable=True),
        sa.Column("is_completed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("current_striker_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("current_non_striker_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("current_bowler_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_cricket_innings_match_id"), "cricket_innings", ["match_id"], unique=False)

    # 3. Cricket Ball Events
    op.create_table(
        "cricket_ball_events",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("innings_id", sa.CHAR(36), sa.ForeignKey("cricket_innings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("over_number", sa.Integer(), nullable=False),
        sa.Column("ball_in_over", sa.Integer(), nullable=False),
        sa.Column("is_legal_delivery", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("striker_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("non_striker_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("bowler_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("runs_off_bat", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extras_type", sa.String(16), nullable=False, server_default="NONE"),
        sa.Column("extras_runs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_wicket", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("dismissal_type", sa.String(32), nullable=True),
        sa.Column("dismissed_player_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("fielder_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_undone", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("scorekeeper_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_cricket_ball_events_innings_id"), "cricket_ball_events", ["innings_id"], unique=False)
    op.create_index(op.f("ix_cricket_ball_events_match_id"), "cricket_ball_events", ["match_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_cricket_ball_events_match_id"), table_name="cricket_ball_events")
    op.drop_index(op.f("ix_cricket_ball_events_innings_id"), table_name="cricket_ball_events")
    op.drop_table("cricket_ball_events")
    op.drop_index(op.f("ix_cricket_innings_match_id"), table_name="cricket_innings")
    op.drop_table("cricket_innings")
    op.drop_table("cricket_match_configs")
