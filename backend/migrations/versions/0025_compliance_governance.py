"""la gouvernance de conformité : revues, dérogations, demandes de changement (docs/adr/0086, 0087)

Revision ID: 0025
Revises: 0024
Date: 2026-11-29

Cinq tables neuves et rien d'autre : `compliance_reviews`, `compliance_assessments`,
`dispensations`, `change_requests` et `change_request_elements`. Aucune ligne existante n'est
lue, réécrite ni convertie, donc la révision ne peut pas échouer sur des données déjà là (elle
tourne au démarrage du conteneur). Les listes des `CHECK` sont écrites en littéral : une
migration n'importe jamais le code qu'elle fige, et `tests/unit/test_governance_migration_lists.py`
les tient égales au domaine. Toute clé étrangère vers `elements` est `SET NULL`, le nom recopié
à côté, pour qu'un registre de gouvernance survive à ce qu'il juge — sauf les éléments qu'une
demande de changement *touche* (`CASCADE` : un lien, pas un jugement). Aucun trigger de gel :
la gouvernance d'un sous-arbre publié doit pouvoir continuer (docs/adr/0086, E16).
`lock_timeout` borne l'attente des verrous que prennent les clés étrangères.

`downgrade` supprime les cinq tables : les revues, dérogations et demandes sont perdues ; aucun
élément ni engagement n'est touché.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LOCK_TIMEOUT = "10s"

_REVIEW_STATES = ("draft", "submitted", "approved", "rejected")
_LEVELS = (
    "irrelevant",
    "consistent",
    "compliant",
    "conformant",
    "fully_conformant",
    "non_conformant",
)
_DISPENSATION_STATES = ("requested", "granted", "refused", "revoked", "superseded")
_CHANGE_STATES = ("submitted", "assessed", "approved", "rejected", "closed")
_CHANGE_CLASSES = ("simplification", "incremental", "rearchitecting")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} in ({', '.join(repr(v) for v in values)})"


def _fk(column: str, table: str, source: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{table}.id"], name=op.f(f"fk_{source}_{column}_{table}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    op.create_table(
        "compliance_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=True),
        sa.Column("subject_element_id", sa.Uuid(), nullable=True),
        sa.Column("subject_name", sa.Text(), nullable=True),
        sa.Column("engagement_name", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by_sub", sa.Text(), nullable=False),
        sa.Column("submitted_by_sub", sa.Text(), nullable=True),
        sa.Column("decided_by_sub", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            _in("state", _REVIEW_STATES), name=op.f("ck_compliance_reviews_state_known")
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_compliance_reviews_revision_positive")),
        sa.CheckConstraint(
            "engagement_id is not null or subject_element_id is not null "
            "or subject_name is not null or engagement_name is not null",
            name=op.f("ck_compliance_reviews_has_subject"),
        ),
        sa.CheckConstraint(
            "engagement_id is null or engagement_name is not null",
            name=op.f("ck_compliance_reviews_engagement_named"),
        ),
        _fk("engagement_id", "adm_engagements", "compliance_reviews", "SET NULL"),
        _fk("subject_element_id", "elements", "compliance_reviews", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_reviews")),
    )
    op.create_index(
        op.f("ix_compliance_reviews_engagement_id"), "compliance_reviews", ["engagement_id"]
    )
    op.create_index(
        op.f("ix_compliance_reviews_subject_element_id"),
        "compliance_reviews",
        ["subject_element_id"],
    )
    op.create_table(
        "compliance_assessments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("review_id", sa.Uuid(), nullable=False),
        sa.Column("criterion_element_id", sa.Uuid(), nullable=True),
        sa.Column("criterion_name", sa.Text(), nullable=False),
        sa.Column("criterion_type", sa.Text(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), server_default="", nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            _in("level", _LEVELS), name=op.f("ck_compliance_assessments_level_known")
        ),
        _fk("review_id", "compliance_reviews", "compliance_assessments", "CASCADE"),
        _fk("criterion_element_id", "elements", "compliance_assessments", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_assessments")),
        sa.UniqueConstraint(
            "review_id",
            "criterion_element_id",
            name=op.f("uq_compliance_assessments_review_id_criterion_element_id"),
        ),
    )
    op.create_index(
        op.f("ix_compliance_assessments_review_id"), "compliance_assessments", ["review_id"]
    )
    op.create_index(
        op.f("ix_compliance_assessments_criterion_element_id"),
        "compliance_assessments",
        ["criterion_element_id"],
    )
    op.create_table(
        "dispensations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subject_element_id", sa.Uuid(), nullable=True),
        sa.Column("subject_name", sa.Text(), nullable=False),
        sa.Column("criterion_element_id", sa.Uuid(), nullable=True),
        sa.Column("criterion_name", sa.Text(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=True),
        sa.Column("review_id", sa.Uuid(), nullable=True),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("conditions", sa.Text(), server_default="", nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("requested_by_sub", sa.Text(), nullable=False),
        sa.Column("decided_by_sub", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            _in("state", _DISPENSATION_STATES), name=op.f("ck_dispensations_state_known")
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_dispensations_revision_positive")),
        _fk("subject_element_id", "elements", "dispensations", "SET NULL"),
        _fk("criterion_element_id", "elements", "dispensations", "SET NULL"),
        _fk("engagement_id", "adm_engagements", "dispensations", "SET NULL"),
        _fk("review_id", "compliance_reviews", "dispensations", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispensations")),
    )
    for column in ("subject_element_id", "criterion_element_id", "engagement_id", "review_id"):
        op.create_index(op.f(f"ix_dispensations_{column}"), "dispensations", [column])
    op.create_index("ix_dispensations_state_expires_on", "dispensations", ["state", "expires_on"])
    # The database's word on two grants for one pair: the service supersedes, this decides.
    op.create_index(
        "uq_dispensations_in_force",
        "dispensations",
        ["subject_element_id", "criterion_element_id"],
        unique=True,
        postgresql_where=sa.text("state = 'granted'"),
    )
    op.create_table(
        "change_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=True),
        sa.Column("classification", sa.Text(), nullable=True),
        sa.Column("assessment", sa.Text(), server_default="", nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("requested_by_sub", sa.Text(), nullable=False),
        sa.Column("decided_by_sub", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), server_default="", nullable=False),
        sa.Column("resulting_engagement_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            _in("state", _CHANGE_STATES), name=op.f("ck_change_requests_state_known")
        ),
        sa.CheckConstraint(
            f"classification is null or {_in('classification', _CHANGE_CLASSES)}",
            name=op.f("ck_change_requests_classification_known"),
        ),
        sa.CheckConstraint(
            "state = 'submitted' or classification is not null",
            name=op.f("ck_change_requests_classified_once_assessed"),
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_change_requests_revision_positive")),
        _fk("engagement_id", "adm_engagements", "change_requests", "SET NULL"),
        _fk("resulting_engagement_id", "adm_engagements", "change_requests", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_requests")),
    )
    op.create_index(op.f("ix_change_requests_engagement_id"), "change_requests", ["engagement_id"])
    op.create_index(
        op.f("ix_change_requests_resulting_engagement_id"),
        "change_requests",
        ["resulting_engagement_id"],
    )
    op.create_table(
        "change_request_elements",
        sa.Column("change_request_id", sa.Uuid(), nullable=False),
        sa.Column("element_id", sa.Uuid(), nullable=False),
        _fk("change_request_id", "change_requests", "change_request_elements", "CASCADE"),
        _fk("element_id", "elements", "change_request_elements", "CASCADE"),
        sa.PrimaryKeyConstraint(
            "change_request_id", "element_id", name=op.f("pk_change_request_elements")
        ),
    )
    op.create_index(
        op.f("ix_change_request_elements_element_id"), "change_request_elements", ["element_id"]
    )


def downgrade() -> None:
    op.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    op.drop_table("change_request_elements")
    op.drop_table("change_requests")
    op.drop_table("dispensations")
    op.drop_table("compliance_assessments")
    op.drop_table("compliance_reviews")
