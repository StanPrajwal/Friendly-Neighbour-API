"""find_players_and_requests

Revision ID: 012_match_requests
Revises: 011_player_stats
Create Date: 2026-10-23 19:00:00.000000

Strength tags, the "let organizers find you" settings, and organizer-to-player match requests.
Notification types are stored as plain strings (see 008), so the new types need no change here.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "012_match_requests"
down_revision: Union[str, None] = "011_player_stats"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("player_sport_preferences") as batch_op:
        batch_op.add_column(sa.Column("strength_tags", sa.JSON(), nullable=False, server_default="[]"))

    with op.batch_alter_table("player_profiles") as batch_op:
        batch_op.add_column(sa.Column("is_discoverable", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("accepts_match_requests", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column("area_label", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("home_lat", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("home_lng", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("availability", sa.JSON(), nullable=False, server_default="[]"))

    op.create_table(
        "match_requests",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organizer_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("player_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("decline_reason", sa.String(16), nullable=True),
        sa.Column("resulting_participant_status", sa.String(16), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("match_id", "player_id", name="uq_match_request"),
    )
    op.create_index("ix_match_requests_match_id", "match_requests", ["match_id"])
    op.create_index("ix_match_requests_organizer_id", "match_requests", ["organizer_id"])
    op.create_index("ix_match_requests_player_status", "match_requests", ["player_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_match_requests_player_status", table_name="match_requests")
    op.drop_index("ix_match_requests_organizer_id", table_name="match_requests")
    op.drop_index("ix_match_requests_match_id", table_name="match_requests")
    op.drop_table("match_requests")
    with op.batch_alter_table("player_profiles") as batch_op:
        for column in ("availability", "home_lng", "home_lat", "area_label", "accepts_match_requests", "is_discoverable"):
            batch_op.drop_column(column)
    with op.batch_alter_table("player_sport_preferences") as batch_op:
        batch_op.drop_column("strength_tags")
