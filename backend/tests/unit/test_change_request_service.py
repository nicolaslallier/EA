"""`ChangeRequestService`: submitted and assessed by an editor, decided by an approver
(docs/adr/0087). The row lock and the foreign keys are proved in
`tests/integration/test_change_request_store.py`."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from ea.domain.adm import DeliverableState
from ea.domain.archimate import ElementType as E
from ea.domain.audit import AuditAction
from ea.domain.change_requests import (
    MAX_CHANGE_ELEMENTS,
    ChangeClass,
    ChangeRequestAction,
    ChangeRequestState,
    Consequence,
)
from ea.domain.errors import (
    ChangeRequestNotFoundError,
    ElementNotFoundError,
    EngagementNotFoundError,
    GovernanceStaleError,
    InvalidGovernanceError,
    NotAuthorisedError,
    SelfDecisionError,
)
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.change_requests import ChangeRequestService
from ea.services.engagements import EngagementService
from ea.services.packages import PackageService
from tests.conftest import InMemoryAuditLog, a_reader, an_approver

pytestmark = pytest.mark.asyncio


async def an_assessed(
    change_request_service: ChangeRequestService,
    service: ArchitectureService,
    classification: ChangeClass = ChangeClass.REARCHITECTING,
) -> tuple[UUID, int]:
    crm = await service.create_element(element_type=E.APPLICATION_COMPONENT, name="CRM")
    made = await change_request_service.submit(
        title="Remplacer le CRM", description="Fin de support", element_ids=[crm.id, crm.id]
    )
    assert [e.name for e in made.request.elements] == ["CRM"]
    assessed = await change_request_service.assess(
        made.request.id, classification, expected_revision=1, assessment="Impact large"
    )
    return made.request.id, assessed.request.revision


async def test_a_request_is_submitted_assessed_decided_and_closed(
    change_request_service: ChangeRequestService,
    service: ArchitectureService,
    audit_log: InMemoryAuditLog,
) -> None:
    request_id, revision = await an_assessed(change_request_service, service)
    read = await change_request_service.get(request_id)
    assert read.request.consequence is Consequence.NEW_CYCLE
    assert (ChangeRequestAction.APPROVE, True) in read.actions

    with acting_as(an_approver()):
        approved = await change_request_service.decide(
            request_id, ChangeRequestAction.APPROVE, expected_revision=revision, note="go"
        )
    closed = await change_request_service.close(
        request_id, expected_revision=approved.request.revision
    )

    assert closed.request.state is ChangeRequestState.CLOSED
    assert closed.actions == ()
    actions = [e.action for e in audit_log.events]
    for expected in (
        AuditAction.CHANGE_REQUEST_SUBMITTED,
        AuditAction.CHANGE_REQUEST_ASSESSED,
        AuditAction.CHANGE_REQUEST_APPROVED,
        AuditAction.CHANGE_REQUEST_CLOSED,
    ):
        assert expected in actions


async def test_an_editor_cannot_decide_and_the_requester_neither(
    change_request_service: ChangeRequestService, service: ArchitectureService
) -> None:
    request_id, revision = await an_assessed(change_request_service, service)
    with pytest.raises(NotAuthorisedError):
        await change_request_service.decide(
            request_id, ChangeRequestAction.REJECT, expected_revision=revision
        )

    with acting_as(an_approver()):
        own, own_revision = await an_assessed(change_request_service, service)
        with pytest.raises(SelfDecisionError):
            await change_request_service.decide(
                own, ChangeRequestAction.APPROVE, expected_revision=own_revision
            )
        with pytest.raises(InvalidGovernanceError, match="decision"):
            await change_request_service.decide(
                request_id, ChangeRequestAction.CLOSE, expected_revision=revision
            )


async def test_a_stale_or_absent_request_is_refused(
    change_request_service: ChangeRequestService, service: ArchitectureService
) -> None:
    request_id, _ = await an_assessed(change_request_service, service)
    with pytest.raises(GovernanceStaleError):
        await change_request_service.assess(
            request_id, ChangeClass.INCREMENTAL, expected_revision=1
        )
    with pytest.raises(ChangeRequestNotFoundError):
        await change_request_service.get(uuid4())
    with pytest.raises(ChangeRequestNotFoundError):
        await change_request_service.close(uuid4(), expected_revision=1)


async def test_what_it_touches_must_exist_and_be_bounded(
    change_request_service: ChangeRequestService,
) -> None:
    with pytest.raises(ElementNotFoundError):
        await change_request_service.submit(title="x", element_ids=[uuid4()])
    with pytest.raises(InvalidGovernanceError, match=str(MAX_CHANGE_ELEMENTS)):
        await change_request_service.submit(
            title="x", element_ids=[uuid4() for _ in range(MAX_CHANGE_ELEMENTS + 1)]
        )
    with pytest.raises(EngagementNotFoundError):
        await change_request_service.submit(title="x", engagement_id=uuid4())


async def test_a_reader_lists_and_cannot_submit(
    change_request_service: ChangeRequestService, service: ArchitectureService
) -> None:
    await an_assessed(change_request_service, service, ChangeClass.SIMPLIFICATION)
    with acting_as(a_reader()):
        items, total = await change_request_service.list_requests(state=ChangeRequestState.ASSESSED)
        with pytest.raises(NotAuthorisedError):
            await change_request_service.submit(title="x")
    assert total == 1
    assert items[0].request.consequence is Consequence.CHANGE_MANAGEMENT
    with pytest.raises(ValueError, match="page"):
        await change_request_service.list_requests(limit=0)


async def test_the_requests_of_an_engagement_are_its_change_request_deliverable(
    change_request_service: ChangeRequestService,
    engagement_service: EngagementService,
    package_service: PackageService,
) -> None:
    scope = (await package_service.create(name="Facturation")).package.id
    made = await engagement_service.create(name="Refonte", scope_package_id=scope)
    engagement_id = made.state.engagement.id
    assert await change_request_service.deliverable_state(engagement_id) is (
        DeliverableState.EXPECTED
    )

    await change_request_service.submit(title="Changer", engagement_id=engagement_id)

    assert await change_request_service.deliverable_state(engagement_id) is (DeliverableState.DRAFT)
