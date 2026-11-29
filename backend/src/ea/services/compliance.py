"""Use cases over the compliance reviews, the dispensation register and the contracts.

See docs/adr/0086. Every rule is `domain/compliance.py`'s, applied by the repository on the row
read under its lock. What only a service can check is here: that a subject or a criterion is an
element of the right kind, and that the caller holds the right role. Requesting, writing a
review and submitting it are an editor's; approving or rejecting a review and granting,
refusing or revoking a dispensation are decisions — `ea-approver`'s (`decide_review`,
`decide_dispensation`), never offered to an agent. The separation of duties is the one setting
`EA_APPROVAL_SEPARATION`, read from the architecture service.

A person's text (a justification, conditions, a decision note, a summary, a comment) is kept,
shown, and never logged; the audit trail holds its length and digest only.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from ea.domain.audit import AuditAction, listed
from ea.domain.auth import Caller
from ea.domain.compliance import (
    MAX_GOVERNANCE_PAGE,
    MAX_REVIEW_CRITERIA,
    Assessment,
    AssessmentInput,
    ComplianceReview,
    ContractView,
    Dispensation,
    DispensationCover,
    DispensationDecision,
    DispensationState,
    DispensationWrite,
    ReviewAction,
    ReviewChange,
    ReviewRecord,
    ReviewResult,
    ReviewState,
    ReviewSummary,
    ReviewWrite,
    allowed_dispensation_decisions,
    allowed_review_actions,
    check_criterion,
    check_dispensation_revision,
    check_dispensation_scope,
    check_review_deletable,
    check_review_revision,
    plan_assessments,
    plan_dispensation_decision,
    plan_review_transition,
    plan_review_update,
    review_needs_approver,
    review_outcome,
    reviews_as_deliverable,
)
from ea.domain.errors import (
    DispensationNotFoundError,
    InvalidGovernanceError,
    ReviewNotFoundError,
)
from ea.domain.package_versions import digest
from ea.services.audit import AuditTrail
from ea.services.caller import require_approver, require_caller, require_editor

if TYPE_CHECKING:
    from ea.domain.adm import DeliverableState
    from ea.domain.audit import AuditEvent
    from ea.domain.ports import ComplianceRepository
    from ea.services.architecture import ArchitectureService

Clock = Callable[[], datetime]
#: Whether an engagement's scope holds a package (`None`: an element filed nowhere) — docs/adr/0086.
EngagementScope = Callable[[UUID, UUID | None], Awaitable[bool]]

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _page(limit: int, offset: int) -> None:
    if not 1 <= limit <= MAX_GOVERNANCE_PAGE or offset < 0:
        msg = f"a page holds 1 to {MAX_GOVERNANCE_PAGE} entries from offset 0"
        raise ValueError(msg)


def text_trace(prefix: str, value: str) -> dict[str, Any]:
    """A person's text as the trail keeps it: a length and a digest, never the words (E17)."""
    return {f"{prefix}_length": len(value), f"{prefix}_sha256": digest(value) if value else None}


@dataclass(frozen=True, slots=True)
class ReviewView:
    """A review, what follows from it today, and what may be done to it now."""

    record: ReviewRecord
    result: ReviewResult
    #: Each action with whether it is the approver's.
    actions: tuple[tuple[ReviewAction, bool], ...]

    @property
    def review(self) -> ComplianceReview:
        return self.record.review


@dataclass(frozen=True, slots=True)
class DispensationView:
    dispensation: Dispensation
    expired: bool
    in_force: bool
    decisions: tuple[DispensationDecision, ...]


def _review_trace(review: ComplianceReview) -> dict[str, Any]:
    return {
        "id": str(review.id),
        "title": review.title,
        "state": review.state.value,
        "engagement_id": str(review.engagement_id) if review.engagement_id else None,
        "subject_element_id": (
            str(review.subject_element_id) if review.subject_element_id else None
        ),
        "revision": review.revision,
        **text_trace("summary", review.summary),
    }


def _lines_trace(lines: Sequence[Assessment]) -> dict[str, Any]:
    return {
        "criteria": listed([a.criterion_element_id for a in lines if a.criterion_element_id]),
        "levels": {a.level.value: sum(1 for b in lines if b.level is a.level) for a in lines},
    }


def _dispensation_trace(dispensation: Dispensation) -> dict[str, Any]:
    return {
        "id": str(dispensation.id),
        "state": dispensation.state.value,
        "subject_element_id": (
            str(dispensation.subject_element_id) if dispensation.subject_element_id else None
        ),
        "criterion_element_id": (
            str(dispensation.criterion_element_id) if dispensation.criterion_element_id else None
        ),
        "expires_on": dispensation.expires_on.isoformat(),
        "revision": dispensation.revision,
        **text_trace("justification", dispensation.justification),
        **text_trace("conditions", dispensation.conditions),
        **text_trace("note", dispensation.decision_note),
    }


def _superseded_trace(dispensation: Dispensation) -> dict[str, Any]:
    """What a superseded dispensation was, and who had decided it when (review M5)."""
    return {
        "state": dispensation.state.value,
        "expires_on": dispensation.expires_on.isoformat(),
        "revision": dispensation.revision,
        "decided_by_sub": dispensation.decided_by_sub,
        "decided_at": dispensation.decided_at.isoformat() if dispensation.decided_at else None,
    }


_REVIEW_EVENTS = {
    ReviewAction.SUBMIT: AuditAction.COMPLIANCE_REVIEW_SUBMITTED,
    ReviewAction.REOPEN: AuditAction.COMPLIANCE_REVIEW_REOPENED,
    ReviewAction.APPROVE: AuditAction.COMPLIANCE_REVIEW_APPROVED,
    ReviewAction.REJECT: AuditAction.COMPLIANCE_REVIEW_REJECTED,
}
_DISPENSATION_EVENTS = {
    DispensationState.GRANTED: AuditAction.DISPENSATION_GRANTED,
    DispensationState.REFUSED: AuditAction.DISPENSATION_REFUSED,
    DispensationState.REVOKED: AuditAction.DISPENSATION_REVOKED,
}


class ComplianceService:
    def __init__(
        self,
        repository: ComplianceRepository,
        architecture: ArchitectureService,
        *,
        clock: Clock = _utc_now,
        engagement_scope: EngagementScope | None = None,
    ) -> None:
        self._repository = repository
        self._architecture = architecture
        self._now = clock
        self._engagement_scope = engagement_scope
        self._trail = AuditTrail(clock)

    async def _in_scope(self, engagement_id: UUID, package_id: UUID | None) -> bool:
        """Fail closed: without the reader, no engagement can be shown to hold the subject."""
        if self._engagement_scope is None:
            return False
        return await self._engagement_scope(engagement_id, package_id)

    def _today(self) -> date:
        return self._now().date()

    # --- Reviews: reading ----------------------------------------------------------------

    async def list_reviews(
        self,
        *,
        engagement_id: UUID | None = None,
        element_id: UUID | None = None,
        state: ReviewState | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[tuple[ReviewSummary, ...], int]:
        require_caller()
        _page(limit, offset)
        return await self._repository.list_reviews(
            engagement_id=engagement_id,
            element_id=element_id,
            state=state,
            limit=limit,
            offset=offset,
        )

    async def get_review(self, review_id: UUID) -> ReviewView:
        require_caller()
        record = await self._repository.get_review(review_id)
        if record is None:
            msg = f"no compliance review with id {review_id}"
            raise ReviewNotFoundError(msg)
        return await self._review_view(record)

    async def assessment_state(self, engagement_id: UUID) -> DeliverableState:
        """What the engagement's Compliance Assessment deliverable reads as (docs/adr/0086)."""
        require_caller()
        return reviews_as_deliverable(await self._repository.review_states(engagement_id))

    async def _review_view(self, record: ReviewRecord) -> ReviewView:
        facts = await self._repository.granted_for_review(record)
        return ReviewView(
            record=record,
            result=review_outcome(record, facts, self._today()),
            actions=tuple(
                (action, review_needs_approver(action))
                for action in allowed_review_actions(record.review)
            ),
        )

    # --- Reviews: writing ------------------------------------------------------------------

    async def create_review(
        self,
        *,
        title: str,
        engagement_id: UUID | None = None,
        subject_element_id: UUID | None = None,
        summary: str = "",
        assessments: Sequence[AssessmentInput] = (),
    ) -> ReviewView:
        """A draft review of an engagement, an element or both, with its first lines if given."""
        caller = require_editor()
        subject_name = None
        if subject_element_id is not None:
            subject_name = (await self._architecture.get_element(subject_element_id)).name
        now = self._now()
        review = ComplianceReview.create(
            title=title,
            summary=summary,
            engagement_id=engagement_id,
            subject_element_id=subject_element_id,
            subject_name=subject_name,
            created_by_sub=caller.subject,
            now=now,
        )
        lines = await self._lines(assessments)
        planned = plan_assessments(ReviewRecord(review), lines, now=now).assessments or ()
        record = ReviewRecord(review, planned)

        def created(stored: ReviewRecord) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.COMPLIANCE_REVIEW_CREATED,
                    entity_id=stored.review.id,
                    after={**_review_trace(stored.review), **_lines_trace(stored.assessments)},
                ),
            )

        stored = await self._repository.add_review(record, audit=created)
        self._log("compliance review created", "compliance_review_created", stored.review)
        return await self._review_view(stored)

    async def update_review(
        self,
        review_id: UUID,
        *,
        expected_revision: int,
        title: str | None = None,
        summary: str | None = None,
    ) -> ReviewView:
        require_editor()
        now = self._now()

        def decide(record: ReviewRecord) -> ReviewChange:
            check_review_revision(record.review, expected_revision)
            return plan_review_update(record, now=now, title=title, summary=summary)

        return await self._change_review(review_id, decide, AuditAction.COMPLIANCE_REVIEW_UPDATED)

    async def record_assessments(
        self,
        review_id: UUID,
        assessments: Sequence[AssessmentInput],
        *,
        expected_revision: int,
        merge: bool = False,
    ) -> ReviewView:
        """Replace the lines of a draft — or, with `merge`, only those of the criteria named."""
        require_editor()
        lines = await self._lines(assessments)
        now = self._now()

        def decide(record: ReviewRecord) -> ReviewChange:
            check_review_revision(record.review, expected_revision)
            return plan_assessments(record, lines, now=now, merge=merge)

        return await self._change_review(review_id, decide, AuditAction.COMPLIANCE_REVIEW_ASSESSED)

    async def move_review(
        self, review_id: UUID, action: ReviewAction, *, expected_revision: int
    ) -> ReviewView:
        """Submit a draft, or reopen a rejected review: the editor's gestures."""
        caller = require_editor()
        if review_needs_approver(action):
            msg = f"to {action.value} a review is a decision: it needs the ea-approver role"
            raise InvalidGovernanceError(msg)
        return await self._transition(review_id, action, expected_revision, caller, "")

    async def decide_review(
        self, review_id: UUID, action: ReviewAction, *, expected_revision: int, note: str = ""
    ) -> ReviewView:
        """Approve or reject a submitted review: a decision, never one's own (E11)."""
        caller = require_approver()
        if not review_needs_approver(action):
            msg = f"to {action.value} a review is an editor's gesture, not a decision"
            raise InvalidGovernanceError(msg)
        return await self._transition(review_id, action, expected_revision, caller, note)

    async def _transition(
        self,
        review_id: UUID,
        action: ReviewAction,
        expected_revision: int,
        caller: Caller,
        note: str,
    ) -> ReviewView:
        now = self._now()
        separate = self._architecture.separates_duties

        def decide(record: ReviewRecord) -> ReviewChange:
            check_review_revision(record.review, expected_revision)
            return plan_review_transition(
                record, action, caller=caller, now=now, separate_duties=separate, note=note
            )

        return await self._change_review(review_id, decide, _REVIEW_EVENTS[action])

    async def _change_review(
        self,
        review_id: UUID,
        decide: Callable[[ReviewRecord], ReviewChange],
        action: AuditAction,
    ) -> ReviewView:
        def events(write: ReviewWrite) -> tuple[AuditEvent, ...]:
            after = write.change.applied_to(write.before)
            return (
                self._trail.event(
                    action,
                    entity_id=review_id,
                    before={
                        **_review_trace(write.before.review),
                        **_lines_trace(write.before.assessments),
                    },
                    after={
                        **_review_trace(after.review),
                        **_lines_trace(after.assessments),
                        **text_trace("note", after.review.decision_note),
                    },
                ),
            )

        stored = await self._repository.change_review(review_id, decide, audit=events)
        self._log("compliance review changed", action.value, stored.review)
        return await self._review_view(stored)

    async def delete_review(self, review_id: UUID) -> None:
        """Delete a draft or a rejected review; an approved one is evidence and stays."""
        require_editor()

        def events(record: ReviewRecord) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.COMPLIANCE_REVIEW_DELETED,
                    entity_id=review_id,
                    before={**_review_trace(record.review), **_lines_trace(record.assessments)},
                ),
            )

        if not await self._repository.delete_review(
            review_id, check_review_deletable, audit=events
        ):
            msg = f"no compliance review with id {review_id}"
            raise ReviewNotFoundError(msg)
        logger.info(
            "compliance review deleted",
            extra={"action": "compliance_review_deleted", "review_id": str(review_id)},
        )

    async def _lines(self, inputs: Sequence[AssessmentInput]) -> tuple[Assessment, ...]:
        """Each criterion read and judged a criterion — bounded before a single read."""
        if len(inputs) > MAX_REVIEW_CRITERIA:
            msg = f"a review judges at most {MAX_REVIEW_CRITERIA} criteria"
            raise InvalidGovernanceError(msg)
        lines = []
        for line in inputs:
            element = await self._architecture.get_element(line.criterion_element_id)
            check_criterion(element.element_type, element.properties)
            lines.append(
                Assessment(
                    criterion_element_id=element.id,
                    criterion_name=element.name,
                    criterion_type=element.element_type,
                    level=line.level,
                    comment=line.comment,
                )
            )
        return tuple(lines)

    # --- Dispensations ---------------------------------------------------------------------

    async def list_dispensations(
        self,
        *,
        state: DispensationState | None = None,
        element_id: UUID | None = None,
        expired: bool | None = None,
        cover: DispensationCover | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[tuple[DispensationView, ...], int]:
        """The register, soonest expiry first; `expired` is read against today."""
        require_caller()
        _page(limit, offset)
        today = self._today()
        items, total = await self._repository.list_dispensations(
            state=state,
            element_id=element_id,
            expired=expired,
            cover=cover,
            today=today,
            limit=limit,
            offset=offset,
        )
        return tuple(self._dispensation_view(d, today) for d in items), total

    async def get_dispensation(self, dispensation_id: UUID) -> DispensationView:
        require_caller()
        found = await self._repository.get_dispensation(dispensation_id)
        if found is None:
            msg = f"no dispensation with id {dispensation_id}"
            raise DispensationNotFoundError(msg)
        return self._dispensation_view(found, self._today())

    async def request_dispensation(
        self,
        *,
        subject_element_id: UUID,
        criterion_element_id: UUID,
        justification: str,
        expires_on: date,
        conditions: str = "",
        engagement_id: UUID | None = None,
        review_id: UUID | None = None,
    ) -> DispensationView:
        """Ask for one subject to be let off one criterion until a day: a request, not a grant."""
        caller = require_editor()
        subject = await self._architecture.get_element(subject_element_id)
        criterion = await self._architecture.get_element(criterion_element_id)
        check_criterion(criterion.element_type, criterion.properties)
        review = None
        if review_id is not None:
            review = await self._repository.get_review(review_id)
            if review is None:
                msg = f"no compliance review with id {review_id}"
                raise ReviewNotFoundError(msg)
        in_play = engagement_id or (review.review.engagement_id if review is not None else None)
        check_dispensation_scope(
            subject_element_id=subject.id,
            criterion_element_id=criterion.id,
            engagement_id=engagement_id,
            review=review,
            subject_in_engagement=(
                None if in_play is None else await self._in_scope(in_play, subject.package_id)
            ),
        )
        now = self._now()
        dispensation = Dispensation.request(
            subject_element_id=subject.id,
            subject_name=subject.name,
            criterion_element_id=criterion.id,
            criterion_name=criterion.name,
            justification=justification,
            conditions=conditions,
            expires_on=expires_on,
            engagement_id=engagement_id,
            review_id=review_id,
            requested_by_sub=caller.subject,
            now=now,
            today=now.date(),
        )

        def requested(stored: Dispensation) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.DISPENSATION_REQUESTED,
                    entity_id=stored.id,
                    after=_dispensation_trace(stored),
                ),
            )

        stored = await self._repository.add_dispensation(dispensation, audit=requested)
        self._log_dispensation("dispensation requested", "dispensation_requested", stored)
        return self._dispensation_view(stored, now.date())

    async def decide_dispensation(
        self,
        dispensation_id: UUID,
        decision: DispensationDecision,
        *,
        expected_revision: int,
        note: str = "",
        expires_on: date | None = None,
    ) -> DispensationView:
        """Grant (confirming or moving the expiry), refuse or revoke: the approver's (E11)."""
        caller = require_approver()
        now = self._now()
        separate = self._architecture.separates_duties

        def decide(current: Dispensation) -> Dispensation:
            check_dispensation_revision(current, expected_revision)
            return plan_dispensation_decision(
                current,
                decision,
                caller=caller,
                now=now,
                today=now.date(),
                separate_duties=separate,
                note=note,
                expires_on=expires_on,
            )

        def events(write: DispensationWrite) -> tuple[AuditEvent, ...]:
            decided = self._trail.event(
                _DISPENSATION_EVENTS[write.after.state],
                entity_id=write.after.id,
                before=_dispensation_trace(write.before),
                after=_dispensation_trace(write.after),
            )
            superseded = tuple(
                self._trail.event(
                    AuditAction.DISPENSATION_SUPERSEDED,
                    entity_id=other.id,
                    before=_superseded_trace(other),
                    after={"state": DispensationState.SUPERSEDED.value, "by": str(write.after.id)},
                )
                for other in write.superseded
            )
            return (decided, *superseded)

        stored = await self._repository.decide_dispensation(dispensation_id, decide, audit=events)
        self._log_dispensation("dispensation decided", f"dispensation_{decision.value}", stored)
        return self._dispensation_view(stored, now.date())

    @staticmethod
    def _dispensation_view(dispensation: Dispensation, today: date) -> DispensationView:
        return DispensationView(
            dispensation=dispensation,
            expired=dispensation.state is DispensationState.GRANTED and dispensation.expired(today),
            in_force=dispensation.in_force(today),
            decisions=allowed_dispensation_decisions(dispensation),
        )

    # --- Contracts -------------------------------------------------------------------------

    async def list_contracts(
        self, *, engagement_id: UUID | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[tuple[ContractView, ...], int]:
        """The `contract` elements: signed by their review, dated by their validity (E8)."""
        require_caller()
        _page(limit, offset)
        return await self._repository.contracts(
            engagement_id=engagement_id, limit=limit, offset=offset
        )

    # --- Logs ------------------------------------------------------------------------------

    @staticmethod
    def _log(message: str, action: str, review: ComplianceReview) -> None:
        logger.info(
            message,
            extra={
                "action": action,
                "review_id": str(review.id),
                "state": review.state.value,
                "revision": review.revision,
            },
        )

    @staticmethod
    def _log_dispensation(message: str, action: str, dispensation: Dispensation) -> None:
        logger.info(
            message,
            extra={
                "action": action,
                "dispensation_id": str(dispensation.id),
                "state": dispensation.state.value,
                "revision": dispensation.revision,
            },
        )
