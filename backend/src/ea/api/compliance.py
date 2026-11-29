"""Compliance governance: reviews, the dispensation register, contracts (docs/adr/0086).

A reader reads; an editor writes a review, submits it, requests a dispensation; an approver
approves or rejects a review and grants, refuses or revokes a dispensation. Which service
method a gesture reaches is the domain's word (`review_needs_approver`), not this router's —
and the service checks the role again.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from ea.api.dependencies import Compliance
from ea.api.schemas import (
    AssessmentsReplace,
    ComplianceCatalogueRead,
    ContractPage,
    ContractRead,
    DispensationCreate,
    DispensationDecisionRequest,
    DispensationPage,
    DispensationRead,
    ErrorResponse,
    Limit,
    Offset,
    ReviewCreate,
    ReviewPage,
    ReviewRead,
    ReviewSummaryRead,
    ReviewTransitionRequest,
    ReviewUpdate,
)
from ea.domain.compliance import DispensationState, ReviewState, review_needs_approver

router = APIRouter(tags=["compliance"])

_ERROR = {"model": ErrorResponse}
NOT_FOUND: dict[int | str, dict[str, type[ErrorResponse]]] = {status.HTTP_404_NOT_FOUND: _ERROR}
REJECTED: dict[int | str, dict[str, type[ErrorResponse]]] = {
    status.HTTP_404_NOT_FOUND: _ERROR,
    status.HTTP_409_CONFLICT: _ERROR,
    status.HTTP_422_UNPROCESSABLE_CONTENT: _ERROR,
}


@router.get("/compliance/levels", response_model=ComplianceCatalogueRead)
async def read_compliance_catalogue() -> ComplianceCatalogueRead:
    """The six levels, the criterion types, the classes of change and what each advises."""
    return ComplianceCatalogueRead.read()


@router.get("/compliance/reviews", response_model=ReviewPage)
async def list_reviews(
    compliance: Compliance,
    engagement_id: Annotated[UUID | None, Query()] = None,
    element_id: Annotated[UUID | None, Query()] = None,
    state: Annotated[ReviewState | None, Query()] = None,
    limit: Annotated[Limit, Query()] = 50,
    offset: Annotated[Offset, Query()] = 0,
) -> ReviewPage:
    """Most recently changed first, with how many criteria each judges."""
    items, total = await compliance.list_reviews(
        engagement_id=engagement_id,
        element_id=element_id,
        state=state,
        limit=limit,
        offset=offset,
    )
    return ReviewPage(
        items=[ReviewSummaryRead.of(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/compliance/reviews",
    response_model=ReviewRead,
    status_code=status.HTTP_201_CREATED,
    responses=REJECTED,
)
async def create_review(body: ReviewCreate, compliance: Compliance) -> ReviewRead:
    """A draft review; each criterion must be a principle, a requirement, a constraint or a
    standard (422 `invalid_governance` otherwise)."""
    view = await compliance.create_review(
        title=body.title,
        engagement_id=body.engagement_id,
        subject_element_id=body.subject_element_id,
        summary=body.summary,
        assessments=[line.as_input() for line in body.assessments],
    )
    return ReviewRead.of(view)


@router.get("/compliance/reviews/{review_id}", response_model=ReviewRead, responses=NOT_FOUND)
async def read_review(review_id: UUID, compliance: Compliance) -> ReviewRead:
    """The review, its lines, and its outcome computed for today."""
    return ReviewRead.of(await compliance.get_review(review_id))


@router.patch("/compliance/reviews/{review_id}", response_model=ReviewRead, responses=REJECTED)
async def update_review(review_id: UUID, body: ReviewUpdate, compliance: Compliance) -> ReviewRead:
    """Rename or re-summarise a draft. An omitted field is kept."""
    view = await compliance.update_review(
        review_id, expected_revision=body.expected_revision, title=body.title, summary=body.summary
    )
    return ReviewRead.of(view)


@router.put(
    "/compliance/reviews/{review_id}/assessments", response_model=ReviewRead, responses=REJECTED
)
async def replace_assessments(
    review_id: UUID, body: AssessmentsReplace, compliance: Compliance
) -> ReviewRead:
    """Replace every line of a draft."""
    view = await compliance.record_assessments(
        review_id,
        [line.as_input() for line in body.assessments],
        expected_revision=body.expected_revision,
    )
    return ReviewRead.of(view)


@router.delete(
    "/compliance/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT, responses=REJECTED
)
async def delete_review(review_id: UUID, compliance: Compliance) -> Response:
    """Only a draft or a rejected review: an approved one is evidence."""
    await compliance.delete_review(review_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/compliance/reviews/{review_id}/transitions", response_model=ReviewRead, responses=REJECTED
)
async def transition_review(
    review_id: UUID, body: ReviewTransitionRequest, compliance: Compliance
) -> ReviewRead:
    """`submit` and `reopen` need `ea-editor`; `approve` and `reject` need `ea-approver`, and
    never on a review one submitted oneself (403 `self_decision`)."""
    if review_needs_approver(body.action):
        view = await compliance.decide_review(
            review_id, body.action, expected_revision=body.expected_revision, note=body.note
        )
    else:
        view = await compliance.move_review(
            review_id, body.action, expected_revision=body.expected_revision
        )
    return ReviewRead.of(view)


@router.get("/dispensations", response_model=DispensationPage)
async def list_dispensations(
    compliance: Compliance,
    state: Annotated[DispensationState | None, Query()] = None,
    element_id: Annotated[
        UUID | None, Query(description="As the subject or as the criterion.")
    ] = None,
    expired: Annotated[
        bool | None, Query(description="Granted and past its last day, read against today.")
    ] = None,
    limit: Annotated[Limit, Query()] = 50,
    offset: Annotated[Offset, Query()] = 0,
) -> DispensationPage:
    """The register, soonest expiry first."""
    items, total = await compliance.list_dispensations(
        state=state, element_id=element_id, expired=expired, limit=limit, offset=offset
    )
    return DispensationPage(
        items=[DispensationRead.of(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/dispensations",
    response_model=DispensationRead,
    status_code=status.HTTP_201_CREATED,
    responses=REJECTED,
)
async def request_dispensation(
    body: DispensationCreate, compliance: Compliance
) -> DispensationRead:
    """Ask for a dispensation, with the day it ends: a request, decided by an approver."""
    view = await compliance.request_dispensation(
        subject_element_id=body.subject_element_id,
        criterion_element_id=body.criterion_element_id,
        justification=body.justification,
        conditions=body.conditions,
        expires_on=body.expires_on,
        engagement_id=body.engagement_id,
        review_id=body.review_id,
    )
    return DispensationRead.of(view)


@router.get(
    "/dispensations/{dispensation_id}", response_model=DispensationRead, responses=NOT_FOUND
)
async def read_dispensation(dispensation_id: UUID, compliance: Compliance) -> DispensationRead:
    return DispensationRead.of(await compliance.get_dispensation(dispensation_id))


@router.post(
    "/dispensations/{dispensation_id}/decision",
    response_model=DispensationRead,
    responses=REJECTED,
)
async def decide_dispensation(
    dispensation_id: UUID, body: DispensationDecisionRequest, compliance: Compliance
) -> DispensationRead:
    """`grant`, `refuse` or `revoke`: `ea-approver`'s. Granting supersedes the dispensation in
    force for the same pair; the expiry is after today and at most 731 days away."""
    view = await compliance.decide_dispensation(
        dispensation_id,
        body.decision,
        expected_revision=body.expected_revision,
        note=body.note,
        expires_on=body.expires_on,
    )
    return DispensationRead.of(view)


@router.get("/compliance/contracts", response_model=ContractPage)
async def list_contracts(
    compliance: Compliance,
    engagement_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[Limit, Query()] = 50,
    offset: Annotated[Offset, Query()] = 0,
) -> ContractPage:
    """The `contract` elements, their review and validity, and whose contract they are."""
    items, total = await compliance.list_contracts(
        engagement_id=engagement_id, limit=limit, offset=offset
    )
    return ContractPage(
        items=[ContractRead.of(item) for item in items], total=total, limit=limit, offset=offset
    )
