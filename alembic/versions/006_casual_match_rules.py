"""casual_match_rules

Revision ID: 006_casual_rules
Revises: 005_cricket
Create Date: 2026-09-29 18:25:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "006_casual_rules"
down_revision: Union[str, None] = "005_cricket"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add casual rules columns to matches table
    with op.batch_alter_table("matches") as batch_op:
        batch_op.add_column(
            sa.Column("rule_mode", sa.String(32), nullable=False, server_default="STANDARD")
        )
        batch_op.add_column(
            sa.Column("time_limit_minutes", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("custom_rules", sa.JSON(), nullable=True)
        )

    # 2. Add casual penalty rules to cricket_match_configs table
    with op.batch_alter_table("cricket_match_configs") as batch_op:
        batch_op.add_column(
            sa.Column("wide_penalty_runs", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column("no_ball_penalty_runs", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column("reball_on_wide", sa.Boolean(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column("reball_on_no_ball", sa.Boolean(), nullable=False, server_default="1")
        )


def downgrade() -> None:
    with op.batch_alter_table("cricket_match_configs") as batch_op:
        batch_op.drop_column("reball_on_no_ball")
        batch_op.drop_column("reball_on_wide")
        batch_op.drop_column("no_ball_penalty_runs")
        batch_op.drop_column("wide_penalty_runs")

    with op.batch_alter_table("matches") as batch_op:
        batch_op.drop_column("custom_rules")
        batch_op.drop_column("time_limit_minutes")
        batch_op.drop_column("rule_mode")
