"""initial_user_profile_sports_schema

Revision ID: 001_initial
Revises: 
Create Date: 2026-09-28 16:20:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Users Table
    op.create_table(
        "users",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=128), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="PLAYER"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    # 2. Sports Table
    op.create_table(
        "sports",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("icon_url", sa.String(length=512), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_sports_slug"), "sports", ["slug"], unique=True)
    op.create_unique_constraint("uq_sports_name", "sports", ["name"])

    # 3. Player Profiles Table
    op.create_table(
        "player_profiles",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("user_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("avatar_url", sa.String(length=512), nullable=True),
        sa.Column("preferred_side", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_unique_constraint("uq_player_profiles_user_id", "player_profiles", ["user_id"])

    # 4. Player Sport Preferences Table
    op.create_table(
        "player_sport_preferences",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("profile_id", sa.CHAR(36), sa.ForeignKey("player_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sport_id", sa.CHAR(36), sa.ForeignKey("sports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("skill_level", sa.String(length=32), nullable=False, server_default="INTERMEDIATE"),
        sa.Column("primary_position", sa.String(length=64), nullable=True),
        sa.Column("secondary_position", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_unique_constraint("uq_profile_sport", "player_sport_preferences", ["profile_id", "sport_id"])


def downgrade() -> None:
    op.drop_table("player_sport_preferences")
    op.drop_table("player_profiles")
    op.drop_table("sports")
    op.drop_table("users")
