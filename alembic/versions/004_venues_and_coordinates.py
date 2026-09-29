"""venues_and_coordinates

Revision ID: 004_venues
Revises: 003_matches
Create Date: 2026-09-28 18:05:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "004_venues"
down_revision: Union[str, None] = "003_matches"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Venues Table
    op.create_table(
        "venues",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("address", sa.String(length=512), nullable=False),
        sa.Column("city", sa.String(length=128), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("supported_sports", sa.JSON(), nullable=False),
        sa.Column("amenities", sa.JSON(), nullable=False),
        sa.Column("external_provider_id", sa.String(length=128), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_verified", sa.Boolean(), default=False, nullable=False),
        sa.Column("created_by_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_venues_name"), "venues", ["name"], unique=False)
    op.create_index(op.f("ix_venues_city"), "venues", ["city"], unique=False)

    # 2. Add venue_id and coordinates to matches table
    op.add_column("matches", sa.Column("venue_id", sa.CHAR(36), sa.ForeignKey("venues.id", ondelete="SET NULL"), nullable=True))
    op.add_column("matches", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("matches", sa.Column("longitude", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("matches", "longitude")
    op.drop_column("matches", "latitude")
    op.drop_column("matches", "venue_id")
    op.drop_index(op.f("ix_venues_city"), table_name="venues")
    op.drop_index(op.f("ix_venues_name"), table_name="venues")
    op.drop_table("venues")
