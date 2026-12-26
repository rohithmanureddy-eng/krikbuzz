"""Initial Krikbuzz Live database schema.

Revision ID: 20261221_0001
Revises:
Create Date: 2026-12-21 13:38:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261221_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), server_default="fan", nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('fan', 'admin')", name="ck_users_valid_user_role"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "matches",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("team_a", sa.String(length=80), nullable=False),
        sa.Column("team_b", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="live", nullable=False),
        sa.Column("current_innings", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "current_innings >= 1", name="ck_matches_valid_current_innings"
        ),
        sa.CheckConstraint(
            "status IN ('scheduled', 'live', 'innings_break', 'completed', 'paused')",
            name="ck_matches_valid_match_status",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_matches"),
    )

    op.create_table(
        "innings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("innings_number", sa.Integer(), nullable=False),
        sa.Column("batting_team", sa.String(length=80), nullable=False),
        sa.Column("bowling_team", sa.String(length=80), nullable=False),
        sa.Column("total_runs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("wickets", sa.Integer(), server_default="0", nullable=False),
        sa.Column("legal_balls", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=32), server_default="live", nullable=False),
        sa.CheckConstraint(
            "innings_number >= 1", name="ck_innings_valid_innings_number"
        ),
        sa.CheckConstraint(
            "total_runs >= 0", name="ck_innings_non_negative_total_runs"
        ),
        sa.CheckConstraint(
            "wickets >= 0 AND wickets <= 10", name="ck_innings_valid_wickets_range"
        ),
        sa.CheckConstraint(
            "legal_balls >= 0", name="ck_innings_non_negative_legal_balls"
        ),
        sa.CheckConstraint(
            "status IN ('scheduled', 'live', 'completed')",
            name="ck_innings_valid_innings_status",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_innings_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_innings"),
        sa.UniqueConstraint(
            "match_id", "innings_number", name="uq_innings_match_number"
        ),
    )
    op.create_index("ix_innings_match_id", "innings", ["match_id"], unique=False)

    op.create_table(
        "balls",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("innings", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("over_number", sa.Integer(), nullable=False),
        sa.Column("ball_number", sa.Integer(), nullable=False),
        sa.Column("batter", sa.String(length=120), nullable=False),
        sa.Column("bowler", sa.String(length=120), nullable=False),
        sa.Column("runs_batter", sa.Integer(), server_default="0", nullable=False),
        sa.Column("extras", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total_runs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("extra_type", sa.String(length=24), nullable=True),
        sa.Column(
            "is_wicket", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("wicket_type", sa.String(length=40), nullable=True),
        sa.Column(
            "is_legal", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("commentary", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("seq >= 1", name="ck_balls_positive_seq"),
        sa.CheckConstraint("innings >= 1", name="ck_balls_valid_ball_innings"),
        sa.CheckConstraint(
            "over_number >= 0", name="ck_balls_non_negative_over_number"
        ),
        sa.CheckConstraint(
            "ball_number >= 0", name="ck_balls_non_negative_ball_number"
        ),
        sa.CheckConstraint(
            "runs_batter >= 0", name="ck_balls_non_negative_runs_batter"
        ),
        sa.CheckConstraint("extras >= 0", name="ck_balls_non_negative_extras"),
        sa.CheckConstraint("total_runs >= 0", name="ck_balls_non_negative_total_runs"),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_balls_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_balls"),
        sa.UniqueConstraint("match_id", "seq", name="uq_balls_match_seq"),
    )
    op.create_index("ix_balls_match_seq", "balls", ["match_id", "seq"], unique=False)
    op.create_index(
        "ix_balls_match_innings_over",
        "balls",
        ["match_id", "innings", "over_number"],
        unique=False,
    )

    op.create_table(
        "predictions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("innings", sa.Integer(), nullable=False),
        sa.Column("over_number", sa.Integer(), nullable=False),
        sa.Column("bucket", sa.String(length=8), nullable=False),
        sa.Column("points", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "is_scored", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "innings >= 1", name="ck_predictions_valid_prediction_innings"
        ),
        sa.CheckConstraint(
            "over_number >= 0", name="ck_predictions_non_negative_prediction_over"
        ),
        sa.CheckConstraint(
            "bucket IN ('0-5', '6-10', '11+')",
            name="ck_predictions_valid_prediction_bucket",
        ),
        sa.CheckConstraint(
            "points >= 0", name="ck_predictions_non_negative_prediction_points"
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_predictions_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_predictions_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_predictions"),
        sa.UniqueConstraint(
            "user_id",
            "match_id",
            "innings",
            "over_number",
            name="uq_predictions_user_match_innings_over",
        ),
    )
    op.create_index(
        "ix_predictions_match_innings_over",
        "predictions",
        ["match_id", "innings", "over_number"],
        unique=False,
    )
    op.create_index(
        "ix_predictions_match_user",
        "predictions",
        ["match_id", "user_id"],
        unique=False,
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_chat_messages_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_chat_messages_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_chat_messages"),
    )
    op.create_index(
        "ix_chat_messages_match_created",
        "chat_messages",
        ["match_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_chat_messages_match_created", table_name="chat_messages")
    op.drop_table("chat_messages")

    op.drop_index("ix_predictions_match_user", table_name="predictions")
    op.drop_index("ix_predictions_match_innings_over", table_name="predictions")
    op.drop_table("predictions")

    op.drop_index("ix_balls_match_innings_over", table_name="balls")
    op.drop_index("ix_balls_match_seq", table_name="balls")
    op.drop_table("balls")

    op.drop_index("ix_innings_match_id", table_name="innings")
    op.drop_table("innings")

    op.drop_table("matches")

    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
