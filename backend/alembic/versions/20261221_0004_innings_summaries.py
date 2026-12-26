"""Add innings_summaries table for completed innings recaps.

Revision ID: 20261221_0004
Revises: 20261221_0003
Create Date: 2026-12-21 14:32:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261221_0004"
down_revision: Union[str, None] = "20261221_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "innings_summaries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("innings_number", sa.Integer(), nullable=False),
        sa.Column("batting_team", sa.String(length=80), nullable=False),
        sa.Column("bowling_team", sa.String(length=80), nullable=False),
        sa.Column("total_runs", sa.Integer(), nullable=False),
        sa.Column("wickets", sa.Integer(), nullable=False),
        sa.Column("legal_balls", sa.Integer(), nullable=False),
        sa.Column("overs", sa.String(length=16), nullable=False),
        sa.Column("run_rate", sa.Float(), nullable=False),
        sa.Column("top_scorer", sa.String(length=200), nullable=True),
        sa.Column("best_bowler", sa.String(length=200), nullable=True),
        sa.Column("highlights_json", sa.Text(), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column(
            "provider", sa.String(length=32), server_default="fallback", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "innings_number >= 1", name="ck_innings_summaries_valid_summary_innings_number"
        ),
        sa.CheckConstraint(
            "total_runs >= 0", name="ck_innings_summaries_non_negative_summary_runs"
        ),
        sa.CheckConstraint(
            "wickets >= 0 AND wickets <= 10",
            name="ck_innings_summaries_valid_summary_wickets",
        ),
        sa.CheckConstraint(
            "legal_balls >= 0",
            name="ck_innings_summaries_non_negative_summary_legal_balls",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_innings_summaries_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_innings_summaries"),
        sa.UniqueConstraint(
            "match_id", "innings_number", name="uq_innings_summaries_match_innings"
        ),
    )
    op.create_index(
        "ix_innings_summaries_match",
        "innings_summaries",
        ["match_id", "innings_number"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_innings_summaries_match", table_name="innings_summaries")
    op.drop_table("innings_summaries")
