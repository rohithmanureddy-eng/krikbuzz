"""Add prediction scoring metadata (scored_at, actual_runs) and index.

Revision ID: 20261221_0002
Revises: 20261221_0001
Create Date: 2026-12-21 14:05:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261221_0002"
down_revision: Union[str, None] = "20261221_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("predictions") as batch_op:
        batch_op.add_column(sa.Column("actual_runs", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("scored_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.create_check_constraint(
            "ck_predictions_non_negative_prediction_actual_runs",
            "actual_runs IS NULL OR actual_runs >= 0",
        )
        batch_op.create_index(
            "ix_predictions_unscored",
            ["match_id", "innings", "over_number", "is_scored"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("predictions") as batch_op:
        batch_op.drop_index("ix_predictions_unscored")
        batch_op.drop_constraint(
            "ck_predictions_non_negative_prediction_actual_runs",
            type_="check",
        )
        batch_op.drop_column("scored_at")
        batch_op.drop_column("actual_runs")
