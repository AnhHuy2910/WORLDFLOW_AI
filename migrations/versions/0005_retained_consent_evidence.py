"""Retain minimized consent evidence during account erasure.

Revision ID: 0005
Revises: 0004
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "retained_consent_evidence",
        sa.Column("evidence_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("subject_token", UUID(as_uuid=True), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_sequence", sa.BigInteger(), nullable=False),
        sa.Column("record_origin", sa.String(32), nullable=False),
        sa.Column("withdraws_evidence_id", UUID(as_uuid=True), nullable=True),
        sa.Column("withdraws_evidence_status", sa.String(16), nullable=True),
        sa.Column("retained_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_retained_consent_evidence_purpose",
        ),
        sa.CheckConstraint(
            "status IN ('granted','withdrawn')",
            name="ck_retained_consent_evidence_status",
        ),
        sa.CheckConstraint(
            "record_origin IN ('user_action','legacy_snapshot','system_migration')",
            name="ck_retained_consent_evidence_origin",
        ),
        sa.CheckConstraint(
            "event_sequence > 0",
            name="ck_retained_consent_evidence_sequence_positive",
        ),
        sa.CheckConstraint(
            "policy_version ~ '[^[:space:]]'",
            name="ck_retained_consent_evidence_policy_nonempty",
        ),
        sa.CheckConstraint(
            "evidence_id <> '00000000000000000000000000000000' AND "
            "subject_token <> '00000000000000000000000000000000'",
            name="ck_retained_consent_evidence_ids_not_nil",
        ),
        sa.CheckConstraint(
            "(withdraws_evidence_id IS NULL AND withdraws_evidence_status IS NULL) OR "
            "(status = 'withdrawn' AND withdraws_evidence_id IS NOT NULL "
            "AND withdraws_evidence_status IS NOT NULL "
            "AND withdraws_evidence_status = 'granted')",
            name="ck_retained_consent_evidence_withdrawal_target",
        ),
        sa.UniqueConstraint(
            "evidence_id", "subject_token", "purpose", "status",
            name="uq_retained_consent_evidence_target_status",
        ),
        sa.UniqueConstraint(
            "subject_token", "purpose", "event_sequence",
            name="uq_retained_consent_evidence_sequence",
        ),
        sa.ForeignKeyConstraint(
            ["withdraws_evidence_id", "subject_token", "purpose", "withdraws_evidence_status"],
            [
                "retained_consent_evidence.evidence_id",
                "retained_consent_evidence.subject_token",
                "retained_consent_evidence.purpose",
                "retained_consent_evidence.status",
            ],
            name="fk_retained_consent_evidence_withdraws_grant",
        ),
    )
    op.create_index(
        "ix_retained_consent_evidence_subject_purpose_time_sequence",
        "retained_consent_evidence",
        ["subject_token", "purpose", "effective_at", "event_sequence"],
    )


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE retained_consent_evidence IN ACCESS EXCLUSIVE MODE"
        )
    )
    has_rows = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM retained_consent_evidence LIMIT 1)")
    ).scalar_one()
    if has_rows:
        raise RuntimeError(
            "Refusing downgrade of 0005: retained consent evidence contains data. "
            "Review retained records before using a separately approved procedure."
        )

    op.drop_table("retained_consent_evidence")
