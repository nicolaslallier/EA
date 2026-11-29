"""The PostgreSQL implementation of `ComplianceRepository` (docs/adr/0086).

Every write on an existing review or dispensation takes its row `FOR UPDATE`, reads it under that
lock and asks the domain what to write. Granting a dispensation supersedes the one in force for
the same subject and criterion in the same transaction; two grants racing for one pair are
decided by the partial unique index `uq_dispensations_in_force`, read by its name. The events
are written in the transaction of the write they describe.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID, uuid4

from sqlalchemy import Date, and_, delete, exists, func, or_, select, update
from sqlalchemy import cast as sql_cast
from sqlalchemy.exc import IntegrityError

from ea.db.models.architecture import ElementRecord
from ea.db.models.engagement import DeliverableRecord, EngagementRecord
from ea.db.models.governance import (
    ComplianceAssessmentRecord,
    ComplianceReviewRecord,
    DispensationRecord,
)
from ea.db.unit_of_work import reading, work
from ea.domain.adm import DeliverableKind
from ea.domain.archimate import ElementType
from ea.domain.audit import events_for
from ea.domain.compliance import (
    Assessment,
    ComplianceLevel,
    ComplianceReview,
    ContractEngagement,
    ContractView,
    Dispensation,
    DispensationCover,
    DispensationFact,
    DispensationState,
    DispensationWrite,
    ReviewChange,
    ReviewRecord,
    ReviewState,
    ReviewSummary,
    ReviewWrite,
)
from ea.domain.errors import (
    DispensationNotFoundError,
    DomainError,
    ElementNotFoundError,
    EngagementNotFoundError,
    GovernanceStaleError,
    InvalidGovernanceError,
    ReviewNotFoundError,
)
from ea.repositories.architecture_store import constraint_of
from ea.repositories.audit_store import write_events

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from ea.domain.audit import AuditOf

#: What a refused write means, by the name of the constraint that refused it.
_REFUSALS: Final[dict[str, Callable[[], DomainError]]] = {
    # The row lock keeps one grant per row; two grants for one pair race on this index, and the
    # loser's view of the register is no longer the database's.
    "uq_dispensations_in_force": lambda: GovernanceStaleError(
        "another dispensation for this subject and criterion was granted meanwhile: "
        "read the register again"
    ),
    "uq_compliance_assessments_review_id_criterion_element_id": lambda: InvalidGovernanceError(
        "a review judges each criterion once"
    ),
    "fk_compliance_reviews_engagement_id_adm_engagements": lambda: EngagementNotFoundError(
        "the engagement does not exist"
    ),
    "fk_compliance_reviews_subject_element_id_elements": lambda: ElementNotFoundError(
        "the subject element does not exist"
    ),
    "fk_compliance_assessments_criterion_element_id_elements": lambda: ElementNotFoundError(
        "a criterion element does not exist"
    ),
    "fk_dispensations_subject_element_id_elements": lambda: ElementNotFoundError(
        "the subject element does not exist"
    ),
    "fk_dispensations_criterion_element_id_elements": lambda: ElementNotFoundError(
        "the criterion element does not exist"
    ),
    "fk_dispensations_engagement_id_adm_engagements": lambda: EngagementNotFoundError(
        "the engagement does not exist"
    ),
    "fk_dispensations_review_id_compliance_reviews": lambda: ReviewNotFoundError(
        "the review does not exist"
    ),
}


def _refused(error: IntegrityError) -> DomainError | None:
    make = _REFUSALS.get(constraint_of(error) or "")
    return make() if make is not None else None


async def _flushed(session: AsyncSession) -> None:
    try:
        await session.flush()
    except IntegrityError as error:
        refusal = _refused(error)
        if refusal is None:
            raise
        raise refusal from error


# --- Reviews -------------------------------------------------------------------------------


def _review(row: ComplianceReviewRecord) -> ComplianceReview:
    return ComplianceReview(
        id=row.id,
        title=row.title,
        summary=row.summary,
        state=ReviewState(row.state),
        created_at=row.created_at,
        updated_at=row.updated_at,
        created_by_sub=row.created_by_sub,
        engagement_id=row.engagement_id,
        subject_element_id=row.subject_element_id,
        subject_name=row.subject_name,
        engagement_name=row.engagement_name,
        revision=row.revision,
        submitted_by_sub=row.submitted_by_sub,
        decided_by_sub=row.decided_by_sub,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
    )


def _store_review(row: ComplianceReviewRecord, review: ComplianceReview) -> None:
    row.title = review.title
    row.summary = review.summary
    row.engagement_id = review.engagement_id
    row.subject_element_id = review.subject_element_id
    row.subject_name = review.subject_name
    row.state = review.state.value
    row.revision = review.revision
    row.submitted_by_sub = review.submitted_by_sub
    row.decided_by_sub = review.decided_by_sub
    row.decided_at = review.decided_at
    row.decision_note = review.decision_note
    row.updated_at = review.updated_at


async def _record(session: AsyncSession, row: ComplianceReviewRecord) -> ReviewRecord:
    lines = await session.scalars(
        select(ComplianceAssessmentRecord)
        .where(ComplianceAssessmentRecord.review_id == row.id)
        .order_by(ComplianceAssessmentRecord.position, ComplianceAssessmentRecord.id)
    )
    return ReviewRecord(
        _review(row),
        tuple(
            Assessment(
                criterion_element_id=line.criterion_element_id,
                criterion_name=line.criterion_name,
                criterion_type=ElementType(line.criterion_type),
                level=ComplianceLevel(line.level),
                comment=line.comment,
            )
            for line in lines
        ),
    )


async def _write_lines(session: AsyncSession, review_id: UUID, lines: Sequence[Assessment]) -> None:
    await session.execute(
        delete(ComplianceAssessmentRecord).where(ComplianceAssessmentRecord.review_id == review_id)
    )
    await session.flush()
    session.add_all(
        ComplianceAssessmentRecord(
            id=uuid4(),
            review_id=review_id,
            criterion_element_id=line.criterion_element_id,
            criterion_name=line.criterion_name,
            criterion_type=line.criterion_type.value,
            level=line.level.value,
            comment=line.comment,
            position=position,
        )
        for position, line in enumerate(lines)
    )


async def _locked_review(session: AsyncSession, review_id: UUID) -> ComplianceReviewRecord:
    row = await session.get(ComplianceReviewRecord, review_id, with_for_update=True)
    if row is None:
        msg = f"no compliance review with id {review_id}"
        raise ReviewNotFoundError(msg)
    return row


# --- Dispensations -----------------------------------------------------------------------------


def _dispensation(row: DispensationRecord) -> Dispensation:
    return Dispensation(
        id=row.id,
        subject_element_id=row.subject_element_id,
        subject_name=row.subject_name,
        criterion_element_id=row.criterion_element_id,
        criterion_name=row.criterion_name,
        justification=row.justification,
        conditions=row.conditions,
        expires_on=row.expires_on,
        state=DispensationState(row.state),
        requested_by_sub=row.requested_by_sub,
        created_at=row.created_at,
        engagement_id=row.engagement_id,
        review_id=row.review_id,
        revision=row.revision,
        decided_by_sub=row.decided_by_sub,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
    )


def _fact(row: DispensationRecord) -> DispensationFact:
    return DispensationFact.of(_dispensation(row))


_GRANTED: Final = DispensationRecord.state == DispensationState.GRANTED.value


class PostgresComplianceRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    # --- Reviews ---------------------------------------------------------------------------

    async def list_reviews(
        self,
        *,
        engagement_id: UUID | None,
        element_id: UUID | None,
        state: ReviewState | None,
        limit: int,
        offset: int,
    ) -> tuple[tuple[ReviewSummary, ...], int]:
        where: list[Any] = []
        if engagement_id is not None:
            where.append(ComplianceReviewRecord.engagement_id == engagement_id)
        if element_id is not None:
            where.append(ComplianceReviewRecord.subject_element_id == element_id)
        if state is not None:
            where.append(ComplianceReviewRecord.state == state.value)
        criteria = (
            select(func.count())
            .where(ComplianceAssessmentRecord.review_id == ComplianceReviewRecord.id)
            .correlate(ComplianceReviewRecord)
            .scalar_subquery()
        )
        async with reading(self._sessions) as session:
            total = await session.scalar(
                select(func.count()).select_from(ComplianceReviewRecord).where(*where)
            )
            rows = await session.execute(
                select(ComplianceReviewRecord, criteria)
                .where(*where)
                .order_by(ComplianceReviewRecord.updated_at.desc(), ComplianceReviewRecord.id)
                .limit(limit)
                .offset(offset)
            )
            return (
                tuple(
                    ReviewSummary(
                        id=row.id,
                        title=row.title,
                        state=ReviewState(row.state),
                        engagement_id=row.engagement_id,
                        subject_element_id=row.subject_element_id,
                        subject_name=row.subject_name,
                        engagement_name=row.engagement_name,
                        updated_at=row.updated_at,
                        criteria=int(count or 0),
                    )
                    for row, count in rows
                ),
                int(total or 0),
            )

    async def get_review(self, review_id: UUID) -> ReviewRecord | None:
        async with reading(self._sessions) as session:
            row = await session.get(ComplianceReviewRecord, review_id)
            return None if row is None else await _record(session, row)

    async def add_review(
        self, record: ReviewRecord, *, audit: AuditOf[ReviewRecord]
    ) -> ReviewRecord:
        review = record.review
        async with work(self._sessions) as session:
            row = ComplianceReviewRecord(
                id=review.id, created_at=review.created_at, created_by_sub=review.created_by_sub
            )
            _store_review(row, review)
            if review.engagement_id is not None:
                # Copied in the transaction that references it: once the engagement is deleted,
                # the `SET NULL` leaves the review named rather than without a subject (B1).
                row.engagement_name = await session.scalar(
                    select(EngagementRecord.name).where(EngagementRecord.id == review.engagement_id)
                )
                if row.engagement_name is None:
                    msg = "the engagement does not exist"
                    raise EngagementNotFoundError(msg)
            session.add(row)
            await _flushed(session)
            await _write_lines(session, review.id, record.assessments)
            await _flushed(session)
            stored = await _record(session, row)
            write_events(session, events_for(audit, stored))
        return stored

    async def change_review(
        self,
        review_id: UUID,
        decide: Callable[[ReviewRecord], ReviewChange],
        *,
        audit: AuditOf[ReviewWrite],
    ) -> ReviewRecord:
        async with work(self._sessions) as session:
            row = await _locked_review(session, review_id)
            before = await _record(session, row)
            change = decide(before)
            _store_review(row, change.review)
            if change.assessments is not None:
                await _write_lines(session, review_id, change.assessments)
            await _flushed(session)
            write_events(session, events_for(audit, ReviewWrite(before, change)))
            session.expire_all()
            return await _record(session, await _locked_review(session, review_id))

    async def delete_review(
        self,
        review_id: UUID,
        decide: Callable[[ReviewRecord], None],
        *,
        audit: AuditOf[ReviewRecord],
    ) -> bool:
        async with work(self._sessions) as session:
            row = await session.get(ComplianceReviewRecord, review_id, with_for_update=True)
            if row is None:
                return False
            before = await _record(session, row)
            decide(before)
            events = events_for(audit, before)
            await session.execute(
                delete(ComplianceReviewRecord).where(ComplianceReviewRecord.id == review_id)
            )
            write_events(session, events)
        return True

    async def review_states(self, engagement_id: UUID) -> tuple[ReviewState, ...]:
        async with reading(self._sessions) as session:
            states = await session.scalars(
                select(ComplianceReviewRecord.state).where(
                    ComplianceReviewRecord.engagement_id == engagement_id
                )
            )
            return tuple(ReviewState(state) for state in states)

    # --- Dispensations ---------------------------------------------------------------------

    async def list_dispensations(
        self,
        *,
        state: DispensationState | None,
        element_id: UUID | None,
        expired: bool | None,
        today: date,
        limit: int,
        offset: int,
        cover: DispensationCover | None = None,
    ) -> tuple[tuple[Dispensation, ...], int]:
        where: list[Any] = []
        if cover is not None:
            where.append(
                or_(
                    DispensationRecord.engagement_id == cover.engagement_id,
                    DispensationRecord.review_id.in_(cover.review_ids),
                    DispensationRecord.subject_element_id.in_(cover.subject_ids),
                )
            )
        if state is not None:
            where.append(DispensationRecord.state == state.value)
        if element_id is not None:
            where.append(
                or_(
                    DispensationRecord.subject_element_id == element_id,
                    DispensationRecord.criterion_element_id == element_id,
                )
            )
        day = sql_cast(today, Date)
        if expired is True:
            where.extend([_GRANTED, DispensationRecord.expires_on < day])
        elif expired is False:
            where.append(~and_(_GRANTED, DispensationRecord.expires_on < day))
        async with reading(self._sessions) as session:
            total = await session.scalar(
                select(func.count()).select_from(DispensationRecord).where(*where)
            )
            rows = await session.scalars(
                select(DispensationRecord)
                .where(*where)
                .order_by(DispensationRecord.expires_on, DispensationRecord.id)
                .limit(limit)
                .offset(offset)
            )
            return tuple(_dispensation(row) for row in rows), int(total or 0)

    async def get_dispensation(self, dispensation_id: UUID) -> Dispensation | None:
        async with reading(self._sessions) as session:
            row = await session.get(DispensationRecord, dispensation_id)
            return None if row is None else _dispensation(row)

    async def add_dispensation(
        self, dispensation: Dispensation, *, audit: AuditOf[Dispensation]
    ) -> Dispensation:
        async with work(self._sessions) as session:
            row = DispensationRecord(
                id=dispensation.id,
                subject_element_id=dispensation.subject_element_id,
                subject_name=dispensation.subject_name,
                criterion_element_id=dispensation.criterion_element_id,
                criterion_name=dispensation.criterion_name,
                engagement_id=dispensation.engagement_id,
                review_id=dispensation.review_id,
                justification=dispensation.justification,
                conditions=dispensation.conditions,
                expires_on=dispensation.expires_on,
                state=dispensation.state.value,
                revision=dispensation.revision,
                requested_by_sub=dispensation.requested_by_sub,
                decision_note=dispensation.decision_note,
                created_at=dispensation.created_at,
            )
            session.add(row)
            await _flushed(session)
            stored = _dispensation(row)
            write_events(session, events_for(audit, stored))
        return stored

    async def decide_dispensation(
        self,
        dispensation_id: UUID,
        decide: Callable[[Dispensation], Dispensation],
        *,
        audit: AuditOf[DispensationWrite],
    ) -> Dispensation:
        async with work(self._sessions) as session:
            row = await session.get(DispensationRecord, dispensation_id, with_for_update=True)
            if row is None:
                msg = f"no dispensation with id {dispensation_id}"
                raise DispensationNotFoundError(msg)
            before = _dispensation(row)
            after = decide(before)
            superseded: tuple[Dispensation, ...] = ()
            if (
                after.state is DispensationState.GRANTED
                and after.subject_element_id is not None
                and after.criterion_element_id is not None
            ):
                # The one in force for the pair goes first: the index allows one at a time. Both
                # sides are named — a `NULL` here would read `IS NULL` and match other pairs (M1).
                others = await session.scalars(
                    select(DispensationRecord)
                    .where(
                        _GRANTED,
                        DispensationRecord.id != dispensation_id,
                        DispensationRecord.subject_element_id == after.subject_element_id,
                        DispensationRecord.criterion_element_id == after.criterion_element_id,
                    )
                    .with_for_update()
                )
                superseded = tuple(_dispensation(other) for other in others)
                if superseded:
                    await session.execute(
                        update(DispensationRecord)
                        .where(DispensationRecord.id.in_([d.id for d in superseded]))
                        .values(
                            state=DispensationState.SUPERSEDED.value,
                            revision=DispensationRecord.revision + 1,
                        )
                    )
            row.state = after.state.value
            row.expires_on = after.expires_on
            row.revision = after.revision
            row.decided_by_sub = after.decided_by_sub
            row.decided_at = after.decided_at
            row.decision_note = after.decision_note
            await _flushed(session)
            write_events(session, events_for(audit, DispensationWrite(before, after, superseded)))
            return _dispensation(row)

    async def granted_for_subjects(
        self, element_ids: Sequence[UUID], limit: int
    ) -> tuple[DispensationFact, ...]:
        if not element_ids:
            return ()
        async with reading(self._sessions) as session:
            rows = await session.scalars(
                select(DispensationRecord)
                .where(_GRANTED, DispensationRecord.subject_element_id.in_(list(element_ids)))
                .order_by(DispensationRecord.expires_on, DispensationRecord.id)
                .limit(limit)
            )
            return tuple(_fact(row) for row in rows)

    async def granted_for_review(self, record: ReviewRecord) -> tuple[DispensationFact, ...]:
        review = record.review
        criteria = [a.criterion_element_id for a in record.assessments if a.criterion_element_id]
        if not criteria:
            return ()
        # A review of an element: that element's dispensations. A review of an engagement
        # alone: only those that name this review — citing the engagement is not enough (C17).
        owner = (
            DispensationRecord.subject_element_id == review.subject_element_id
            if review.subject_element_id is not None
            else DispensationRecord.review_id == review.id
        )
        async with reading(self._sessions) as session:
            rows = await session.scalars(
                select(DispensationRecord).where(
                    _GRANTED, owner, DispensationRecord.criterion_element_id.in_(criteria)
                )
            )
            return tuple(_fact(row) for row in rows)

    # --- Contracts -------------------------------------------------------------------------

    async def contracts(
        self, *, engagement_id: UUID | None, limit: int, offset: int
    ) -> tuple[tuple[ContractView, ...], int]:
        is_contract = DeliverableRecord.kind == DeliverableKind.ARCHITECTURE_CONTRACT.value
        where: list[Any] = [ElementRecord.element_type == ElementType.CONTRACT.value]
        if engagement_id is not None:
            where.append(
                exists().where(
                    is_contract,
                    DeliverableRecord.element_id == ElementRecord.id,
                    DeliverableRecord.engagement_id == engagement_id,
                )
            )
        async with reading(self._sessions) as session:
            total = await session.scalar(
                select(func.count()).select_from(ElementRecord).where(*where)
            )
            rows = list(
                await session.scalars(
                    select(ElementRecord)
                    .where(*where)
                    .order_by(ElementRecord.name, ElementRecord.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            bound: dict[UUID, list[ContractEngagement]] = {}
            for element_id, engagement, name in await session.execute(
                select(DeliverableRecord.element_id, EngagementRecord.id, EngagementRecord.name)
                .join(EngagementRecord, EngagementRecord.id == DeliverableRecord.engagement_id)
                .where(is_contract, DeliverableRecord.element_id.in_([r.id for r in rows]))
                .order_by(EngagementRecord.name)
            ):
                if element_id is not None:
                    bound.setdefault(element_id, []).append(ContractEngagement(engagement, name))
            return (
                tuple(
                    ContractView(
                        element_id=row.id,
                        name=row.name,
                        approval=row.approval_state,
                        locked=row.locked,
                        valid_from=row.properties.get("valid_from"),
                        valid_until=row.properties.get("valid_until"),
                        engagements=tuple(bound.get(row.id, ())),
                    )
                    for row in rows
                ),
                int(total or 0),
            )
