"""teams_and_memberships

Revision ID: 002_teams
Revises: 001_initial
Create Date: 2026-09-28 17:18:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "002_teams"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Teams Table
    op.create_table(
        "teams",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sport_id", sa.CHAR(36), sa.ForeignKey("sports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("captain_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("logo_url", sa.String(length=512), nullable=True),
        sa.Column("is_recruiting", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_teams_name"), "teams", ["name"], unique=True)
    op.create_index(op.f("ix_teams_slug"), "teams", ["slug"], unique=True)
    op.create_index(op.f("ix_teams_city"), "teams", ["city"])

    # 2. Team Members Table
    op.create_table(
        "team_members",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="MEMBER"),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_unique_constraint("uq_team_member", "team_members", ["team_id", "user_id"])

    # 3. Team Invitations Table
    op.create_table(
        "team_invitations",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("inviter_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invitee_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
    )

    # 4. Team Membership Requests Table
    op.create_table(
        "team_membership_requests",
        sa.Column("id", sa.CHAR(36), primary_key=True, nullable=False),
        sa.Column("team_id", sa.CHAR(36), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.CHAR(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("team_membership_requests")
    op.drop_table("team_invitations")
    op.drop_table("team_members")
    op.drop_table("teams")
