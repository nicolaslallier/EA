"""ADM engagements: an architecture project walking TOGAF's Architecture Development Method.

See docs/adr/0083 (the engagement) and docs/adr/0084 (a deliverable is an element).

An engagement walks the Preliminary phase, phases A to H, and Requirements Management at the
centre. What is a *dated fact* is stored (the engagement, each run of a phase, each deliverable
linked or waived, each member); what is a *rule* lives here (the phases, the transitions, the
deliverables each phase expects); what *follows* is computed when read (a phase not started, the
state of a deliverable, the transitions offered). Every decision is taken on an
`EngagementState` read under the engagement's row lock, in the transaction that writes.

Pure: no framework, no driver, no clock (`now` is always given).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Final
from uuid import UUID, uuid4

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

MAX_ENGAGEMENT_NAME: Final = 200
MAX_ENGAGEMENT_DESCRIPTION: Final = 2000
MAX_PHASE_NOTE: Final = 2000
MAX_WAIVER_REASON: Final = 2000
#: How many times one phase may be run again: an ADM iterates, it does not loop for ever.
MAX_PHASE_ITERATIONS: Final = 20
MAX_ENGAGEMENT_MEMBERS: Final = 200
MAX_ENGAGEMENT_DELIVERABLES: Final = 200
MAX_ENGAGEMENT_PAGE: Final = 200


class Phase(StrEnum):
    PRELIMINARY = "preliminary"
    A = "a"
    B = "b"
    C = "c"
    D = "d"
    E = "e"
    F = "f"
    G = "g"
    H = "h"
    #: The centre of the cycle: continuous, started and ended with the engagement.
    REQUIREMENTS = "requirements_management"


#: The cycle, in the order TOGAF draws it. Requirements Management is not on it.
PHASE_ORDER: Final = (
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


class RunState(StrEnum):
    """What a stored run of a phase can be. "Not started" is the absence of a run."""

    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"


class PhaseState(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"


class EngagementStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class EngagementAction(StrEnum):
    ACTIVATE = "activate"
    CLOSE = "close"
    REOPEN = "reopen"
    CANCEL = "cancel"


class PhaseAction(StrEnum):
    START = "start"
    COMPLETE = "complete"
    SKIP = "skip"


class DeliverableSource(StrEnum):
    #: An ArchiMate element linked to the engagement (docs/adr/0084).
    ELEMENT = "element"
    #: Read from the governance register — the engagement's compliance reviews and change
    #: requests (docs/adr/0086, 0087): shown, never linked, never blocking.
    REGISTER = "register"


class DeliverableKind(StrEnum):
    ARCHITECTURE_VISION = "architecture_vision"
    STATEMENT_OF_ARCHITECTURE_WORK = "statement_of_architecture_work"
    ARCHITECTURE_DEFINITION_DOCUMENT = "architecture_definition_document"
    ARCHITECTURE_REQUIREMENTS_SPECIFICATION = "architecture_requirements_specification"
    ARCHITECTURE_ROADMAP = "architecture_roadmap"
    IMPLEMENTATION_MIGRATION_PLAN = "implementation_migration_plan"
    ARCHITECTURE_CONTRACT = "architecture_contract"
    COMPLIANCE_ASSESSMENT = "compliance_assessment"
    CHANGE_REQUEST = "change_request"

    @property
    def source(self) -> DeliverableSource:
        return (
            DeliverableSource.REGISTER
            if self in (DeliverableKind.COMPLIANCE_ASSESSMENT, DeliverableKind.CHANGE_REQUEST)
            else DeliverableSource.ELEMENT
        )


class DeliverableAction(StrEnum):
    """What a deliverable of the board offers: link an element, or waive it."""

    LINK = "link"
    WAIVE = "waive"


class DeliverableState(StrEnum):
    EXPECTED = "expected"
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    ACCEPTED = "accepted"
    WAIVED = "waived"


class Minimum(StrEnum):
    #: An element is linked, whatever its review state.
    PRESENT = "present"
    #: An element is linked and approved (docs/adr/0048).
    ACCEPTED = "accepted"


class MemberRole(StrEnum):
    STAKEHOLDER = "stakeholder"
    PRINCIPLE = "principle"


#: The type an element must have to be named in each role. A principle need not carry the
#: stereotype "Principe TOGAF" (docs/adr/0082): the type says what it is, a label adds to it.
MEMBER_TYPES: Final[Mapping[MemberRole, ElementType]] = {
    MemberRole.STAKEHOLDER: ElementType.STAKEHOLDER,
    MemberRole.PRINCIPLE: ElementType.PRINCIPLE,
}

_DELIVERABLE: Final = frozenset({ElementType.DELIVERABLE})
#: Which element types can evidence which deliverable (docs/adr/0084).
EVIDENCE_TYPES: Final[Mapping[DeliverableKind, frozenset[ElementType]]] = {
    **dict.fromkeys(DeliverableKind, _DELIVERABLE),
    DeliverableKind.ARCHITECTURE_CONTRACT: frozenset({ElementType.CONTRACT}),
}


@dataclass(frozen=True, slots=True)
class Expectation:
    phase: Phase
    kind: DeliverableKind
    minimum: Minimum


def _expect(phase: Phase, minimum: Minimum, *kinds: DeliverableKind) -> tuple[Expectation, ...]:
    return tuple(Expectation(phase, kind, minimum) for kind in kinds)


_K = DeliverableKind
_PRESENT, _ACCEPTED = Minimum.PRESENT, Minimum.ACCEPTED
#: What completing each phase waits for — a reading of the outputs TOGAF lists per phase, to be
#: reread against the standard's text (docs/adr/0083). The Preliminary phase's principles are
#: elements named as members, and H's change requests come from the register: neither blocks.
EXPECTATIONS: Final[tuple[Expectation, ...]] = (
    *_expect(Phase.A, _ACCEPTED, _K.ARCHITECTURE_VISION, _K.STATEMENT_OF_ARCHITECTURE_WORK),
    *(
        expectation
        for phase in (Phase.B, Phase.C, Phase.D)
        for expectation in _expect(
            phase,
            _PRESENT,
            _K.ARCHITECTURE_DEFINITION_DOCUMENT,
            _K.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
        )
    ),
    *_expect(Phase.E, _PRESENT, _K.ARCHITECTURE_ROADMAP),
    *_expect(
        Phase.F,
        _ACCEPTED,
        _K.ARCHITECTURE_ROADMAP,
        _K.IMPLEMENTATION_MIGRATION_PLAN,
        _K.ARCHITECTURE_DEFINITION_DOCUMENT,
        _K.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
    ),
    *_expect(Phase.G, _ACCEPTED, _K.ARCHITECTURE_CONTRACT),
    *_expect(Phase.REQUIREMENTS, _PRESENT, _K.ARCHITECTURE_REQUIREMENTS_SPECIFICATION),
)

#: The gestures that need `ea-approver` rather than `ea-editor` (docs/adr/0083, O3): closing
#: or reopening an engagement, and completing G, which is where the Architecture Contract binds.
#: Cancelling an active engagement too (`needs_approver`, by status).
_APPROVER_PHASE_GESTURES: Final = frozenset({(Phase.G, PhaseAction.COMPLETE)})
_APPROVER_ENGAGEMENT_GESTURES: Final = frozenset({EngagementAction.CLOSE, EngagementAction.REOPEN})


def needs_approver(
    phase: Phase | None,
    action: PhaseAction | EngagementAction,
    *,
    status: EngagementStatus | None = None,
) -> bool:
    """Whether this gesture is the approver's: `phase=None` for a gesture on the engagement.

    Cancelling depends on what is cancelled: a draft is the editor's to drop, an active
    engagement is not — cancelling is irreversible and opens its deletion. Without a
    `status`, cancelling is answered as for an active one, the stricter of the two.
    """
    if action is EngagementAction.CANCEL:
        return status is not EngagementStatus.DRAFT
    if isinstance(action, EngagementAction):
        return action in _APPROVER_ENGAGEMENT_GESTURES
    return (phase, action) in _APPROVER_PHASE_GESTURES


# --- The stored facts -----------------------------------------------------------------


def _no_nul(value: str, what: str) -> None:
    # PostgreSQL cannot store a NUL in `text`: refused here, never echoed.
    if "\x00" in value:
        msg = f"{what} cannot contain a NUL character"
        raise InvalidEngagementError(msg)


def _bounded(value: str, what: str, maximum: int, *, required: bool = False) -> str:
    _no_nul(value, what)
    cleaned = value.strip()
    if required and not cleaned:
        msg = f"{what} is required"
        raise InvalidEngagementError(msg)
    if len(cleaned) > maximum:
        msg = f"{what} is at most {maximum} characters"
        raise InvalidEngagementError(msg)
    return cleaned


@dataclass(frozen=True, slots=True)
class Engagement:
    id: UUID
    name: str
    description: str
    status: EngagementStatus
    scope_package_id: UUID
    created_at: datetime
    updated_at: datetime
    created_by_sub: str
    #: Optional: the `work_package` that puts the engagement on the roadmap (docs/adr/0061).
    work_package_id: UUID | None = None
    revision: int = 1
    closed_at: datetime | None = None

    @classmethod
    def create(
        cls,
        *,
        name: str,
        scope_package_id: UUID,
        created_by_sub: str,
        now: datetime,
        description: str = "",
        work_package_id: UUID | None = None,
    ) -> Engagement:
        return cls(
            id=uuid4(),
            name=_bounded(name, "an engagement name", MAX_ENGAGEMENT_NAME, required=True),
            description=_bounded(
                description, "an engagement description", MAX_ENGAGEMENT_DESCRIPTION
            ),
            status=EngagementStatus.DRAFT,
            scope_package_id=scope_package_id,
            work_package_id=work_package_id,
            created_at=now,
            updated_at=now,
            created_by_sub=created_by_sub,
        )


@dataclass(frozen=True, slots=True)
class PhaseRun:
    """One run of one phase: its iteration, and how it ended (or that it has not)."""

    id: UUID
    phase: Phase
    iteration: int
    state: RunState
    started_at: datetime
    ended_at: datetime | None
    note: str
    by_sub: str


@dataclass(frozen=True, slots=True)
class Deliverable:
    """An element linked as a deliverable, or a waiver of one kind with its reason.

    The element's name, type and review state are *read* with the row (joined), never stored:
    the state of a deliverable is its element's review (docs/adr/0084).
    """

    id: UUID
    kind: DeliverableKind
    element_id: UUID | None
    waived_reason: str | None
    created_at: datetime
    by_sub: str
    element_name: str | None = None
    element_type: ElementType | None = None
    approval: ApprovalState | None = None


@dataclass(frozen=True, slots=True)
class Member:
    role: MemberRole
    element_id: UUID
    name: str = ""


@dataclass(frozen=True, slots=True)
class EngagementSummary:
    id: UUID
    name: str
    status: EngagementStatus
    scope_package_id: UUID
    updated_at: datetime
    #: The phases of the cycle in progress, in cycle order.
    in_progress: tuple[Phase, ...]


@dataclass(frozen=True, slots=True)
class EngagementState:
    """Everything about one engagement, as read together (under its lock, when writing)."""

    engagement: Engagement
    runs: tuple[PhaseRun, ...]
    deliverables: tuple[Deliverable, ...]
    members: tuple[Member, ...]


@dataclass(frozen=True, slots=True)
class EngagementChange:
    """What one use case writes: the engagement as it must be stored (its revision moved on),
    and the rows to add, replace or remove. `members` replaces the roles it names."""

    engagement: Engagement
    runs_added: tuple[PhaseRun, ...] = ()
    runs_ended: tuple[PhaseRun, ...] = ()
    deliverables_added: tuple[Deliverable, ...] = ()
    deliverables_removed: tuple[UUID, ...] = ()
    members: Mapping[MemberRole, tuple[UUID, ...]] = field(default_factory=dict)

    def applied_to(self, state: EngagementState) -> EngagementState:
        """The state this change leaves — what the repository writes, said in memory."""
        ended = {run.id: run for run in self.runs_ended}
        runs = tuple(ended.get(run.id, run) for run in state.runs) + self.runs_added
        removed = set(self.deliverables_removed)
        deliverables = (
            tuple(d for d in state.deliverables if d.id not in removed) + self.deliverables_added
        )
        members = tuple(m for m in state.members if m.role not in self.members) + tuple(
            Member(role, element_id) for role, ids in self.members.items() for element_id in ids
        )
        return EngagementState(self.engagement, runs, deliverables, members)


@dataclass(frozen=True, slots=True)
class EngagementWrite:
    """A write as the repository did it: the state it locked, and the change it applied."""

    before: EngagementState
    change: EngagementChange


# --- Reading a state --------------------------------------------------------------------


def runs_of(runs: Iterable[PhaseRun], phase: Phase) -> tuple[PhaseRun, ...]:
    return tuple(sorted((r for r in runs if r.phase is phase), key=lambda r: r.iteration))


def current_run(runs: Iterable[PhaseRun], phase: Phase) -> PhaseRun | None:
    """The last iteration of the phase, or `None` when it was never started nor skipped."""
    mine = runs_of(runs, phase)
    return mine[-1] if mine else None


def phase_state(runs: Iterable[PhaseRun], phase: Phase) -> PhaseState:
    run = current_run(runs, phase)
    return PhaseState.NOT_STARTED if run is None else PhaseState(run.state.value)


def out_of_order(runs: Sequence[PhaseRun], phase: Phase) -> bool:
    """A phase of the cycle started while an earlier one was never started nor skipped.

    Advice, never a refusal: TOGAF says the ADM is adapted, and B, C and D run together.
    """
    if phase not in PHASE_ORDER or phase_state(runs, phase) is PhaseState.NOT_STARTED:
        return False
    earlier = PHASE_ORDER[: PHASE_ORDER.index(phase)]
    return any(phase_state(runs, p) is PhaseState.NOT_STARTED for p in earlier)


_FROM_REVIEW: Final[Mapping[ApprovalState, DeliverableState]] = {
    ApprovalState.DRAFT: DeliverableState.DRAFT,
    ApprovalState.IN_REVIEW: DeliverableState.IN_REVIEW,
    ApprovalState.APPROVED: DeliverableState.ACCEPTED,
}
#: Best first: what a kind reads as when several rows evidence it.
_RANK: Final = (
    DeliverableState.WAIVED,
    DeliverableState.ACCEPTED,
    DeliverableState.IN_REVIEW,
    DeliverableState.DRAFT,
    DeliverableState.EXPECTED,
)


def deliverable_state(deliverable: Deliverable) -> DeliverableState:
    """A waiver is waived; an element's deliverable is what its review says."""
    if deliverable.element_id is None:
        return DeliverableState.WAIVED
    return _FROM_REVIEW[deliverable.approval or ApprovalState.DRAFT]


def kind_state(deliverables: Iterable[Deliverable], kind: DeliverableKind) -> DeliverableState:
    found = {deliverable_state(d) for d in deliverables if d.kind is kind}
    return next((state for state in _RANK if state in found), DeliverableState.EXPECTED)


def _meets(state: DeliverableState, minimum: Minimum) -> bool:
    if state in (DeliverableState.WAIVED, DeliverableState.ACCEPTED):
        return True
    return minimum is Minimum.PRESENT and state is not DeliverableState.EXPECTED


def missing_deliverables(
    phase: Phase, deliverables: Sequence[Deliverable]
) -> tuple[DeliverableKind, ...]:
    """The kinds this phase still waits for, in catalogue order."""
    return tuple(
        e.kind
        for e in EXPECTATIONS
        if e.phase is phase and not _meets(kind_state(deliverables, e.kind), e.minimum)
    )


def allowed_phase_actions(state: EngagementState, phase: Phase) -> tuple[PhaseAction, ...]:
    """What may be done to this phase now — not who may: see `needs_approver`."""
    if state.engagement.status is not EngagementStatus.ACTIVE or phase is Phase.REQUIREMENTS:
        return ()
    current = phase_state(state.runs, phase)
    if current is PhaseState.IN_PROGRESS:
        return (PhaseAction.COMPLETE,)
    if current is PhaseState.NOT_STARTED:
        return (PhaseAction.START, PhaseAction.SKIP)
    return (PhaseAction.START,)


def allowed_engagement_actions(state: EngagementState) -> tuple[EngagementAction, ...]:
    return {
        EngagementStatus.DRAFT: (EngagementAction.ACTIVATE, EngagementAction.CANCEL),
        EngagementStatus.ACTIVE: (EngagementAction.CLOSE, EngagementAction.CANCEL),
        EngagementStatus.CLOSED: (EngagementAction.REOPEN,),
        EngagementStatus.CANCELLED: (),
    }[state.engagement.status]


def allowed_deliverable_actions(
    state: EngagementState, kind: DeliverableKind
) -> tuple[DeliverableAction, ...]:
    """What `plan_link` and `plan_waiver` would accept for this kind, without a candidate.

    Nothing on a closed or cancelled engagement, nothing for a kind the register brings
    (a review or a change request, written in its own section), and no second waiver.
    """
    if state.engagement.status in (EngagementStatus.CLOSED, EngagementStatus.CANCELLED):
        return ()
    if kind.source is DeliverableSource.REGISTER:
        return ()
    waived = any(d.kind is kind and d.element_id is None for d in state.deliverables)
    return (
        (DeliverableAction.LINK,) if waived else (DeliverableAction.LINK, DeliverableAction.WAIVE)
    )


def check_revision(state: EngagementState, expected: int) -> None:
    if state.engagement.revision != expected:
        msg = (
            f"the engagement is at revision {state.engagement.revision}, not {expected}: "
            "read it again"
        )
        raise EngagementStaleError(msg)


def check_member_type(role: MemberRole, element_type: ElementType) -> None:
    wanted = MEMBER_TYPES[role]
    if element_type is not wanted:
        msg = f"a {role.value} of an engagement is a `{wanted.value}` element"
        raise InvalidEngagementError(msg)


def check_evidence(kind: DeliverableKind, element_type: ElementType) -> None:
    if kind.source is DeliverableSource.REGISTER:
        msg = f"a {kind.value} comes from the governance register: it is not linked here"
        raise InvalidEngagementError(msg)
    wanted = EVIDENCE_TYPES[kind]
    if element_type not in wanted:
        names = ", ".join(sorted(f"`{t.value}`" for t in wanted))
        msg = f"a {kind.value} is evidenced by a {names} element"
        raise InvalidEngagementError(msg)


# --- Planning a write ---------------------------------------------------------------------


def _moved_on(engagement: Engagement, now: datetime, **changes: object) -> Engagement:
    return replace(engagement, revision=engagement.revision + 1, updated_at=now, **changes)  # type: ignore[arg-type]


def _open(state: EngagementState, what: str) -> None:
    """Members and deliverables change on a draft or an active engagement only."""
    if state.engagement.status in (EngagementStatus.CLOSED, EngagementStatus.CANCELLED):
        msg = f"a {state.engagement.status.value} engagement takes no {what}: reopen it first"
        raise InvalidTransitionError(msg)


def _new_run(
    runs: Sequence[PhaseRun],
    phase: Phase,
    *,
    now: datetime,
    by_sub: str,
    note: str = "",
    state: RunState = RunState.IN_PROGRESS,
) -> PhaseRun:
    previous = current_run(runs, phase)
    iteration = 1 if previous is None else previous.iteration + 1
    if iteration > MAX_PHASE_ITERATIONS:
        msg = f"a phase is run at most {MAX_PHASE_ITERATIONS} times in one engagement"
        raise InvalidTransitionError(msg)
    return PhaseRun(
        id=uuid4(),
        phase=phase,
        iteration=iteration,
        state=state,
        started_at=now,
        ended_at=None if state is RunState.IN_PROGRESS else now,
        note=note,
        by_sub=by_sub,
    )


def _ended(run: PhaseRun, state: RunState, now: datetime, note: str = "") -> PhaseRun:
    return replace(run, state=state, ended_at=now, note=note or run.note)


def plan_update(
    state: EngagementState,
    *,
    now: datetime,
    name: str | None = None,
    description: str | None = None,
    scope_package_id: UUID | None = None,
    work_package_id: UUID | None = None,
    clear_work_package: bool = False,
) -> EngagementChange:
    _open(state, "change")
    current = state.engagement
    return EngagementChange(
        _moved_on(
            current,
            now,
            name=current.name
            if name is None
            else _bounded(name, "an engagement name", MAX_ENGAGEMENT_NAME, required=True),
            description=current.description
            if description is None
            else _bounded(description, "an engagement description", MAX_ENGAGEMENT_DESCRIPTION),
            scope_package_id=scope_package_id or current.scope_package_id,
            work_package_id=None
            if clear_work_package
            else (work_package_id or current.work_package_id),
        )
    )


def plan_phase_transition(
    state: EngagementState,
    phase: Phase,
    action: PhaseAction,
    *,
    now: datetime,
    by_sub: str,
    note: str = "",
) -> EngagementChange:
    """Start, complete or skip a phase — or refuse, saying why without echoing the note."""
    note = _bounded(note, "a phase note", MAX_PHASE_NOTE)
    if phase is Phase.REQUIREMENTS:
        msg = "requirements management is continuous: it follows the engagement"
        raise InvalidTransitionError(msg)
    if state.engagement.status is not EngagementStatus.ACTIVE:
        msg = f"phases move only on an active engagement, not a {state.engagement.status.value} one"
        raise InvalidTransitionError(msg)
    if action not in allowed_phase_actions(state, phase):
        msg = (
            f"phase {phase.value} is {phase_state(state.runs, phase).value}: "
            f"it cannot {action.value}"
        )
        raise InvalidTransitionError(msg)
    moved = _moved_on(state.engagement, now)
    if action is PhaseAction.COMPLETE:
        _check_complete(phase, state)
        run = current_run(state.runs, phase)
        if run is None:  # pragma: no cover - `allowed_phase_actions` said it is in progress
            raise InvalidTransitionError(f"phase {phase.value} is not in progress")
        return EngagementChange(moved, runs_ended=(_ended(run, RunState.COMPLETED, now, note),))
    run_state = RunState.SKIPPED if action is PhaseAction.SKIP else RunState.IN_PROGRESS
    return EngagementChange(
        moved,
        runs_added=(
            _new_run(state.runs, phase, now=now, by_sub=by_sub, note=note, state=run_state),
        ),
    )


def _check_complete(phase: Phase, state: EngagementState) -> None:
    """The checkpoint (D10): a phase completes only once what it expects is there or waived."""
    missing = missing_deliverables(phase, state.deliverables)
    if missing:
        codes = tuple(kind.value for kind in missing)
        msg = f"phase {phase.value} still waits for: {', '.join(codes)}"
        raise PhaseIncompleteError(msg, codes)


def plan_engagement_transition(
    state: EngagementState, action: EngagementAction, *, now: datetime, by_sub: str
) -> EngagementChange:
    current = state.engagement
    if action not in allowed_engagement_actions(state):
        msg = f"a {current.status.value} engagement cannot {action.value}"
        raise InvalidTransitionError(msg)
    centre = current_run(state.runs, Phase.REQUIREMENTS)
    centre_open = centre is not None and centre.state is RunState.IN_PROGRESS
    if action in (EngagementAction.ACTIVATE, EngagementAction.REOPEN):
        moved = _moved_on(current, now, status=EngagementStatus.ACTIVE, closed_at=None)
        added = (
            ()
            if centre_open
            else (_new_run(state.runs, Phase.REQUIREMENTS, now=now, by_sub=by_sub),)
        )
        return EngagementChange(moved, runs_added=added)
    if action is EngagementAction.CLOSE:
        busy = [
            p.value for p in PHASE_ORDER if phase_state(state.runs, p) is PhaseState.IN_PROGRESS
        ]
        if busy:
            msg = f"phases still in progress: {', '.join(busy)}: complete them first"
            raise InvalidTransitionError(msg)
        # Closing completes Requirements Management: the same checkpoint as any completion.
        _check_complete(Phase.REQUIREMENTS, state)
        moved = _moved_on(current, now, status=EngagementStatus.CLOSED, closed_at=now)
        ended = (_ended(centre, RunState.COMPLETED, now),) if centre_open and centre else ()
        return EngagementChange(moved, runs_ended=ended)
    return EngagementChange(_moved_on(current, now, status=EngagementStatus.CANCELLED))


def check_deletable(state: EngagementState) -> None:
    if state.engagement.status not in (EngagementStatus.DRAFT, EngagementStatus.CANCELLED):
        msg = "only a draft or a cancelled engagement is deleted: cancel it first"
        raise InvalidTransitionError(msg)


def plan_members(
    state: EngagementState, role: MemberRole, element_ids: Sequence[UUID], *, now: datetime
) -> EngagementChange:
    """Replace the elements named in one role. Their types are the service's to check."""
    _open(state, "member")
    unique = tuple(dict.fromkeys(element_ids))
    if len(unique) > MAX_ENGAGEMENT_MEMBERS:
        msg = f"an engagement names at most {MAX_ENGAGEMENT_MEMBERS} {role.value}s"
        raise InvalidEngagementError(msg)
    return EngagementChange(_moved_on(state.engagement, now), members={role: unique})


def _room_for_one(state: EngagementState) -> None:
    if len(state.deliverables) >= MAX_ENGAGEMENT_DELIVERABLES:
        msg = f"an engagement holds at most {MAX_ENGAGEMENT_DELIVERABLES} deliverables"
        raise InvalidEngagementError(msg)


def plan_link(
    state: EngagementState, deliverable: Deliverable, *, now: datetime
) -> EngagementChange:
    """Link an element as a deliverable; `deliverable` carries the element as it was read."""
    _open(state, "deliverable")
    if deliverable.element_type is not None:
        check_evidence(deliverable.kind, deliverable.element_type)
    if any(
        d.kind is deliverable.kind and d.element_id == deliverable.element_id
        for d in state.deliverables
    ):
        msg = f"this element already evidences the {deliverable.kind.value}"
        raise DuplicateEngagementError(msg)
    _room_for_one(state)
    return EngagementChange(_moved_on(state.engagement, now), deliverables_added=(deliverable,))


def plan_waiver(
    state: EngagementState, kind: DeliverableKind, reason: str, *, now: datetime, by_sub: str
) -> EngagementChange:
    """Waive one kind, with the reason why: the one way past a checkpoint without it."""
    _open(state, "waiver")
    if kind.source is DeliverableSource.REGISTER:
        msg = f"a {kind.value} never blocks a phase: there is nothing to waive"
        raise InvalidEngagementError(msg)
    reason = _bounded(reason, "a waiver reason", MAX_WAIVER_REASON, required=True)
    if any(d.kind is kind and d.element_id is None for d in state.deliverables):
        msg = f"the {kind.value} is already waived"
        raise DuplicateEngagementError(msg)
    _room_for_one(state)
    waiver = Deliverable(
        id=uuid4(),
        kind=kind,
        element_id=None,
        waived_reason=reason,
        created_at=now,
        by_sub=by_sub,
    )
    return EngagementChange(_moved_on(state.engagement, now), deliverables_added=(waiver,))


def plan_unlink(state: EngagementState, deliverable_id: UUID, *, now: datetime) -> EngagementChange:
    """Take a deliverable (or a waiver) off the engagement — never the element itself."""
    _open(state, "deliverable")
    if not any(d.id == deliverable_id for d in state.deliverables):
        msg = f"no deliverable {deliverable_id} on this engagement"
        raise EngagementNotFoundError(msg)
    return EngagementChange(
        _moved_on(state.engagement, now), deliverables_removed=(deliverable_id,)
    )


# --- The board: what a reader sees --------------------------------------------------------

#: An action, and whether it is the approver's.
Offer = tuple[PhaseAction, bool]


@dataclass(frozen=True, slots=True)
class PhaseRow:
    phase: Phase
    state: PhaseState
    iteration: int
    runs: tuple[PhaseRun, ...]
    actions: tuple[Offer, ...]
    missing: tuple[DeliverableKind, ...]
    out_of_order: bool


@dataclass(frozen=True, slots=True)
class KindRow:
    kind: DeliverableKind
    state: DeliverableState
    #: What may be done on it now — the SPA draws these and decides nothing.
    actions: tuple[DeliverableAction, ...] = ()


@dataclass(frozen=True, slots=True)
class Board:
    state: EngagementState
    phases: tuple[PhaseRow, ...]
    kinds: tuple[KindRow, ...]
    actions: tuple[tuple[EngagementAction, bool], ...]


def board_of(
    state: EngagementState, register: Mapping[DeliverableKind, DeliverableState] | None = None
) -> Board:
    """Every phase with its state, what it offers and lacks; every kind with its state.

    A kind the register feeds reads what `register` says of it (docs/adr/0086, 0087), and
    `expected` when it says nothing.
    """
    register = register or {}
    rows = []
    for phase in (*PHASE_ORDER, Phase.REQUIREMENTS):
        run = current_run(state.runs, phase)
        rows.append(
            PhaseRow(
                phase=phase,
                state=phase_state(state.runs, phase),
                iteration=run.iteration if run else 0,
                runs=runs_of(state.runs, phase),
                actions=tuple(
                    (action, needs_approver(phase, action))
                    for action in allowed_phase_actions(state, phase)
                ),
                missing=missing_deliverables(phase, state.deliverables),
                out_of_order=out_of_order(state.runs, phase),
            )
        )
    return Board(
        state=state,
        phases=tuple(rows),
        kinds=tuple(
            KindRow(
                kind,
                register.get(kind, DeliverableState.EXPECTED)
                if kind.source is DeliverableSource.REGISTER
                else kind_state(state.deliverables, kind),
                allowed_deliverable_actions(state, kind),
            )
            for kind in DeliverableKind
        ),
        actions=tuple(
            (action, needs_approver(None, action, status=state.engagement.status))
            for action in allowed_engagement_actions(state)
        ),
    )


def in_progress(runs: Sequence[PhaseRun]) -> tuple[Phase, ...]:
    return tuple(p for p in PHASE_ORDER if phase_state(runs, p) is PhaseState.IN_PROGRESS)
