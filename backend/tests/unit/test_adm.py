"""The ADM engagement rules: pure, no store, no clock (docs/adr/0083, 0084)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from ea.domain.adm import (
    EVIDENCE_TYPES,
    EXPECTATIONS,
    MAX_ENGAGEMENT_DELIVERABLES,
    MAX_PHASE_ITERATIONS,
    PHASE_ORDER,
    Deliverable,
    DeliverableAction,
    DeliverableKind,
    DeliverableSource,
    DeliverableState,
    Engagement,
    EngagementAction,
    EngagementState,
    EngagementStatus,
    MemberRole,
    Phase,
    PhaseAction,
    PhaseRun,
    PhaseState,
    RunState,
    allowed_engagement_actions,
    allowed_phase_actions,
    board_of,
    check_evidence,
    check_member_type,
    check_revision,
    deliverable_state,
    kind_state,
    missing_deliverables,
    needs_approver,
    out_of_order,
    phase_state,
    plan_engagement_transition,
    plan_link,
    plan_members,
    plan_phase_transition,
    plan_unlink,
    plan_waiver,
)
from ea.domain.approval import ApprovalState
from ea.domain.archimate import ElementType
from ea.domain.errors import (
    DuplicateEngagementError,
    EngagementNotFoundError,
    EngagementStaleError,
    InvalidEngagementError,
    InvalidTransitionError,
    PhaseIncompleteError,
)

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def an_engagement(**overrides: object) -> Engagement:
    engagement = Engagement.create(
        name="Refonte facturation",
        scope_package_id=uuid4(),
        created_by_sub="editor-1",
        now=NOW,
    )
    return replace(engagement, **overrides)  # type: ignore[arg-type]


def a_state(
    *,
    status: EngagementStatus = EngagementStatus.ACTIVE,
    runs: tuple[PhaseRun, ...] = (),
    deliverables: tuple[Deliverable, ...] = (),
) -> EngagementState:
    return EngagementState(
        engagement=an_engagement(status=status), runs=runs, deliverables=deliverables, members=()
    )


def a_run(phase: Phase, state: RunState = RunState.IN_PROGRESS, iteration: int = 1) -> PhaseRun:
    return PhaseRun(
        id=uuid4(),
        phase=phase,
        iteration=iteration,
        state=state,
        started_at=NOW,
        ended_at=None if state is RunState.IN_PROGRESS else NOW,
        note="",
        by_sub="editor-1",
    )


def evidence(kind: DeliverableKind, approval: ApprovalState = ApprovalState.DRAFT) -> Deliverable:
    return Deliverable(
        id=uuid4(),
        kind=kind,
        element_id=uuid4(),
        waived_reason=None,
        created_at=NOW,
        by_sub="editor-1",
        element_name="Vision 2027",
        element_type=ElementType.CONTRACT
        if kind is DeliverableKind.ARCHITECTURE_CONTRACT
        else ElementType.DELIVERABLE,
        approval=approval,
    )


def a_waiver(kind: DeliverableKind) -> Deliverable:
    return Deliverable(
        id=uuid4(),
        kind=kind,
        element_id=None,
        waived_reason="hors périmètre",
        created_at=NOW,
        by_sub="editor-1",
    )


def advance(
    state: EngagementState, phase: Phase, action: PhaseAction, note: str = ""
) -> EngagementState:
    change = plan_phase_transition(state, phase, action, now=LATER, by_sub="editor-1", note=note)
    return change.applied_to(state)


class TestThePhases:
    def test_a_phase_with_no_run_is_not_started(self) -> None:
        assert phase_state(a_state().runs, Phase.B) is PhaseState.NOT_STARTED

    def test_starting_opens_the_first_iteration(self) -> None:
        state = advance(a_state(), Phase.A, PhaseAction.START)

        assert phase_state(state.runs, Phase.A) is PhaseState.IN_PROGRESS
        [run] = state.runs
        assert (run.iteration, run.started_at, run.by_sub) == (1, LATER, "editor-1")
        assert state.engagement.revision == 2

    def test_starting_twice_is_refused(self) -> None:
        state = advance(a_state(), Phase.A, PhaseAction.START)

        with pytest.raises(InvalidTransitionError):
            advance(state, Phase.A, PhaseAction.START)

    def test_completing_needs_the_phase_in_progress(self) -> None:
        with pytest.raises(InvalidTransitionError):
            advance(a_state(), Phase.B, PhaseAction.COMPLETE)

    def test_skipping_is_only_for_a_phase_not_started(self) -> None:
        skipped = advance(a_state(), Phase.H, PhaseAction.SKIP)
        assert phase_state(skipped.runs, Phase.H) is PhaseState.SKIPPED

        started = advance(a_state(), Phase.B, PhaseAction.START)
        with pytest.raises(InvalidTransitionError):
            advance(started, Phase.B, PhaseAction.SKIP)

    def test_restarting_a_completed_phase_opens_the_next_iteration(self) -> None:
        state = a_state(runs=(a_run(Phase.B, RunState.COMPLETED),))

        state = advance(state, Phase.B, PhaseAction.START)

        assert [(r.iteration, r.state) for r in state.runs] == [
            (1, RunState.COMPLETED),
            (2, RunState.IN_PROGRESS),
        ]

    def test_restarting_a_skipped_phase_opens_the_next_iteration_too(self) -> None:
        state = advance(
            a_state(runs=(a_run(Phase.H, RunState.SKIPPED),)), Phase.H, PhaseAction.START
        )

        assert max(r.iteration for r in state.runs) == 2

    def test_a_twenty_first_iteration_is_refused(self) -> None:
        runs = tuple(
            a_run(Phase.C, RunState.COMPLETED, iteration=i)
            for i in range(1, MAX_PHASE_ITERATIONS + 1)
        )

        with pytest.raises(InvalidTransitionError, match=str(MAX_PHASE_ITERATIONS)):
            advance(a_state(runs=runs), Phase.C, PhaseAction.START)

    @pytest.mark.parametrize(
        "status", [EngagementStatus.DRAFT, EngagementStatus.CLOSED, EngagementStatus.CANCELLED]
    )
    def test_nothing_moves_on_an_engagement_that_is_not_active(
        self, status: EngagementStatus
    ) -> None:
        state = a_state(status=status)

        assert allowed_phase_actions(state, Phase.A) == ()
        with pytest.raises(InvalidTransitionError, match="active"):
            advance(state, Phase.A, PhaseAction.START)

    def test_requirements_management_is_neither_skipped_nor_completed_by_hand(self) -> None:
        state = a_state(runs=(a_run(Phase.REQUIREMENTS),))

        assert allowed_phase_actions(state, Phase.REQUIREMENTS) == ()
        for action in PhaseAction:
            with pytest.raises(InvalidTransitionError, match="continuous"):
                advance(state, Phase.REQUIREMENTS, action)

    def test_starting_d_before_b_is_allowed_and_flagged_out_of_order(self) -> None:
        state = advance(a_state(), Phase.D, PhaseAction.START)

        assert phase_state(state.runs, Phase.D) is PhaseState.IN_PROGRESS
        assert out_of_order(state.runs, Phase.D)
        assert not out_of_order(state.runs, Phase.PRELIMINARY)

    def test_a_skipped_earlier_phase_is_not_out_of_order(self) -> None:
        runs = (*tuple(a_run(p, RunState.SKIPPED) for p in PHASE_ORDER[:3]), a_run(Phase.C))

        assert not out_of_order(runs, Phase.C)

    def test_several_phases_may_be_in_progress_together(self) -> None:
        state = a_state()
        for phase in (Phase.B, Phase.C, Phase.D):
            state = advance(state, phase, PhaseAction.START)

        assert all(
            phase_state(state.runs, p) is PhaseState.IN_PROGRESS
            for p in (Phase.B, Phase.C, Phase.D)
        )

    def test_completing_records_the_end_and_the_note(self) -> None:
        state = advance(a_state(), Phase.PRELIMINARY, PhaseAction.START)

        state = advance(state, Phase.PRELIMINARY, PhaseAction.COMPLETE, note="cadre adapté")

        [run] = state.runs
        assert (run.state, run.ended_at, run.note) == (RunState.COMPLETED, LATER, "cadre adapté")

    def test_a_note_with_a_nul_is_refused_without_echoing_it(self) -> None:
        with pytest.raises(InvalidEngagementError) as refused:
            advance(a_state(), Phase.A, PhaseAction.START, note="secret\x00")

        assert "secret" not in str(refused.value)


class TestTheCheckpoint:
    def test_completing_a_is_blocked_until_the_vision_is_accepted(self) -> None:
        state = a_state(
            runs=(a_run(Phase.A),),
            deliverables=(
                evidence(DeliverableKind.ARCHITECTURE_VISION, ApprovalState.IN_REVIEW),
                evidence(DeliverableKind.STATEMENT_OF_ARCHITECTURE_WORK, ApprovalState.APPROVED),
            ),
        )

        with pytest.raises(PhaseIncompleteError) as refused:
            advance(state, Phase.A, PhaseAction.COMPLETE)

        assert refused.value.missing == ("architecture_vision",)

    def test_an_accepted_vision_and_statement_complete_a(self) -> None:
        state = a_state(
            runs=(a_run(Phase.A),),
            deliverables=(
                evidence(DeliverableKind.ARCHITECTURE_VISION, ApprovalState.APPROVED),
                evidence(DeliverableKind.STATEMENT_OF_ARCHITECTURE_WORK, ApprovalState.APPROVED),
            ),
        )

        assert phase_state(advance(state, Phase.A, PhaseAction.COMPLETE).runs, Phase.A) is (
            PhaseState.COMPLETED
        )

    def test_present_is_enough_where_present_is_asked(self) -> None:
        deliverables = (
            evidence(DeliverableKind.ARCHITECTURE_DEFINITION_DOCUMENT),
            evidence(DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION),
        )

        assert missing_deliverables(Phase.B, deliverables) == ()
        assert missing_deliverables(Phase.B, ()) == (
            DeliverableKind.ARCHITECTURE_DEFINITION_DOCUMENT,
            DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
        )

    def test_a_waived_deliverable_counts_as_met(self) -> None:
        deliverables = (
            a_waiver(DeliverableKind.ARCHITECTURE_VISION),
            evidence(DeliverableKind.STATEMENT_OF_ARCHITECTURE_WORK, ApprovalState.APPROVED),
        )

        assert missing_deliverables(Phase.A, deliverables) == ()

    def test_the_preliminary_phase_and_h_expect_nothing_blocking(self) -> None:
        assert missing_deliverables(Phase.PRELIMINARY, ()) == ()
        assert missing_deliverables(Phase.H, ()) == ()

    def test_g_waits_for_an_accepted_contract(self) -> None:
        assert missing_deliverables(Phase.G, ()) == (DeliverableKind.ARCHITECTURE_CONTRACT,)

    def test_completing_g_and_closing_or_reopening_are_the_approvers(self) -> None:
        assert needs_approver(Phase.G, PhaseAction.COMPLETE)
        assert not needs_approver(Phase.G, PhaseAction.START)
        assert not needs_approver(Phase.F, PhaseAction.COMPLETE)
        assert needs_approver(None, EngagementAction.CLOSE)
        assert needs_approver(None, EngagementAction.REOPEN)
        assert not needs_approver(None, EngagementAction.ACTIVATE)

    def test_cancelling_an_active_engagement_is_the_approvers_a_draft_the_editors(self) -> None:
        # Irreversible, and it opens the deletion: on a running project it is an approval.
        assert needs_approver(None, EngagementAction.CANCEL, status=EngagementStatus.ACTIVE)
        assert not needs_approver(None, EngagementAction.CANCEL, status=EngagementStatus.DRAFT)
        offered = board_of(a_state(status=EngagementStatus.ACTIVE)).actions
        assert (EngagementAction.CANCEL, True) in offered
        offered = board_of(a_state(status=EngagementStatus.DRAFT)).actions
        assert (EngagementAction.CANCEL, False) in offered


class TestTheDeliverables:
    @pytest.mark.parametrize(
        ("approval", "expected"),
        [
            (ApprovalState.DRAFT, DeliverableState.DRAFT),
            (ApprovalState.IN_REVIEW, DeliverableState.IN_REVIEW),
            (ApprovalState.APPROVED, DeliverableState.ACCEPTED),
        ],
    )
    def test_a_deliverable_state_follows_its_element_review(
        self, approval: ApprovalState, expected: DeliverableState
    ) -> None:
        assert deliverable_state(evidence(DeliverableKind.ARCHITECTURE_ROADMAP, approval)) is (
            expected
        )

    def test_a_kind_reads_as_its_best_evidence(self) -> None:
        kind = DeliverableKind.ARCHITECTURE_ROADMAP
        both = (evidence(kind), evidence(kind, ApprovalState.APPROVED))

        assert kind_state(both, kind) is DeliverableState.ACCEPTED
        assert kind_state((), kind) is DeliverableState.EXPECTED
        assert kind_state((a_waiver(kind),), kind) is DeliverableState.WAIVED

    def test_a_contract_is_evidenced_by_a_contract_element(self) -> None:
        check_evidence(DeliverableKind.ARCHITECTURE_CONTRACT, ElementType.CONTRACT)
        with pytest.raises(InvalidEngagementError, match="contract"):
            check_evidence(DeliverableKind.ARCHITECTURE_CONTRACT, ElementType.DELIVERABLE)
        with pytest.raises(InvalidEngagementError, match="deliverable"):
            check_evidence(DeliverableKind.ARCHITECTURE_VISION, ElementType.NODE)

    def test_the_register_kinds_are_never_linked(self) -> None:
        with pytest.raises(InvalidEngagementError, match="register"):
            check_evidence(DeliverableKind.COMPLIANCE_ASSESSMENT, ElementType.DELIVERABLE)

    def test_linking_twice_the_same_element_for_the_same_kind_is_refused(self) -> None:
        linked = evidence(DeliverableKind.ARCHITECTURE_VISION)
        state = a_state(deliverables=(linked,))

        with pytest.raises(DuplicateEngagementError):
            plan_link(state, replace(linked, id=uuid4()), now=LATER)

    def test_a_waiver_needs_a_reason_and_only_one_per_kind(self) -> None:
        state = a_state()
        with pytest.raises(InvalidEngagementError, match="reason"):
            plan_waiver(state, DeliverableKind.ARCHITECTURE_VISION, "  ", now=LATER, by_sub="e")

        waived = plan_waiver(
            state, DeliverableKind.ARCHITECTURE_VISION, "hors périmètre", now=LATER, by_sub="e"
        ).applied_to(state)
        with pytest.raises(DuplicateEngagementError):
            plan_waiver(
                waived, DeliverableKind.ARCHITECTURE_VISION, "encore", now=LATER, by_sub="e"
            )

    def test_the_two_hundred_and_first_deliverable_is_refused(self) -> None:
        kind = DeliverableKind.ARCHITECTURE_ROADMAP
        state = a_state(
            deliverables=tuple(evidence(kind) for _ in range(MAX_ENGAGEMENT_DELIVERABLES))
        )

        with pytest.raises(InvalidEngagementError, match=str(MAX_ENGAGEMENT_DELIVERABLES)):
            plan_link(state, evidence(kind), now=LATER)

    def test_unlinking_names_a_deliverable_of_this_engagement(self) -> None:
        linked = evidence(DeliverableKind.ARCHITECTURE_VISION)
        state = a_state(deliverables=(linked,))

        assert plan_unlink(state, linked.id, now=LATER).applied_to(state).deliverables == ()
        with pytest.raises(EngagementNotFoundError):
            plan_unlink(state, uuid4(), now=LATER)

    def test_nothing_is_linked_to_a_closed_engagement(self) -> None:
        state = a_state(status=EngagementStatus.CLOSED)

        with pytest.raises(InvalidTransitionError):
            plan_link(state, evidence(DeliverableKind.ARCHITECTURE_VISION), now=LATER)


class TestTheEngagement:
    def test_it_starts_as_a_draft_at_revision_one(self) -> None:
        engagement = an_engagement()

        assert (engagement.status, engagement.revision) == (EngagementStatus.DRAFT, 1)

    @pytest.mark.parametrize("name", ["", "   ", "x" * 201, "a\x00b"])
    def test_a_name_is_one_to_two_hundred_characters(self, name: str) -> None:
        with pytest.raises(InvalidEngagementError):
            Engagement.create(name=name, scope_package_id=uuid4(), created_by_sub="e", now=NOW)

    def test_activating_starts_requirements_management(self) -> None:
        state = a_state(status=EngagementStatus.DRAFT)

        state = plan_engagement_transition(
            state, EngagementAction.ACTIVATE, now=LATER, by_sub="e"
        ).applied_to(state)

        assert state.engagement.status is EngagementStatus.ACTIVE
        assert phase_state(state.runs, Phase.REQUIREMENTS) is PhaseState.IN_PROGRESS

    def test_closing_is_refused_while_a_phase_is_in_progress(self) -> None:
        state = a_state(runs=(a_run(Phase.REQUIREMENTS), a_run(Phase.E)))

        with pytest.raises(InvalidTransitionError, match="in progress"):
            plan_engagement_transition(state, EngagementAction.CLOSE, now=LATER, by_sub="e")

    def test_closing_completes_requirements_management_so_it_waits_for_its_deliverable(
        self,
    ) -> None:
        state = a_state(runs=(a_run(Phase.REQUIREMENTS),), deliverables=())

        with pytest.raises(PhaseIncompleteError) as refused:
            plan_engagement_transition(state, EngagementAction.CLOSE, now=LATER, by_sub="a")

        assert refused.value.missing == ("architecture_requirements_specification",)

    def test_closing_ends_requirements_management_and_reopening_starts_it_again(self) -> None:
        state = a_state(
            runs=(a_run(Phase.REQUIREMENTS),),
            deliverables=(evidence(DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION),),
        )

        closed = plan_engagement_transition(
            state, EngagementAction.CLOSE, now=LATER, by_sub="a"
        ).applied_to(state)
        assert (closed.engagement.status, closed.engagement.closed_at) == (
            EngagementStatus.CLOSED,
            LATER,
        )
        assert phase_state(closed.runs, Phase.REQUIREMENTS) is PhaseState.COMPLETED

        reopened = plan_engagement_transition(
            closed, EngagementAction.REOPEN, now=LATER, by_sub="a"
        ).applied_to(closed)
        assert reopened.engagement.status is EngagementStatus.ACTIVE
        assert reopened.engagement.closed_at is None
        assert [r.iteration for r in reopened.runs] == [1, 2]

    def test_the_lifecycle_offers_what_the_status_allows(self) -> None:
        offered = {
            status: allowed_engagement_actions(a_state(status=status))
            for status in EngagementStatus
        }

        assert offered == {
            EngagementStatus.DRAFT: (EngagementAction.ACTIVATE, EngagementAction.CANCEL),
            EngagementStatus.ACTIVE: (EngagementAction.CLOSE, EngagementAction.CANCEL),
            EngagementStatus.CLOSED: (EngagementAction.REOPEN,),
            EngagementStatus.CANCELLED: (),
        }

    def test_a_stale_revision_is_refused(self) -> None:
        state = a_state()

        check_revision(state, 1)
        with pytest.raises(EngagementStaleError):
            check_revision(state, 2)

    def test_members_are_replaced_per_role_and_deduplicated(self) -> None:
        state = a_state()
        one, two = uuid4(), uuid4()

        change = plan_members(state, MemberRole.STAKEHOLDER, [one, two, one], now=LATER)

        assert change.members == {MemberRole.STAKEHOLDER: (one, two)}

    def test_a_member_must_have_the_type_of_its_role(self) -> None:
        check_member_type(MemberRole.STAKEHOLDER, ElementType.STAKEHOLDER)
        check_member_type(MemberRole.PRINCIPLE, ElementType.PRINCIPLE)
        with pytest.raises(InvalidEngagementError, match="principle"):
            check_member_type(MemberRole.PRINCIPLE, ElementType.STAKEHOLDER)


class TestTheCatalogue:
    def test_every_expectation_names_a_known_phase_and_kind(self) -> None:
        for expectation in EXPECTATIONS:
            assert expectation.phase in Phase
            assert expectation.kind in DeliverableKind
            assert expectation.kind in EVIDENCE_TYPES

    def test_the_register_kinds_never_block(self) -> None:
        register = {k for k in DeliverableKind if k.source is DeliverableSource.REGISTER}

        assert register == {
            DeliverableKind.COMPLIANCE_ASSESSMENT,
            DeliverableKind.CHANGE_REQUEST,
        }
        assert not any(e.kind in register for e in EXPECTATIONS)

    def test_the_cycle_is_preliminary_then_a_to_h(self) -> None:
        assert PHASE_ORDER == (
            Phase.PRELIMINARY,
            Phase.A,
            Phase.B,
            Phase.C,
            Phase.D,
            Phase.E,
            Phase.F,
            Phase.G,
            Phase.H,
        )
        assert Phase.REQUIREMENTS not in PHASE_ORDER


class TestTheBoard:
    def test_each_deliverable_says_what_it_offers(self) -> None:
        kinds = {row.kind: row.actions for row in board_of(a_state()).kinds}
        assert kinds[DeliverableKind.ARCHITECTURE_VISION] == (
            DeliverableAction.LINK,
            DeliverableAction.WAIVE,
        )
        # The register feeds these: they are written in their own section, never linked here.
        assert kinds[DeliverableKind.COMPLIANCE_ASSESSMENT] == ()
        assert kinds[DeliverableKind.CHANGE_REQUEST] == ()

    def test_the_register_kinds_read_what_the_register_says(self) -> None:
        register = {DeliverableKind.COMPLIANCE_ASSESSMENT: DeliverableState.ACCEPTED}

        kinds = {row.kind: row.state for row in board_of(a_state(), register).kinds}

        assert kinds[DeliverableKind.COMPLIANCE_ASSESSMENT] is DeliverableState.ACCEPTED
        assert kinds[DeliverableKind.CHANGE_REQUEST] is DeliverableState.EXPECTED
        assert kinds[DeliverableKind.ARCHITECTURE_VISION] is DeliverableState.EXPECTED

    def test_a_waived_deliverable_offers_a_link_and_no_second_waiver(self) -> None:
        state = a_state(deliverables=(a_waiver(DeliverableKind.ARCHITECTURE_VISION),))
        kinds = {row.kind: row.actions for row in board_of(state).kinds}
        assert kinds[DeliverableKind.ARCHITECTURE_VISION] == (DeliverableAction.LINK,)

    @pytest.mark.parametrize("status", [EngagementStatus.CLOSED, EngagementStatus.CANCELLED])
    def test_a_finished_engagement_offers_nothing_on_its_deliverables(
        self, status: EngagementStatus
    ) -> None:
        assert all(row.actions == () for row in board_of(a_state(status=status)).kinds)

    def test_it_reads_every_phase_with_what_it_offers_and_lacks(self) -> None:
        state = a_state(runs=(a_run(Phase.REQUIREMENTS), a_run(Phase.C)))

        board = board_of(state)

        phases = {row.phase: row for row in board.phases}
        assert list(phases) == [*PHASE_ORDER, Phase.REQUIREMENTS]
        assert phases[Phase.C].state is PhaseState.IN_PROGRESS
        assert phases[Phase.C].out_of_order
        assert phases[Phase.C].actions == ((PhaseAction.COMPLETE, False),)
        assert phases[Phase.C].missing == (
            DeliverableKind.ARCHITECTURE_DEFINITION_DOCUMENT,
            DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
        )
        assert phases[Phase.A].actions == ((PhaseAction.START, False), (PhaseAction.SKIP, False))
        assert board.actions == ((EngagementAction.CLOSE, True), (EngagementAction.CANCEL, True))
        assert {k.kind: k.state for k in board.kinds}[DeliverableKind.ARCHITECTURE_VISION] is (
            DeliverableState.EXPECTED
        )

    def test_g_in_progress_says_its_completion_is_the_approvers(self) -> None:
        board = board_of(a_state(runs=(a_run(Phase.G),)))

        [g] = [row for row in board.phases if row.phase is Phase.G]
        assert g.actions == ((PhaseAction.COMPLETE, True),)


def test_an_id_is_a_uuid() -> None:
    assert isinstance(an_engagement().id, UUID)
