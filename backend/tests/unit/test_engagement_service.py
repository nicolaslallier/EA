"""`EngagementService`: who may do what to an ADM engagement, and what the trail keeps.

Over the in-memory doubles. The row lock and the database's refusals are proved against
PostgreSQL in `tests/integration/test_engagement_store.py`.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from ea.domain.adm import (
    MAX_ENGAGEMENT_MEMBERS,
    DeliverableKind,
    DeliverableState,
    EngagementAction,
    EngagementStatus,
    MemberRole,
    Phase,
    PhaseAction,
    PhaseState,
)
from ea.domain.approval import Transition
from ea.domain.archimate import ElementType as E
from ea.domain.audit import AuditAction
from ea.domain.errors import (
    ElementNotFoundError,
    EngagementNotFoundError,
    EngagementStaleError,
    InvalidEngagementError,
    NotAuthenticatedError,
    NotAuthorisedError,
    PackageNotFoundError,
    PhaseIncompleteError,
)
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.engagements import EngagementService
from ea.services.packages import PackageService
from tests.conftest import InMemoryAuditLog, a_reader, an_approver

pytestmark = pytest.mark.asyncio


async def a_scope(package_service: PackageService) -> UUID:
    return (await package_service.create(name="Facturation")).package.id


async def an_active_engagement(
    engagement_service: EngagementService, package_service: PackageService
) -> tuple[UUID, int]:
    created = await engagement_service.create(
        name="Refonte facturation", scope_package_id=await a_scope(package_service)
    )
    engagement = created.state.engagement
    board = await engagement_service.transition(
        engagement.id, EngagementAction.ACTIVATE, expected_revision=engagement.revision
    )
    return engagement.id, board.state.engagement.revision


async def an_approved(service: ArchitectureService, element_type: E, name: str) -> UUID:
    element = await service.create_element(element_type=element_type, name=name)
    submitted = await service.transition_element(element.id, Transition.SUBMIT)
    with acting_as(an_approver()):
        approved = await service.transition_element(
            element.id, Transition.APPROVE, expected_revision=submitted.revision
        )
    return approved.id


async def test_a_reader_reads_and_cannot_advance(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    with acting_as(a_reader()):
        board = await engagement_service.get(engagement_id)
        assert board.state.engagement.status is EngagementStatus.ACTIVE
        with pytest.raises(NotAuthorisedError):
            await engagement_service.advance_phase(
                engagement_id, Phase.A, PhaseAction.START, expected_revision=revision
            )


async def test_nobody_reads_nothing(
    engagement_service: EngagementService, nobody_calling: None
) -> None:
    with pytest.raises(NotAuthenticatedError):
        await engagement_service.list_engagements()


async def test_creating_records_the_author_and_an_event(
    engagement_service: EngagementService,
    package_service: PackageService,
    audit_log: InMemoryAuditLog,
) -> None:
    audit_log.events.clear()
    view = await engagement_service.create(
        name="Refonte", scope_package_id=await a_scope(package_service)
    )

    assert view.state.engagement.created_by_sub == "editor-1"
    assert view.scope_path == "Facturation"
    [event] = [e for e in audit_log.events if e.action is AuditAction.ENGAGEMENT_CREATED]
    assert event.entity_id == view.state.engagement.id


async def test_a_scope_that_does_not_exist_is_a_404(
    engagement_service: EngagementService,
) -> None:
    with pytest.raises(PackageNotFoundError):
        await engagement_service.create(name="Refonte", scope_package_id=uuid4())


async def test_a_work_package_must_be_a_work_package(
    engagement_service: EngagementService,
    package_service: PackageService,
    service: ArchitectureService,
) -> None:
    node = await service.create_element(element_type=E.NODE, name="db-01")
    work = await service.create_element(element_type=E.WORK_PACKAGE, name="Lot 1")
    scope = await a_scope(package_service)

    with pytest.raises(InvalidEngagementError, match="work_package"):
        await engagement_service.create(name="X", scope_package_id=scope, work_package_id=node.id)
    made = await engagement_service.create(
        name="Y", scope_package_id=scope, work_package_id=work.id
    )
    assert made.state.engagement.work_package_id == work.id


async def test_a_stakeholder_must_be_a_stakeholder_element(
    engagement_service: EngagementService,
    package_service: PackageService,
    service: ArchitectureService,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    actor = await service.create_element(element_type=E.BUSINESS_ACTOR, name="DSI")
    person = await service.create_element(element_type=E.STAKEHOLDER, name="DSI")

    with pytest.raises(InvalidEngagementError, match="stakeholder"):
        await engagement_service.set_members(
            engagement_id, MemberRole.STAKEHOLDER, [actor.id], expected_revision=revision
        )
    board = await engagement_service.set_members(
        engagement_id, MemberRole.STAKEHOLDER, [person.id], expected_revision=revision
    )
    assert [(m.role, m.name) for m in board.state.members] == [(MemberRole.STAKEHOLDER, "DSI")]


async def test_a_principle_must_be_a_principle_element(
    engagement_service: EngagementService,
    package_service: PackageService,
    service: ArchitectureService,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    goal = await service.create_element(element_type=E.GOAL, name="Réduire les coûts")

    with pytest.raises(InvalidEngagementError, match="principle"):
        await engagement_service.set_members(
            engagement_id, MemberRole.PRINCIPLE, [goal.id], expected_revision=revision
        )


async def test_a_member_that_does_not_exist_is_a_404(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    with pytest.raises(ElementNotFoundError):
        await engagement_service.set_members(
            engagement_id, MemberRole.PRINCIPLE, [uuid4()], expected_revision=revision
        )


async def test_the_two_hundred_and_first_member_is_refused(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    with pytest.raises(InvalidEngagementError, match=str(MAX_ENGAGEMENT_MEMBERS)):
        await engagement_service.set_members(
            engagement_id,
            MemberRole.STAKEHOLDER,
            [uuid4() for _ in range(MAX_ENGAGEMENT_MEMBERS + 1)],
            expected_revision=revision,
        )


async def test_a_contract_is_evidenced_by_a_contract_element(
    engagement_service: EngagementService,
    package_service: PackageService,
    service: ArchitectureService,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    paper = await service.create_element(element_type=E.DELIVERABLE, name="Contrat")
    contract = await service.create_element(element_type=E.CONTRACT, name="Contrat")

    with pytest.raises(InvalidEngagementError, match="contract"):
        await engagement_service.link_deliverable(
            engagement_id,
            DeliverableKind.ARCHITECTURE_CONTRACT,
            paper.id,
            expected_revision=revision,
        )
    board = await engagement_service.link_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_CONTRACT,
        contract.id,
        expected_revision=revision,
    )
    kinds = {row.kind: row.state for row in board.kinds}
    assert kinds[DeliverableKind.ARCHITECTURE_CONTRACT] is DeliverableState.DRAFT


async def test_a_stale_revision_is_a_conflict_and_writes_nothing(
    engagement_service: EngagementService,
    package_service: PackageService,
    audit_log: InMemoryAuditLog,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    events = len(audit_log.events)

    with pytest.raises(EngagementStaleError):
        await engagement_service.advance_phase(
            engagement_id, Phase.A, PhaseAction.START, expected_revision=revision - 1
        )

    assert len(audit_log.events) == events


async def test_completing_a_walks_the_checkpoint(
    engagement_service: EngagementService,
    package_service: PackageService,
    service: ArchitectureService,
    audit_log: InMemoryAuditLog,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    board = await engagement_service.advance_phase(
        engagement_id, Phase.A, PhaseAction.START, expected_revision=revision
    )
    revision = board.state.engagement.revision

    with pytest.raises(PhaseIncompleteError) as refused:
        await engagement_service.advance_phase(
            engagement_id, Phase.A, PhaseAction.COMPLETE, expected_revision=revision
        )
    assert refused.value.missing == (
        "architecture_vision",
        "statement_of_architecture_work",
    )

    for kind, name in (
        (DeliverableKind.ARCHITECTURE_VISION, "Vision"),
        (DeliverableKind.STATEMENT_OF_ARCHITECTURE_WORK, "SoAW"),
    ):
        element = await an_approved(service, E.DELIVERABLE, name)
        board = await engagement_service.link_deliverable(
            engagement_id, kind, element, expected_revision=revision
        )
        revision = board.state.engagement.revision
    board = await engagement_service.advance_phase(
        engagement_id, Phase.A, PhaseAction.COMPLETE, expected_revision=revision, note="validé"
    )

    [a] = [row for row in board.phases if row.phase is Phase.A]
    assert a.state is PhaseState.COMPLETED
    [event] = [e for e in audit_log.events if e.action is AuditAction.ENGAGEMENT_PHASE_COMPLETED]
    assert event.after is not None
    assert event.after["phase"] == "a"
    assert "validé" not in str(event.after)
    assert event.after["note_length"] == len("validé")


async def test_a_waiver_is_recorded_by_digest_only(
    engagement_service: EngagementService,
    package_service: PackageService,
    audit_log: InMemoryAuditLog,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    board = await engagement_service.waive_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_VISION,
        "vision héritée du programme",
        expected_revision=revision,
    )

    assert {r.kind: r.state for r in board.kinds}[DeliverableKind.ARCHITECTURE_VISION] is (
        DeliverableState.WAIVED
    )
    [event] = [e for e in audit_log.events if e.action is AuditAction.ENGAGEMENT_DELIVERABLE_WAIVED]
    assert "héritée" not in str(event.after)


async def test_completing_g_is_the_approvers(
    engagement_service: EngagementService,
    package_service: PackageService,
    service: ArchitectureService,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    board = await engagement_service.advance_phase(
        engagement_id, Phase.G, PhaseAction.START, expected_revision=revision
    )
    contract = await an_approved(service, E.CONTRACT, "Contrat d'architecture")
    board = await engagement_service.link_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_CONTRACT,
        contract,
        expected_revision=board.state.engagement.revision,
    )
    revision = board.state.engagement.revision

    with pytest.raises(NotAuthorisedError, match="ea-approver"):
        await engagement_service.advance_phase(
            engagement_id, Phase.G, PhaseAction.COMPLETE, expected_revision=revision
        )
    with pytest.raises(NotAuthorisedError):
        await engagement_service.approve_phase(engagement_id, Phase.G, expected_revision=revision)
    with acting_as(an_approver()):
        board = await engagement_service.approve_phase(
            engagement_id, Phase.G, expected_revision=revision
        )
    [g] = [row for row in board.phases if row.phase is Phase.G]
    assert g.state is PhaseState.COMPLETED


async def test_closing_and_reopening_are_the_approvers(
    engagement_service: EngagementService,
    package_service: PackageService,
    audit_log: InMemoryAuditLog,
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    # Closing completes Requirements Management, which waits for its specification.
    with pytest.raises(PhaseIncompleteError), acting_as(an_approver()):
        await engagement_service.govern(
            engagement_id, EngagementAction.CLOSE, expected_revision=revision
        )
    waived = await engagement_service.waive_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
        "exigences portées par le programme",
        expected_revision=revision,
    )
    revision = waived.state.engagement.revision

    with pytest.raises(NotAuthorisedError, match="ea-approver"):
        await engagement_service.transition(
            engagement_id, EngagementAction.CLOSE, expected_revision=revision
        )
    with acting_as(an_approver()):
        closed = await engagement_service.govern(
            engagement_id, EngagementAction.CLOSE, expected_revision=revision
        )
        assert closed.state.engagement.status is EngagementStatus.CLOSED
        reopened = await engagement_service.govern(
            engagement_id,
            EngagementAction.REOPEN,
            expected_revision=closed.state.engagement.revision,
        )
    assert reopened.state.engagement.status is EngagementStatus.ACTIVE
    actions = [e.action for e in audit_log.events if e.entity_id == engagement_id]
    assert actions[-2:] == [AuditAction.ENGAGEMENT_CLOSED, AuditAction.ENGAGEMENT_REOPENED]


async def test_only_a_draft_or_cancelled_engagement_is_deleted(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    with pytest.raises(Exception, match="cancel"):
        await engagement_service.delete(engagement_id)
    with acting_as(an_approver()):
        await engagement_service.govern(
            engagement_id, EngagementAction.CANCEL, expected_revision=revision
        )
    await engagement_service.delete(engagement_id)

    page, total = await engagement_service.list_engagements()
    assert (page, total) == ((), 0)


async def test_the_list_says_which_phases_are_in_progress(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)
    await engagement_service.advance_phase(
        engagement_id, Phase.B, PhaseAction.START, expected_revision=revision
    )

    [summary], total = await engagement_service.list_engagements(status=EngagementStatus.ACTIVE)

    assert (summary.in_progress, total) == ((Phase.B,), 1)


async def test_the_update_changes_what_it_names_and_keeps_the_rest(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    board = await engagement_service.update(
        engagement_id, expected_revision=revision, description="Phase 2 du programme"
    )

    engagement = board.state.engagement
    assert (engagement.name, engagement.description) == (
        "Refonte facturation",
        "Phase 2 du programme",
    )


async def test_cancelling_an_active_engagement_is_the_approvers(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    with pytest.raises(NotAuthorisedError, match="ea-approver"):
        await engagement_service.transition(
            engagement_id, EngagementAction.CANCEL, expected_revision=revision
        )
    with acting_as(an_approver()):
        cancelled = await engagement_service.govern(
            engagement_id, EngagementAction.CANCEL, expected_revision=revision
        )
    assert cancelled.state.engagement.status is EngagementStatus.CANCELLED


async def test_cancelling_a_draft_stays_the_editors(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    scope = (await package_service.create(name="Brouillon")).package.id
    draft = await engagement_service.create(name="Essai", scope_package_id=scope)

    with acting_as(an_approver()), pytest.raises(InvalidEngagementError, match="editor"):
        await engagement_service.govern(
            draft.state.engagement.id,
            EngagementAction.CANCEL,
            expected_revision=draft.state.engagement.revision,
        )
    cancelled = await engagement_service.transition(
        draft.state.engagement.id,
        EngagementAction.CANCEL,
        expected_revision=draft.state.engagement.revision,
    )
    assert cancelled.state.engagement.status is EngagementStatus.CANCELLED


async def test_a_page_is_bounded(engagement_service: EngagementService) -> None:
    with pytest.raises(ValueError, match="page"):
        await engagement_service.list_engagements(limit=0)


async def test_an_absent_engagement_is_not_deleted(engagement_service: EngagementService) -> None:
    with pytest.raises(EngagementNotFoundError):
        await engagement_service.delete(uuid4())


async def test_the_approvers_doors_refuse_an_editors_gesture(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    with acting_as(an_approver()):
        with pytest.raises(InvalidEngagementError, match="editor"):
            await engagement_service.govern(
                engagement_id, EngagementAction.ACTIVATE, expected_revision=revision
            )
        with pytest.raises(InvalidEngagementError, match="editor"):
            await engagement_service.approve_phase(
                engagement_id, Phase.B, expected_revision=revision
            )


async def test_re_scoping_names_a_package_that_exists(
    engagement_service: EngagementService, package_service: PackageService
) -> None:
    engagement_id, revision = await an_active_engagement(engagement_service, package_service)

    with pytest.raises(PackageNotFoundError):
        await engagement_service.update(
            engagement_id, expected_revision=revision, scope_package_id=uuid4()
        )
