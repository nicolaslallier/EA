"""Use cases over the ADM engagements (docs/adr/0083, 0084).

Every decision is `domain/adm.py`'s, taken by the repository on the engagement read under its
row lock. What only a service can check is here: that a scope package exists, that a member
or a deliverable is an element of the right type, that the caller holds the right role. The
gestures of governance — closing or reopening an engagement, completing phase G — are the
approver's (`govern`, `approve_phase`); every other write is the editor's.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from ea.domain.adm import (
    MAX_ENGAGEMENT_MEMBERS,
    MAX_ENGAGEMENT_PAGE,
    Board,
    Deliverable,
    DeliverableKind,
    Engagement,
    EngagementAction,
    EngagementChange,
    EngagementState,
    EngagementStatus,
    EngagementSummary,
    EngagementWrite,
    KindRow,
    MemberRole,
    Phase,
    PhaseAction,
    PhaseRow,
    board_of,
    check_deletable,
    check_evidence,
    check_member_type,
    check_revision,
    current_run,
    needs_approver,
    plan_engagement_transition,
    plan_link,
    plan_members,
    plan_phase_transition,
    plan_unlink,
    plan_update,
    plan_waiver,
)
from ea.domain.archimate import ElementType
from ea.domain.audit import AuditAction, listed
from ea.domain.auth import APPROVER_ROLE
from ea.domain.errors import (
    DuplicateEngagementError,
    EngagementNotFoundError,
    InvalidEngagementError,
    NotAuthorisedError,
)
from ea.domain.package_versions import digest
from ea.services.audit import AuditTrail
from ea.services.caller import logged, require_approver, require_caller, require_editor

if TYPE_CHECKING:
    from ea.domain.adm import DeliverableState
    from ea.domain.audit import AuditEvent
    from ea.domain.package_versions import FrozenBy
    from ea.domain.ports import EngagementRepository
    from ea.services.architecture import ArchitectureService
    from ea.services.packages import PackageService

Clock = Callable[[], datetime]
#: The state of the deliverables the governance register feeds, for one engagement
#: (docs/adr/0086, 0087). The seam with the register: this service knows no review.
RegisterReader = Callable[[UUID], Awaitable[Mapping[DeliverableKind, "DeliverableState"]]]

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class EngagementView:
    """The board of one engagement, with where its scope is and whether it is published."""

    board: Board
    scope_path: str
    scope_frozen_by: FrozenBy | None

    @property
    def state(self) -> EngagementState:
        return self.board.state

    @property
    def phases(self) -> tuple[PhaseRow, ...]:
        return self.board.phases

    @property
    def kinds(self) -> tuple[KindRow, ...]:
        return self.board.kinds


def engagement_view(engagement: Engagement) -> dict[str, Any]:
    return {
        "id": str(engagement.id),
        "name": engagement.name,
        "description": engagement.description,
        "status": engagement.status.value,
        "scope_package_id": str(engagement.scope_package_id),
        "work_package_id": str(engagement.work_package_id) if engagement.work_package_id else None,
        "revision": engagement.revision,
    }


def _text(prefix: str, value: str) -> dict[str, Any]:
    """A person's text as the trail keeps it: a length and a digest, never the words."""
    return {f"{prefix}_length": len(value), f"{prefix}_sha256": digest(value) if value else None}


def _deliverable_view(deliverable: Deliverable) -> dict[str, Any]:
    return {
        "id": str(deliverable.id),
        "kind": deliverable.kind.value,
        "element_id": str(deliverable.element_id) if deliverable.element_id else None,
        **_text("reason", deliverable.waived_reason or ""),
    }


_ENGAGEMENT_EVENTS = {
    EngagementAction.ACTIVATE: AuditAction.ENGAGEMENT_ACTIVATED,
    EngagementAction.CLOSE: AuditAction.ENGAGEMENT_CLOSED,
    EngagementAction.REOPEN: AuditAction.ENGAGEMENT_REOPENED,
    EngagementAction.CANCEL: AuditAction.ENGAGEMENT_CANCELLED,
}
_PHASE_EVENTS = {
    PhaseAction.START: AuditAction.ENGAGEMENT_PHASE_STARTED,
    PhaseAction.COMPLETE: AuditAction.ENGAGEMENT_PHASE_COMPLETED,
    PhaseAction.SKIP: AuditAction.ENGAGEMENT_PHASE_SKIPPED,
}


def _the_approvers(what: str) -> NotAuthorisedError:
    return NotAuthorisedError(f"{what} needs the {APPROVER_ROLE} role")


class EngagementService:
    def __init__(
        self,
        repository: EngagementRepository,
        architecture: ArchitectureService,
        packages: PackageService,
        *,
        clock: Clock = _utc_now,
        register: RegisterReader | None = None,
    ) -> None:
        self._repository = repository
        self._architecture = architecture
        self._packages = packages
        self._now = clock
        self._register = register
        self._trail = AuditTrail(clock)

    # --- Reading -------------------------------------------------------------------------

    async def list_engagements(
        self, *, status: EngagementStatus | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[tuple[EngagementSummary, ...], int]:
        require_caller()
        if not 1 <= limit <= MAX_ENGAGEMENT_PAGE or offset < 0:
            msg = f"a page holds 1 to {MAX_ENGAGEMENT_PAGE} engagements from offset 0"
            raise ValueError(msg)
        return await self._repository.list_page(status=status, limit=limit, offset=offset)

    async def get(self, engagement_id: UUID) -> EngagementView:
        require_caller()
        state = await self._repository.get(engagement_id)
        if state is None:
            msg = f"no engagement with id {engagement_id}"
            raise EngagementNotFoundError(msg)
        return await self._view(state)

    async def _view(self, state: EngagementState) -> EngagementView:
        scope = await self._packages.get(state.engagement.scope_package_id)
        register = await self._register(state.engagement.id) if self._register is not None else None
        return EngagementView(board_of(state, register), scope.path, scope.frozen_by)

    # --- Writing the engagement ---------------------------------------------------------

    async def create(
        self,
        *,
        name: str,
        scope_package_id: UUID,
        description: str = "",
        work_package_id: UUID | None = None,
    ) -> EngagementView:
        caller = require_editor()
        await self._packages.get(scope_package_id)  # a readable 404 before the foreign key
        await self._check_work_package(work_package_id)
        engagement = Engagement.create(
            name=name,
            scope_package_id=scope_package_id,
            description=description,
            work_package_id=work_package_id,
            created_by_sub=caller.subject,
            now=self._now(),
        )

        def created(state: EngagementState) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.ENGAGEMENT_CREATED,
                    entity_id=state.engagement.id,
                    after=engagement_view(state.engagement),
                ),
            )

        state = await self._repository.add(engagement, audit=created)
        self._log("engagement created: %r", state.engagement, "engagement_created")
        return await self._view(state)

    async def update(
        self,
        engagement_id: UUID,
        *,
        expected_revision: int,
        name: str | None = None,
        description: str | None = None,
        scope_package_id: UUID | None = None,
        work_package_id: UUID | None = None,
        clear_work_package: bool = False,
    ) -> EngagementView:
        """Rename, describe, re-scope or re-attach to a work package. An omitted field is kept."""
        require_editor()
        if scope_package_id is not None:
            await self._packages.get(scope_package_id)
        await self._check_work_package(work_package_id)
        now = self._now()

        def decide(state: EngagementState) -> EngagementChange:
            check_revision(state, expected_revision)
            return plan_update(
                state,
                now=now,
                name=name,
                description=description,
                scope_package_id=scope_package_id,
                work_package_id=work_package_id,
                clear_work_package=clear_work_package,
            )

        def events(write: EngagementWrite) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.ENGAGEMENT_UPDATED,
                    entity_id=engagement_id,
                    before=engagement_view(write.before.engagement),
                    after=engagement_view(write.change.engagement),
                ),
            )

        state = await self._repository.change(engagement_id, decide, audit=events)
        return await self._done(state)

    async def delete(self, engagement_id: UUID) -> None:
        """Delete a draft or cancelled engagement — never a package, never an element."""
        require_editor()

        def events(state: EngagementState) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.ENGAGEMENT_DELETED,
                    entity_id=engagement_id,
                    before={
                        **engagement_view(state.engagement),
                        "runs": len(state.runs),
                        "deliverables": listed([d.id for d in state.deliverables]),
                        "members": len(state.members),
                    },
                ),
            )

        if not await self._repository.delete(engagement_id, check_deletable, audit=events):
            msg = f"no engagement with id {engagement_id}"
            raise EngagementNotFoundError(msg)
        logger.info(
            "engagement deleted",
            extra={"action": "engagement_deleted", "engagement_id": str(engagement_id)},
        )

    async def transition(
        self, engagement_id: UUID, action: EngagementAction, *, expected_revision: int
    ) -> EngagementView:
        """Activate, or cancel a draft. Closing, reopening and cancelling an active engagement
        are `govern`, the approver's — judged on the status read under the lock."""
        caller = require_editor()
        if action is not EngagementAction.CANCEL and needs_approver(None, action):
            raise _the_approvers(f"to {action.value} an engagement")
        return await self._move(
            engagement_id, action, expected_revision, caller.subject, approver=False
        )

    async def govern(
        self, engagement_id: UUID, action: EngagementAction, *, expected_revision: int
    ) -> EngagementView:
        """Close, reopen, or cancel an active engagement: the approver's gestures
        (docs/adr/0083, O3)."""
        caller = require_approver()
        if not needs_approver(None, action):
            msg = f"to {action.value} an engagement is an editor's gesture, not an approval"
            raise InvalidEngagementError(msg)
        return await self._move(
            engagement_id, action, expected_revision, caller.subject, approver=True
        )

    async def _move(
        self,
        engagement_id: UUID,
        action: EngagementAction,
        expected_revision: int,
        sub: str,
        *,
        approver: bool,
    ) -> EngagementView:
        now = self._now()

        def decide(state: EngagementState) -> EngagementChange:
            check_revision(state, expected_revision)
            # Who may cancel depends on the status, read here under the lock.
            wanted = needs_approver(None, action, status=state.engagement.status)
            if wanted and not approver:
                raise _the_approvers(
                    f"to {action.value} an {state.engagement.status.value} engagement"
                )
            if approver and not wanted:
                msg = (
                    f"to {action.value} a {state.engagement.status.value} engagement is an "
                    "editor's gesture, not an approval"
                )
                raise InvalidEngagementError(msg)
            return plan_engagement_transition(state, action, now=now, by_sub=sub)

        def events(write: EngagementWrite) -> tuple[AuditEvent, ...]:
            before, after = write.before.engagement, write.change.engagement
            return (
                self._trail.event(
                    _ENGAGEMENT_EVENTS[action],
                    entity_id=engagement_id,
                    before={"status": before.status.value, "revision": before.revision},
                    after={"status": after.status.value, "revision": after.revision},
                ),
            )

        state = await self._repository.change(engagement_id, decide, audit=events)
        return await self._done(state)

    # --- The phases ------------------------------------------------------------------------

    async def advance_phase(
        self,
        engagement_id: UUID,
        phase: Phase,
        action: PhaseAction,
        *,
        expected_revision: int,
        note: str = "",
    ) -> EngagementView:
        """Start, complete or skip a phase. Completing G is `approve_phase`, the approver's."""
        caller = require_editor()
        if needs_approver(phase, action):
            raise _the_approvers(f"to {action.value} phase {phase.value}")
        return await self._phase(
            engagement_id, phase, action, expected_revision, note, caller.subject
        )

    async def approve_phase(
        self, engagement_id: UUID, phase: Phase, *, expected_revision: int, note: str = ""
    ) -> EngagementView:
        """Complete a phase whose completion is a governance act — G, where the contract binds."""
        caller = require_approver()
        if not needs_approver(phase, PhaseAction.COMPLETE):
            msg = f"completing phase {phase.value} is an editor's gesture, not an approval"
            raise InvalidEngagementError(msg)
        return await self._phase(
            engagement_id, phase, PhaseAction.COMPLETE, expected_revision, note, caller.subject
        )

    async def _phase(
        self,
        engagement_id: UUID,
        phase: Phase,
        action: PhaseAction,
        expected_revision: int,
        note: str,
        sub: str,
    ) -> EngagementView:
        now = self._now()

        def decide(state: EngagementState) -> EngagementChange:
            check_revision(state, expected_revision)
            return plan_phase_transition(state, phase, action, now=now, by_sub=sub, note=note)

        def events(write: EngagementWrite) -> tuple[AuditEvent, ...]:
            run = current_run(write.change.applied_to(write.before).runs, phase)
            return (
                self._trail.event(
                    _PHASE_EVENTS[action],
                    entity_id=engagement_id,
                    after={
                        "phase": phase.value,
                        "iteration": run.iteration if run else None,
                        "state": run.state.value if run else None,
                        "revision": write.change.engagement.revision,
                        **_text("note", run.note if run else ""),
                    },
                ),
            )

        state = await self._repository.change(engagement_id, decide, audit=events)
        return await self._done(state)

    # --- Members and deliverables ----------------------------------------------------------

    async def set_members(
        self,
        engagement_id: UUID,
        role: MemberRole,
        element_ids: Sequence[UUID],
        *,
        expected_revision: int,
    ) -> EngagementView:
        """Replace the stakeholders or the principles the engagement names."""
        require_editor()
        unique = tuple(dict.fromkeys(element_ids))
        if len(unique) > MAX_ENGAGEMENT_MEMBERS:
            msg = f"an engagement names at most {MAX_ENGAGEMENT_MEMBERS} {role.value}s"
            raise InvalidEngagementError(msg)
        for element_id in unique:
            element = await self._architecture.get_element(element_id)
            check_member_type(role, element.element_type)
        now = self._now()

        def decide(state: EngagementState) -> EngagementChange:
            check_revision(state, expected_revision)
            return plan_members(state, role, unique, now=now)

        def events(write: EngagementWrite) -> tuple[AuditEvent, ...]:
            before = [m.element_id for m in write.before.members if m.role is role]
            return (
                self._trail.event(
                    AuditAction.ENGAGEMENT_MEMBERS_CHANGED,
                    entity_id=engagement_id,
                    before={"role": role.value, **listed(before)},
                    after={"role": role.value, **listed(unique)},
                ),
            )

        state = await self._repository.change(engagement_id, decide, audit=events)
        return await self._done(state)

    async def link_deliverable(
        self,
        engagement_id: UUID,
        kind: DeliverableKind,
        element_id: UUID,
        *,
        expected_revision: int,
    ) -> EngagementView:
        """Name an element as the evidence of a deliverable. Its review is its state."""
        caller = require_editor()
        element = await self._architecture.get_element(element_id)
        check_evidence(kind, element.element_type)
        now = self._now()
        deliverable = Deliverable(
            id=uuid4(),
            kind=kind,
            element_id=element.id,
            waived_reason=None,
            created_at=now,
            by_sub=caller.subject,
            element_name=element.name,
            element_type=element.element_type,
            approval=element.approval_state,
        )

        def decide(state: EngagementState) -> EngagementChange:
            check_revision(state, expected_revision)
            return plan_link(state, deliverable, now=now)

        def events(write: EngagementWrite) -> tuple[AuditEvent, ...]:
            return (
                self._trail.event(
                    AuditAction.ENGAGEMENT_DELIVERABLE_LINKED,
                    entity_id=engagement_id,
                    after=_deliverable_view(deliverable),
                ),
            )

        state = await self._repository.change(engagement_id, decide, audit=events)
        return await self._done(state)

    async def ready_to_link(
        self,
        engagement_id: UUID,
        kind: DeliverableKind,
        element_id: UUID,
        *,
        expected_revision: int,
    ) -> bool:
        """Whether `link_deliverable` would take this link now, judged and not written.

        For a write that comes later, after a long step (a report built, docs/adr/0089): the
        same checks, on the state read now. `True` when the element already evidences the kind
        — nothing left to link. The write itself judges again, under the lock.
        """
        caller = require_editor()
        element = await self._architecture.get_element(element_id)
        check_evidence(kind, element.element_type)
        state = await self._repository.get(engagement_id)
        if state is None:
            msg = f"no engagement with id {engagement_id}"
            raise EngagementNotFoundError(msg)
        check_revision(state, expected_revision)
        candidate = Deliverable(
            id=uuid4(),
            kind=kind,
            element_id=element.id,
            waived_reason=None,
            created_at=self._now(),
            by_sub=caller.subject,
            element_type=element.element_type,
        )
        try:
            plan_link(state, candidate, now=self._now())
        except DuplicateEngagementError:
            return True
        return False

    async def waive_deliverable(
        self,
        engagement_id: UUID,
        kind: DeliverableKind,
        reason: str,
        *,
        expected_revision: int,
    ) -> EngagementView:
        """Dispense with a deliverable, with the reason why. The reason is kept, not logged."""
        caller = require_editor()
        now = self._now()

        def decide(state: EngagementState) -> EngagementChange:
            check_revision(state, expected_revision)
            return plan_waiver(state, kind, reason, now=now, by_sub=caller.subject)

        def events(write: EngagementWrite) -> tuple[AuditEvent, ...]:
            [waiver] = write.change.deliverables_added
            return (
                self._trail.event(
                    AuditAction.ENGAGEMENT_DELIVERABLE_WAIVED,
                    entity_id=engagement_id,
                    after=_deliverable_view(waiver),
                ),
            )

        state = await self._repository.change(engagement_id, decide, audit=events)
        return await self._done(state)

    async def unlink_deliverable(
        self, engagement_id: UUID, deliverable_id: UUID, *, expected_revision: int
    ) -> EngagementView:
        """Take a deliverable or a waiver off the engagement. The element stays."""
        require_editor()
        now = self._now()

        def decide(state: EngagementState) -> EngagementChange:
            check_revision(state, expected_revision)
            return plan_unlink(state, deliverable_id, now=now)

        def events(write: EngagementWrite) -> tuple[AuditEvent, ...]:
            [gone] = [d for d in write.before.deliverables if d.id == deliverable_id]
            return (
                self._trail.event(
                    AuditAction.ENGAGEMENT_DELIVERABLE_UNLINKED,
                    entity_id=engagement_id,
                    before=_deliverable_view(gone),
                ),
            )

        state = await self._repository.change(engagement_id, decide, audit=events)
        return await self._done(state)

    # --- Shared ------------------------------------------------------------------------------

    async def _check_work_package(self, element_id: UUID | None) -> None:
        if element_id is None:
            return
        element = await self._architecture.get_element(element_id)
        if element.element_type is not ElementType.WORK_PACKAGE:
            msg = "an engagement's work package is a `work_package` element"
            raise InvalidEngagementError(msg)

    async def _done(self, state: EngagementState) -> EngagementView:
        self._log("engagement changed: %r", state.engagement, "engagement_changed")
        return await self._view(state)

    @staticmethod
    def _log(message: str, engagement: Engagement, action: str) -> None:
        logger.info(
            message,
            logged(engagement.name),
            extra={
                "action": action,
                "engagement_id": str(engagement.id),
                "revision": engagement.revision,
            },
        )
