"""Phase H change requests (docs/adr/0087).

An editor submits, assesses and closes; an approver approves or rejects. Approving creates no
engagement: the consequence of the class is advice, shown.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from ea.api.dependencies import ChangeRequests
from ea.api.schemas import (
    ChangeAssessmentRequest,
    ChangeCloseRequest,
    ChangeDecisionRequest,
    ChangeRequestCreate,
    ChangeRequestPage,
    ChangeRequestRead,
    ErrorResponse,
    Limit,
    Offset,
)
from ea.domain.change_requests import ChangeRequestAction, ChangeRequestState

router = APIRouter(tags=["change-requests"])

_ERROR = {"model": ErrorResponse}
NOT_FOUND: dict[int | str, dict[str, type[ErrorResponse]]] = {status.HTTP_404_NOT_FOUND: _ERROR}
REJECTED: dict[int | str, dict[str, type[ErrorResponse]]] = {
    status.HTTP_404_NOT_FOUND: _ERROR,
    status.HTTP_409_CONFLICT: _ERROR,
    status.HTTP_422_UNPROCESSABLE_CONTENT: _ERROR,
}


@router.get("/change-requests", response_model=ChangeRequestPage)
async def list_change_requests(
    requests: ChangeRequests,
    state: Annotated[ChangeRequestState | None, Query()] = None,
    engagement_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[Limit, Query()] = 50,
    offset: Annotated[Offset, Query()] = 0,
) -> ChangeRequestPage:
    """Most recently changed first."""
    items, total = await requests.list_requests(
        state=state, engagement_id=engagement_id, limit=limit, offset=offset
    )
    return ChangeRequestPage(
        items=[ChangeRequestRead.of(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/change-requests",
    response_model=ChangeRequestRead,
    status_code=status.HTTP_201_CREATED,
    responses=REJECTED,
)
async def submit_change_request(
    body: ChangeRequestCreate, requests: ChangeRequests
) -> ChangeRequestRead:
    view = await requests.submit(
        title=body.title,
        description=body.description,
        engagement_id=body.engagement_id,
        element_ids=body.element_ids,
    )
    return ChangeRequestRead.of(view)


@router.get("/change-requests/{request_id}", response_model=ChangeRequestRead, responses=NOT_FOUND)
async def read_change_request(request_id: UUID, requests: ChangeRequests) -> ChangeRequestRead:
    return ChangeRequestRead.of(await requests.get(request_id))


@router.post(
    "/change-requests/{request_id}/assessment",
    response_model=ChangeRequestRead,
    responses=REJECTED,
)
async def assess_change_request(
    request_id: UUID, body: ChangeAssessmentRequest, requests: ChangeRequests
) -> ChangeRequestRead:
    """Classify it — simplification, incremental, re-architecting — and write the analysis."""
    view = await requests.assess(
        request_id,
        body.classification,
        expected_revision=body.expected_revision,
        assessment=body.assessment,
    )
    return ChangeRequestRead.of(view)


@router.post(
    "/change-requests/{request_id}/decision",
    response_model=ChangeRequestRead,
    responses=REJECTED,
)
async def decide_change_request(
    request_id: UUID, body: ChangeDecisionRequest, requests: ChangeRequests
) -> ChangeRequestRead:
    """`approve` or `reject` an assessed request: `ea-approver`'s, never on one's own."""
    view = await requests.decide(
        request_id,
        ChangeRequestAction(body.action),
        expected_revision=body.expected_revision,
        note=body.note,
    )
    return ChangeRequestRead.of(view)


@router.post(
    "/change-requests/{request_id}/close", response_model=ChangeRequestRead, responses=REJECTED
)
async def close_change_request(
    request_id: UUID, body: ChangeCloseRequest, requests: ChangeRequests
) -> ChangeRequestRead:
    """Close a decided request, with the engagement an approved one led to."""
    view = await requests.close(
        request_id,
        expected_revision=body.expected_revision,
        resulting_engagement_id=body.resulting_engagement_id,
    )
    return ChangeRequestRead.of(view)
