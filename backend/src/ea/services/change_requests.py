"""Use cases over the phase H change requests (docs/adr/0087).

Submitting, assessing and closing are an editor's; approving and rejecting are decisions —
`ea-approver`'s (`decide`), never one's own request, never offered to an agent. Approving a
re-architecting creates no engagement: an editor opens one and closes the request with it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from ea.domain.audit import AuditAction, listed
from ea.domain.change_requests import (
    MAX_CHANGE_ELEMENTS,
    ChangeClass,
    ChangeRequest,
    ChangeRequestAction,
    ChangeRequestState,
    ChangeRequestWrite,
    allowed_change_actions,
    change_needs_approver,
    check_change_revision,
    plan_change_assessment,
    plan_change_close,
    plan_change_decision,
    requests_as_deliverable,
)
from ea.domain.compliance import MAX_GOVERNANCE_PAGE
from ea.domain.errors import ChangeRequestNotFoundError, InvalidGovernanceError
from ea.services.audit import AuditTrail
from ea.services.caller import require_approver, require_caller, require_editor
from ea.services.compliance import text_trace

if TYPE_CHECKING:
    from ea.domain.adm import DeliverableState
    from ea.domain.audit import AuditEvent
    from ea.domain.ports import ChangeRequestRepository
    from ea.services.architecture import ArchitectureService

Clock = Callable[[], datetime]

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ChangeRequestView:
    request: ChangeRequest
    #: Each action with whether it is the approver's.
    actions: tuple[tuple[ChangeRequestAction, bool], ...]


def _trace(request: ChangeRequest) -> dict[str, Any]:
    return {
        "id": str(request.id),
        "title": request.title,
        "state": request.state.value,
        "classification": request.classification.value if request.classification else None,
        "engagement_id": str(request.engagement_id) if request.engagement_id else None,
        "resulting_engagement_id": (
            str(request.resulting_engagement_id) if request.resulting_engagement_id else None
        ),
        "elements": listed([e.element_id for e in request.elements]),
        "revision": request.revision,
        **text_trace("description", request.description),
        **text_trace("assessment", request.assessment),
        **text_trace("note", request.decision_note),
    }


_EVENTS = {
    ChangeRequestAction.ASSESS: AuditAction.CHANGE_REQUEST_ASSESSED,
    ChangeRequestAction.APPROVE: AuditAction.CHANGE_REQUEST_APPROVED,
    ChangeRequestAction.REJECT: AuditAction.CHANGE_REQUEST_REJECTED,
    ChangeRequestAction.CLOSE: AuditAction.CHANGE_REQUEST_CLOSED,
}


def view_of(request: ChangeRequest) -> ChangeRequestView:
    return ChangeRequestView(
        request,
        tuple((a, change_needs_approver(a)) for a in allowed_change_actions(request)),
    )


class ChangeRequestService:
    def __init__(
        self,
        repository: ChangeRequestRepository,
        architecture: ArchitectureService,
        *,
        clock: Clock = _utc_now,
    ) -> None:
        self._repository = repository
        self._architecture = architecture
        self._now = clock
        self._trail = AuditTrail(clock)

    async def list_requests(
        self,
        *,
        state: ChangeRequestState | None = None,
        engagement_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[tuple[ChangeRequestView, ...], int]:
        require_caller()
        if not 1 <= limit <= MAX_GOVERNANCE_PAGE or offset < 0:
            msg = f"a page holds 1 to {MAX_GOVERNANCE_PAGE} entries from offset 0"
            raise ValueError(msg)
        items, total = await self._repository.list_page(
            state=state, engagement_id=engagement_id, limit=limit, offset=offset
        )
        return tuple(view_of(item) for item in items), total

    async def get(self, request_id: UUID) -> ChangeRequestView:
        require_caller()
        found = await self._repository.get(request_id)
        if found is None:
            msg = f"no change request with id {request_id}"
            raise ChangeRequestNotFoundError(msg)
        return view_of(found)

    async def deliverable_state(self, engagement_id: UUID) -> DeliverableState:
        """What the engagement's Change Request deliverable reads as (docs/adr/0087)."""
        require_caller()
        return requests_as_deliverable(await self._repository.states(engagement_id))

    async def submit(
        self,
        *,
        title: str,
        description: str = "",
        engagement_id: UUID | None = None,
        element_ids: Sequence[UUID] = (),
    ) -> ChangeRequestView:
        """A request for change, naming the elements it touches; assessed later."""
        caller = require_editor()
        unique = tuple(dict.fromkeys(element_ids))
        if len(unique) > MAX_CHANGE_ELEMENTS:
            msg = f"a change request names at most {MAX_CHANGE_ELEMENTS} elements"
            raise InvalidGovernanceError(msg)
        for element_id in unique:
            await self._architecture.get_element(element_id)  # a readable 404 first
        request = ChangeRequest.submit(
            title=title,
            description=description,
            engagement_id=engagement_id,
            element_ids=unique,
            requested_by_sub=caller.subject,
            now=self._now(),
        )

        def submitted(stored: ChangeRequest) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.CHANGE_REQUEST_SUBMITTED, entity_id=stored.id, after=_trace(stored)
                ),
            )

        stored = await self._repository.add(request, audit=submitted)
        self._log(stored, "change_request_submitted")
        return view_of(stored)

    async def assess(
        self,
        request_id: UUID,
        classification: ChangeClass,
        *,
        expected_revision: int,
        assessment: str = "",
    ) -> ChangeRequestView:
        """Classify and analyse: simplification, incremental or re-architecting."""
        require_editor()
        now = self._now()

        def decide(current: ChangeRequest) -> ChangeRequest:
            check_change_revision(current, expected_revision)
            return plan_change_assessment(current, classification, assessment, now=now)

        return await self._change(request_id, decide, ChangeRequestAction.ASSESS)

    async def decide(
        self,
        request_id: UUID,
        action: ChangeRequestAction,
        *,
        expected_revision: int,
        note: str = "",
    ) -> ChangeRequestView:
        """Approve or reject an assessed request: the approver's, never on their own request."""
        caller = require_approver()
        now = self._now()
        separate = self._architecture.separates_duties

        def decide(current: ChangeRequest) -> ChangeRequest:
            check_change_revision(current, expected_revision)
            return plan_change_decision(
                current, action, caller=caller, now=now, separate_duties=separate, note=note
            )

        return await self._change(request_id, decide, action)

    async def close(
        self,
        request_id: UUID,
        *,
        expected_revision: int,
        resulting_engagement_id: UUID | None = None,
    ) -> ChangeRequestView:
        """Close a decided request, naming the engagement an approved one led to, if any."""
        require_editor()
        now = self._now()

        def decide(current: ChangeRequest) -> ChangeRequest:
            check_change_revision(current, expected_revision)
            return plan_change_close(
                current, now=now, resulting_engagement_id=resulting_engagement_id
            )

        return await self._change(request_id, decide, ChangeRequestAction.CLOSE)

    async def _change(
        self,
        request_id: UUID,
        decide: Callable[[ChangeRequest], ChangeRequest],
        action: ChangeRequestAction,
    ) -> ChangeRequestView:
        def events(write: ChangeRequestWrite) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    _EVENTS[action],
                    entity_id=request_id,
                    before=_trace(write.before),
                    after=_trace(write.after),
                ),
            )

        stored = await self._repository.change(request_id, decide, audit=events)
        self._log(stored, f"change_request_{action.value}")
        return view_of(stored)

    @staticmethod
    def _log(request: ChangeRequest, action: str) -> None:
        logger.info(
            "change request %s",
            request.state.value,
            extra={
                "action": action,
                "change_request_id": str(request.id),
                "revision": request.revision,
            },
        )
