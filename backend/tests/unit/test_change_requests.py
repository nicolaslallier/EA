"""Phase H change requests, pure (docs/adr/0087)."""

from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

import pytest

from ea.domain.adm import DeliverableState
from ea.domain.change_requests import (
    MAX_CHANGE_ELEMENTS,
    ChangeClass,
    ChangeRequest,
    ChangeRequestAction,
    ChangeRequestState,
    Consequence,
    allowed_change_actions,
    change_needs_approver,
    check_change_revision,
    consequence_of,
    plan_change_assessment,
    plan_change_close,
    plan_change_decision,
    requests_as_deliverable,
)
from ea.domain.errors import (
    GovernanceStaleError,
    InvalidGovernanceError,
    InvalidTransitionError,
    SelfDecisionError,
)
from tests.conftest import FIXED_NOW, an_approver


def a_request(**overrides: object) -> ChangeRequest:
    made = ChangeRequest.submit(
        title="Remplacer le CRM",
        requested_by_sub="editor-1",
        now=FIXED_NOW,
        element_ids=[uuid4()],
    )
    return replace(made, **overrides)  # type: ignore[arg-type]


def assessed(**overrides: object) -> ChangeRequest:
    fields: dict[str, object] = {
        "state": ChangeRequestState.ASSESSED,
        "classification": ChangeClass.INCREMENTAL,
    }
    return a_request(**{**fields, **overrides})


def test_each_class_has_its_consequence() -> None:
    assert consequence_of(ChangeClass.SIMPLIFICATION) is Consequence.CHANGE_MANAGEMENT
    assert consequence_of(ChangeClass.INCREMENTAL) is Consequence.PARTIAL_CYCLE
    assert consequence_of(ChangeClass.REARCHITECTING) is Consequence.NEW_CYCLE
    assert a_request().consequence is None
    assert assessed().consequence is Consequence.PARTIAL_CYCLE


def test_a_request_names_its_elements_once_and_within_the_ceiling() -> None:
    twice = uuid4()
    made = ChangeRequest.submit(
        title="x", requested_by_sub="s", now=FIXED_NOW, element_ids=[twice, twice]
    )
    assert [e.element_id for e in made.elements] == [twice]
    with pytest.raises(InvalidGovernanceError, match=str(MAX_CHANGE_ELEMENTS)):
        ChangeRequest.submit(
            title="x",
            requested_by_sub="s",
            now=FIXED_NOW,
            element_ids=[uuid4() for _ in range(MAX_CHANGE_ELEMENTS + 1)],
        )


def test_a_request_needs_a_title() -> None:
    with pytest.raises(InvalidGovernanceError, match="title is required"):
        ChangeRequest.submit(title=" ", requested_by_sub="s", now=FIXED_NOW)


def test_a_request_is_not_assessed_without_a_class() -> None:
    # Without a class nothing may be decided: the only way out of `submitted` is `assess`.
    assert allowed_change_actions(a_request()) == (ChangeRequestAction.ASSESS,)
    with pytest.raises(InvalidTransitionError, match="submitted change request cannot approve"):
        plan_change_decision(
            a_request(),
            ChangeRequestAction.APPROVE,
            caller=an_approver(),
            now=FIXED_NOW,
            separate_duties=False,
        )


def test_assessing_classifies_and_can_be_done_again() -> None:
    first = plan_change_assessment(
        a_request(), ChangeClass.SIMPLIFICATION, "  analyse  ", now=FIXED_NOW
    )
    assert first.state is ChangeRequestState.ASSESSED
    assert first.assessment == "analyse"
    assert first.revision == 2
    again = plan_change_assessment(first, ChangeClass.REARCHITECTING, "", now=FIXED_NOW)
    assert again.classification is ChangeClass.REARCHITECTING


def test_only_an_assessed_request_is_decided() -> None:
    approved = plan_change_decision(
        assessed(),
        ChangeRequestAction.APPROVE,
        caller=an_approver(),
        now=FIXED_NOW,
        separate_duties=True,
        note="comité du 7",
    )
    assert approved.state is ChangeRequestState.APPROVED
    assert approved.decided_by_sub == "approver-1"
    with pytest.raises(InvalidTransitionError):
        plan_change_decision(
            approved,
            ChangeRequestAction.REJECT,
            caller=an_approver(),
            now=FIXED_NOW,
            separate_duties=True,
        )


def test_assess_and_close_are_not_decisions() -> None:
    assert change_needs_approver(ChangeRequestAction.APPROVE)
    assert not change_needs_approver(ChangeRequestAction.CLOSE)
    with pytest.raises(InvalidGovernanceError, match="not a decision"):
        plan_change_decision(
            assessed(),
            ChangeRequestAction.CLOSE,
            caller=an_approver(),
            now=FIXED_NOW,
            separate_duties=True,
        )


def test_an_approver_does_not_decide_their_own_request() -> None:
    with pytest.raises(SelfDecisionError):
        plan_change_decision(
            assessed(requested_by_sub="approver-1"),
            ChangeRequestAction.REJECT,
            caller=an_approver(),
            now=FIXED_NOW,
            separate_duties=True,
        )


def test_approving_a_rearchitecting_only_closes_with_the_engagement_an_editor_opened() -> None:
    approved = replace(
        assessed(classification=ChangeClass.REARCHITECTING), state=ChangeRequestState.APPROVED
    )
    engagement = uuid4()

    closed = plan_change_close(approved, now=FIXED_NOW, resulting_engagement_id=engagement)

    assert closed.state is ChangeRequestState.CLOSED
    assert closed.resulting_engagement_id == engagement
    assert allowed_change_actions(closed) == ()


def test_a_rejected_request_closes_without_an_engagement() -> None:
    rejected = replace(assessed(), state=ChangeRequestState.REJECTED)
    assert plan_change_close(rejected, now=FIXED_NOW).state is ChangeRequestState.CLOSED
    with pytest.raises(InvalidGovernanceError, match="only an approved"):
        plan_change_close(rejected, now=FIXED_NOW, resulting_engagement_id=uuid4())


def test_a_stale_revision_is_refused() -> None:
    with pytest.raises(GovernanceStaleError):
        check_change_revision(a_request(), 2)
    check_change_revision(a_request(), 1)


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        ((), DeliverableState.EXPECTED),
        ((ChangeRequestState.SUBMITTED,), DeliverableState.DRAFT),
        ((ChangeRequestState.SUBMITTED, ChangeRequestState.ASSESSED), DeliverableState.IN_REVIEW),
        ((ChangeRequestState.REJECTED,), DeliverableState.ACCEPTED),
        ((ChangeRequestState.CLOSED, ChangeRequestState.SUBMITTED), DeliverableState.ACCEPTED),
    ],
)
def test_the_requests_of_an_engagement_are_its_change_request_deliverable(
    states: tuple[ChangeRequestState, ...], expected: DeliverableState
) -> None:
    assert requests_as_deliverable(states) is expected
