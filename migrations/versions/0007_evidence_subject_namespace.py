"""Record HMAC derivation namespace and scope with retained evidence.

Revision ID: 0007
Revises: 0006
"""

from alembic import op
import sqlalchemy as sa


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "retained_consent_evidence",
        sa.Column("subject_namespace", sa.String(64), nullable=True),
    )
    op.add_column(
        "retained_consent_evidence",
        sa.Column("subject_scope", sa.String(32), nullable=True),
    )
    op.create_check_constraint(
        "ck_retained_consent_evidence_namespace_format",
        "retained_consent_evidence",
        "subject_namespace IS NULL OR subject_namespace ~ '^[A-Za-z0-9._-]{1,64}$'",
    )
    op.create_check_constraint(
        "ck_retained_consent_evidence_scope",
        "retained_consent_evidence",
        "subject_scope IS NULL OR subject_scope IN ('consent_history','legacy_snapshot')",
    )


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE retained_evidence_purge_audit, retained_consent_evidence "
            "IN ACCESS EXCLUSIVE MODE"
        )
    )
    has_derivation_metadata = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM retained_consent_evidence "
            "WHERE subject_namespace IS NOT NULL OR subject_scope IS NOT NULL "
            "OR subject_key_version IS NOT NULL LIMIT 1)"
        )
    ).scalar_one()
    if has_derivation_metadata:
        raise RuntimeError(
            "Refusing downgrade of 0007: retained evidence has HMAC derivation metadata. "
            "Preserve key-version, namespace, and scope information before downgrade."
        )

    op.drop_constraint(
        "ck_retained_consent_evidence_scope",
        "retained_consent_evidence",
        type_="check",
    )
    op.drop_constraint(
        "ck_retained_consent_evidence_namespace_format",
        "retained_consent_evidence",
        type_="check",
    )
    op.drop_column("retained_consent_evidence", "subject_scope")
    op.drop_column("retained_consent_evidence", "subject_namespace")

