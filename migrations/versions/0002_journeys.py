"""Persist Journey Mode progress without rewriting existing games."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "journeys",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("player_id", UUID(as_uuid=True), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("current_level", sa.Integer(), nullable=False),
        sa.Column("can_select_level", sa.Boolean(), nullable=False),
        sa.Column("transition_reason", sa.String(48), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('active','completed')"),
        sa.CheckConstraint("current_level BETWEEN 1 AND 5"),
        sa.CheckConstraint(
            "(status = 'active' AND completed_at IS NULL) OR "
            "(status = 'completed' AND completed_at IS NOT NULL)",
            name="ck_journeys_completion_state",
        ),
        sa.CheckConstraint(
            "status != 'completed' OR can_select_level = false",
            name="ck_journeys_completed_cannot_reselect",
        ),
        sa.UniqueConstraint("id", "player_id", name="uq_journeys_id_player"),
    )
    op.create_index("ix_journeys_player_id", "journeys", ["player_id"])
    op.create_index(
        "uq_active_journey",
        "journeys",
        ["player_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.add_column("games", sa.Column("journey_id", UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_games_journey_player_journeys",
        "games",
        "journeys",
        ["journey_id", "player_id"],
        ["id", "player_id"],
    )
    op.create_index("ix_games_journey_id", "games", ["journey_id"])


def downgrade():
    raise RuntimeError("Destructive downgrade disabled. Restore a reviewed backup instead.")
