"""The PostgreSQL implementation of `EngagementRepository` (docs/adr/0083).

Every write on an existing engagement takes its row `FOR UPDATE`, reads the whole state under
that lock and asks the domain what to write: two architects advancing the same board are
serialised by the lock, and the partial unique index on the runs in progress is the database's
own word should anything get past it. The events are written in the same transaction.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from ea.db.models.architecture import ElementRecord
from ea.db.models.engagement import (
    DeliverableRecord,
    EngagementMemberRecord,
    EngagementRecord,
    PhaseRunRecord,
)
from ea.db.unit_of_work import reading, work
from ea.domain.adm import (
    Deliverable,
    DeliverableKind,
    Engagement,
    EngagementChange,
    EngagementState,
    EngagementStatus,
    EngagementSummary,
    EngagementWrite,
    Member,
    MemberRole,
    Phase,
    PhaseRun,
    RunState,
    in_progress,
)
from ea.domain.approval import ApprovalState
from ea.domain.archimate import ElementType
from ea.domain.audit import events_for
from ea.domain.errors import (
    DomainError,
    DuplicateEngagementError,
    ElementNotFoundError,
    EngagementNotFoundError,
    EngagementStaleError,
    PackageNotFoundError,
)
from ea.repositories.architecture_store import constraint_of
from ea.repositories.audit_store import write_events

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from ea.domain.audit import AuditOf

#: What a refused write means, by the name of the constraint that refused it.
_REFUSALS: Final[dict[str, Callable[[], DomainError]]] = {
    "uq_adm_engagements_name": lambda: DuplicateEngagementError(
        "an engagement already has that name"
    ),
    "uq_adm_deliverables_engagement_id_kind_element_id": lambda: DuplicateEngagementError(
        "this element already evidences that deliverable"
    ),
    "uq_adm_deliverables_one_waiver": lambda: DuplicateEngagementError(
        "that deliverable is already waived"
    ),
    # The row lock keeps the domain's prediction right; a run these indexes still refuse was
    # written past it, and the board the caller read is no longer the one in the database.
    "uq_adm_phase_runs_one_in_progress": lambda: EngagementStaleError(
        "that phase was moved meanwhile: read the engagement again"
    ),
    "uq_adm_phase_runs_engagement_id_phase_iteration": lambda: EngagementStaleError(
        "that iteration was written meanwhile: read the engagement again"
    ),
    "fk_adm_engagements_scope_package_id_packages": lambda: PackageNotFoundError(
        "the scope package does not exist"
    ),
    "fk_adm_engagements_work_package_id_elements": lambda: ElementNotFoundError(
        "the work package does not exist"
    ),
    "fk_adm_deliverables_element_id_elements": lambda: ElementNotFoundError(
        "the deliverable's element does not exist"
    ),
    "fk_adm_engagement_elements_element_id_elements": lambda: ElementNotFoundError(
        "a member of the engagement does not exist"
    ),
}


def _refused(error: IntegrityError) -> DomainError | None:
    make = _REFUSALS.get(constraint_of(error) or "")
    return make() if make is not None else None


def _engagement(row: EngagementRecord) -> Engagement:
    return Engagement(
        id=row.id,
        name=row.name,
        description=row.description,
        status=EngagementStatus(row.status),
        scope_package_id=row.scope_package_id,
        work_package_id=row.work_package_id,
        revision=row.revision,
        created_at=row.created_at,
        updated_at=row.updated_at,
        created_by_sub=row.created_by_sub,
        closed_at=row.closed_at,
    )


def _run(row: PhaseRunRecord) -> PhaseRun:
    return PhaseRun(
        id=row.id,
        phase=Phase(row.phase),
        iteration=row.iteration,
        state=RunState(row.state),
        started_at=row.started_at,
        ended_at=row.ended_at,
        note=row.note,
        by_sub=row.by_sub,
    )


def _store(row: EngagementRecord, engagement: Engagement) -> None:
    row.name = engagement.name
    row.description = engagement.description
    row.status = engagement.status.value
    row.scope_package_id = engagement.scope_package_id
    row.work_package_id = engagement.work_package_id
    row.revision = engagement.revision
    row.updated_at = engagement.updated_at
    row.closed_at = engagement.closed_at


def _new_row(engagement: Engagement) -> EngagementRecord:
    row = EngagementRecord(
        id=engagement.id,
        created_at=engagement.created_at,
        created_by_sub=engagement.created_by_sub,
    )
    _store(row, engagement)
    return row


async def _state(session: AsyncSession, row: EngagementRecord) -> EngagementState:
    runs = await session.scalars(
        select(PhaseRunRecord)
        .where(PhaseRunRecord.engagement_id == row.id)
        .order_by(PhaseRunRecord.phase, PhaseRunRecord.iteration)
    )
    deliverables = await session.execute(
        select(
            DeliverableRecord,
            ElementRecord.name,
            ElementRecord.element_type,
            ElementRecord.approval_state,
        )
        .outerjoin(ElementRecord, ElementRecord.id == DeliverableRecord.element_id)
        .where(DeliverableRecord.engagement_id == row.id)
        .order_by(DeliverableRecord.created_at, DeliverableRecord.id)
    )
    members = await session.execute(
        select(EngagementMemberRecord.role, EngagementMemberRecord.element_id, ElementRecord.name)
        .join(ElementRecord, ElementRecord.id == EngagementMemberRecord.element_id)
        .where(EngagementMemberRecord.engagement_id == row.id)
        .order_by(EngagementMemberRecord.role, ElementRecord.name, ElementRecord.id)
    )
    return EngagementState(
        engagement=_engagement(row),
        runs=tuple(_run(run) for run in runs),
        deliverables=tuple(
            Deliverable(
                id=found.id,
                kind=DeliverableKind(found.kind),
                element_id=found.element_id,
                waived_reason=found.waived_reason,
                created_at=found.created_at,
                by_sub=found.by_sub,
                element_name=name,
                element_type=ElementType(element_type) if element_type else None,
                approval=ApprovalState(approval) if approval else None,
            )
            for found, name, element_type, approval in deliverables
        ),
        members=tuple(
            Member(MemberRole(role), element_id, name) for role, element_id, name in members
        ),
    )


async def _apply(session: AsyncSession, row: EngagementRecord, change: EngagementChange) -> None:
    _store(row, change.engagement)
    for ended in change.runs_ended:
        run = await session.get(PhaseRunRecord, ended.id)
        if run is None or run.engagement_id != row.id:  # pragma: no cover - read under lock
            msg = f"no run {ended.id} on this engagement"
            raise EngagementNotFoundError(msg)
        run.state, run.ended_at, run.note = ended.state.value, ended.ended_at, ended.note
    # Ended runs are flushed before new ones are added: an index allows one in progress.
    await session.flush()
    session.add_all(
        PhaseRunRecord(
            id=run.id,
            engagement_id=row.id,
            phase=run.phase.value,
            iteration=run.iteration,
            state=run.state.value,
            started_at=run.started_at,
            ended_at=run.ended_at,
            note=run.note,
            by_sub=run.by_sub,
        )
        for run in change.runs_added
    )
    if change.deliverables_removed:
        await session.execute(
            delete(DeliverableRecord).where(
                DeliverableRecord.engagement_id == row.id,
                DeliverableRecord.id.in_(change.deliverables_removed),
            )
        )
    session.add_all(
        DeliverableRecord(
            id=added.id,
            engagement_id=row.id,
            kind=added.kind.value,
            element_id=added.element_id,
            waived_reason=added.waived_reason,
            created_at=added.created_at,
            by_sub=added.by_sub,
        )
        for added in change.deliverables_added
    )
    for role, element_ids in change.members.items():
        await session.execute(
            delete(EngagementMemberRecord).where(
                EngagementMemberRecord.engagement_id == row.id,
                EngagementMemberRecord.role == role.value,
            )
        )
        session.add_all(
            EngagementMemberRecord(engagement_id=row.id, element_id=element_id, role=role.value)
            for element_id in element_ids
        )
    await session.flush()


async def _locked(session: AsyncSession, engagement_id: UUID) -> EngagementRecord:
    row = await session.get(EngagementRecord, engagement_id, with_for_update=True)
    if row is None:
        msg = f"no engagement with id {engagement_id}"
        raise EngagementNotFoundError(msg)
    return row


class PostgresEngagementRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def list_page(
        self, *, status: EngagementStatus | None, limit: int, offset: int
    ) -> tuple[tuple[EngagementSummary, ...], int]:
        where = [] if status is None else [EngagementRecord.status == status.value]
        async with reading(self._sessions) as session:
            total = await session.scalar(
                select(func.count()).select_from(EngagementRecord).where(*where)
            )
            rows = list(
                await session.scalars(
                    select(EngagementRecord)
                    .where(*where)
                    .order_by(EngagementRecord.updated_at.desc(), EngagementRecord.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            runs = await session.scalars(
                select(PhaseRunRecord).where(
                    PhaseRunRecord.engagement_id.in_([row.id for row in rows]),
                    PhaseRunRecord.state == RunState.IN_PROGRESS.value,
                )
            )
            busy: dict[UUID, list[PhaseRun]] = {}
            for run in runs:
                busy.setdefault(run.engagement_id, []).append(_run(run))
            return (
                tuple(
                    EngagementSummary(
                        id=row.id,
                        name=row.name,
                        status=EngagementStatus(row.status),
                        scope_package_id=row.scope_package_id,
                        updated_at=row.updated_at,
                        in_progress=in_progress(busy.get(row.id, [])),
                    )
                    for row in rows
                ),
                int(total or 0),
            )

    async def get(self, engagement_id: UUID) -> EngagementState | None:
        async with reading(self._sessions) as session:
            row = await session.get(EngagementRecord, engagement_id)
            return None if row is None else await _state(session, row)

    async def add(
        self, engagement: Engagement, *, audit: AuditOf[EngagementState]
    ) -> EngagementState:
        async with work(self._sessions) as session:
            row = _new_row(engagement)
            session.add(row)
            try:
                await session.flush()
            except IntegrityError as error:
                refusal = _refused(error)
                if refusal is None:
                    raise
                raise refusal from error
            state = await _state(session, row)
            write_events(session, events_for(audit, state))
        return state

    async def change(
        self,
        engagement_id: UUID,
        decide: Callable[[EngagementState], EngagementChange],
        *,
        audit: AuditOf[EngagementWrite],
    ) -> EngagementState:
        async with work(self._sessions) as session:
            row = await _locked(session, engagement_id)
            before = await _state(session, row)
            change = decide(before)
            try:
                await _apply(session, row, change)
            except IntegrityError as error:
                refusal = _refused(error)
                if refusal is None:
                    raise
                raise refusal from error
            write_events(session, events_for(audit, EngagementWrite(before, change)))
            session.expire_all()
            return await _state(session, await _locked(session, engagement_id))

    async def delete(
        self,
        engagement_id: UUID,
        decide: Callable[[EngagementState], None],
        *,
        audit: AuditOf[EngagementState],
    ) -> bool:
        async with work(self._sessions) as session:
            row = await session.get(EngagementRecord, engagement_id, with_for_update=True)
            if row is None:
                return False
            before = await _state(session, row)
            decide(before)
            events = events_for(audit, before)
            await session.execute(
                delete(EngagementRecord).where(EngagementRecord.id == engagement_id)
            )
            write_events(session, events)
        return True
