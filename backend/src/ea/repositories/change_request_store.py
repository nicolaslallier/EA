"""The PostgreSQL implementation of `ChangeRequestRepository` (docs/adr/0087).

A change request and the elements it touches. Every write on an existing request takes its row
`FOR UPDATE` and asks the domain what to write; the events go in the same transaction.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ea.db.models.architecture import ElementRecord
from ea.db.models.governance import ChangeRequestElementRecord, ChangeRequestRecord
from ea.db.unit_of_work import reading, work
from ea.domain.audit import events_for
from ea.domain.change_requests import (
    ChangeClass,
    ChangeRequest,
    ChangeRequestState,
    ChangeRequestWrite,
    TouchedElement,
)
from ea.domain.errors import (
    ChangeRequestNotFoundError,
    DomainError,
    ElementNotFoundError,
    EngagementNotFoundError,
)
from ea.repositories.architecture_store import constraint_of
from ea.repositories.audit_store import write_events

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from ea.domain.audit import AuditOf

_REFUSALS: Final[dict[str, Callable[[], DomainError]]] = {
    "fk_change_requests_engagement_id_adm_engagements": lambda: EngagementNotFoundError(
        "the engagement does not exist"
    ),
    "fk_change_requests_resulting_engagement_id_adm_engagements": lambda: EngagementNotFoundError(
        "the resulting engagement does not exist"
    ),
    "fk_change_request_elements_element_id_elements": lambda: ElementNotFoundError(
        "an element the request touches does not exist"
    ),
}


async def _flushed(session: AsyncSession) -> None:
    try:
        await session.flush()
    except IntegrityError as error:
        make = _REFUSALS.get(constraint_of(error) or "")
        if make is None:
            raise
        raise make() from error


def _request(row: ChangeRequestRecord, elements: Sequence[TouchedElement]) -> ChangeRequest:
    return ChangeRequest(
        id=row.id,
        title=row.title,
        description=row.description,
        state=ChangeRequestState(row.state),
        requested_by_sub=row.requested_by_sub,
        created_at=row.created_at,
        updated_at=row.updated_at,
        engagement_id=row.engagement_id,
        classification=ChangeClass(row.classification) if row.classification else None,
        assessment=row.assessment,
        revision=row.revision,
        decided_by_sub=row.decided_by_sub,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
        resulting_engagement_id=row.resulting_engagement_id,
        elements=tuple(elements),
    )


def _store(row: ChangeRequestRecord, request: ChangeRequest) -> None:
    row.title = request.title
    row.description = request.description
    row.engagement_id = request.engagement_id
    row.classification = request.classification.value if request.classification else None
    row.assessment = request.assessment
    row.state = request.state.value
    row.revision = request.revision
    row.decided_by_sub = request.decided_by_sub
    row.decided_at = request.decided_at
    row.decision_note = request.decision_note
    row.resulting_engagement_id = request.resulting_engagement_id
    row.updated_at = request.updated_at


async def _touched(
    session: AsyncSession, request_ids: Sequence[UUID]
) -> dict[UUID, list[TouchedElement]]:
    found: dict[UUID, list[TouchedElement]] = {}
    if not request_ids:
        return found
    for request_id, element_id, name in await session.execute(
        select(
            ChangeRequestElementRecord.change_request_id,
            ChangeRequestElementRecord.element_id,
            ElementRecord.name,
        )
        .join(ElementRecord, ElementRecord.id == ChangeRequestElementRecord.element_id)
        .where(ChangeRequestElementRecord.change_request_id.in_(list(request_ids)))
        .order_by(ElementRecord.name, ElementRecord.id)
    ):
        found.setdefault(request_id, []).append(TouchedElement(element_id, name))
    return found


async def _read(session: AsyncSession, row: ChangeRequestRecord) -> ChangeRequest:
    return _request(row, (await _touched(session, [row.id])).get(row.id, []))


class PostgresChangeRequestRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def list_page(
        self,
        *,
        state: ChangeRequestState | None,
        engagement_id: UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[tuple[ChangeRequest, ...], int]:
        where: list[Any] = []
        if state is not None:
            where.append(ChangeRequestRecord.state == state.value)
        if engagement_id is not None:
            where.append(ChangeRequestRecord.engagement_id == engagement_id)
        async with reading(self._sessions) as session:
            total = await session.scalar(
                select(func.count()).select_from(ChangeRequestRecord).where(*where)
            )
            rows = list(
                await session.scalars(
                    select(ChangeRequestRecord)
                    .where(*where)
                    .order_by(ChangeRequestRecord.updated_at.desc(), ChangeRequestRecord.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            touched = await _touched(session, [row.id for row in rows])
            return (
                tuple(_request(row, touched.get(row.id, [])) for row in rows),
                int(total or 0),
            )

    async def get(self, request_id: UUID) -> ChangeRequest | None:
        async with reading(self._sessions) as session:
            row = await session.get(ChangeRequestRecord, request_id)
            return None if row is None else await _read(session, row)

    async def add(self, request: ChangeRequest, *, audit: AuditOf[ChangeRequest]) -> ChangeRequest:
        async with work(self._sessions) as session:
            row = ChangeRequestRecord(
                id=request.id,
                requested_by_sub=request.requested_by_sub,
                created_at=request.created_at,
            )
            _store(row, request)
            session.add(row)
            await _flushed(session)
            session.add_all(
                ChangeRequestElementRecord(change_request_id=request.id, element_id=e.element_id)
                for e in request.elements
            )
            await _flushed(session)
            stored = await _read(session, row)
            write_events(session, events_for(audit, stored))
        return stored

    async def change(
        self,
        request_id: UUID,
        decide: Callable[[ChangeRequest], ChangeRequest],
        *,
        audit: AuditOf[ChangeRequestWrite],
    ) -> ChangeRequest:
        async with work(self._sessions) as session:
            row = await session.get(ChangeRequestRecord, request_id, with_for_update=True)
            if row is None:
                msg = f"no change request with id {request_id}"
                raise ChangeRequestNotFoundError(msg)
            before = await _read(session, row)
            after = decide(before)
            _store(row, after)
            await _flushed(session)
            write_events(session, events_for(audit, ChangeRequestWrite(before, after)))
            return await _read(session, row)

    async def states(self, engagement_id: UUID) -> tuple[ChangeRequestState, ...]:
        async with reading(self._sessions) as session:
            states = await session.scalars(
                select(ChangeRequestRecord.state).where(
                    ChangeRequestRecord.engagement_id == engagement_id
                )
            )
            return tuple(ChangeRequestState(state) for state in states)
