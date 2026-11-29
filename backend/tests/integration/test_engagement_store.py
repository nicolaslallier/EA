"""`PostgresEngagementRepository` and `EngagementService` against a real PostgreSQL.

What only the database can show: two writers serialised by the engagement's row lock, a stale
revision that writes nothing, the event committed with the write and only with it, an element's
deletion that takes its attachments and says so, a package in scope that cannot be deleted — and
an engagement that keeps moving once its scope is published (docs/adr/0083, D13).
"""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ea.db.postgres import create_session_factory
from ea.domain.adm import (
    DeliverableKind,
    EngagementAction,
    EngagementChange,
    EngagementState,
    EngagementStatus,
    MemberRole,
    Phase,
    PhaseAction,
    PhaseRun,
    PhaseState,
    RunState,
)
from ea.domain.approval import Transition
from ea.domain.archimate import ElementType as E
from ea.domain.audit import AuditAction, AuditFilter, EntityKind
from ea.domain.errors import (
    EngagementStaleError,
    InvalidTransitionError,
    PackageInEngagementError,
)
from ea.repositories.audit_store import PostgresAuditRepository
from ea.repositories.engagement_store import PostgresEngagementRepository
from ea.repositories.package_store import PostgresPackageRepository
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.engagements import EngagementService
from ea.services.packages import PackageService
from tests.conftest import an_approver
from tests.integration.test_package_freeze_triggers import publish

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio]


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
def trail(engine_at_head: AsyncEngine) -> PostgresAuditRepository:
    return PostgresAuditRepository(create_session_factory(engine_at_head))


async def an_active(engagements: EngagementService, packages: PackageService) -> tuple[UUID, int]:
    scope = (await packages.create(name="Facturation")).package.id
    made = await engagements.create(name="Refonte", scope_package_id=scope)
    active = await engagements.transition(
        made.state.engagement.id,
        EngagementAction.ACTIVATE,
        expected_revision=made.state.engagement.revision,
    )
    return active.state.engagement.id, active.state.engagement.revision


async def test_a_board_survives_a_round_trip(
    engagements: EngagementService, packages: PackageService, graph_service: ArchitectureService
) -> None:
    engagement_id, revision = await an_active(engagements, packages)
    person = await graph_service.create_element(element_type=E.STAKEHOLDER, name="DSI")
    vision = await graph_service.create_element(element_type=E.DELIVERABLE, name="Vision")

    await engagements.set_members(
        engagement_id, MemberRole.STAKEHOLDER, [person.id], expected_revision=revision
    )
    board = await engagements.link_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_VISION,
        vision.id,
        expected_revision=revision + 1,
    )
    read = await engagements.get(engagement_id)

    assert read.state == board.state
    assert [(m.role, m.name) for m in read.state.members] == [(MemberRole.STAKEHOLDER, "DSI")]
    [deliverable] = read.state.deliverables
    assert (deliverable.element_name, deliverable.element_type) == ("Vision", E.DELIVERABLE)
    phases = {row.phase: row.state for row in read.phases}
    assert phases[Phase.REQUIREMENTS] is PhaseState.IN_PROGRESS


async def test_two_starts_of_one_phase_one_wins(
    engagements: EngagementService, packages: PackageService
) -> None:
    engagement_id, revision = await an_active(engagements, packages)

    outcomes = await asyncio.gather(
        *(
            engagements.advance_phase(
                engagement_id, Phase.B, PhaseAction.START, expected_revision=revision
            )
            for _ in range(2)
        ),
        return_exceptions=True,
    )

    assert sum(not isinstance(o, BaseException) for o in outcomes) == 1
    assert any(isinstance(o, EngagementStaleError | InvalidTransitionError) for o in outcomes)
    board = await engagements.get(engagement_id)
    assert [r.iteration for r in board.state.runs if r.phase is Phase.B] == [1]


async def test_a_stale_revision_is_a_conflict_and_writes_nothing(
    engagements: EngagementService,
    packages: PackageService,
    trail: PostgresAuditRepository,
) -> None:
    engagement_id, revision = await an_active(engagements, packages)
    before = await trail.page(AuditFilter(entity_kind=EntityKind.ENGAGEMENT))

    with pytest.raises(EngagementStaleError):
        await engagements.advance_phase(
            engagement_id, Phase.C, PhaseAction.START, expected_revision=revision + 5
        )

    after = await trail.page(AuditFilter(entity_kind=EntityKind.ENGAGEMENT))
    assert len(after.events) == len(before.events)
    assert (await engagements.get(engagement_id)).state.engagement.revision == revision


async def test_the_event_is_there_iff_the_write_is(
    engagements: EngagementService,
    packages: PackageService,
    trail: PostgresAuditRepository,
) -> None:
    engagement_id, revision = await an_active(engagements, packages)

    await engagements.advance_phase(
        engagement_id, Phase.A, PhaseAction.START, expected_revision=revision, note="lancement"
    )

    page = await trail.page(AuditFilter(entity_id=engagement_id))
    actions = [e.action for e in page.events]
    assert actions[0] is AuditAction.ENGAGEMENT_PHASE_STARTED
    assert AuditAction.ENGAGEMENT_ACTIVATED in actions
    assert "lancement" not in str(page.events[0].after)


async def test_deleting_an_element_takes_its_attachments_and_says_so(
    engagements: EngagementService,
    packages: PackageService,
    graph_service: ArchitectureService,
    trail: PostgresAuditRepository,
) -> None:
    engagement_id, revision = await an_active(engagements, packages)
    vision = await graph_service.create_element(element_type=E.DELIVERABLE, name="Vision")
    await engagements.link_deliverable(
        engagement_id, DeliverableKind.ARCHITECTURE_VISION, vision.id, expected_revision=revision
    )

    await graph_service.delete_element(vision.id)

    assert (await engagements.get(engagement_id)).state.deliverables == ()
    page = await trail.page(AuditFilter(entity_kind=EntityKind.ELEMENT, entity_id=vision.id))
    deleted = next(e for e in page.events if e.action is AuditAction.ELEMENT_DELETED)
    assert deleted.before is not None
    assert deleted.before["cascaded"]["engagements"] == {
        "count": 1,
        "ids": [str(engagement_id)],
    }


async def test_a_package_in_scope_is_not_deleted(
    engagements: EngagementService, packages: PackageService
) -> None:
    scope = (await packages.create(name="Périmètre")).package.id
    await engagements.create(name="Refonte", scope_package_id=scope)

    with pytest.raises(PackageInEngagementError):
        await packages.delete(scope, move_contents_to=None)


async def test_a_phase_still_advances_once_its_scope_is_published(
    engagements: EngagementService, packages: PackageService, engine_at_head: AsyncEngine
) -> None:
    engagement_id, revision = await an_active(engagements, packages)
    scope = (await engagements.get(engagement_id)).state.engagement.scope_package_id
    async with engine_at_head.begin() as connection:
        await publish(connection, scope)

    board = await engagements.advance_phase(
        engagement_id, Phase.F, PhaseAction.START, expected_revision=revision
    )

    assert board.scope_frozen_by is not None
    assert {row.phase: row.state for row in board.phases}[Phase.F] is PhaseState.IN_PROGRESS


async def test_a_deliverable_of_a_published_subtree_is_still_linked(
    engagements: EngagementService,
    packages: PackageService,
    graph_service: ArchitectureService,
    engine_at_head: AsyncEngine,
) -> None:
    engagement_id, revision = await an_active(engagements, packages)
    scope = (await engagements.get(engagement_id)).state.engagement.scope_package_id
    contract = await graph_service.create_element(element_type=E.CONTRACT, name="Contrat")
    async with engine_at_head.begin() as connection:
        await connection.execute(
            text("UPDATE elements SET package_id = :p WHERE id = :e"),
            {"p": scope, "e": contract.id},
        )
        await publish(connection, scope)

    board = await engagements.link_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_CONTRACT,
        contract.id,
        expected_revision=revision,
    )

    assert [d.element_id for d in board.state.deliverables] == [contract.id]


async def test_closing_with_an_approved_contract_ends_requirements_management(
    engagements: EngagementService, packages: PackageService, graph_service: ArchitectureService
) -> None:
    engagement_id, revision = await an_active(engagements, packages)
    contract = await graph_service.create_element(element_type=E.CONTRACT, name="Contrat")
    submitted = await graph_service.transition_element(contract.id, Transition.SUBMIT)
    with acting_as(an_approver()):
        await graph_service.transition_element(
            contract.id, Transition.APPROVE, expected_revision=submitted.revision
        )
    board = await engagements.advance_phase(
        engagement_id, Phase.G, PhaseAction.START, expected_revision=revision
    )
    board = await engagements.link_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_CONTRACT,
        contract.id,
        expected_revision=board.state.engagement.revision,
    )

    board = await engagements.waive_deliverable(
        engagement_id,
        DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
        "portées par le programme",
        expected_revision=board.state.engagement.revision,
    )

    with acting_as(an_approver()):
        board = await engagements.approve_phase(
            engagement_id, Phase.G, expected_revision=board.state.engagement.revision
        )
        board = await engagements.govern(
            engagement_id, EngagementAction.CLOSE, expected_revision=board.state.engagement.revision
        )

    assert board.state.engagement.status is EngagementStatus.CLOSED
    phases = {row.phase: row.state for row in board.phases}
    assert phases[Phase.REQUIREMENTS] is PhaseState.COMPLETED
    assert phases[Phase.G] is PhaseState.COMPLETED


@pytest.mark.parametrize(
    ("iteration", "why"),
    [(2, "a second run in progress"), (1, "the same iteration twice")],
)
async def test_a_run_the_database_refuses_is_a_typed_conflict_not_a_500(
    engagements: EngagementService,
    packages: PackageService,
    engine_at_head: AsyncEngine,
    iteration: int,
    why: str,
) -> None:
    """The row lock keeps the domain right; should a write slip past it, the unique indexes
    of `adm_phase_runs` refuse it, and the refusal is read by the constraint's name."""
    engagement_id, revision = await an_active(engagements, packages)
    board = await engagements.advance_phase(
        engagement_id, Phase.B, PhaseAction.START, expected_revision=revision
    )
    store = PostgresEngagementRepository(create_session_factory(engine_at_head))

    def a_wrong_decision(state: EngagementState) -> EngagementChange:
        return EngagementChange(
            state.engagement,
            runs_added=(
                PhaseRun(
                    id=uuid4(),
                    phase=Phase.B,
                    iteration=iteration,
                    state=RunState.IN_PROGRESS,
                    started_at=board.state.engagement.updated_at,
                    ended_at=None,
                    note="",
                    by_sub="e",
                ),
            ),
        )

    with pytest.raises(EngagementStaleError, match="read the engagement again"):
        await store.change(engagement_id, a_wrong_decision, audit=lambda _: ())
