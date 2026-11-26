"""Add consent request idempotency receipts.

Revision ID: 0004
Revises: 0003
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_unique_constraint(
        "uq_player_consent_history_event_request_target",
        "player_consent_history",
        ["consent_id", "player_id", "purpose", "status", "request_id"],
    )

    op.create_table(
        "consent_request_receipts",
        sa.Column("receipt_id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "player_id",
            UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("request_id", UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("result_status", sa.String(16), nullable=False),
        sa.Column("result_policy_version", sa.String(64), nullable=False),
        sa.Column("result_effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consent_id", UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_consent_request_receipts_purpose",
        ),
        sa.CheckConstraint(
            "action IN ('grant','withdraw')",
            name="ck_consent_request_receipts_action",
        ),
        sa.CheckConstraint(
            "result_status IN ('granted','withdrawn')",
            name="ck_consent_request_receipts_result_status",
        ),
        sa.CheckConstraint(
            "(action = 'grant' AND result_status = 'granted') OR "
            "(action = 'withdraw' AND result_status = 'withdrawn')",
            name="ck_consent_request_receipts_action_result",
        ),
        sa.CheckConstraint(
            "request_id <> '00000000000000000000000000000000'",
            name="ck_consent_request_receipts_request_not_nil",
        ),
        sa.CheckConstraint(
            "policy_version ~ '[^[:space:]]' AND "
            "result_policy_version ~ '[^[:space:]]'",
            name="ck_consent_request_receipts_policy_versions_nonempty",
        ),
        sa.CheckConstraint(
            "consent_id IS NULL OR "
            "consent_id <> '00000000000000000000000000000000'",
            name="ck_consent_request_receipts_consent_not_nil",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"],
            ["players.id"],
            name="fk_consent_request_receipts_player",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["consent_id", "player_id", "purpose", "result_status", "request_id"],
            [
                "player_consent_history.consent_id",
                "player_consent_history.player_id",
                "player_consent_history.purpose",
                "player_consent_history.status",
                "player_consent_history.request_id",
            ],
            name="fk_consent_request_receipts_event_request",
        ),
        sa.UniqueConstraint(
            "player_id", "purpose", "request_id",
            name="uq_consent_request_receipts_player_purpose_request",
        ),
    )
    op.create_index(
        "ix_consent_request_receipts_consent_id",
        "consent_request_receipts",
        ["consent_id"],
    )


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE consent_request_receipts IN ACCESS EXCLUSIVE MODE"
        )
    )
    receipts_have_rows = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM consent_request_receipts LIMIT 1)")
    ).scalar_one()
    if receipts_have_rows:
        raise RuntimeError(
            "Refusing downgrade of 0004: consent request receipts contain data. "
            "Review idempotency state before using a separately approved procedure."
        )

    op.drop_table("consent_request_receipts")
    op.drop_constraint(
        "uq_player_consent_history_event_request_target",
        "player_consent_history",
        type_="unique",
    )
