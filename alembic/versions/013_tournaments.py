"""tournaments

Revision ID: 013_tournaments
Revises: 012_match_requests
Create Date: 2026-10-26 12:00:00.000000

Tournaments, their registered teams, and team rosters (T1 week 1: setup, registration, rosters).
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "013_tournaments"
down_revision: Union[str, None] = "012_match_requests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tournaments",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("organizer_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sport_id", sa.CHAR(36), sa.ForeignKey("sports.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("city", sa.String(128), nullable=True),
        sa.Column("venue_name", sa.String(255), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("match_format", sa.String(64), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("pool_count", sa.Integer(), nullable=True),
        sa.Column("advance_per_pool", sa.Integer(), nullable=True),
        sa.Column("team_cap", sa.Integer(), nullable=False),
        sa.Column("roster_min", sa.Integer(), nullable=False),
        sa.Column("roster_max", sa.Integer(), nullable=False),
        sa.Column("auto_approve", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("tie_resolution", sa.String(17), nullable=False, server_default="SUPER_OVER"),
        sa.Column("registration_closes_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("grounds", sa.Integer(), nullable=True),
        sa.Column("match_days", sa.Integer(), nullable=True),
        sa.Column("slots_per_day", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(19), nullable=False, server_default="DRAFT"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tournaments_organizer_id", "tournaments", ["organizer_id"])
    op.create_index("ix_tournaments_city", "tournaments", ["city"])

    op.create_table(
        "tournament_teams",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("tournament_id", sa.CHAR(36), sa.ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("captain_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("status", sa.String(9), nullable=False, server_default="PENDING"),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tournament_id", "captain_id", name="uq_tournament_captain"),
    )
    op.create_index("ix_tournament_teams_tournament_id", "tournament_teams", ["tournament_id"])

    op.create_table(
        "tournament_players",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("tournament_id", sa.CHAR(36), sa.ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("team_id", sa.CHAR(36), sa.ForeignKey("tournament_teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("display_name", sa.String(64), nullable=False),
        sa.Column("phone", sa.String(32), nullable=True),
        sa.Column("jersey_number", sa.Integer(), nullable=True),
        sa.Column("is_captain", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_vice_captain", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tournament_id", "user_id", name="uq_tournament_player"),
    )
    op.create_index("ix_tournament_players_tournament_id", "tournament_players", ["tournament_id"])
    op.create_index("ix_tournament_players_team_id", "tournament_players", ["team_id"])


def downgrade() -> None:
    op.drop_index("ix_tournament_players_team_id", table_name="tournament_players")
    op.drop_index("ix_tournament_players_tournament_id", table_name="tournament_players")
    op.drop_table("tournament_players")
    op.drop_index("ix_tournament_teams_tournament_id", table_name="tournament_teams")
    op.drop_table("tournament_teams")
    op.drop_index("ix_tournaments_city", table_name="tournaments")
    op.drop_index("ix_tournaments_organizer_id", table_name="tournaments")
    op.drop_table("tournaments")
