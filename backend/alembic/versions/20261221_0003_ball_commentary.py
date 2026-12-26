"""Add ball_commentaries table for async AI ball-by-ball commentary.

Revision ID: 20261221_0003
Revises: 20261221_0002
Create Date: 2026-12-21 14:30:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261221_0003"
down_revision: Union[str, None] = "20261221_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ball_commentaries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("ball_id", sa.Integer(), nullable=False),
        sa.Column("innings", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("over_number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "provider", sa.String(length=32), server_default="fallback", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("seq >= 1", name="ck_ball_commentaries_positive_commentary_seq"),
        sa.CheckConstraint(
            "innings >= 1", name="ck_ball_commentaries_valid_commentary_innings"
        ),
        sa.CheckConstraint(
            "over_number >= 0", name="ck_ball_commentaries_non_negative_commentary_over"
        ),
        sa.ForeignKeyConstraint(
            ["ball_id"],
            ["balls.id"],
            name="fk_ball_commentaries_ball_id_balls",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_ball_commentaries_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ball_commentaries"),
        sa.UniqueConstraint("ball_id", name="uq_ball_commentaries_ball_id"),
        sa.UniqueConstraint("match_id", "seq", name="uq_ball_commentaries_match_seq"),
    )
    op.create_index(
        "ix_ball_commentaries_match_seq",
        "ball_commentaries",
        ["match_id", "seq"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_ball_commentaries_match_seq", table_name="ball_commentaries")
    op.drop_table("ball_commentaries")
