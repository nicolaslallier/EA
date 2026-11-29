"""ADM engagements: an architecture project walking TOGAF's method (docs/adr/0083, 0084).

A reader reads the board; an editor creates, describes, starts, completes and skips phases,
names members and links deliverables; an approver closes, reopens and completes G. Which of
the two services a gesture goes to is the domain's word (`needs_approver`), not this router's.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from ea.api.dependencies import Engagements
from ea.api.schemas import (
    AdmCatalogueRead,
    DeliverableLink,
    EngagementCreate,
    EngagementPage,
    EngagementRead,
    EngagementRevision,
    EngagementSummaryRead,
    EngagementTransitionRequest,
    EngagementUpdate,
    ErrorResponse,
    Limit,
    MembersReplace,
    Offset,
    PhaseTransitionRequest,
)
from ea.domain.adm import EngagementAction, EngagementStatus, MemberRole, Phase, needs_approver

router = APIRouter(tags=["engagements"])

_ERROR = {"model": ErrorResponse}
NOT_FOUND: dict[int | str, dict[str, type[ErrorResponse]]] = {status.HTTP_404_NOT_FOUND: _ERROR}
REJECTED: dict[int | str, dict[str, type[ErrorResponse]]] = {
    status.HTTP_404_NOT_FOUND: _ERROR,
    status.HTTP_409_CONFLICT: _ERROR,
    status.HTTP_422_UNPROCESSABLE_CONTENT: _ERROR,
}


@router.get("/adm/catalogue", response_model=AdmCatalogueRead)
async def read_adm_catalogue() -> AdmCatalogueRead:
    """The phases, the deliverables, what each phase expects, which element types evidence what."""
    return AdmCatalogueRead.read()


@router.get("/engagements", response_model=EngagementPage)
async def list_engagements(
    engagements: Engagements,
    status_filter: Annotated[EngagementStatus | None, Query(alias="status")] = None,
    limit: Annotated[Limit, Query()] = 50,
    offset: Annotated[Offset, Query()] = 0,
) -> EngagementPage:
    """Most recently changed first, with the phases each has in progress."""
    items, total = await engagements.list_engagements(
        status=status_filter, limit=limit, offset=offset
    )
    return EngagementPage(
        items=[EngagementSummaryRead.of(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/engagements",
    response_model=EngagementRead,
    status_code=status.HTTP_201_CREATED,
    responses=REJECTED,
)
async def create_engagement(body: EngagementCreate, engagements: Engagements) -> EngagementRead:
    """A draft engagement on a package's subtree. 404 if the package does not exist."""
    view = await engagements.create(
        name=body.name,
        description=body.description,
        scope_package_id=body.scope_package_id,
        work_package_id=body.work_package_id,
    )
    return EngagementRead.of(view)


@router.get("/engagements/{engagement_id}", response_model=EngagementRead, responses=NOT_FOUND)
async def read_engagement(engagement_id: UUID, engagements: Engagements) -> EngagementRead:
    return EngagementRead.of(await engagements.get(engagement_id))


@router.patch("/engagements/{engagement_id}", response_model=EngagementRead, responses=REJECTED)
async def update_engagement(
    engagement_id: UUID, body: EngagementUpdate, engagements: Engagements
) -> EngagementRead:
    view = await engagements.update(
        engagement_id,
        expected_revision=body.expected_revision,
        name=body.name,
        description=body.description,
        scope_package_id=body.scope_package_id,
        work_package_id=body.work_package_id,
        clear_work_package=body.clear_work_package,
    )
    return EngagementRead.of(view)


@router.delete(
    "/engagements/{engagement_id}", status_code=status.HTTP_204_NO_CONTENT, responses=REJECTED
)
async def delete_engagement(engagement_id: UUID, engagements: Engagements) -> Response:
    """Only a draft or a cancelled engagement: never its package, never an element."""
    await engagements.delete(engagement_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/engagements/{engagement_id}/transitions", response_model=EngagementRead, responses=REJECTED
)
async def transition_engagement(
    engagement_id: UUID, body: EngagementTransitionRequest, engagements: Engagements
) -> EngagementRead:
    """`activate` and cancelling a draft need `ea-editor`; `close`, `reopen` and cancelling an
    active engagement need `ea-approver`. Closing completes Requirements Management: a 422
    `phase_incomplete` while its specification is missing."""
    status_now = None
    if body.action is EngagementAction.CANCEL:
        # Which door depends on the status; the service judges it again under the lock.
        status_now = (await engagements.get(engagement_id)).state.engagement.status
    approver = needs_approver(None, body.action, status=status_now)
    move = engagements.govern if approver else engagements.transition
    return EngagementRead.of(
        await move(engagement_id, body.action, expected_revision=body.expected_revision)
    )


@router.post(
    "/engagements/{engagement_id}/phases/{phase}/transitions",
    response_model=EngagementRead,
    responses=REJECTED,
)
async def transition_phase(
    engagement_id: UUID, phase: Phase, body: PhaseTransitionRequest, engagements: Engagements
) -> EngagementRead:
    """`start`, `complete` or `skip`. A completion waiting for a deliverable is a 422
    `phase_incomplete` whose `missing` lists the kinds; completing G needs `ea-approver`."""
    if needs_approver(phase, body.action):
        view = await engagements.approve_phase(
            engagement_id, phase, expected_revision=body.expected_revision, note=body.note
        )
    else:
        view = await engagements.advance_phase(
            engagement_id,
            phase,
            body.action,
            expected_revision=body.expected_revision,
            note=body.note,
        )
    return EngagementRead.of(view)


async def _members(
    engagements: Engagements, engagement_id: UUID, role: MemberRole, body: MembersReplace
) -> EngagementRead:
    view = await engagements.set_members(
        engagement_id, role, body.element_ids, expected_revision=body.expected_revision
    )
    return EngagementRead.of(view)


@router.put(
    "/engagements/{engagement_id}/stakeholders", response_model=EngagementRead, responses=REJECTED
)
async def replace_stakeholders(
    engagement_id: UUID, body: MembersReplace, engagements: Engagements
) -> EngagementRead:
    """Replace the `stakeholder` elements the engagement names."""
    return await _members(engagements, engagement_id, MemberRole.STAKEHOLDER, body)


@router.put(
    "/engagements/{engagement_id}/principles", response_model=EngagementRead, responses=REJECTED
)
async def replace_principles(
    engagement_id: UUID, body: MembersReplace, engagements: Engagements
) -> EngagementRead:
    """Replace the `principle` elements the engagement names."""
    return await _members(engagements, engagement_id, MemberRole.PRINCIPLE, body)


@router.post(
    "/engagements/{engagement_id}/deliverables",
    response_model=EngagementRead,
    status_code=status.HTTP_201_CREATED,
    responses=REJECTED,
)
async def link_deliverable(
    engagement_id: UUID, body: DeliverableLink, engagements: Engagements
) -> EngagementRead:
    """Link an element as a deliverable (its review is its state), or waive the kind."""
    if body.element_id is not None:
        view = await engagements.link_deliverable(
            engagement_id, body.kind, body.element_id, expected_revision=body.expected_revision
        )
    else:
        view = await engagements.waive_deliverable(
            engagement_id,
            body.kind,
            body.waived_reason or "",
            expected_revision=body.expected_revision,
        )
    return EngagementRead.of(view)


@router.delete(
    "/engagements/{engagement_id}/deliverables/{deliverable_id}",
    response_model=EngagementRead,
    responses=REJECTED,
)
async def unlink_deliverable(
    engagement_id: UUID,
    deliverable_id: UUID,
    engagements: Engagements,
    expected_revision: Annotated[EngagementRevision, Query()],
) -> EngagementRead:
    """Take a deliverable or a waiver off the engagement. The element itself stays."""
    view = await engagements.unlink_deliverable(
        engagement_id, deliverable_id, expected_revision=expected_revision
    )
    return EngagementRead.of(view)
