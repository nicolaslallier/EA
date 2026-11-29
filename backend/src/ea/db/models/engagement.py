"""The ADM engagements and what is dated about them (docs/adr/0083, migration 0024).

Four tables of facts: the engagement, each run of a phase, each element named as a stakeholder or
a principle, each deliverable linked or waived. The rules — which phases exist, what each
expects, which transition is allowed — are `domain/adm.py`'s; the CHECKs below only keep a
value the code does not know out of the table. No freeze trigger: an engagement governs a
subtree, it is not part of one.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ea.db.base import Base
from ea.domain.adm import (
    MAX_ENGAGEMENT_NAME,
    DeliverableKind,
    EngagementStatus,
    MemberRole,
    Phase,
    RunState,
)


def _in(
    column: str, values: type[EngagementStatus | Phase | RunState | MemberRole | DeliverableKind]
) -> str:
    return f"{column} in ({', '.join(repr(v.value) for v in values)})"


class EngagementRecord(Base):
    __tablename__ = "adm_engagements"
    __table_args__ = (
        CheckConstraint(_in("status", EngagementStatus), name="status_known"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint("(status = 'closed') = (closed_at is not null)", name="closed_when_closed"),
        UniqueConstraint("name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(String(MAX_ENGAGEMENT_NAME), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    status: Mapped[str] = mapped_column(Text, nullable=False)
    scope_package_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("packages.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    work_package_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_sub: Mapped[str] = mapped_column(Text, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PhaseRunRecord(Base):
    __tablename__ = "adm_phase_runs"
    __table_args__ = (
        CheckConstraint(_in("phase", Phase), name="phase_known"),
        CheckConstraint(_in("state", RunState), name="state_known"),
        CheckConstraint("iteration >= 1", name="iteration_positive"),
        CheckConstraint(
            "(state = 'in_progress') = (ended_at is null)", name="ended_unless_in_progress"
        ),
        UniqueConstraint("engagement_id", "phase", "iteration"),
        # Static DDL text: at most one run of a phase in progress per engagement.
        Index(
            "uq_adm_phase_runs_one_in_progress",
            "engagement_id",
            "phase",
            unique=True,
            postgresql_where=text("state = 'in_progress'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    engagement_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("adm_engagements.id", ondelete="CASCADE"), nullable=False
    )
    phase: Mapped[str] = mapped_column(Text, nullable=False)
    iteration: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    by_sub: Mapped[str] = mapped_column(Text, nullable=False)


class EngagementMemberRecord(Base):
    __tablename__ = "adm_engagement_elements"
    __table_args__ = (CheckConstraint(_in("role", MemberRole), name="role_known"),)

    engagement_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("adm_engagements.id", ondelete="CASCADE"), primary_key=True
    )
    element_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str] = mapped_column(Text, primary_key=True)


class DeliverableRecord(Base):
    __tablename__ = "adm_deliverables"
    __table_args__ = (
        CheckConstraint(_in("kind", DeliverableKind), name="kind_known"),
        CheckConstraint("(element_id is null) <> (waived_reason is null)", name="one_of"),
        UniqueConstraint("engagement_id", "kind", "element_id"),
        # Static DDL text: one waiver per kind and engagement.
        Index(
            "uq_adm_deliverables_one_waiver",
            "engagement_id",
            "kind",
            unique=True,
            postgresql_where=text("element_id IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    engagement_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("adm_engagements.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    element_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="CASCADE"), nullable=True, index=True
    )
    waived_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    by_sub: Mapped[str] = mapped_column(Text, nullable=False)
