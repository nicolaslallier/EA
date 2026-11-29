"""Compliance governance: reviews judged on TOGAF's six levels, and dispensations that expire.

See docs/adr/0086. A *review* evaluates one subject — an ADM engagement, an element, or both —
criterion by criterion; a *criterion* is a principle, a requirement, a constraint or a standard
of the Standards Information Base. A *dispensation* lets one subject off one criterion until a
day it names. What is a dated fact is stored (the review, each line, each dispensation and who
decided it); what is a rule lives here (the levels, the states, who decides, how long a
dispensation may run); what *follows* is computed when read — the outcome of a review, whether
a dispensation has expired — because a stored answer would be wrong the day after an expiry.

Pure: no framework, no driver, no clock (`now` and `today` are always given).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from typing import Final
from uuid import UUID, uuid4

from ea.domain.adm import DeliverableState
from ea.domain.archimate import ElementType
from ea.domain.auth import Caller
from ea.domain.errors import (
    GovernanceStaleError,
    InvalidGovernanceError,
    InvalidTransitionError,
    SelfDecisionError,
)

MAX_REVIEW_TITLE: Final = 200
MAX_REVIEW_SUMMARY: Final = 4000
MAX_ASSESSMENT_COMMENT: Final = 2000
MAX_DECISION_NOTE: Final = 2000
MAX_JUSTIFICATION: Final = 4000
MAX_CONDITIONS: Final = 2000
#: How many criteria one review judges; counted under the review's lock.
MAX_REVIEW_CRITERIA: Final = 200
#: The longest a dispensation may run from the day it is granted (P5): two years and a day.
MAX_DISPENSATION_DAYS: Final = 731
MAX_GOVERNANCE_PAGE: Final = 200
#: The longest a stored name copy is, so a deleted subject is still named (docs/adr/0086, E15).
MAX_COPIED_NAME: Final = 500


class ComplianceLevel(StrEnum):
    """The six levels of conformance TOGAF defines for an Architecture Compliance review."""

    IRRELEVANT = "irrelevant"
    CONSISTENT = "consistent"
    COMPLIANT = "compliant"
    CONFORMANT = "conformant"
    FULLY_CONFORMANT = "fully_conformant"
    NON_CONFORMANT = "non_conformant"


class ReviewState(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"


class ReviewAction(StrEnum):
    SUBMIT = "submit"
    REOPEN = "reopen"
    APPROVE = "approve"
    REJECT = "reject"


class ReviewOutcome(StrEnum):
    """Computed, never stored: it changes on its own the day a dispensation expires."""

    NOT_ASSESSED = "not_assessed"
    CONFORMANT = "conformant"
    CONFORMANT_WITH_DISPENSATIONS = "conformant_with_dispensations"
    NON_CONFORMANT = "non_conformant"


class DispensationState(StrEnum):
    """What is decided. "Expired" is not a state: it is `expires_on` read against a day (E6)."""

    REQUESTED = "requested"
    GRANTED = "granted"
    REFUSED = "refused"
    REVOKED = "revoked"
    SUPERSEDED = "superseded"


class DispensationDecision(StrEnum):
    GRANT = "grant"
    REFUSE = "refuse"
    REVOKE = "revoke"


#: The element types a criterion may have outright: the architecture principles, and what
#: the requirements viewpoint calls a requirement or a constraint.
CRITERION_TYPES: Final = frozenset(
    {ElementType.PRINCIPLE, ElementType.REQUIREMENT, ElementType.CONSTRAINT}
)
#: The types a standard of the Standards Information Base is modelled with (P1). Any other
#: element counts as a standard once it carries `STANDARD_PROPERTY`.
STANDARD_TYPES: Final = frozenset(
    {
        ElementType.SYSTEM_SOFTWARE,
        ElementType.TECHNOLOGY_SERVICE,
        ElementType.ARTIFACT,
        ElementType.TECHNOLOGY_INTERFACE,
    }
)
STANDARD_PROPERTY: Final = "standard_status"


def is_criterion(element_type: ElementType, properties: Mapping[str, str]) -> bool:
    """Whether a review may judge against this element."""
    return (
        element_type in CRITERION_TYPES
        or element_type in STANDARD_TYPES
        or STANDARD_PROPERTY in properties
    )


def check_criterion(element_type: ElementType, properties: Mapping[str, str]) -> None:
    if not is_criterion(element_type, properties):
        msg = (
            "a criterion is a principle, a requirement, a constraint or a standard "
            f"({', '.join(sorted(t.value for t in STANDARD_TYPES))}, or any element "
            f"carrying `{STANDARD_PROPERTY}`), not a `{element_type.value}`"
        )
        raise InvalidGovernanceError(msg)


#: The gestures that are decisions, and so `ea-approver`'s (docs/adr/0086, E11).
_DECIDING: Final = frozenset({ReviewAction.APPROVE, ReviewAction.REJECT})


def review_needs_approver(action: ReviewAction) -> bool:
    return action in _DECIDING


def dispensation_needs_approver(decision: DispensationDecision) -> bool:
    """Every decision on a dispensation is the approver's; requesting one is an editor's."""
    del decision
    return True


# --- Texts -------------------------------------------------------------------------------


def bounded(value: str, what: str, maximum: int, *, required: bool = False) -> str:
    """A person's text, trimmed and bounded. Refused without echoing it; a NUL is refused
    because PostgreSQL cannot store one in `text`."""
    if "\x00" in value:
        msg = f"{what} cannot contain a NUL character"
        raise InvalidGovernanceError(msg)
    cleaned = value.strip()
    if required and not cleaned:
        msg = f"{what} is required"
        raise InvalidGovernanceError(msg)
    if len(cleaned) > maximum:
        msg = f"{what} is at most {maximum} characters"
        raise InvalidGovernanceError(msg)
    return cleaned


def copied_name(name: str) -> str:
    """The copy of a name kept beside a reference, so the record survives its subject."""
    return name[:MAX_COPIED_NAME]


# --- Separation of duties ---------------------------------------------------------------


def guard_separation(author_sub: str | None, caller: Caller, *, separate_duties: bool) -> None:
    """An approver does not decide what they submitted (E11). Fail-closed when the author is
    unknown; only `separate_duties=False` (`EA_APPROVAL_SEPARATION`) lets it through."""
    if not separate_duties:
        return
    if not author_sub:
        msg = "separation of duties: who submitted this is unknown, so it cannot be decided"
        raise SelfDecisionError(msg)
    if author_sub == caller.subject:
        msg = "separation of duties: you submitted this, someone else must decide it"
        raise SelfDecisionError(msg)


# --- Reviews ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ComplianceReview:
    id: UUID
    title: str
    summary: str
    state: ReviewState
    created_at: datetime
    updated_at: datetime
    created_by_sub: str
    engagement_id: UUID | None = None
    subject_element_id: UUID | None = None
    #: The subject's name as it was when the review was opened: kept if the element goes.
    subject_name: str | None = None
    #: The engagement's name, copied by the store when the review is written: kept if the
    #: engagement is deleted, so a review of an engagement alone still names what it judged.
    engagement_name: str | None = None
    revision: int = 1
    submitted_by_sub: str | None = None
    decided_by_sub: str | None = None
    decided_at: datetime | None = None
    decision_note: str = ""

    @classmethod
    def create(
        cls,
        *,
        title: str,
        created_by_sub: str,
        now: datetime,
        summary: str = "",
        engagement_id: UUID | None = None,
        subject_element_id: UUID | None = None,
        subject_name: str | None = None,
    ) -> ComplianceReview:
        if engagement_id is None and subject_element_id is None:
            msg = "a review judges an engagement, an element, or both: name at least one"
            raise InvalidGovernanceError(msg)
        return cls(
            id=uuid4(),
            title=bounded(title, "a review title", MAX_REVIEW_TITLE, required=True),
            summary=bounded(summary, "a review summary", MAX_REVIEW_SUMMARY),
            state=ReviewState.DRAFT,
            created_at=now,
            updated_at=now,
            created_by_sub=created_by_sub,
            engagement_id=engagement_id,
            subject_element_id=subject_element_id,
            subject_name=copied_name(subject_name) if subject_name is not None else None,
        )


@dataclass(frozen=True, slots=True)
class Assessment:
    """One line of a review: a criterion, the level it is met at, and why."""

    criterion_element_id: UUID | None
    criterion_name: str
    criterion_type: ElementType
    level: ComplianceLevel
    comment: str = ""


@dataclass(frozen=True, slots=True)
class AssessmentInput:
    """A line as a caller writes it; the service fills in what the element says."""

    criterion_element_id: UUID
    level: ComplianceLevel
    comment: str = ""


@dataclass(frozen=True, slots=True)
class ReviewRecord:
    """A review and its lines, as read together (under its lock, when writing)."""

    review: ComplianceReview
    assessments: tuple[Assessment, ...] = ()


@dataclass(frozen=True, slots=True)
class ReviewChange:
    """The review as it must be stored (its revision moved on), and its lines if replaced."""

    review: ComplianceReview
    assessments: tuple[Assessment, ...] | None = None

    def applied_to(self, record: ReviewRecord) -> ReviewRecord:
        lines = record.assessments if self.assessments is None else self.assessments
        return ReviewRecord(self.review, lines)


@dataclass(frozen=True, slots=True)
class ReviewWrite:
    before: ReviewRecord
    change: ReviewChange


@dataclass(frozen=True, slots=True)
class ReviewSummary:
    id: UUID
    title: str
    state: ReviewState
    engagement_id: UUID | None
    subject_element_id: UUID | None
    subject_name: str | None
    updated_at: datetime
    criteria: int
    engagement_name: str | None = None


def check_review_revision(review: ComplianceReview, expected: int) -> None:
    if review.revision != expected:
        msg = f"the review is at revision {review.revision}, not {expected}: read it again"
        raise GovernanceStaleError(msg)


def allowed_review_actions(review: ComplianceReview) -> tuple[ReviewAction, ...]:
    return {
        ReviewState.DRAFT: (ReviewAction.SUBMIT,),
        ReviewState.SUBMITTED: (ReviewAction.APPROVE, ReviewAction.REJECT),
        ReviewState.APPROVED: (),
        ReviewState.REJECTED: (ReviewAction.REOPEN,),
    }[review.state]


def _moved_on(review: ComplianceReview, now: datetime) -> ComplianceReview:
    return replace(review, revision=review.revision + 1, updated_at=now)


def _draft_only(review: ComplianceReview, what: str) -> None:
    """Lines and texts are written on a draft only: a signed review that changes proves nothing."""
    if review.state is not ReviewState.DRAFT:
        msg = f"a {review.state.value} review takes no {what}: only a draft is written"
        raise InvalidTransitionError(msg)


def plan_review_update(
    record: ReviewRecord, *, now: datetime, title: str | None = None, summary: str | None = None
) -> ReviewChange:
    review = record.review
    _draft_only(review, "change")
    return ReviewChange(
        replace(
            _moved_on(review, now),
            title=review.title
            if title is None
            else bounded(title, "a review title", MAX_REVIEW_TITLE, required=True),
            summary=review.summary
            if summary is None
            else bounded(summary, "a review summary", MAX_REVIEW_SUMMARY),
        )
    )


def plan_assessments(
    record: ReviewRecord,
    lines: Sequence[Assessment],
    *,
    now: datetime,
    merge: bool = False,
) -> ReviewChange:
    """Replace the lines of a draft — or, with `merge`, replace only the criteria named."""
    _draft_only(record.review, "assessment")
    seen: set[UUID | None] = set()
    for line in lines:
        if line.criterion_element_id in seen:
            msg = "a review judges each criterion once"
            raise InvalidGovernanceError(msg)
        seen.add(line.criterion_element_id)
    cleaned = tuple(
        replace(line, comment=bounded(line.comment, "a comment", MAX_ASSESSMENT_COMMENT))
        for line in lines
    )
    if merge:
        kept = tuple(a for a in record.assessments if a.criterion_element_id not in seen)
        cleaned = kept + cleaned
    if len(cleaned) > MAX_REVIEW_CRITERIA:
        msg = f"a review judges at most {MAX_REVIEW_CRITERIA} criteria"
        raise InvalidGovernanceError(msg)
    return ReviewChange(_moved_on(record.review, now), cleaned)


def plan_review_transition(
    record: ReviewRecord,
    action: ReviewAction,
    *,
    caller: Caller,
    now: datetime,
    separate_duties: bool,
    note: str = "",
) -> ReviewChange:
    """Submit, reopen, approve or reject — or refuse, without echoing the note."""
    review = record.review
    note = bounded(note, "a decision note", MAX_DECISION_NOTE)
    if action not in allowed_review_actions(review):
        msg = f"a {review.state.value} review cannot {action.value}"
        raise InvalidTransitionError(msg)
    moved = _moved_on(review, now)
    if action is ReviewAction.SUBMIT:
        if not record.assessments:
            msg = "a review with no criterion judged cannot be submitted"
            raise InvalidGovernanceError(msg)
        return ReviewChange(
            replace(moved, state=ReviewState.SUBMITTED, submitted_by_sub=caller.subject)
        )
    if action is ReviewAction.REOPEN:
        return ReviewChange(
            replace(
                moved,
                state=ReviewState.DRAFT,
                submitted_by_sub=None,
                decided_by_sub=None,
                decided_at=None,
                decision_note="",
            )
        )
    guard_separation(review.submitted_by_sub, caller, separate_duties=separate_duties)
    state = ReviewState.APPROVED if action is ReviewAction.APPROVE else ReviewState.REJECTED
    return ReviewChange(
        replace(
            moved, state=state, decided_by_sub=caller.subject, decided_at=now, decision_note=note
        )
    )


def check_review_deletable(record: ReviewRecord) -> None:
    if record.review.state not in (ReviewState.DRAFT, ReviewState.REJECTED):
        msg = "only a draft or a rejected review is deleted: an approved one is evidence"
        raise InvalidTransitionError(msg)


# --- Dispensations --------------------------------------------------------------------------


def is_expired(expires_on: date, today: date) -> bool:
    """The last day still counts, as for `valid_until` (docs/adr/0059)."""
    return expires_on < today


def validate_expiry(expires_on: date, today: date) -> date:
    """Strictly after today, and at most `MAX_DISPENSATION_DAYS` away (E7)."""
    if expires_on <= today:
        msg = "a dispensation expires after today: a date in the past or today is refused"
        raise InvalidGovernanceError(msg)
    if (expires_on - today).days > MAX_DISPENSATION_DAYS:
        msg = f"a dispensation runs at most {MAX_DISPENSATION_DAYS} days from today"
        raise InvalidGovernanceError(msg)
    return expires_on


@dataclass(frozen=True, slots=True)
class Dispensation:
    id: UUID
    subject_element_id: UUID | None
    subject_name: str
    criterion_element_id: UUID | None
    criterion_name: str
    justification: str
    conditions: str
    expires_on: date
    state: DispensationState
    requested_by_sub: str
    created_at: datetime
    engagement_id: UUID | None = None
    review_id: UUID | None = None
    revision: int = 1
    decided_by_sub: str | None = None
    decided_at: datetime | None = None
    decision_note: str = ""

    @classmethod
    def request(
        cls,
        *,
        subject_element_id: UUID,
        subject_name: str,
        criterion_element_id: UUID,
        criterion_name: str,
        justification: str,
        expires_on: date,
        requested_by_sub: str,
        now: datetime,
        today: date,
        conditions: str = "",
        engagement_id: UUID | None = None,
        review_id: UUID | None = None,
    ) -> Dispensation:
        return cls(
            id=uuid4(),
            subject_element_id=subject_element_id,
            subject_name=copied_name(subject_name),
            criterion_element_id=criterion_element_id,
            criterion_name=copied_name(criterion_name),
            justification=bounded(
                justification, "a justification", MAX_JUSTIFICATION, required=True
            ),
            conditions=bounded(conditions, "the conditions", MAX_CONDITIONS),
            expires_on=validate_expiry(expires_on, today),
            state=DispensationState.REQUESTED,
            requested_by_sub=requested_by_sub,
            created_at=now,
            engagement_id=engagement_id,
            review_id=review_id,
        )

    def expired(self, today: date) -> bool:
        return is_expired(self.expires_on, today)

    def in_force(self, today: date) -> bool:
        return self.state is DispensationState.GRANTED and not self.expired(today)


@dataclass(frozen=True, slots=True)
class DispensationCover:
    """The dispensations an engagement's reviews may count, whatever their state (docs/adr/0089).

    One is covered when it was requested in the engagement, when it names one of the
    engagement's reviews (it then carries no engagement of its own), or when it lets off the
    subject of one of the engagement's element reviews: `granted_for_review` counts all three,
    so a register that printed fewer would contradict the outcome printed above it.
    """

    engagement_id: UUID
    review_ids: frozenset[UUID] = frozenset()
    subject_ids: frozenset[UUID] = frozenset()

    def covers(self, dispensation: Dispensation) -> bool:
        return (
            dispensation.engagement_id == self.engagement_id
            or dispensation.review_id in self.review_ids
            or dispensation.subject_element_id in self.subject_ids
        )


@dataclass(frozen=True, slots=True)
class DispensationWrite:
    """A decision as the repository wrote it: the row it locked, the row it stored, and the
    dispensations in force for the same pair that granting this one superseded, as they were."""

    before: Dispensation
    after: Dispensation
    superseded: tuple[Dispensation, ...] = ()


def check_dispensation_revision(dispensation: Dispensation, expected: int) -> None:
    if dispensation.revision != expected:
        msg = (
            f"the dispensation is at revision {dispensation.revision}, not {expected}: "
            "read it again"
        )
        raise GovernanceStaleError(msg)


def allowed_dispensation_decisions(
    dispensation: Dispensation,
) -> tuple[DispensationDecision, ...]:
    return {
        DispensationState.REQUESTED: (DispensationDecision.GRANT, DispensationDecision.REFUSE),
        DispensationState.GRANTED: (DispensationDecision.REVOKE,),
    }.get(dispensation.state, ())


_DECIDED: Final[Mapping[DispensationDecision, DispensationState]] = {
    DispensationDecision.GRANT: DispensationState.GRANTED,
    DispensationDecision.REFUSE: DispensationState.REFUSED,
    DispensationDecision.REVOKE: DispensationState.REVOKED,
}


def plan_dispensation_decision(
    dispensation: Dispensation,
    decision: DispensationDecision,
    *,
    caller: Caller,
    now: datetime,
    today: date,
    separate_duties: bool,
    note: str = "",
    expires_on: date | None = None,
) -> Dispensation:
    """Grant (confirming or changing the expiry), refuse or revoke. Granting and refusing are
    refused to whoever requested it; revoking ends a dispensation and anyone approving may."""
    note = bounded(note, "a decision note", MAX_DECISION_NOTE)
    if decision not in allowed_dispensation_decisions(dispensation):
        msg = f"a {dispensation.state.value} dispensation cannot be {_DECIDED[decision].value}"
        raise InvalidTransitionError(msg)
    if decision is DispensationDecision.GRANT and (
        dispensation.subject_element_id is None or dispensation.criterion_element_id is None
    ):
        # A pair with a side gone is no pair: granting it would supersede what it does not name.
        msg = "the subject or the criterion of this dispensation no longer exists: refuse it"
        raise InvalidGovernanceError(msg)
    if decision is not DispensationDecision.REVOKE:
        guard_separation(dispensation.requested_by_sub, caller, separate_duties=separate_duties)
    expiry = dispensation.expires_on
    if decision is DispensationDecision.GRANT:
        expiry = validate_expiry(expires_on or dispensation.expires_on, today)
    return replace(
        dispensation,
        state=_DECIDED[decision],
        expires_on=expiry,
        revision=dispensation.revision + 1,
        decided_by_sub=caller.subject,
        decided_at=now,
        decision_note=note,
    )


@dataclass(frozen=True, slots=True)
class DispensationFact:
    """What the quality rule and a review's outcome read of a dispensation."""

    id: UUID
    subject_element_id: UUID | None
    criterion_element_id: UUID | None
    criterion_name: str
    state: DispensationState
    expires_on: date
    engagement_id: UUID | None = None
    review_id: UUID | None = None

    @classmethod
    def of(cls, dispensation: Dispensation) -> DispensationFact:
        return cls(
            id=dispensation.id,
            subject_element_id=dispensation.subject_element_id,
            criterion_element_id=dispensation.criterion_element_id,
            criterion_name=dispensation.criterion_name,
            state=dispensation.state,
            expires_on=dispensation.expires_on,
            engagement_id=dispensation.engagement_id,
            review_id=dispensation.review_id,
        )

    def in_force(self, today: date) -> bool:
        return self.state is DispensationState.GRANTED and not is_expired(self.expires_on, today)


def check_dispensation_scope(
    *,
    subject_element_id: UUID,
    criterion_element_id: UUID,
    engagement_id: UUID | None,
    review: ReviewRecord | None,
    subject_in_engagement: bool | None,
) -> None:
    """Refuse a request whose subject, criterion, engagement and review disagree (C17).

    A cited review must judge this subject (or, for a review of an engagement alone, a subject
    in that engagement's scope) on this criterion; a cited engagement must be the review's and
    must hold the subject in its scope. `subject_in_engagement` is the service's answer for the
    engagement in play (the cited one, else the review's), `None` when there is none.
    """
    if review is not None:
        judged = review.review
        if judged.subject_element_id is None and (
            judged.subject_name is not None or judged.engagement_id is None
        ):
            # Its element or its engagement deleted: what it judged no longer exists, and a
            # review with neither left would scope nothing (review B1).
            msg = "the review cited judges a subject that no longer exists"
            raise InvalidGovernanceError(msg)
        if (
            judged.subject_element_id is not None
            and judged.subject_element_id != subject_element_id
        ):
            msg = "the review cited judges another subject"
            raise InvalidGovernanceError(msg)
        if criterion_element_id not in {a.criterion_element_id for a in review.assessments}:
            msg = "the review cited does not judge this criterion"
            raise InvalidGovernanceError(msg)
        if (
            engagement_id is not None
            and judged.engagement_id is not None
            and judged.engagement_id != engagement_id
        ):
            msg = "the review cited belongs to another engagement"
            raise InvalidGovernanceError(msg)
    if subject_in_engagement is False:
        msg = "the subject is outside the scope of the engagement"
        raise InvalidGovernanceError(msg)


# --- What follows, computed ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReviewResult:
    outcome: ReviewOutcome
    counts: tuple[tuple[ComplianceLevel, int], ...]
    #: Non-conformant lines covered by a dispensation in force on the day read.
    covered: int
    #: Non-conformant lines no dispensation covers.
    uncovered: int


def _covers(fact: DispensationFact, review: ComplianceReview, line: Assessment) -> bool:
    """A review of an element is covered by a dispensation of that element; a review of an
    engagement alone only by a dispensation that names *this review* — citing the engagement
    is not enough, or a dispensation on any element would excuse the whole engagement
    (docs/adr/0086, C17)."""
    if line.criterion_element_id is None or fact.criterion_element_id != line.criterion_element_id:
        return False
    if review.subject_element_id is not None:
        return fact.subject_element_id == review.subject_element_id
    return fact.review_id == review.id


def review_outcome(
    record: ReviewRecord, dispensations: Iterable[DispensationFact], today: date
) -> ReviewResult:
    """Counted by level; non-conformant unless every non-conformant line is covered by a
    dispensation in force *today* — which is why the outcome is never stored (E3)."""
    in_force = [fact for fact in dispensations if fact.in_force(today)]
    tally = Counter(line.level for line in record.assessments)
    failing = [a for a in record.assessments if a.level is ComplianceLevel.NON_CONFORMANT]
    covered = sum(1 for a in failing if any(_covers(f, record.review, a) for f in in_force))
    uncovered = len(failing) - covered
    if not record.assessments:
        outcome = ReviewOutcome.NOT_ASSESSED
    elif uncovered:
        outcome = ReviewOutcome.NON_CONFORMANT
    elif covered:
        outcome = ReviewOutcome.CONFORMANT_WITH_DISPENSATIONS
    else:
        outcome = ReviewOutcome.CONFORMANT
    return ReviewResult(
        outcome=outcome,
        counts=tuple((level, tally.get(level, 0)) for level in ComplianceLevel),
        covered=covered,
        uncovered=uncovered,
    )


def reviews_as_deliverable(states: Iterable[ReviewState]) -> DeliverableState:
    """What the engagement's Compliance Assessment reads as, from its reviews (docs/adr/0086)."""
    found = set(states)
    if ReviewState.APPROVED in found:
        return DeliverableState.ACCEPTED
    if ReviewState.SUBMITTED in found:
        return DeliverableState.IN_REVIEW
    if found:
        return DeliverableState.DRAFT
    return DeliverableState.EXPECTED


# --- Architecture contracts ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ContractEngagement:
    engagement_id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class ContractView:
    """A `contract` element as governance reads it (docs/adr/0086, E8): no table, its signature
    is the element's review, its term the element's `valid_from` / `valid_until`, and the
    engagements whose Architecture Contract it is."""

    element_id: UUID
    name: str
    approval: str
    locked: bool
    valid_from: str | None
    valid_until: str | None
    engagements: tuple[ContractEngagement, ...] = ()
