"""matches_and_automatic_joining

Revision ID: 003_matches
Revises: 002_teams
Create Date: 2026-09-28 17:47:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "003_matches"
down_revision: Union[str, None] = "002_teams"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Matches Table
    op.create_table(
        "matches",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("title", sa.String(length=128), nullable=False),
        sa.Column("sport_id", sa.CHAR(36), sa.ForeignKey("sports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("creator_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("host_team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("opposing_team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("match_type", sa.String(length=32), nullable=False, server_default="OPEN_COMMUNITY"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="OPEN"),
        sa.Column("match_format", sa.String(length=64), nullable=False),
        sa.Column("team_size", sa.Integer(), nullable=False, server_default="11"),
        sa.Column("total_slots", sa.Integer(), nullable=False, server_default="22"),
        sa.Column("available_slots", sa.Integer(), nullable=False, server_default="22"),
        sa.Column("venue_name", sa.String(length=255), nullable=False),
        sa.Column("venue_address", sa.String(length=512), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("scheduled_start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_end_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("skill_level", sa.String(length=32), nullable=False, server_default="ALL"),
        sa.Column("rules_or_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_matches_city"), "matches", ["city"])

    # 2. Match Participants Table
    op.create_table(
        "match_participants",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("team_side", sa.String(length=32), nullable=False, server_default="UNASSIGNED"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="CONFIRMED"),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_unique_constraint("uq_match_participant", "match_participants", ["match_id", "user_id"])

    # 3. Match Challenges Table
    op.create_table(
        "match_challenges",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("challenger_team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("challenged_team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="SENT"),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("match_challenges")
    op.drop_table("match_participants")
    op.drop_table("matches")
