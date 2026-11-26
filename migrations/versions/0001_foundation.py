"""Week 1 transactional schema, including account authentication."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def identity():
    return sa.Column("id", UUID(as_uuid=True), primary_key=True)


def created():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)


def fk(name, target, nullable=False):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target), nullable=nullable)


def upgrade():
    op.create_table("players", identity(), created(),
        sa.Column("username", sa.String(32), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_guest", sa.Boolean(), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True)), sa.Column("consent_version", sa.String(32)),
        sa.Column("experiment_group", sa.String(32)))
    op.create_table("auth_sessions", identity(), created(), fk("player_id", "players.id"),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)))
    op.create_index("ix_auth_sessions_player_id", "auth_sessions", ["player_id"])
    op.create_table("solutions", identity(), sa.Column("word", sa.String(5), nullable=False, unique=True),
        sa.Column("difficulty", sa.Integer(), nullable=False), sa.Column("frequency_score", sa.Float()),
        sa.Column("enabled", sa.Boolean(), nullable=False), sa.CheckConstraint("difficulty BETWEEN 1 AND 5"))
    op.create_table("allowed_guesses", sa.Column("word", sa.String(5), primary_key=True))
    op.create_table("games", identity(), fk("player_id", "players.id"), fk("solution_id", "solutions.id"),
        sa.Column("difficulty", sa.Integer(), nullable=False), sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False), sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("policy_version", sa.String(32), nullable=False), sa.Column("model_version", sa.String(32)),
        sa.Column("feature_cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decision_json", JSONB(), nullable=False), sa.Column("request_id", UUID(as_uuid=True), nullable=False),
        sa.UniqueConstraint("player_id", "request_id"), sa.CheckConstraint("difficulty BETWEEN 1 AND 5"),
        sa.CheckConstraint("status IN ('active','won','lost','abandoned')"))
    op.create_index("ix_games_player_started", "games", ["player_id", "started_at"])
    op.create_index("uq_active_player", "games", ["player_id"], unique=True, postgresql_where=sa.text("status = 'active'"))
    op.create_table("guesses", identity(), created(), fk("game_id", "games.id"),
        sa.Column("guess_index", sa.Integer(), nullable=False), sa.Column("guess_word", sa.String(5), nullable=False),
        sa.Column("feedback", JSONB(), nullable=False), sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("request_id", UUID(as_uuid=True), nullable=False), sa.UniqueConstraint("game_id", "guess_index"),
        sa.UniqueConstraint("game_id", "request_id"), sa.CheckConstraint("guess_index BETWEEN 1 AND 6"),
        sa.CheckConstraint("elapsed_ms >= 0"))
    op.create_index("ix_guesses_game_created", "guesses", ["game_id", "created_at"])
    op.create_table("hints", identity(), created(), fk("game_id", "games.id"),
        sa.Column("type", sa.String(32), nullable=False), sa.Column("cost", sa.Integer(), nullable=False),
        sa.Column("result_json", JSONB(), nullable=False), sa.Column("idempotency_key", UUID(as_uuid=True), nullable=False, unique=True))
    op.create_index("ix_hints_game_id", "hints", ["game_id"])
    op.create_table("wallet_transactions", identity(), created(), fk("player_id", "players.id"), fk("game_id", "games.id", True),
        sa.Column("amount", sa.Integer(), nullable=False), sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("idempotency_key", UUID(as_uuid=True), nullable=False, unique=True))
    op.create_index("ix_wallet_transactions_player_id", "wallet_transactions", ["player_id"])
    op.create_table("events", identity(), fk("player_id", "players.id"), fk("game_id", "games.id", True),
        sa.Column("event_type", sa.String(32), nullable=False), sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_json", JSONB(), nullable=False), sa.Column("source", sa.String(16), nullable=False))
    op.create_index("ix_events_player_id", "events", ["player_id"])
    op.create_index("ix_events_game_at", "events", ["game_id", "event_at"])


def downgrade():
    raise RuntimeError("Destructive downgrade disabled. Restore a reviewed backup instead.")
