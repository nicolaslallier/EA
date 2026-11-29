"""les engagements ADM : projet, passages de phase, livrables et membres (docs/adr/0083)

Revision ID: 0024
Revises: 0023
Date: 2026-11-29

Quatre tables neuves et rien d'autre : `adm_engagements`, `adm_phase_runs`,
`adm_engagement_elements` et `adm_deliverables`. Aucune ligne existante n'est lue, réécrite
ni convertie, donc la révision ne peut pas échouer sur des données déjà là (elle tourne au
démarrage du conteneur). Les listes des `CHECK` sont écrites en littéral : une migration
n'importe jamais le code qu'elle fige, et `tests/unit/test_adm_migration_lists.py` les tient
égales au domaine. Aucun trigger de gel : un engagement gouverne un sous-arbre, il n'en fait
pas partie (docs/adr/0083, D13). `lock_timeout` borne l'attente des verrous que prennent les
clés étrangères sur `packages` et `elements`.

`downgrade` supprime les quatre tables : les engagements, leurs passages de phase et leurs
rattachements sont perdus ; aucun élément ni package n'est touché.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LOCK_TIMEOUT = "10s"

_STATUSES = ("draft", "active", "closed", "cancelled")
_PHASES = (
    "preliminary",
    "a",
    "b",
    "c",
    "d",
    "e",
    "f",
    "g",
    "h",
    "requirements_management",
)
_RUN_STATES = ("in_progress", "completed", "skipped")
_ROLES = ("stakeholder", "principle")
_KINDS = (
    "architecture_vision",
    "statement_of_architecture_work",
    "architecture_definition_document",
    "architecture_requirements_specification",
    "architecture_roadmap",
    "implementation_migration_plan",
    "architecture_contract",
    "compliance_assessment",
    "change_request",
)


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} in ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    op.create_table(
        "adm_engagements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("scope_package_id", sa.Uuid(), nullable=False),
        sa.Column("work_package_id", sa.Uuid(), nullable=True),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_sub", sa.Text(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in("status", _STATUSES), name=op.f("ck_adm_engagements_status_known")),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_adm_engagements_revision_positive")),
        sa.CheckConstraint(
            "(status = 'closed') = (closed_at is not null)",
            name=op.f("ck_adm_engagements_closed_when_closed"),
        ),
        sa.ForeignKeyConstraint(
            ["scope_package_id"],
            ["packages.id"],
            name=op.f("fk_adm_engagements_scope_package_id_packages"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["work_package_id"],
            ["elements.id"],
            name=op.f("fk_adm_engagements_work_package_id_elements"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_adm_engagements")),
        sa.UniqueConstraint("name", name=op.f("uq_adm_engagements_name")),
    )
    op.create_index(
        op.f("ix_adm_engagements_scope_package_id"), "adm_engagements", ["scope_package_id"]
    )
    op.create_index(
        op.f("ix_adm_engagements_work_package_id"), "adm_engagements", ["work_package_id"]
    )
    op.create_table(
        "adm_phase_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("phase", sa.Text(), nullable=False),
        sa.Column("iteration", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("by_sub", sa.Text(), nullable=False),
        sa.CheckConstraint(_in("phase", _PHASES), name=op.f("ck_adm_phase_runs_phase_known")),
        sa.CheckConstraint(_in("state", _RUN_STATES), name=op.f("ck_adm_phase_runs_state_known")),
        sa.CheckConstraint("iteration >= 1", name=op.f("ck_adm_phase_runs_iteration_positive")),
        sa.CheckConstraint(
            "(state = 'in_progress') = (ended_at is null)",
            name=op.f("ck_adm_phase_runs_ended_unless_in_progress"),
        ),
        sa.ForeignKeyConstraint(
            ["engagement_id"],
            ["adm_engagements.id"],
            name=op.f("fk_adm_phase_runs_engagement_id_adm_engagements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_adm_phase_runs")),
        sa.UniqueConstraint(
            "engagement_id",
            "phase",
            "iteration",
            name=op.f("uq_adm_phase_runs_engagement_id_phase_iteration"),
        ),
    )
    # The database's word on two starts of one phase: the domain only predicts it.
    op.create_index(
        "uq_adm_phase_runs_one_in_progress",
        "adm_phase_runs",
        ["engagement_id", "phase"],
        unique=True,
        postgresql_where=sa.text("state = 'in_progress'"),
    )
    op.create_table(
        "adm_engagement_elements",
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("element_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.CheckConstraint(_in("role", _ROLES), name=op.f("ck_adm_engagement_elements_role_known")),
        sa.ForeignKeyConstraint(
            ["engagement_id"],
            ["adm_engagements.id"],
            name=op.f("fk_adm_engagement_elements_engagement_id_adm_engagements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["element_id"],
            ["elements.id"],
            name=op.f("fk_adm_engagement_elements_element_id_elements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "engagement_id", "element_id", "role", name=op.f("pk_adm_engagement_elements")
        ),
    )
    op.create_index(
        op.f("ix_adm_engagement_elements_element_id"), "adm_engagement_elements", ["element_id"]
    )
    op.create_table(
        "adm_deliverables",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("element_id", sa.Uuid(), nullable=True),
        sa.Column("waived_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("by_sub", sa.Text(), nullable=False),
        sa.CheckConstraint(_in("kind", _KINDS), name=op.f("ck_adm_deliverables_kind_known")),
        sa.CheckConstraint(
            "(element_id is null) <> (waived_reason is null)",
            name=op.f("ck_adm_deliverables_one_of"),
        ),
        sa.ForeignKeyConstraint(
            ["engagement_id"],
            ["adm_engagements.id"],
            name=op.f("fk_adm_deliverables_engagement_id_adm_engagements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["element_id"],
            ["elements.id"],
            name=op.f("fk_adm_deliverables_element_id_elements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_adm_deliverables")),
        sa.UniqueConstraint(
            "engagement_id",
            "kind",
            "element_id",
            name=op.f("uq_adm_deliverables_engagement_id_kind_element_id"),
        ),
    )
    op.create_index(
        op.f("ix_adm_deliverables_engagement_id"), "adm_deliverables", ["engagement_id"]
    )
    op.create_index(op.f("ix_adm_deliverables_element_id"), "adm_deliverables", ["element_id"])
    op.create_index(
        "uq_adm_deliverables_one_waiver",
        "adm_deliverables",
        ["engagement_id", "kind"],
        unique=True,
        postgresql_where=sa.text("element_id IS NULL"),
    )


def downgrade() -> None:
    op.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    op.drop_table("adm_deliverables")
    op.drop_table("adm_engagement_elements")
    op.drop_table("adm_phase_runs")
    op.drop_table("adm_engagements")
