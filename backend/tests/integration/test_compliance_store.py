"""`PostgresComplianceRepository`, `PostgresChangeRequestRepository` and their services against
a real PostgreSQL (docs/adr/0086, 0087).

What only the database shows: a grant that supersedes the one in force in the same transaction,
two grants for one pair that cannot both stand, a stale decision that writes nothing, the event
committed with the write, names kept when an element goes, a published component still granted
a dispensation, and a restored baseline that leaves the register alone.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ea.db.postgres import create_session_factory
from ea.domain.adm import DeliverableState, EngagementAction, EngagementStatus
from ea.domain.archimate import ElementType as E
from ea.domain.audit import AuditAction, AuditFilter, EntityKind
from ea.domain.change_requests import ChangeClass, ChangeRequestAction, ChangeRequestState
from ea.domain.compliance import (
    AssessmentInput,
    ComplianceLevel,
    DispensationCover,
    DispensationDecision,
    DispensationState,
    ReviewAction,
    ReviewOutcome,
    ReviewState,
)
from ea.domain.errors import (
    ElementNotFoundError,
    EngagementNotFoundError,
    GovernanceStaleError,
    InvalidGovernanceError,
)
from ea.repositories.audit_store import PostgresAuditRepository
from ea.repositories.baseline_store import PostgresBaselineRepository
from ea.repositories.change_request_store import PostgresChangeRequestRepository
from ea.repositories.compliance_store import PostgresComplianceRepository
from ea.repositories.engagement_store import PostgresEngagementRepository
from ea.repositories.package_store import PostgresPackageRepository
from ea.services.architecture import ArchitectureService
from ea.services.baselines import BaselineService
from ea.services.caller import acting_as
from ea.services.change_requests import ChangeRequestService
from ea.services.compliance import ComplianceService
from ea.services.engagements import EngagementService
from ea.services.packages import PackageService
from tests.conftest import an_approver, nothing_published
from tests.integration.test_package_freeze_triggers import publish

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio]

TODAY = datetime.now(UTC).date()


@pytest.fixture
def requests(
    engine_at_head: AsyncEngine, graph_service: ArchitectureService
) -> ChangeRequestService:
    store = PostgresChangeRequestRepository(create_session_factory(engine_at_head))
    return ChangeRequestService(store, graph_service)


@pytest.fixture
def packages(engine_at_head: AsyncEngine) -> PackageService:
    return PackageService(PostgresPackageRepository(create_session_factory(engine_at_head)))


@pytest.fixture
def engagements(
    engine_at_head: AsyncEngine, graph_service: ArchitectureService, packages: PackageService
) -> EngagementService:
    store = PostgresEngagementRepository(create_session_factory(engine_at_head))
    return EngagementService(store, graph_service, packages)


@pytest.fixture
def compliance(
    engine_at_head: AsyncEngine,
    graph_service: ArchitectureService,
    engagements: EngagementService,
    packages: PackageService,
) -> ComplianceService:
    async def in_scope(engagement_id: UUID, package_id: UUID | None) -> bool:
        scope = (await engagements.get(engagement_id)).state.engagement.scope_package_id
        return await packages.contains(scope, package_id)

    store = PostgresComplianceRepository(create_session_factory(engine_at_head))
    return ComplianceService(store, graph_service, engagement_scope=in_scope)


@pytest.fixture
def trail(engine_at_head: AsyncEngine) -> PostgresAuditRepository:
    return PostgresAuditRepository(create_session_factory(engine_at_head))


async def the_pair(graph_service: ArchitectureService) -> tuple[UUID, UUID]:
    crm = await graph_service.create_element(element_type=E.APPLICATION_COMPONENT, name="CRM")
    principle = await graph_service.create_element(element_type=E.PRINCIPLE, name="Principe")
    return crm.id, principle.id


async def a_request(
    compliance: ComplianceService, subject: UUID, criterion: UUID, days: int = 30
) -> UUID:
    asked = await compliance.request_dispensation(
        subject_element_id=subject,
        criterion_element_id=criterion,
        justification="Fournisseur en retard",
        expires_on=TODAY + timedelta(days=days),
    )
    return asked.dispensation.id


async def test_a_review_survives_a_round_trip_and_reads_its_outcome(
    compliance: ComplianceService, graph_service: ArchitectureService
) -> None:
    crm, principle = await the_pair(graph_service)
    sso = await graph_service.create_element(element_type=E.REQUIREMENT, name="SSO")
    made = await compliance.create_review(
        title="Revue",
        subject_element_id=crm,
        summary="Périmètre",
        assessments=[
            AssessmentInput(principle, ComplianceLevel.NON_CONFORMANT, "écart"),
            AssessmentInput(sso.id, ComplianceLevel.FULLY_CONFORMANT),
        ],
    )
    merged = await compliance.record_assessments(
        made.review.id,
        [AssessmentInput(sso.id, ComplianceLevel.COMPLIANT)],
        expected_revision=made.review.revision,
        merge=True,
    )
    read = await compliance.get_review(made.review.id)

    assert read.review.subject_name == "CRM"
    assert [(a.criterion_name, a.level) for a in read.record.assessments] == [
        ("Principe", ComplianceLevel.NON_CONFORMANT),
        ("SSO", ComplianceLevel.COMPLIANT),
    ]
    assert read.review.revision == merged.review.revision
    assert read.result.outcome is ReviewOutcome.NON_CONFORMANT
    items, total = await compliance.list_reviews(element_id=crm)
    assert (total, items[0].criteria) == (1, 2)


async def test_granting_supersedes_the_one_in_force_in_one_transaction(
    compliance: ComplianceService,
    graph_service: ArchitectureService,
    trail: PostgresAuditRepository,
) -> None:
    crm, principle = await the_pair(graph_service)
    first = await a_request(compliance, crm, principle)
    second = await a_request(compliance, crm, principle, days=90)
    with acting_as(an_approver()):
        await compliance.decide_dispensation(first, DispensationDecision.GRANT, expected_revision=1)
        await compliance.decide_dispensation(
            second, DispensationDecision.GRANT, expected_revision=1
        )

    assert (await compliance.get_dispensation(first)).dispensation.state is (
        DispensationState.SUPERSEDED
    )
    assert (await compliance.get_dispensation(second)).in_force
    page = await trail.page(AuditFilter(entity_id=first))
    assert AuditAction.DISPENSATION_SUPERSEDED in [e.action for e in page.events]


async def test_two_grants_for_one_pair_cannot_both_stand(
    compliance: ComplianceService, graph_service: ArchitectureService
) -> None:
    crm, principle = await the_pair(graph_service)
    one = await a_request(compliance, crm, principle)
    two = await a_request(compliance, crm, principle)

    async def grant(dispensation_id: UUID) -> object:
        with acting_as(an_approver()):
            return await compliance.decide_dispensation(
                dispensation_id, DispensationDecision.GRANT, expected_revision=1
            )

    results = await asyncio.gather(grant(one), grant(two), return_exceptions=True)

    failures = [r for r in results if isinstance(r, BaseException)]
    assert all(isinstance(f, GovernanceStaleError) for f in failures), failures
    _, granted = await compliance.list_dispensations(state=DispensationState.GRANTED)
    assert granted == 1


async def test_a_stale_decision_writes_nothing(
    compliance: ComplianceService,
    graph_service: ArchitectureService,
    trail: PostgresAuditRepository,
) -> None:
    crm, principle = await the_pair(graph_service)
    dispensation = await a_request(compliance, crm, principle)
    before = await trail.page(AuditFilter(entity_kind=EntityKind.DISPENSATION))

    with acting_as(an_approver()), pytest.raises(GovernanceStaleError):
        await compliance.decide_dispensation(
            dispensation, DispensationDecision.GRANT, expected_revision=4
        )

    after = await trail.page(AuditFilter(entity_kind=EntityKind.DISPENSATION))
    assert len(after.events) == len(before.events)
    assert (await compliance.get_dispensation(dispensation)).dispensation.revision == 1


async def test_the_register_filters_the_expired_and_feeds_the_quality_rule(
    compliance: ComplianceService,
    graph_service: ArchitectureService,
    engine_at_head: AsyncEngine,
) -> None:
    crm, principle = await the_pair(graph_service)
    dispensation = await a_request(compliance, crm, principle, days=1)
    with acting_as(an_approver()):
        await compliance.decide_dispensation(
            dispensation, DispensationDecision.GRANT, expected_revision=1
        )
    async with engine_at_head.begin() as connection:  # a day that has passed
        await connection.execute(
            text("UPDATE dispensations SET expires_on = :d WHERE id = :i"),
            {"d": TODAY - timedelta(days=1), "i": dispensation},
        )

    expired, total = await compliance.list_dispensations(expired=True)
    _, current = await compliance.list_dispensations(expired=False)
    store = PostgresComplianceRepository(create_session_factory(engine_at_head))
    facts = await store.granted_for_subjects([crm], 10)

    assert (total, current) == (1, 0)
    assert expired[0].expired
    assert [f.subject_element_id for f in facts] == [crm]


async def test_deleting_an_element_keeps_the_review_under_its_name(
    compliance: ComplianceService, graph_service: ArchitectureService
) -> None:
    crm, principle = await the_pair(graph_service)
    made = await compliance.create_review(
        title="Revue",
        subject_element_id=crm,
        assessments=[AssessmentInput(principle, ComplianceLevel.CONFORMANT)],
    )
    dispensation = await a_request(compliance, crm, principle)

    await graph_service.delete_element(principle)

    read = await compliance.get_review(made.review.id)
    assert read.record.assessments[0].criterion_element_id is None
    assert read.record.assessments[0].criterion_name == "Principe"
    kept = await compliance.get_dispensation(dispensation)
    assert kept.dispensation.criterion_element_id is None
    assert kept.dispensation.criterion_name == "Principe"


async def test_a_published_component_is_still_granted_a_dispensation(
    compliance: ComplianceService,
    graph_service: ArchitectureService,
    packages: PackageService,
    engine_at_head: AsyncEngine,
) -> None:
    scope = (await packages.create(name="Applications")).package.id
    crm = await graph_service.create_element(element_type=E.APPLICATION_COMPONENT, name="CRM")
    await packages.move_elements([crm.id], scope)
    principle = await graph_service.create_element(element_type=E.PRINCIPLE, name="Principe")
    async with engine_at_head.begin() as connection:
        await publish(connection, scope)
    dispensation = await a_request(compliance, crm.id, principle.id)

    with acting_as(an_approver()):
        granted = await compliance.decide_dispensation(
            dispensation, DispensationDecision.GRANT, expected_revision=1
        )
        revoked = await compliance.decide_dispensation(
            dispensation, DispensationDecision.REVOKE, expected_revision=2
        )

    assert granted.in_force
    assert revoked.dispensation.state is DispensationState.REVOKED


async def test_restoring_a_baseline_leaves_the_register_alone(
    compliance: ComplianceService,
    graph_service: ArchitectureService,
    engine_at_head: AsyncEngine,
) -> None:
    baselines = BaselineService(
        PostgresBaselineRepository(create_session_factory(engine_at_head)),
        freezes=nothing_published,
    )
    empty = await baselines.create(name="Vide")
    crm, principle = await the_pair(graph_service)
    dispensation = await a_request(compliance, crm, principle)

    plan = await baselines.restore(empty.id)
    await baselines.restore(empty.id, dry_run=False, expected_digest=plan.digest)

    kept = await compliance.get_dispensation(dispensation)
    assert kept.dispensation.subject_element_id is None
    assert kept.dispensation.subject_name == "CRM"


async def test_unknown_references_are_typed(
    compliance: ComplianceService, requests: ChangeRequestService
) -> None:
    with pytest.raises(EngagementNotFoundError):
        await compliance.create_review(title="x", engagement_id=uuid4())
    with pytest.raises(EngagementNotFoundError):
        await requests.submit(title="x", engagement_id=uuid4())
    with pytest.raises(ElementNotFoundError):
        await requests.submit(title="x", element_ids=[uuid4()])


async def test_a_change_request_travels_and_feeds_its_engagement(
    requests: ChangeRequestService,
    compliance: ComplianceService,
    engagements: EngagementService,
    packages: PackageService,
    graph_service: ArchitectureService,
    trail: PostgresAuditRepository,
) -> None:
    scope = (await packages.create(name="Facturation")).package.id
    engagement = (await engagements.create(name="Refonte", scope_package_id=scope)).state
    crm = await graph_service.create_element(element_type=E.APPLICATION_COMPONENT, name="CRM")
    made = await requests.submit(
        title="Remplacer", engagement_id=engagement.engagement.id, element_ids=[crm.id]
    )
    assessed = await requests.assess(
        made.request.id, ChangeClass.REARCHITECTING, expected_revision=1, assessment="large"
    )
    with acting_as(an_approver()):
        approved = await requests.decide(
            made.request.id,
            ChangeRequestAction.APPROVE,
            expected_revision=assessed.request.revision,
        )
    successor = (await engagements.create(name="Suite", scope_package_id=scope)).state
    closed = await requests.close(
        made.request.id,
        expected_revision=approved.request.revision,
        resulting_engagement_id=successor.engagement.id,
    )
    await compliance.create_review(title="Revue", engagement_id=engagement.engagement.id)

    assert closed.request.state is ChangeRequestState.CLOSED
    assert closed.request.resulting_engagement_id == successor.engagement.id
    assert [e.name for e in closed.request.elements] == ["CRM"]
    items, total = await requests.list_requests(engagement_id=engagement.engagement.id)
    assert total == 1 and items[0].request.id == made.request.id
    page = await trail.page(AuditFilter(entity_id=made.request.id))
    assert AuditAction.CHANGE_REQUEST_CLOSED in [e.action for e in page.events]
    assert await requests.deliverable_state(engagement.engagement.id) is DeliverableState.ACCEPTED
    assert await compliance.assessment_state(engagement.engagement.id) is DeliverableState.DRAFT
    with pytest.raises(InvalidGovernanceError):
        await compliance.create_review(
            title="x",
            engagement_id=engagement.engagement.id,
            assessments=[AssessmentInput(crm.id, ComplianceLevel.CONFORMANT)],
        )


async def test_a_submitted_review_is_decided_once(
    compliance: ComplianceService, graph_service: ArchitectureService
) -> None:
    crm, principle = await the_pair(graph_service)
    made = await compliance.create_review(
        title="Revue",
        subject_element_id=crm,
        assessments=[AssessmentInput(principle, ComplianceLevel.CONFORMANT)],
    )
    submitted = await compliance.move_review(
        made.review.id, ReviewAction.SUBMIT, expected_revision=1
    )
    with acting_as(an_approver()):
        approved = await compliance.decide_review(
            made.review.id, ReviewAction.APPROVE, expected_revision=submitted.review.revision
        )
        with pytest.raises(GovernanceStaleError):
            await compliance.decide_review(
                made.review.id, ReviewAction.REJECT, expected_revision=submitted.review.revision
            )
    assert approved.result.outcome is ReviewOutcome.CONFORMANT


async def test_an_engagement_review_is_excused_only_by_a_dispensation_naming_it(
    compliance: ComplianceService,
    engagements: EngagementService,
    packages: PackageService,
    graph_service: ArchitectureService,
) -> None:
    """Regression (security review, lot 4), against the SQL of `granted_for_review`."""
    scope = (await packages.create(name="Facturation")).package.id
    engagement = (await engagements.create(name="Refonte", scope_package_id=scope)).state
    inside = await graph_service.create_element(
        element_type=E.APPLICATION_COMPONENT, name="Facturier"
    )
    await packages.move_elements([inside.id], scope)
    principle = await graph_service.create_element(element_type=E.PRINCIPLE, name="Principe")
    review = await compliance.create_review(
        title="Revue",
        engagement_id=engagement.engagement.id,
        assessments=[AssessmentInput(principle.id, ComplianceLevel.NON_CONFORMANT)],
    )
    citing = await compliance.request_dispensation(
        subject_element_id=inside.id,
        criterion_element_id=principle.id,
        justification="j",
        expires_on=TODAY + timedelta(days=10),
        engagement_id=engagement.engagement.id,
    )
    with acting_as(an_approver()):
        await compliance.decide_dispensation(
            citing.dispensation.id, DispensationDecision.GRANT, expected_revision=1
        )
    assert (await compliance.get_review(review.review.id)).result.outcome is (
        ReviewOutcome.NON_CONFORMANT
    )

    naming = await compliance.request_dispensation(
        subject_element_id=inside.id,
        criterion_element_id=principle.id,
        justification="j",
        expires_on=TODAY + timedelta(days=20),
        review_id=review.review.id,
    )
    with acting_as(an_approver()):
        await compliance.decide_dispensation(
            naming.dispensation.id, DispensationDecision.GRANT, expected_revision=1
        )
    assert (await compliance.get_review(review.review.id)).result.outcome is (
        ReviewOutcome.CONFORMANT_WITH_DISPENSATIONS
    )


async def test_deleting_an_engagement_keeps_its_review_under_its_name(
    compliance: ComplianceService,
    engagements: EngagementService,
    packages: PackageService,
    graph_service: ArchitectureService,
) -> None:
    """Regression (review B1): the `SET NULL` used to leave a review of an engagement alone with
    no subject at all, which `ck_compliance_reviews_has_subject` refused — a 500 on delete."""
    scope = (await packages.create(name="Facturation")).package.id
    engagement = (await engagements.create(name="Refonte", scope_package_id=scope)).state
    principle = await graph_service.create_element(element_type=E.PRINCIPLE, name="Principe")
    made = await compliance.create_review(
        title="Revue",
        engagement_id=engagement.engagement.id,
        assessments=[AssessmentInput(principle.id, ComplianceLevel.CONFORMANT)],
    )
    submitted = await compliance.move_review(
        made.review.id, ReviewAction.SUBMIT, expected_revision=1
    )
    with acting_as(an_approver()):
        await compliance.decide_review(
            made.review.id, ReviewAction.APPROVE, expected_revision=submitted.review.revision
        )
    cancelled = await engagements.transition(
        engagement.engagement.id,
        EngagementAction.CANCEL,
        expected_revision=engagement.engagement.revision,
    )
    assert cancelled.state.engagement.status is EngagementStatus.CANCELLED

    await engagements.delete(engagement.engagement.id)

    kept = await compliance.get_review(made.review.id)
    assert kept.review.engagement_id is None
    assert kept.review.engagement_name == "Refonte"
    assert kept.review.state is ReviewState.APPROVED
    inside = await graph_service.create_element(
        element_type=E.APPLICATION_COMPONENT, name="Facturier"
    )
    with pytest.raises(InvalidGovernanceError, match="no longer"):
        await compliance.request_dispensation(
            subject_element_id=inside.id,
            criterion_element_id=principle.id,
            justification="j",
            expires_on=TODAY + timedelta(days=10),
            review_id=made.review.id,
        )


async def test_granting_never_supersedes_across_a_deleted_criterion(
    compliance: ComplianceService, graph_service: ArchitectureService
) -> None:
    """Regression (review M1): a criterion gone is `NULL`, and `= NULL` became `IS NULL`."""
    crm, principle = await the_pair(graph_service)
    other = await graph_service.create_element(element_type=E.REQUIREMENT, name="SSO")
    kept = await a_request(compliance, crm, principle)
    orphan = await a_request(compliance, crm, other.id)
    with acting_as(an_approver()):
        await compliance.decide_dispensation(kept, DispensationDecision.GRANT, expected_revision=1)
    await graph_service.delete_element(other.id)

    with acting_as(an_approver()), pytest.raises(InvalidGovernanceError, match="no longer"):
        await compliance.decide_dispensation(
            orphan, DispensationDecision.GRANT, expected_revision=1
        )
    assert (await compliance.get_dispensation(kept)).in_force


async def test_a_superseded_dispensation_records_what_it_was(
    compliance: ComplianceService,
    graph_service: ArchitectureService,
    trail: PostgresAuditRepository,
) -> None:
    """Review M5: the event of a superseded dispensation carries its state before."""
    crm, principle = await the_pair(graph_service)
    first = await a_request(compliance, crm, principle)
    second = await a_request(compliance, crm, principle, days=90)
    with acting_as(an_approver()):
        await compliance.decide_dispensation(first, DispensationDecision.GRANT, expected_revision=1)
        await compliance.decide_dispensation(
            second, DispensationDecision.GRANT, expected_revision=1
        )

    page = await trail.page(AuditFilter(entity_id=first))
    event = next(e for e in page.events if e.action is AuditAction.DISPENSATION_SUPERSEDED)
    assert event.before is not None
    assert event.before["state"] == DispensationState.GRANTED.value
    assert event.before["decided_by_sub"] == an_approver().subject
    assert event.before["decided_at"] is not None


async def test_the_register_keeps_the_dispensations_an_engagement_s_reviews_cover(
    compliance: ComplianceService,
    engagements: EngagementService,
    packages: PackageService,
    graph_service: ArchitectureService,
) -> None:
    crm, principle = await the_pair(graph_service)
    erp = (await graph_service.create_element(element_type=E.APPLICATION_COMPONENT, name="ERP")).id
    other = (await graph_service.create_element(element_type=E.NODE, name="Serveur")).id
    scope = await packages.create(name="Périmètre")
    await packages.move_elements([crm, erp], scope.package.id)
    engagement = (
        await engagements.create(name="Refonte", scope_package_id=scope.package.id)
    ).state.engagement
    review = await compliance.create_review(
        title="Revue",
        engagement_id=engagement.id,
        assessments=[AssessmentInput(principle, ComplianceLevel.NON_CONFORMANT)],
    )
    in_engagement = await compliance.request_dispensation(
        subject_element_id=crm,
        criterion_element_id=principle,
        justification="Dans l'engagement",
        expires_on=TODAY + timedelta(days=30),
        engagement_id=engagement.id,
    )
    naming_the_review = await compliance.request_dispensation(
        subject_element_id=erp,
        criterion_element_id=principle,
        justification="Par la revue",
        expires_on=TODAY + timedelta(days=30),
        review_id=review.review.id,
    )
    of_a_reviewed_subject = await a_request(compliance, other, principle)
    await a_request(compliance, crm, principle)  # outside any engagement, and not reviewed

    covered, total = await compliance.list_dispensations(
        cover=DispensationCover(
            engagement.id,
            review_ids=frozenset({review.review.id}),
            subject_ids=frozenset({other}),
        )
    )
    _, everyone = await compliance.list_dispensations()

    assert (total, everyone) == (3, 4)
    assert {d.dispensation.id for d in covered} == {
        in_engagement.dispensation.id,
        naming_the_review.dispensation.id,
        of_a_reviewed_subject,
    }
