"""`ComplianceService`: who writes a review, who decides, what the register and the trail keep.

Over the in-memory doubles; the row lock, the superseding and the database's refusals are
proved against PostgreSQL in `tests/integration/test_compliance_store.py` (docs/adr/0086).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from ea.domain.adm import DeliverableKind, DeliverableState, EngagementAction
from ea.domain.archimate import ElementType as E
from ea.domain.audit import AuditAction
from ea.domain.compliance import (
    MAX_REVIEW_CRITERIA,
    AssessmentInput,
    ComplianceLevel,
    DispensationDecision,
    DispensationState,
    ReviewAction,
    ReviewOutcome,
    ReviewState,
)
from ea.domain.errors import (
    DispensationNotFoundError,
    ElementNotFoundError,
    EngagementNotFoundError,
    GovernanceStaleError,
    InvalidGovernanceError,
    InvalidTransitionError,
    NotAuthenticatedError,
    NotAuthorisedError,
    ReviewNotFoundError,
    SelfDecisionError,
)
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.compliance import ComplianceService
from ea.services.engagements import EngagementService
from ea.services.packages import PackageService
from tests.conftest import (
    FIXED_NOW,
    InMemoryAuditLog,
    InMemoryCompliance,
    a_reader,
    an_approver,
)

pytestmark = pytest.mark.asyncio

TODAY = FIXED_NOW.date()
JUSTIFICATION = "Le fournisseur livre la version conforme en mars."


async def the_pair(service: ArchitectureService) -> tuple[UUID, UUID]:
    """A subject and a criterion."""
    crm = await service.create_element(element_type=E.APPLICATION_COMPONENT, name="CRM")
    principle = await service.create_element(
        element_type=E.PRINCIPLE, name="Données maîtres uniques"
    )
    return crm.id, principle.id


async def a_submitted_review(
    compliance_service: ComplianceService,
    service: ArchitectureService,
    level: ComplianceLevel = ComplianceLevel.NON_CONFORMANT,
) -> tuple[UUID, int, UUID, UUID]:
    subject, criterion = await the_pair(service)
    made = await compliance_service.create_review(
        title="Revue du CRM",
        subject_element_id=subject,
        assessments=[AssessmentInput(criterion, level, "écart constaté")],
    )
    submitted = await compliance_service.move_review(
        made.review.id, ReviewAction.SUBMIT, expected_revision=made.review.revision
    )
    return made.review.id, submitted.review.revision, subject, criterion


async def a_request(
    compliance_service: ComplianceService, service: ArchitectureService, days: int = 30
) -> tuple[UUID, UUID, UUID]:
    subject, criterion = await the_pair(service)
    asked = await compliance_service.request_dispensation(
        subject_element_id=subject,
        criterion_element_id=criterion,
        justification=JUSTIFICATION,
        expires_on=TODAY + timedelta(days=days),
    )
    return asked.dispensation.id, subject, criterion


class TestReviews:
    async def test_a_review_judges_against_criteria_and_names_its_subject(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        subject, criterion = await the_pair(service)

        made = await compliance_service.create_review(
            title="Revue du CRM",
            subject_element_id=subject,
            assessments=[AssessmentInput(criterion, ComplianceLevel.CONFORMANT)],
        )

        assert made.review.subject_name == "CRM"
        assert made.record.assessments[0].criterion_name == "Données maîtres uniques"
        assert made.result.outcome is ReviewOutcome.CONFORMANT
        assert made.actions == ((ReviewAction.SUBMIT, False),)

    async def test_a_criterion_of_the_wrong_kind_is_refused(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        subject, _ = await the_pair(service)
        with pytest.raises(InvalidGovernanceError, match="application_component"):
            await compliance_service.create_review(
                title="x",
                subject_element_id=subject,
                assessments=[AssessmentInput(subject, ComplianceLevel.CONFORMANT)],
            )

    async def test_an_unknown_subject_or_engagement_is_a_404(
        self, compliance_service: ComplianceService
    ) -> None:
        with pytest.raises(ElementNotFoundError):
            await compliance_service.create_review(title="x", subject_element_id=uuid4())
        with pytest.raises(EngagementNotFoundError):
            await compliance_service.create_review(title="x", engagement_id=uuid4())

    async def test_too_many_criteria_are_refused_before_any_read(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        subject, _ = await the_pair(service)
        lines = [
            AssessmentInput(uuid4(), ComplianceLevel.CONFORMANT)
            for _ in range(MAX_REVIEW_CRITERIA + 1)
        ]
        with pytest.raises(InvalidGovernanceError, match=str(MAX_REVIEW_CRITERIA)):
            await compliance_service.create_review(
                title="x", subject_element_id=subject, assessments=lines
            )

    async def test_a_draft_is_updated_and_its_lines_replaced(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        subject, criterion = await the_pair(service)
        made = await compliance_service.create_review(title="x", subject_element_id=subject)

        renamed = await compliance_service.update_review(
            made.review.id, expected_revision=1, title="Revue CRM 2026", summary="Périmètre"
        )
        judged = await compliance_service.record_assessments(
            made.review.id,
            [AssessmentInput(criterion, ComplianceLevel.FULLY_CONFORMANT)],
            expected_revision=renamed.review.revision,
        )

        assert judged.review.title == "Revue CRM 2026"
        assert [a.level for a in judged.record.assessments] == [ComplianceLevel.FULLY_CONFORMANT]
        with pytest.raises(GovernanceStaleError):
            await compliance_service.update_review(made.review.id, expected_revision=1, title="z")

    async def test_the_outcome_counts_a_dispensation_in_force(
        self,
        compliance_service: ComplianceService,
        service: ArchitectureService,
        compliance: InMemoryCompliance,
    ) -> None:
        review_id, _, subject, criterion = await a_submitted_review(compliance_service, service)
        assert (await compliance_service.get_review(review_id)).result.outcome is (
            ReviewOutcome.NON_CONFORMANT
        )
        asked = await compliance_service.request_dispensation(
            subject_element_id=subject,
            criterion_element_id=criterion,
            justification=JUSTIFICATION,
            expires_on=TODAY + timedelta(days=10),
            review_id=review_id,
        )
        with acting_as(an_approver()):
            await compliance_service.decide_dispensation(
                asked.dispensation.id, DispensationDecision.GRANT, expected_revision=1
            )

        read = await compliance_service.get_review(review_id)

        assert read.result.outcome is ReviewOutcome.CONFORMANT_WITH_DISPENSATIONS
        assert read.result.covered == 1

    async def test_an_editor_submits_and_cannot_approve(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        review_id, revision, _, _ = await a_submitted_review(compliance_service, service)

        with pytest.raises(NotAuthorisedError):
            await compliance_service.decide_review(
                review_id, ReviewAction.APPROVE, expected_revision=revision
            )
        with pytest.raises(InvalidGovernanceError, match="decision"):
            await compliance_service.move_review(
                review_id, ReviewAction.APPROVE, expected_revision=revision
            )

    async def test_an_approver_decides_but_not_an_editors_gesture(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        review_id, revision, _, _ = await a_submitted_review(compliance_service, service)

        with acting_as(an_approver()):
            with pytest.raises(InvalidGovernanceError, match="editor"):
                await compliance_service.decide_review(
                    review_id, ReviewAction.SUBMIT, expected_revision=revision
                )
            approved = await compliance_service.decide_review(
                review_id, ReviewAction.APPROVE, expected_revision=revision, note="comité"
            )

        assert approved.review.state is ReviewState.APPROVED
        assert approved.actions == ()
        with pytest.raises(InvalidTransitionError):
            await compliance_service.delete_review(review_id)

    async def test_an_approver_who_is_not_an_editor_still_decides(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        review_id, revision, _, _ = await a_submitted_review(compliance_service, service)
        only_approves = an_approver(roles=frozenset({"ea-approver"}))

        with acting_as(only_approves):
            rejected = await compliance_service.decide_review(
                review_id, ReviewAction.REJECT, expected_revision=revision
            )

        assert rejected.review.state is ReviewState.REJECTED
        reopened = await compliance_service.move_review(
            review_id, ReviewAction.REOPEN, expected_revision=rejected.review.revision
        )
        assert reopened.review.state is ReviewState.DRAFT

    async def test_the_submitter_cannot_decide_unless_separation_is_off(
        self,
        compliance: InMemoryCompliance,
        service: ArchitectureService,
    ) -> None:
        strict = ComplianceService(compliance, service, clock=lambda: FIXED_NOW)
        with acting_as(an_approver()):
            review_id, revision, _, _ = await a_submitted_review(strict, service)
            with pytest.raises(SelfDecisionError):
                await strict.decide_review(
                    review_id, ReviewAction.APPROVE, expected_revision=revision
                )
        lenient = ComplianceService(
            compliance, ArchitectureService(service._repository, separate_duties=False)
        )
        with acting_as(an_approver()):
            approved = await lenient.decide_review(
                review_id, ReviewAction.APPROVE, expected_revision=revision
            )
        assert approved.review.state is ReviewState.APPROVED

    async def test_a_draft_is_deleted_and_an_absent_one_is_a_404(
        self,
        compliance_service: ComplianceService,
        service: ArchitectureService,
        audit_log: InMemoryAuditLog,
    ) -> None:
        subject, _ = await the_pair(service)
        made = await compliance_service.create_review(title="x", subject_element_id=subject)

        await compliance_service.delete_review(made.review.id)

        assert any(e.action is AuditAction.COMPLIANCE_REVIEW_DELETED for e in audit_log.events)
        with pytest.raises(ReviewNotFoundError):
            await compliance_service.delete_review(made.review.id)
        with pytest.raises(ReviewNotFoundError):
            await compliance_service.get_review(made.review.id)

    async def test_a_reader_lists_and_reads(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        review_id, _, subject, _ = await a_submitted_review(compliance_service, service)

        with acting_as(a_reader()):
            items, total = await compliance_service.list_reviews(element_id=subject)
            with pytest.raises(NotAuthorisedError):
                await compliance_service.create_review(title="x", subject_element_id=subject)

        assert (total, items[0].id, items[0].criteria) == (1, review_id, 1)

    async def test_a_page_is_bounded(self, compliance_service: ComplianceService) -> None:
        with pytest.raises(ValueError, match="page"):
            await compliance_service.list_reviews(limit=0)
        with pytest.raises(ValueError, match="page"):
            await compliance_service.list_dispensations(offset=-1)

    async def test_nobody_reads_nothing(
        self, compliance_service: ComplianceService, nobody_calling: None
    ) -> None:
        with pytest.raises(NotAuthenticatedError):
            await compliance_service.list_reviews()

    async def test_the_trail_keeps_the_texts_by_length_and_digest(
        self,
        compliance_service: ComplianceService,
        service: ArchitectureService,
        audit_log: InMemoryAuditLog,
    ) -> None:
        subject, _ = await the_pair(service)
        audit_log.events.clear()

        await compliance_service.create_review(
            title="x", subject_element_id=subject, summary="résumé confidentiel"
        )

        [event] = audit_log.events
        assert event.action is AuditAction.COMPLIANCE_REVIEW_CREATED
        assert event.after is not None
        assert event.after["summary_length"] == len("résumé confidentiel")
        assert "résumé confidentiel" not in str(event.after)


class TestTheRegister:
    async def test_an_editor_requests_and_cannot_grant(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        dispensation_id, _, _ = await a_request(compliance_service, service)

        read = await compliance_service.get_dispensation(dispensation_id)
        assert read.dispensation.state is DispensationState.REQUESTED
        assert read.decisions == (DispensationDecision.GRANT, DispensationDecision.REFUSE)
        with pytest.raises(NotAuthorisedError):
            await compliance_service.decide_dispensation(
                dispensation_id, DispensationDecision.GRANT, expected_revision=1
            )

    async def test_granting_supersedes_the_one_in_force_and_says_so(
        self,
        compliance_service: ComplianceService,
        service: ArchitectureService,
        audit_log: InMemoryAuditLog,
    ) -> None:
        first, subject, criterion = await a_request(compliance_service, service)
        second = await compliance_service.request_dispensation(
            subject_element_id=subject,
            criterion_element_id=criterion,
            justification=JUSTIFICATION,
            expires_on=TODAY + timedelta(days=60),
        )
        with acting_as(an_approver()):
            await compliance_service.decide_dispensation(
                first, DispensationDecision.GRANT, expected_revision=1
            )
            renewed = await compliance_service.decide_dispensation(
                second.dispensation.id,
                DispensationDecision.GRANT,
                expected_revision=1,
                expires_on=TODAY + timedelta(days=90),
            )

        assert renewed.in_force
        assert renewed.dispensation.expires_on == TODAY + timedelta(days=90)
        old = await compliance_service.get_dispensation(first)
        assert old.dispensation.state is DispensationState.SUPERSEDED
        actions = [e.action for e in audit_log.events]
        assert actions.count(AuditAction.DISPENSATION_SUPERSEDED) == 1
        gone = next(e for e in audit_log.events if e.action is AuditAction.DISPENSATION_SUPERSEDED)
        # Review M5: what it was, who had granted it and when, beside what replaced it.
        assert gone.before is not None
        assert gone.before["state"] == DispensationState.GRANTED.value
        assert gone.before["decided_by_sub"] == an_approver().subject
        assert gone.before["decided_at"] == FIXED_NOW.isoformat()
        assert gone.after == {
            "state": DispensationState.SUPERSEDED.value,
            "by": str(second.dispensation.id),
        }

    async def test_the_requester_cannot_decide_it(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        with acting_as(an_approver()):
            dispensation_id, _, _ = await a_request(compliance_service, service)
            with pytest.raises(SelfDecisionError):
                await compliance_service.decide_dispensation(
                    dispensation_id, DispensationDecision.GRANT, expected_revision=1
                )

    async def test_a_stale_or_absent_decision_writes_nothing(
        self,
        compliance_service: ComplianceService,
        service: ArchitectureService,
        audit_log: InMemoryAuditLog,
    ) -> None:
        dispensation_id, _, _ = await a_request(compliance_service, service)
        count = len(audit_log.events)

        with acting_as(an_approver()):
            with pytest.raises(GovernanceStaleError):
                await compliance_service.decide_dispensation(
                    dispensation_id, DispensationDecision.REFUSE, expected_revision=7
                )
            with pytest.raises(DispensationNotFoundError):
                await compliance_service.decide_dispensation(
                    uuid4(), DispensationDecision.REFUSE, expected_revision=1
                )

        assert len(audit_log.events) == count
        with pytest.raises(DispensationNotFoundError):
            await compliance_service.get_dispensation(uuid4())

    async def test_revoking_ends_it_and_refusing_closes_a_request(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        granted, _, _ = await a_request(compliance_service, service)
        refused, _, _ = await a_request(compliance_service, service)
        with acting_as(an_approver()):
            await compliance_service.decide_dispensation(
                granted, DispensationDecision.GRANT, expected_revision=1
            )
            revoked = await compliance_service.decide_dispensation(
                granted, DispensationDecision.REVOKE, expected_revision=2, note="livré"
            )
            closed = await compliance_service.decide_dispensation(
                refused, DispensationDecision.REFUSE, expected_revision=1
            )

        assert revoked.dispensation.state is DispensationState.REVOKED
        assert not revoked.in_force
        assert closed.decisions == ()

    async def test_the_register_filters_the_expired_on_the_injected_day(
        self,
        compliance: InMemoryCompliance,
        service: ArchitectureService,
    ) -> None:
        today = ComplianceService(compliance, service, clock=lambda: FIXED_NOW)
        dispensation_id, _, _ = await a_request(today, service, days=1)
        with acting_as(an_approver()):
            await today.decide_dispensation(
                dispensation_id, DispensationDecision.GRANT, expected_revision=1
            )
        later = ComplianceService(compliance, service, clock=lambda: FIXED_NOW + timedelta(days=2))

        assert (await today.list_dispensations(expired=True))[1] == 0
        items, total = await later.list_dispensations(expired=True)
        assert total == 1
        assert items[0].expired
        assert not items[0].in_force
        assert (await later.list_dispensations(expired=False))[1] == 0

    async def test_a_criterion_must_be_a_criterion(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        subject, _ = await the_pair(service)
        with pytest.raises(InvalidGovernanceError):
            await compliance_service.request_dispensation(
                subject_element_id=subject,
                criterion_element_id=subject,
                justification=JUSTIFICATION,
                expires_on=TODAY + timedelta(days=1),
            )

    async def test_the_justification_reaches_no_log(
        self,
        compliance_service: ComplianceService,
        service: ArchitectureService,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        with caplog.at_level(logging.DEBUG):
            dispensation_id, _, _ = await a_request(compliance_service, service)
            with acting_as(an_approver()):
                await compliance_service.decide_dispensation(
                    dispensation_id,
                    DispensationDecision.GRANT,
                    expected_revision=1,
                    note="motif secret du comité",
                )

        assert caplog.records
        assert all(JUSTIFICATION not in r.getMessage() for r in caplog.records)
        assert all("motif secret" not in str(r.__dict__) for r in caplog.records)


class TestContractsAndEngagements:
    async def test_a_contract_is_listed_with_its_engagement(
        self,
        compliance_service: ComplianceService,
        engagement_service: EngagementService,
        package_service: PackageService,
        service: ArchitectureService,
    ) -> None:
        contract = await service.create_element(
            element_type=E.CONTRACT,
            name="Contrat facturation",
            properties={"valid_from": "2026-01-01"},
        )
        await service.create_element(element_type=E.CONTRACT, name="Contrat libre")
        scope = (await package_service.create(name="Facturation")).package.id
        made = await engagement_service.create(name="Refonte", scope_package_id=scope)
        await engagement_service.link_deliverable(
            made.state.engagement.id,
            DeliverableKind.ARCHITECTURE_CONTRACT,
            contract.id,
            expected_revision=made.state.engagement.revision,
        )

        _, total = await compliance_service.list_contracts()
        bound, count = await compliance_service.list_contracts(
            engagement_id=made.state.engagement.id
        )

        assert total == 2
        assert [(c.name, c.valid_from) for c in bound] == [("Contrat facturation", "2026-01-01")]
        assert count == 1
        assert [e.name for e in bound[0].engagements] == ["Refonte"]

    async def test_the_reviews_of_an_engagement_are_its_compliance_assessment(
        self,
        compliance_service: ComplianceService,
        engagement_service: EngagementService,
        package_service: PackageService,
    ) -> None:
        scope = (await package_service.create(name="Facturation")).package.id
        made = await engagement_service.create(name="Refonte", scope_package_id=scope)
        engagement_id = made.state.engagement.id
        assert await compliance_service.assessment_state(engagement_id) is (
            DeliverableState.EXPECTED
        )

        await compliance_service.create_review(title="Revue", engagement_id=engagement_id)

        assert await compliance_service.assessment_state(engagement_id) is DeliverableState.DRAFT
        await engagement_service.transition(
            engagement_id, EngagementAction.ACTIVATE, expected_revision=1
        )


class TestTheScopeOfARequest:
    """Regression (security review, lot 4): a dispensation's subject, engagement and review must
    agree, and citing an engagement never excuses its reviews."""

    async def an_engagement_with(
        self,
        engagement_service: EngagementService,
        package_service: PackageService,
        service: ArchitectureService,
    ) -> tuple[UUID, UUID, UUID]:
        """An engagement scoped to « Facturation », a component inside it, one outside."""
        scope = (await package_service.create(name="Facturation")).package.id
        made = await engagement_service.create(name="Refonte", scope_package_id=scope)
        inside = await service.create_element(
            element_type=E.APPLICATION_COMPONENT, name="Facturier"
        )
        await package_service.move_elements([inside.id], scope)
        outside = await service.create_element(element_type=E.APPLICATION_COMPONENT, name="Paie")
        return made.state.engagement.id, inside.id, outside.id

    async def test_citing_an_engagement_does_not_excuse_its_review(
        self,
        compliance_service: ComplianceService,
        engagement_service: EngagementService,
        package_service: PackageService,
        service: ArchitectureService,
    ) -> None:
        engagement, inside, _ = await self.an_engagement_with(
            engagement_service, package_service, service
        )
        principle = await service.create_element(element_type=E.PRINCIPLE, name="Principe")
        review = await compliance_service.create_review(
            title="Revue de l'engagement",
            engagement_id=engagement,
            assessments=[AssessmentInput(principle.id, ComplianceLevel.NON_CONFORMANT)],
        )
        asked = await compliance_service.request_dispensation(
            subject_element_id=inside,
            criterion_element_id=principle.id,
            justification=JUSTIFICATION,
            expires_on=TODAY + timedelta(days=10),
            engagement_id=engagement,
        )
        with acting_as(an_approver()):
            await compliance_service.decide_dispensation(
                asked.dispensation.id, DispensationDecision.GRANT, expected_revision=1
            )

        read = await compliance_service.get_review(review.review.id)

        assert read.result.outcome is ReviewOutcome.NON_CONFORMANT

    async def test_a_dispensation_naming_the_review_excuses_it(
        self,
        compliance_service: ComplianceService,
        engagement_service: EngagementService,
        package_service: PackageService,
        service: ArchitectureService,
    ) -> None:
        engagement, inside, _ = await self.an_engagement_with(
            engagement_service, package_service, service
        )
        principle = await service.create_element(element_type=E.PRINCIPLE, name="Principe")
        review = await compliance_service.create_review(
            title="Revue",
            engagement_id=engagement,
            assessments=[AssessmentInput(principle.id, ComplianceLevel.NON_CONFORMANT)],
        )
        asked = await compliance_service.request_dispensation(
            subject_element_id=inside,
            criterion_element_id=principle.id,
            justification=JUSTIFICATION,
            expires_on=TODAY + timedelta(days=10),
            review_id=review.review.id,
        )
        with acting_as(an_approver()):
            await compliance_service.decide_dispensation(
                asked.dispensation.id, DispensationDecision.GRANT, expected_revision=1
            )

        read = await compliance_service.get_review(review.review.id)
        assert read.result.outcome is ReviewOutcome.CONFORMANT_WITH_DISPENSATIONS

    async def test_a_subject_outside_the_engagement_is_a_422(
        self,
        compliance_service: ComplianceService,
        engagement_service: EngagementService,
        package_service: PackageService,
        service: ArchitectureService,
        audit_log: InMemoryAuditLog,
    ) -> None:
        engagement, _, outside = await self.an_engagement_with(
            engagement_service, package_service, service
        )
        principle = await service.create_element(element_type=E.PRINCIPLE, name="Principe")
        count = len(audit_log.events)

        with pytest.raises(InvalidGovernanceError, match="scope"):
            await compliance_service.request_dispensation(
                subject_element_id=outside,
                criterion_element_id=principle.id,
                justification=JUSTIFICATION,
                expires_on=TODAY + timedelta(days=10),
                engagement_id=engagement,
            )
        assert len(audit_log.events) == count

    async def test_a_review_of_another_subject_or_criterion_is_a_422(
        self, compliance_service: ComplianceService, service: ArchitectureService
    ) -> None:
        review_id, _, subject, criterion = await a_submitted_review(compliance_service, service)
        other = await service.create_element(element_type=E.APPLICATION_COMPONENT, name="ERP")
        sso = await service.create_element(element_type=E.REQUIREMENT, name="SSO")

        with pytest.raises(InvalidGovernanceError, match="another subject"):
            await compliance_service.request_dispensation(
                subject_element_id=other.id,
                criterion_element_id=criterion,
                justification=JUSTIFICATION,
                expires_on=TODAY + timedelta(days=10),
                review_id=review_id,
            )
        with pytest.raises(InvalidGovernanceError, match="criterion"):
            await compliance_service.request_dispensation(
                subject_element_id=subject,
                criterion_element_id=sso.id,
                justification=JUSTIFICATION,
                expires_on=TODAY + timedelta(days=10),
                review_id=review_id,
            )
        with pytest.raises(ReviewNotFoundError):
            await compliance_service.request_dispensation(
                subject_element_id=subject,
                criterion_element_id=criterion,
                justification=JUSTIFICATION,
                expires_on=TODAY + timedelta(days=10),
                review_id=uuid4(),
            )

    async def test_an_engagement_is_checked_even_without_a_scope_reader(
        self, compliance: InMemoryCompliance, service: ArchitectureService
    ) -> None:
        """Fail closed: a service built without the scope reader refuses to cite one."""
        bare = ComplianceService(compliance, service, clock=lambda: FIXED_NOW)
        subject, criterion = await the_pair(service)
        with pytest.raises(InvalidGovernanceError, match="scope"):
            await bare.request_dispensation(
                subject_element_id=subject,
                criterion_element_id=criterion,
                justification=JUSTIFICATION,
                expires_on=TODAY + timedelta(days=10),
                engagement_id=uuid4(),
            )


class TestAnEngagementThatGoes:
    """Regression (review B1): deleting an engagement nulls the reference of its reviews; the
    one judging that engagement alone keeps its name, and can no longer scope a request."""

    async def test_its_review_survives_under_its_name(
        self,
        compliance_service: ComplianceService,
        engagement_service: EngagementService,
        package_service: PackageService,
        service: ArchitectureService,
    ) -> None:
        scope = (await package_service.create(name="Facturation")).package.id
        made = await engagement_service.create(name="Refonte", scope_package_id=scope)
        engagement = made.state.engagement
        _, criterion = await the_pair(service)
        review = await compliance_service.create_review(
            title="Revue",
            engagement_id=engagement.id,
            assessments=[AssessmentInput(criterion, ComplianceLevel.CONFORMANT)],
        )
        assert review.review.engagement_name == "Refonte"
        listed, _ = await compliance_service.list_reviews()
        assert listed[0].engagement_name == "Refonte"
        await engagement_service.transition(
            engagement.id, EngagementAction.CANCEL, expected_revision=engagement.revision
        )

        await engagement_service.delete(engagement.id)

        kept = await compliance_service.get_review(review.review.id)
        assert kept.review.engagement_id is None
        assert kept.review.engagement_name == "Refonte"
        subject = await service.create_element(element_type=E.NODE, name="Serveur")
        with pytest.raises(InvalidGovernanceError, match="no longer"):
            await compliance_service.request_dispensation(
                subject_element_id=subject.id,
                criterion_element_id=criterion,
                justification=JUSTIFICATION,
                expires_on=TODAY + timedelta(days=10),
                review_id=review.review.id,
            )
