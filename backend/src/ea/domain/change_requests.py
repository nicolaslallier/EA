"""Architecture change requests: phase H of the ADM (docs/adr/0087).

A change request names what it touches, is *assessed* by an editor — who classifies it as a
simplification, an incremental change or a re-architecting — and *decided* by an approver. The
class says what follows (TOGAF's change management): the advice is computed here and never
acted on by a decision. Approving a re-architecting creates no engagement; an editor opens
one, then closes the request with it.

Pure: no framework, no driver, no clock.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Final
from uuid import UUID, uuid4

from ea.domain.adm import DeliverableState
from ea.domain.auth import Caller
from ea.domain.compliance import MAX_DECISION_NOTE, bounded, guard_separation
from ea.domain.errors import GovernanceStaleError, InvalidGovernanceError, InvalidTransitionError

MAX_CHANGE_TITLE: Final = 200
MAX_CHANGE_DESCRIPTION: Final = 4000
MAX_CHANGE_ASSESSMENT: Final = 4000
#: How many elements one request names.
MAX_CHANGE_ELEMENTS: Final = 200


class ChangeClass(StrEnum):
    SIMPLIFICATION = "simplification"
    INCREMENTAL = "incremental"
    REARCHITECTING = "rearchitecting"


class Consequence(StrEnum):
    """What TOGAF's change management advises for each class: advice, never an act."""

    #: Handled by change management, the architecture as it stands.
    CHANGE_MANAGEMENT = "change_management"
    #: Part of the cycle runs again (an iteration of the phases touched).
    PARTIAL_CYCLE = "partial_cycle"
    #: A new engagement, from the Preliminary phase or phase A.
    NEW_CYCLE = "new_cycle"


CONSEQUENCES: Final[Mapping[ChangeClass, Consequence]] = {
    ChangeClass.SIMPLIFICATION: Consequence.CHANGE_MANAGEMENT,
    ChangeClass.INCREMENTAL: Consequence.PARTIAL_CYCLE,
    ChangeClass.REARCHITECTING: Consequence.NEW_CYCLE,
}


def consequence_of(change_class: ChangeClass) -> Consequence:
    return CONSEQUENCES[change_class]


class ChangeRequestState(StrEnum):
    SUBMITTED = "submitted"
    ASSESSED = "assessed"
    APPROVED = "approved"
    REJECTED = "rejected"
    CLOSED = "closed"


class ChangeRequestAction(StrEnum):
    ASSESS = "assess"
    APPROVE = "approve"
    REJECT = "reject"
    CLOSE = "close"


def change_needs_approver(action: ChangeRequestAction) -> bool:
    return action in (ChangeRequestAction.APPROVE, ChangeRequestAction.REJECT)


@dataclass(frozen=True, slots=True)
class TouchedElement:
    element_id: UUID
    name: str = ""


@dataclass(frozen=True, slots=True)
class ChangeRequest:
    id: UUID
    title: str
    description: str
    state: ChangeRequestState
    requested_by_sub: str
    created_at: datetime
    updated_at: datetime
    engagement_id: UUID | None = None
    classification: ChangeClass | None = None
    assessment: str = ""
    revision: int = 1
    decided_by_sub: str | None = None
    decided_at: datetime | None = None
    decision_note: str = ""
    resulting_engagement_id: UUID | None = None
    #: The elements it touches, their names read with the row (never stored).
    elements: tuple[TouchedElement, ...] = ()

    @classmethod
    def submit(
        cls,
        *,
        title: str,
        requested_by_sub: str,
        now: datetime,
        description: str = "",
        engagement_id: UUID | None = None,
        element_ids: Sequence[UUID] = (),
    ) -> ChangeRequest:
        unique = tuple(dict.fromkeys(element_ids))
        if len(unique) > MAX_CHANGE_ELEMENTS:
            msg = f"a change request names at most {MAX_CHANGE_ELEMENTS} elements"
            raise InvalidGovernanceError(msg)
        return cls(
            id=uuid4(),
            title=bounded(title, "a change request title", MAX_CHANGE_TITLE, required=True),
            description=bounded(description, "a description", MAX_CHANGE_DESCRIPTION),
            state=ChangeRequestState.SUBMITTED,
            requested_by_sub=requested_by_sub,
            created_at=now,
            updated_at=now,
            engagement_id=engagement_id,
            elements=tuple(TouchedElement(element_id) for element_id in unique),
        )

    @property
    def consequence(self) -> Consequence | None:
        return None if self.classification is None else consequence_of(self.classification)


@dataclass(frozen=True, slots=True)
class ChangeRequestWrite:
    before: ChangeRequest
    after: ChangeRequest


def check_change_revision(request: ChangeRequest, expected: int) -> None:
    if request.revision != expected:
        msg = f"the change request is at revision {request.revision}, not {expected}: read it again"
        raise GovernanceStaleError(msg)


def allowed_change_actions(request: ChangeRequest) -> tuple[ChangeRequestAction, ...]:
    return {
        ChangeRequestState.SUBMITTED: (ChangeRequestAction.ASSESS,),
        ChangeRequestState.ASSESSED: (
            ChangeRequestAction.ASSESS,
            ChangeRequestAction.APPROVE,
            ChangeRequestAction.REJECT,
        ),
        ChangeRequestState.APPROVED: (ChangeRequestAction.CLOSE,),
        ChangeRequestState.REJECTED: (ChangeRequestAction.CLOSE,),
        ChangeRequestState.CLOSED: (),
    }[request.state]


def _allowed(request: ChangeRequest, action: ChangeRequestAction) -> None:
    if action not in allowed_change_actions(request):
        msg = f"a {request.state.value} change request cannot {action.value}"
        raise InvalidTransitionError(msg)


def _moved_on(request: ChangeRequest, now: datetime) -> ChangeRequest:
    return replace(request, revision=request.revision + 1, updated_at=now)


def plan_change_assessment(
    request: ChangeRequest,
    classification: ChangeClass,
    assessment: str,
    *,
    now: datetime,
) -> ChangeRequest:
    """Classify the request and write the analysis: the class is what makes it decidable."""
    _allowed(request, ChangeRequestAction.ASSESS)
    return replace(
        _moved_on(request, now),
        state=ChangeRequestState.ASSESSED,
        classification=classification,
        assessment=bounded(assessment, "an assessment", MAX_CHANGE_ASSESSMENT),
    )


def plan_change_decision(
    request: ChangeRequest,
    action: ChangeRequestAction,
    *,
    caller: Caller,
    now: datetime,
    separate_duties: bool,
    note: str = "",
) -> ChangeRequest:
    """Approve or reject an assessed request; never one the approver submitted."""
    if not change_needs_approver(action):
        msg = f"to {action.value} a change request is not a decision"
        raise InvalidGovernanceError(msg)
    note = bounded(note, "a decision note", MAX_DECISION_NOTE)
    _allowed(request, action)
    if request.classification is None:  # pragma: no cover - the CHECK and `assess` keep it set
        msg = "a change request is decided once it is classified"
        raise InvalidGovernanceError(msg)
    guard_separation(request.requested_by_sub, caller, separate_duties=separate_duties)
    state = (
        ChangeRequestState.APPROVED
        if action is ChangeRequestAction.APPROVE
        else ChangeRequestState.REJECTED
    )
    return replace(
        _moved_on(request, now),
        state=state,
        decided_by_sub=caller.subject,
        decided_at=now,
        decision_note=note,
    )


def plan_change_close(
    request: ChangeRequest, *, now: datetime, resulting_engagement_id: UUID | None = None
) -> ChangeRequest:
    """Close a decided request — an approved one with the engagement it led to, if any."""
    _allowed(request, ChangeRequestAction.CLOSE)
    if resulting_engagement_id is not None and request.state is not ChangeRequestState.APPROVED:
        msg = "only an approved change request leads to an engagement"
        raise InvalidGovernanceError(msg)
    return replace(
        _moved_on(request, now),
        state=ChangeRequestState.CLOSED,
        resulting_engagement_id=resulting_engagement_id,
    )


def requests_as_deliverable(states: Iterable[ChangeRequestState]) -> DeliverableState:
    """What the engagement's Change Request deliverable reads as (docs/adr/0087): accepted once
    one request has been decided — approved or rejected, governance did its work."""
    found = set(states)
    if found & {
        ChangeRequestState.APPROVED,
        ChangeRequestState.REJECTED,
        ChangeRequestState.CLOSED,
    }:
        return DeliverableState.ACCEPTED
    if ChangeRequestState.ASSESSED in found:
        return DeliverableState.IN_REVIEW
    if found:
        return DeliverableState.DRAFT
    return DeliverableState.EXPECTED
