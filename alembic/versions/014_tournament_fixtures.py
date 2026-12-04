"""tournament pools and fixtures

Revision ID: 014_tournament_fixtures
Revises: 013_tournaments
Create Date: 2026-12-04 12:00:00.000000

T1 week 2: pool draw, round-robin fixtures (each one an ordinary match), schedule settings.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "014_tournament_fixtures"
down_revision: Union[str, None] = "013_tournaments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("tournaments") as batch_op:
        batch_op.add_column(sa.Column("first_match_time", sa.String(5), nullable=True))
        batch_op.add_column(sa.Column("slot_minutes", sa.Integer(), nullable=True))

    with op.batch_alter_table("tournament_teams") as batch_op:
        batch_op.add_column(sa.Column("pool", sa.String(2), nullable=True))
        batch_op.add_column(sa.Column("team_id", sa.CHAR(36), nullable=True))
        batch_op.create_foreign_key(
            "fk_tournament_teams_team_id", "teams", ["team_id"], ["id"], ondelete="SET NULL"
        )

    op.create_table(
        "tournament_fixtures",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("tournament_id", sa.CHAR(36), sa.ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stage", sa.String(8), nullable=False),
        sa.Column("pool", sa.String(2), nullable=True),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("home_team_id", sa.CHAR(36), sa.ForeignKey("tournament_teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("away_team_id", sa.CHAR(36), sa.ForeignKey("tournament_teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("home_source", sa.String(16), nullable=True),
        sa.Column("away_source", sa.String(16), nullable=True),
        sa.Column("match_id", sa.CHAR(36), sa.ForeignKey("matches.id", ondelete="SET NULL"), nullable=True, unique=True),
        sa.Column("ground", sa.Integer(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tournament_fixtures_tournament_id", "tournament_fixtures", ["tournament_id"])


def downgrade() -> None:
    op.drop_index("ix_tournament_fixtures_tournament_id", table_name="tournament_fixtures")
    op.drop_table("tournament_fixtures")
    with op.batch_alter_table("tournament_teams") as batch_op:
        batch_op.drop_constraint("fk_tournament_teams_team_id", type_="foreignkey")
        batch_op.drop_column("team_id")
        batch_op.drop_column("pool")
    with op.batch_alter_table("tournaments") as batch_op:
        batch_op.drop_column("slot_minutes")
        batch_op.drop_column("first_match_time")
