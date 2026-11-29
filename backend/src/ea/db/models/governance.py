"""Compliance governance: reviews, their lines, dispensations, change requests (migration 0025).

See docs/adr/0086 and 0087. Every foreign key to `elements` is `SET NULL` with the name copied
beside it, so a register outlives what it judged, like the audit trail; only the elements a
change request *touches* cascade, since that row is a link and not a judgement. No freeze
trigger: governing a published subtree must still be possible after it is published.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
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
from ea.domain.change_requests import MAX_CHANGE_TITLE, ChangeClass, ChangeRequestState
from ea.domain.compliance import (
    MAX_REVIEW_TITLE,
    ComplianceLevel,
    DispensationState,
    ReviewState,
)


def _in(column: str, values: type[StrEnum]) -> str:
    return f"{column} in ({', '.join(repr(v.value) for v in values)})"


class ComplianceReviewRecord(Base):
    __tablename__ = "compliance_reviews"
    __table_args__ = (
        CheckConstraint(_in("state", ReviewState), name="state_known"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint(
            "engagement_id is not null or subject_element_id is not null "
            "or subject_name is not null or engagement_name is not null",
            name="has_subject",
        ),
        # The name is copied with the reference, so deleting the engagement leaves it named.
        CheckConstraint(
            "engagement_id is null or engagement_name is not null", name="engagement_named"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    title: Mapped[str] = mapped_column(String(MAX_REVIEW_TITLE), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    engagement_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("adm_engagements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subject_element_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subject_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    engagement_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by_sub: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_by_sub: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by_sub: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ComplianceAssessmentRecord(Base):
    __tablename__ = "compliance_assessments"
    __table_args__ = (
        CheckConstraint(_in("level", ComplianceLevel), name="level_known"),
        UniqueConstraint("review_id", "criterion_element_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    review_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("compliance_reviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    criterion_element_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    criterion_name: Mapped[str] = mapped_column(Text, nullable=False)
    criterion_type: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[str] = mapped_column(Text, nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class DispensationRecord(Base):
    __tablename__ = "dispensations"
    __table_args__ = (
        CheckConstraint(_in("state", DispensationState), name="state_known"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        # Static DDL text: one dispensation in force per (subject, criterion) — E7.
        Index(
            "uq_dispensations_in_force",
            "subject_element_id",
            "criterion_element_id",
            unique=True,
            postgresql_where=text("state = 'granted'"),
        ),
        Index("ix_dispensations_state_expires_on", "state", "expires_on"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    subject_element_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subject_name: Mapped[str] = mapped_column(Text, nullable=False)
    criterion_element_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    criterion_name: Mapped[str] = mapped_column(Text, nullable=False)
    engagement_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("adm_engagements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    review_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("compliance_reviews.id", ondelete="SET NULL"), nullable=True, index=True
    )
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    conditions: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    expires_on: Mapped[date] = mapped_column(Date, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    requested_by_sub: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by_sub: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ChangeRequestRecord(Base):
    __tablename__ = "change_requests"
    __table_args__ = (
        CheckConstraint(_in("state", ChangeRequestState), name="state_known"),
        CheckConstraint(
            f"classification is null or {_in('classification', ChangeClass)}",
            name="classification_known",
        ),
        CheckConstraint(
            "state = 'submitted' or classification is not null", name="classified_once_assessed"
        ),
        CheckConstraint("revision >= 1", name="revision_positive"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    title: Mapped[str] = mapped_column(String(MAX_CHANGE_TITLE), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    engagement_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("adm_engagements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    classification: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessment: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    state: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    requested_by_sub: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by_sub: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    resulting_engagement_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("adm_engagements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ChangeRequestElementRecord(Base):
    __tablename__ = "change_request_elements"

    change_request_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("change_requests.id", ondelete="CASCADE"), primary_key=True
    )
    element_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("elements.id", ondelete="CASCADE"), primary_key=True, index=True
    )
