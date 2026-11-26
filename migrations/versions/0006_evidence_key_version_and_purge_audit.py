"""Track evidence pseudonym key versions and authorized purge operations.

Revision ID: 0006
Revises: 0005
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "retained_consent_evidence",
        sa.Column("subject_key_version", sa.String(64), nullable=True),
    )
    op.create_check_constraint(
        "ck_retained_consent_evidence_key_version_nonempty",
        "retained_consent_evidence",
        "subject_key_version IS NULL OR subject_key_version ~ '[^[:space:]]'",
    )
    op.create_table(
        "retained_evidence_purge_audit",
        sa.Column("audit_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("request_id", UUID(as_uuid=True), nullable=False),
        sa.Column("subject_token", UUID(as_uuid=True), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("actor_reference", UUID(as_uuid=True), nullable=False),
        sa.Column("records_purged", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_retained_evidence_purge_audit_purpose",
        ),
        sa.CheckConstraint(
            "request_id <> '00000000000000000000000000000000' AND "
            "subject_token <> '00000000000000000000000000000000' AND "
            "audit_id <> '00000000000000000000000000000000' AND "
            "actor_reference <> '00000000000000000000000000000000'",
            name="ck_retained_evidence_purge_audit_ids_not_nil",
        ),
        sa.CheckConstraint(
            "records_purged >= 0",
            name="ck_retained_evidence_purge_audit_count_nonnegative",
        ),
        sa.UniqueConstraint(
            "request_id",
            name="uq_retained_evidence_purge_audit_request_id",
        ),
    )
    op.create_index(
        "ix_retained_evidence_purge_audit_subject_purpose_requested",
        "retained_evidence_purge_audit",
        ["subject_token", "purpose", "requested_at"],
    )


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE retained_evidence_purge_audit, retained_consent_evidence "
            "IN ACCESS EXCLUSIVE MODE"
        )
    )
    audit_has_rows = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM retained_evidence_purge_audit LIMIT 1)")
    ).scalar_one()
    evidence_has_key_versions = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM retained_consent_evidence "
            "WHERE subject_key_version IS NOT NULL LIMIT 1)"
        )
    ).scalar_one()
    if audit_has_rows or evidence_has_key_versions:
        raise RuntimeError(
            "Refusing downgrade of 0006: purge audit or evidence key-version data exists. "
            "Review retained governance metadata before using a separately approved procedure."
        )

    op.drop_index(
        "ix_retained_evidence_purge_audit_subject_purpose_requested",
        table_name="retained_evidence_purge_audit",
    )
    op.drop_table("retained_evidence_purge_audit")
    op.drop_constraint(
        "ck_retained_consent_evidence_key_version_nonempty",
        "retained_consent_evidence",
        type_="check",
    )
    op.drop_column("retained_consent_evidence", "subject_key_version")

