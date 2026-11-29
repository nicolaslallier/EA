"""The compliance governance rules, pure (docs/adr/0086)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from ea.domain.adm import DeliverableState
from ea.domain.archimate import ElementType
from ea.domain.compliance import (
    MAX_DISPENSATION_DAYS,
    MAX_REVIEW_CRITERIA,
    Assessment,
    ComplianceLevel,
    ComplianceReview,
    Dispensation,
    DispensationDecision,
    DispensationFact,
    DispensationState,
    ReviewAction,
    ReviewOutcome,
    ReviewRecord,
    ReviewState,
    allowed_dispensation_decisions,
    allowed_review_actions,
    bounded,
    check_criterion,
    check_dispensation_revision,
    check_dispensation_scope,
    check_review_deletable,
    check_review_revision,
    dispensation_needs_approver,
    guard_separation,
    is_criterion,
    is_expired,
    plan_assessments,
    plan_dispensation_decision,
    plan_review_transition,
    plan_review_update,
    review_needs_approver,
    review_outcome,
    reviews_as_deliverable,
    validate_expiry,
)
from ea.domain.errors import (
    GovernanceStaleError,
    InvalidGovernanceError,
    InvalidTransitionError,
    SelfDecisionError,
)
from tests.conftest import FIXED_NOW, an_approver, an_editor

TODAY = FIXED_NOW.date()
SUBJECT = uuid4()
CRITERION = uuid4()


def a_review(**overrides: object) -> ComplianceReview:
    review = ComplianceReview.create(
        title="Revue du CRM",
        created_by_sub="editor-1",
        now=FIXED_NOW,
        subject_element_id=SUBJECT,
        subject_name="CRM",
    )
    return replace(review, **overrides)  # type: ignore[arg-type]


def a_line(level: ComplianceLevel = ComplianceLevel.CONFORMANT, **overrides: object) -> Assessment:
    line = Assessment(
        criterion_element_id=CRITERION,
        criterion_name="Données maîtres uniques",
        criterion_type=ElementType.PRINCIPLE,
        level=level,
    )
    return replace(line, **overrides)  # type: ignore[arg-type]


def a_dispensation(**overrides: object) -> Dispensation:
    made = Dispensation.request(
        subject_element_id=SUBJECT,
        subject_name="CRM",
        criterion_element_id=CRITERION,
        criterion_name="Données maîtres uniques",
        justification="Le fournisseur livre la v2 en mars.",
        expires_on=TODAY + timedelta(days=30),
        requested_by_sub="editor-1",
        now=FIXED_NOW,
        today=TODAY,
    )
    return replace(made, **overrides)  # type: ignore[arg-type]


def a_fact(**overrides: object) -> DispensationFact:
    return replace(  # type: ignore[arg-type]
        DispensationFact.of(a_dispensation(state=DispensationState.GRANTED)), **overrides
    )


class TestTheVocabulary:
    def test_the_six_levels_are_the_togaf_ones(self) -> None:
        assert [level.value for level in ComplianceLevel] == [
            "irrelevant",
            "consistent",
            "compliant",
            "conformant",
            "fully_conformant",
            "non_conformant",
        ]

    @pytest.mark.parametrize(
        "element_type",
        [
            ElementType.PRINCIPLE,
            ElementType.REQUIREMENT,
            ElementType.CONSTRAINT,
            ElementType.SYSTEM_SOFTWARE,
            ElementType.TECHNOLOGY_SERVICE,
            ElementType.ARTIFACT,
            ElementType.TECHNOLOGY_INTERFACE,
        ],
    )
    def test_a_criterion_is_a_principle_a_requirement_a_constraint_or_a_standard(
        self, element_type: ElementType
    ) -> None:
        assert is_criterion(element_type, {})
        check_criterion(element_type, {})

    def test_any_element_carrying_a_standard_status_is_a_standard(self) -> None:
        assert is_criterion(ElementType.APPLICATION_COMPONENT, {"standard_status": "retenu"})

    def test_anything_else_is_refused_as_a_criterion(self) -> None:
        assert not is_criterion(ElementType.APPLICATION_COMPONENT, {})
        with pytest.raises(InvalidGovernanceError, match="application_component"):
            check_criterion(ElementType.APPLICATION_COMPONENT, {})

    def test_only_decisions_are_the_approvers(self) -> None:
        assert review_needs_approver(ReviewAction.APPROVE)
        assert review_needs_approver(ReviewAction.REJECT)
        assert not review_needs_approver(ReviewAction.SUBMIT)
        assert not review_needs_approver(ReviewAction.REOPEN)
        assert all(dispensation_needs_approver(d) for d in DispensationDecision)


class TestTexts:
    def test_a_nul_is_refused_without_echo(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="NUL") as refused:
            bounded("secret\x00", "a note", 10)
        assert "secret" not in str(refused.value)

    def test_a_required_text_is_required_and_bounded(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="required"):
            bounded("   ", "a justification", 10, required=True)
        with pytest.raises(InvalidGovernanceError, match="at most 3"):
            bounded("abcd", "a note", 3)
        assert bounded("  ok  ", "a note", 3) == "ok"


class TestAReview:
    def test_a_review_names_a_subject(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="at least one"):
            ComplianceReview.create(title="x", created_by_sub="s", now=FIXED_NOW)

    def test_the_subject_name_is_copied_and_bounded(self) -> None:
        review = ComplianceReview.create(
            title="x",
            created_by_sub="s",
            now=FIXED_NOW,
            subject_element_id=SUBJECT,
            subject_name="n" * 900,
        )
        assert review.subject_name is not None
        assert len(review.subject_name) == 500

    def test_lines_are_written_only_in_a_draft(self) -> None:
        submitted = ReviewRecord(a_review(state=ReviewState.SUBMITTED), (a_line(),))

        with pytest.raises(InvalidTransitionError, match="only a draft"):
            plan_assessments(submitted, [a_line()], now=FIXED_NOW)
        with pytest.raises(InvalidTransitionError, match="only a draft"):
            plan_review_update(submitted, now=FIXED_NOW, title="autre")

    def test_an_approved_review_accepts_nothing(self) -> None:
        approved = ReviewRecord(a_review(state=ReviewState.APPROVED), (a_line(),))

        assert allowed_review_actions(approved.review) == ()
        for action in ReviewAction:
            with pytest.raises(InvalidTransitionError):
                plan_review_transition(
                    approved, action, caller=an_approver(), now=FIXED_NOW, separate_duties=False
                )
        with pytest.raises(InvalidTransitionError):
            check_review_deletable(approved)

    def test_a_draft_and_a_rejected_review_are_deleted(self) -> None:
        check_review_deletable(ReviewRecord(a_review()))
        check_review_deletable(ReviewRecord(a_review(state=ReviewState.REJECTED)))

    def test_an_update_moves_the_revision_and_keeps_what_is_omitted(self) -> None:
        change = plan_review_update(ReviewRecord(a_review()), now=FIXED_NOW, summary="résumé")

        assert change.review.revision == 2
        assert change.review.title == "Revue du CRM"
        assert change.review.summary == "résumé"
        assert change.assessments is None
        renamed = plan_review_update(ReviewRecord(a_review()), now=FIXED_NOW, title="Autre")
        assert renamed.review.title == "Autre"

    def test_a_criterion_is_judged_once(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="once"):
            plan_assessments(ReviewRecord(a_review()), [a_line(), a_line()], now=FIXED_NOW)

    def test_merging_replaces_only_the_criteria_named(self) -> None:
        other = a_line(criterion_element_id=uuid4(), criterion_name="Autre")
        record = ReviewRecord(a_review(), (a_line(), other))

        change = plan_assessments(
            record, [a_line(ComplianceLevel.NON_CONFORMANT)], now=FIXED_NOW, merge=True
        )

        assert change.assessments is not None
        levels = {a.criterion_name: a.level for a in change.assessments}
        assert levels == {
            "Autre": ComplianceLevel.CONFORMANT,
            "Données maîtres uniques": ComplianceLevel.NON_CONFORMANT,
        }
        assert change.applied_to(record).assessments == change.assessments

    def test_the_two_hundred_and_first_criterion_is_refused(self) -> None:
        lines = [a_line(criterion_element_id=uuid4()) for _ in range(MAX_REVIEW_CRITERIA + 1)]
        with pytest.raises(InvalidGovernanceError, match=str(MAX_REVIEW_CRITERIA)):
            plan_assessments(ReviewRecord(a_review()), lines, now=FIXED_NOW)

    def test_an_empty_review_is_not_submitted(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="no criterion"):
            plan_review_transition(
                ReviewRecord(a_review()),
                ReviewAction.SUBMIT,
                caller=an_editor(),
                now=FIXED_NOW,
                separate_duties=True,
            )

    def test_submitting_records_who_submitted(self) -> None:
        change = plan_review_transition(
            ReviewRecord(a_review(), (a_line(),)),
            ReviewAction.SUBMIT,
            caller=an_editor(),
            now=FIXED_NOW,
            separate_duties=True,
        )
        assert change.review.state is ReviewState.SUBMITTED
        assert change.review.submitted_by_sub == "editor-1"
        assert change.applied_to(ReviewRecord(a_review(), (a_line(),))).assessments == (a_line(),)

    def test_an_approver_cannot_decide_what_they_submitted(self) -> None:
        mine = ReviewRecord(
            a_review(state=ReviewState.SUBMITTED, submitted_by_sub="approver-1"), (a_line(),)
        )
        with pytest.raises(SelfDecisionError, match="you submitted"):
            plan_review_transition(
                mine,
                ReviewAction.APPROVE,
                caller=an_approver(),
                now=FIXED_NOW,
                separate_duties=True,
            )

    def test_an_unknown_author_fails_closed(self) -> None:
        unknown = ReviewRecord(a_review(state=ReviewState.SUBMITTED), (a_line(),))
        with pytest.raises(SelfDecisionError, match="unknown"):
            plan_review_transition(
                unknown,
                ReviewAction.REJECT,
                caller=an_approver(),
                now=FIXED_NOW,
                separate_duties=True,
            )

    def test_separation_off_lets_it_through(self) -> None:
        mine = ReviewRecord(
            a_review(state=ReviewState.SUBMITTED, submitted_by_sub="approver-1"), (a_line(),)
        )
        change = plan_review_transition(
            mine,
            ReviewAction.APPROVE,
            caller=an_approver(),
            now=FIXED_NOW,
            separate_duties=False,
            note="vu en comité",
        )
        assert change.review.state is ReviewState.APPROVED
        assert change.review.decided_by_sub == "approver-1"
        assert change.review.decision_note == "vu en comité"

    def test_a_rejected_review_reopens_as_a_blank_draft(self) -> None:
        rejected = ReviewRecord(
            a_review(
                state=ReviewState.REJECTED,
                submitted_by_sub="editor-1",
                decided_by_sub="approver-1",
                decided_at=FIXED_NOW,
                decision_note="incomplet",
            ),
            (a_line(),),
        )
        change = plan_review_transition(
            rejected, ReviewAction.REOPEN, caller=an_editor(), now=FIXED_NOW, separate_duties=True
        )
        assert change.review.state is ReviewState.DRAFT
        assert (change.review.submitted_by_sub, change.review.decided_by_sub) == (None, None)
        assert change.review.decision_note == ""

    def test_a_stale_revision_is_refused(self) -> None:
        with pytest.raises(GovernanceStaleError, match="revision 1"):
            check_review_revision(a_review(), 2)
        check_review_revision(a_review(), 1)


class TestTheOutcome:
    def test_no_line_is_not_assessed(self) -> None:
        result = review_outcome(ReviewRecord(a_review()), (), TODAY)
        assert result.outcome is ReviewOutcome.NOT_ASSESSED

    def test_every_line_passing_is_conformant(self) -> None:
        record = ReviewRecord(a_review(), (a_line(ComplianceLevel.FULLY_CONFORMANT),))
        result = review_outcome(record, (), TODAY)
        assert result.outcome is ReviewOutcome.CONFORMANT
        assert dict(result.counts)[ComplianceLevel.FULLY_CONFORMANT] == 1

    def test_the_outcome_counts_a_non_conformant_line_covered_by_a_dispensation_in_force(
        self,
    ) -> None:
        record = ReviewRecord(a_review(), (a_line(ComplianceLevel.NON_CONFORMANT),))

        assert review_outcome(record, (), TODAY).outcome is ReviewOutcome.NON_CONFORMANT
        covered = review_outcome(record, (a_fact(),), TODAY)
        assert covered.outcome is ReviewOutcome.CONFORMANT_WITH_DISPENSATIONS
        assert (covered.covered, covered.uncovered) == (1, 0)

    def test_the_outcome_changes_the_day_after_expiry(self) -> None:
        record = ReviewRecord(a_review(), (a_line(ComplianceLevel.NON_CONFORMANT),))
        fact = a_fact(expires_on=TODAY)

        assert review_outcome(record, (fact,), TODAY).covered == 1
        tomorrow = TODAY + timedelta(days=1)
        assert review_outcome(record, (fact,), tomorrow).outcome is ReviewOutcome.NON_CONFORMANT

    def test_a_dispensation_for_another_subject_or_criterion_covers_nothing(self) -> None:
        record = ReviewRecord(a_review(), (a_line(ComplianceLevel.NON_CONFORMANT),))
        elsewhere = a_fact(subject_element_id=uuid4())
        other_rule = a_fact(criterion_element_id=uuid4())
        requested = a_fact(state=DispensationState.REQUESTED)

        result = review_outcome(record, (elsewhere, other_rule, requested), TODAY)

        assert result.outcome is ReviewOutcome.NON_CONFORMANT

    def test_an_engagement_review_is_covered_only_by_a_dispensation_naming_it(self) -> None:
        engagement = uuid4()
        review = a_review(subject_element_id=None, engagement_id=engagement)
        record = ReviewRecord(review, (a_line(ComplianceLevel.NON_CONFORMANT),))

        named = a_fact(engagement_id=engagement, review_id=review.id)
        assert review_outcome(record, (named,), TODAY).covered == 1
        assert review_outcome(record, (a_fact(),), TODAY).covered == 0

    def test_citing_the_engagement_does_not_cover_its_reviews(self) -> None:
        """Regression: a dispensation on any element that merely cites the engagement used to
        cover every review of that engagement (security review, lot 4)."""
        engagement = uuid4()
        review = a_review(subject_element_id=None, engagement_id=engagement)
        record = ReviewRecord(review, (a_line(ComplianceLevel.NON_CONFORMANT),))
        elsewhere = a_fact(subject_element_id=uuid4(), engagement_id=engagement)

        result = review_outcome(record, (elsewhere,), TODAY)

        assert result.covered == 0
        assert result.outcome is ReviewOutcome.NON_CONFORMANT

    def test_a_dispensation_naming_another_review_does_not_cover(self) -> None:
        engagement = uuid4()
        review = a_review(subject_element_id=None, engagement_id=engagement)
        record = ReviewRecord(review, (a_line(ComplianceLevel.NON_CONFORMANT),))
        other = a_fact(engagement_id=engagement, review_id=uuid4())

        assert review_outcome(record, (other,), TODAY).covered == 0

    def test_a_line_whose_criterion_was_deleted_is_never_covered(self) -> None:
        line = a_line(ComplianceLevel.NON_CONFORMANT, criterion_element_id=None)
        record = ReviewRecord(a_review(), (line,))
        assert review_outcome(record, (a_fact(),), TODAY).uncovered == 1

    @pytest.mark.parametrize(
        ("states", "expected"),
        [
            ((), DeliverableState.EXPECTED),
            ((ReviewState.DRAFT,), DeliverableState.DRAFT),
            ((ReviewState.REJECTED,), DeliverableState.DRAFT),
            ((ReviewState.DRAFT, ReviewState.SUBMITTED), DeliverableState.IN_REVIEW),
            ((ReviewState.SUBMITTED, ReviewState.APPROVED), DeliverableState.ACCEPTED),
        ],
    )
    def test_the_reviews_of_an_engagement_are_its_compliance_assessment(
        self, states: tuple[ReviewState, ...], expected: DeliverableState
    ) -> None:
        assert reviews_as_deliverable(states) is expected


class TestADispensation:
    def test_the_last_day_still_counts(self) -> None:
        assert not is_expired(TODAY, TODAY)
        assert is_expired(TODAY - timedelta(days=1), TODAY)
        granted = a_dispensation(state=DispensationState.GRANTED, expires_on=TODAY)
        assert granted.in_force(TODAY)
        assert not granted.in_force(TODAY + timedelta(days=1))
        assert granted.expired(TODAY + timedelta(days=1))

    def test_an_expiry_in_the_past_or_today_is_refused(self) -> None:
        for day in (TODAY, TODAY - timedelta(days=1)):
            with pytest.raises(InvalidGovernanceError, match="after today"):
                validate_expiry(day, TODAY)

    def test_an_expiry_past_the_ceiling_is_refused(self) -> None:
        assert validate_expiry(TODAY + timedelta(days=MAX_DISPENSATION_DAYS), TODAY)
        with pytest.raises(InvalidGovernanceError, match=str(MAX_DISPENSATION_DAYS)):
            validate_expiry(TODAY + timedelta(days=MAX_DISPENSATION_DAYS + 1), TODAY)

    def test_a_request_needs_a_justification_and_a_date_to_come(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="justification is required"):
            Dispensation.request(
                subject_element_id=SUBJECT,
                subject_name="CRM",
                criterion_element_id=CRITERION,
                criterion_name="x",
                justification=" ",
                expires_on=TODAY + timedelta(days=1),
                requested_by_sub="s",
                now=FIXED_NOW,
                today=TODAY,
            )

    def test_requested_offers_grant_and_refuse_granted_offers_revoke(self) -> None:
        assert allowed_dispensation_decisions(a_dispensation()) == (
            DispensationDecision.GRANT,
            DispensationDecision.REFUSE,
        )
        granted = a_dispensation(state=DispensationState.GRANTED)
        assert allowed_dispensation_decisions(granted) == (DispensationDecision.REVOKE,)
        for done in (
            DispensationState.REFUSED,
            DispensationState.REVOKED,
            DispensationState.SUPERSEDED,
        ):
            assert allowed_dispensation_decisions(a_dispensation(state=done)) == ()

    def test_granting_confirms_or_changes_the_expiry(self) -> None:
        later = TODAY + timedelta(days=90)
        granted = plan_dispensation_decision(
            a_dispensation(),
            DispensationDecision.GRANT,
            caller=an_approver(),
            now=FIXED_NOW,
            today=TODAY,
            separate_duties=True,
            expires_on=later,
        )
        assert granted.state is DispensationState.GRANTED
        assert granted.expires_on == later
        assert granted.revision == 2
        assert granted.decided_by_sub == "approver-1"

    def test_an_expiry_in_the_past_is_refused_at_grant(self) -> None:
        # Requested a month ago for a fortnight: the date has gone by when it is decided.
        stale = a_dispensation(expires_on=TODAY - timedelta(days=1))
        with pytest.raises(InvalidGovernanceError, match="after today"):
            plan_dispensation_decision(
                stale,
                DispensationDecision.GRANT,
                caller=an_approver(),
                now=FIXED_NOW,
                today=TODAY,
                separate_duties=True,
            )

    def test_an_approver_cannot_decide_what_they_requested(self) -> None:
        mine = a_dispensation(requested_by_sub="approver-1")
        for decision in (DispensationDecision.GRANT, DispensationDecision.REFUSE):
            with pytest.raises(SelfDecisionError):
                plan_dispensation_decision(
                    mine,
                    decision,
                    caller=an_approver(),
                    now=FIXED_NOW,
                    today=TODAY,
                    separate_duties=True,
                )

    def test_revoking_is_not_judged_by_who_requested(self) -> None:
        mine = a_dispensation(state=DispensationState.GRANTED, requested_by_sub="approver-1")
        revoked = plan_dispensation_decision(
            mine,
            DispensationDecision.REVOKE,
            caller=an_approver(),
            now=FIXED_NOW,
            today=TODAY,
            separate_duties=True,
            note="le fournisseur a livré",
        )
        assert revoked.state is DispensationState.REVOKED

    def test_a_decision_the_state_does_not_offer_is_refused(self) -> None:
        with pytest.raises(InvalidTransitionError, match="cannot be revoked"):
            plan_dispensation_decision(
                a_dispensation(),
                DispensationDecision.REVOKE,
                caller=an_approver(),
                now=FIXED_NOW,
                today=TODAY,
                separate_duties=False,
            )

    def test_a_stale_revision_is_refused(self) -> None:
        with pytest.raises(GovernanceStaleError):
            check_dispensation_revision(a_dispensation(), 3)
        check_dispensation_revision(a_dispensation(), 1)

    def test_a_dispensation_whose_subject_or_criterion_is_gone_is_not_granted(self) -> None:
        """Review M1: a `NULL` pair would supersede what it does not name."""
        for gone in (
            a_dispensation(criterion_element_id=None),
            a_dispensation(subject_element_id=None),
        ):
            with pytest.raises(InvalidGovernanceError, match="no longer"):
                plan_dispensation_decision(
                    gone,
                    DispensationDecision.GRANT,
                    caller=an_approver(),
                    now=FIXED_NOW,
                    today=TODAY,
                    separate_duties=True,
                )
        refused = plan_dispensation_decision(
            a_dispensation(criterion_element_id=None),
            DispensationDecision.REFUSE,
            caller=an_approver(),
            now=FIXED_NOW,
            today=TODAY,
            separate_duties=True,
        )
        assert refused.state is DispensationState.REFUSED

    def test_a_fact_is_in_force_until_its_last_day(self) -> None:
        assert a_fact(expires_on=TODAY).in_force(TODAY)
        assert not a_fact(expires_on=TODAY - timedelta(days=1)).in_force(TODAY)
        assert not a_fact(state=DispensationState.REVOKED).in_force(TODAY)


class TestSeparation:
    def test_separation_off_lets_anyone_through(self) -> None:
        guard_separation(None, an_approver(), separate_duties=False)
        guard_separation("approver-1", an_approver(), separate_duties=False)

    def test_someone_else_decides(self) -> None:
        guard_separation("editor-1", an_approver(), separate_duties=True)


class TestTheScopeOfARequest:
    """A dispensation names one subject, one criterion and, optionally, the engagement and the
    review it answers; they must agree (security review, lot 4)."""

    def test_a_review_of_another_subject_is_refused(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="review"):
            check_dispensation_scope(
                subject_element_id=uuid4(),
                criterion_element_id=CRITERION,
                engagement_id=None,
                review=ReviewRecord(a_review(), (a_line(),)),
                subject_in_engagement=None,
            )

    def test_a_criterion_the_review_does_not_judge_is_refused(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="criterion"):
            check_dispensation_scope(
                subject_element_id=SUBJECT,
                criterion_element_id=uuid4(),
                engagement_id=None,
                review=ReviewRecord(a_review(), (a_line(),)),
                subject_in_engagement=None,
            )

    def test_a_review_of_another_engagement_is_refused(self) -> None:
        review = a_review(engagement_id=uuid4())
        with pytest.raises(InvalidGovernanceError, match="engagement"):
            check_dispensation_scope(
                subject_element_id=SUBJECT,
                criterion_element_id=CRITERION,
                engagement_id=uuid4(),
                review=ReviewRecord(review, (a_line(),)),
                subject_in_engagement=True,
            )

    def test_a_subject_outside_the_engagement_is_refused(self) -> None:
        with pytest.raises(InvalidGovernanceError, match="scope"):
            check_dispensation_scope(
                subject_element_id=SUBJECT,
                criterion_element_id=CRITERION,
                engagement_id=uuid4(),
                review=None,
                subject_in_engagement=False,
            )

    def test_an_engagement_review_needs_its_subject_in_scope(self) -> None:
        engagement = uuid4()
        review = a_review(subject_element_id=None, subject_name=None, engagement_id=engagement)
        with pytest.raises(InvalidGovernanceError, match="scope"):
            check_dispensation_scope(
                subject_element_id=uuid4(),
                criterion_element_id=CRITERION,
                engagement_id=None,
                review=ReviewRecord(review, (a_line(),)),
                subject_in_engagement=False,
            )

    def test_a_review_whose_engagement_is_gone_cannot_be_cited(self) -> None:
        """Review B1: its engagement deleted, the review judges nothing left to scope a request."""
        orphan = a_review(subject_element_id=None, subject_name=None, engagement_name="Refonte")
        with pytest.raises(InvalidGovernanceError, match="no longer"):
            check_dispensation_scope(
                subject_element_id=SUBJECT,
                criterion_element_id=CRITERION,
                engagement_id=None,
                review=ReviewRecord(orphan, (a_line(),)),
                subject_in_engagement=None,
            )

    def test_a_review_whose_element_is_gone_cannot_be_cited(self) -> None:
        """Its subject deleted, it must not pass for a review of its engagement alone."""
        gone = a_review(subject_element_id=None, engagement_id=uuid4())
        with pytest.raises(InvalidGovernanceError, match="no longer"):
            check_dispensation_scope(
                subject_element_id=SUBJECT,
                criterion_element_id=CRITERION,
                engagement_id=None,
                review=ReviewRecord(gone, (a_line(),)),
                subject_in_engagement=True,
            )

    def test_what_agrees_passes(self) -> None:
        engagement = uuid4()
        review = a_review(engagement_id=engagement)
        check_dispensation_scope(
            subject_element_id=SUBJECT,
            criterion_element_id=CRITERION,
            engagement_id=engagement,
            review=ReviewRecord(review, (a_line(),)),
            subject_in_engagement=True,
        )
        check_dispensation_scope(
            subject_element_id=SUBJECT,
            criterion_element_id=CRITERION,
            engagement_id=None,
            review=None,
            subject_in_engagement=None,
        )
