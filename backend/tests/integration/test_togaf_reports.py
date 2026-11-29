"""The TOGAF deliverables built against a real PostgreSQL (docs/adr/0088).

What the in-memory doubles cannot prove: that a package seeded through the real stores - its
sub-packages, its plateaus and their members, a requirement realized from another package -
gives every TOGAF template a report, with the coverage read on the whole model and narrowed
to the package, and the plateaus compared through the real recursive reads.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from ea.db.postgres import create_session_factory
from ea.domain.adm import EngagementAction
from ea.domain.archimate import ElementType as E
from ea.domain.archimate import RelationshipType as R
from ea.domain.model import Element
from ea.domain.ports import ElementFilter
from ea.domain.reports import DeliverableTarget, ReportRequest, ReportSubject
from ea.repositories.architecture_store import PostgresArchitectureRepository
from ea.repositories.change_request_store import PostgresChangeRequestRepository
from ea.repositories.compliance_store import PostgresComplianceRepository
from ea.repositories.diagram_store import PostgresDiagramRepository
from ea.repositories.document_store import PostgresDocumentRepository
from ea.repositories.engagement_store import PostgresEngagementRepository
from ea.repositories.package_store import PostgresPackageRepository
from ea.services.analysis import AnalysisService
from ea.services.architecture import ArchitectureService
from ea.services.change_requests import ChangeRequestService
from ea.services.compliance import ComplianceService
from ea.services.diagrams import DiagramService
from ea.services.documents import DocumentService
from ea.services.engagements import EngagementService
from ea.services.files import FileService
from ea.services.packages import PackageService
from ea.services.reports import ReportService
from ea.services.requirements import RequirementService
from ea.services.timeline import TimelineService
from tests.conftest import InMemoryObjectStore

pytestmark = [pytest.mark.integration, pytest.mark.postgres, pytest.mark.asyncio]

TOGAF_IDS = (
    "togaf-architecture-vision",
    "togaf-architecture-definition",
    "togaf-requirements-specification",
    "togaf-migration-plan",
)


class Stores:
    def __init__(self, engine: AsyncEngine) -> None:
        sessions = create_session_factory(engine)
        graph = PostgresArchitectureRepository(sessions)
        package_store = PostgresPackageRepository(sessions)
        self.architecture = ArchitectureService(graph)
        self.packages = PackageService(package_store)
        self.documents = DocumentService(PostgresDocumentRepository(sessions), self.architecture)
        self.reports = ReportService(
            DiagramService(
                PostgresDiagramRepository(sessions), self.architecture, packages=package_store
            ),
            self.architecture,
            self.documents,
            FileService(None, metadata=None),
            packages=self.packages,
            requirements=RequirementService(graph),
            timeline=TimelineService(self.architecture, graph),
        )

    async def element(self, kind: E, name: str, **properties: str) -> Element:
        return await self.architecture.create_element(
            element_type=kind, name=name, properties=properties or None
        )

    async def link(self, kind: R, source: Element, target: Element) -> None:
        await self.architecture.connect(
            relationship_type=kind, source_id=source.id, target_id=target.id
        )


@pytest.fixture
def stores(engine_at_head: AsyncEngine) -> Stores:
    return Stores(engine_at_head)


async def test_every_togaf_template_builds_over_a_seeded_package(stores: Stores) -> None:
    root = (await stores.packages.create(name="Finance")).package
    child = (await stores.packages.create(name="Paie", parent_id=root.id)).package
    elsewhere = (await stores.packages.create(name="Socle")).package
    cfo = await stores.element(E.STAKEHOLDER, "Direction financière")
    goal = await stores.element(E.GOAL, "Clore en trois jours")
    app = await stores.element(E.APPLICATION_COMPONENT, "Facturation")
    node = await stores.element(E.NODE, "Serveur de paie")
    requirement = await stores.element(E.REQUIREMENT, "Tracer les paiements", req_id="REQ-7")
    journal = await stores.element(E.APPLICATION_COMPONENT, "Journal central")
    as_is = await stores.element(E.PLATEAU, "Actuel", valid_from="2026-01-01")
    to_be = await stores.element(E.PLATEAU, "Cible", valid_from="2028-01-01")
    lot = await stores.element(E.WORK_PACKAGE, "Lot migration", valid_from="2026-06-01")
    await stores.link(R.ASSOCIATION, cfo, goal)
    await stores.link(R.SERVING, node, app)
    await stores.link(R.REALIZATION, journal, requirement)
    await stores.link(R.COMPOSITION, as_is, app)
    await stores.link(R.COMPOSITION, to_be, journal)
    await stores.link(R.ASSOCIATION, lot, to_be)
    await stores.packages.move_elements(
        [cfo.id, goal.id, app.id, requirement.id, as_is.id, to_be.id, lot.id], root.id
    )
    await stores.packages.move_elements([node.id], child.id)
    await stores.packages.move_elements([journal.id], elsewhere.id)
    await stores.documents.attach_text(app.id, filename="runbook.md", content="# Exploitation\n")

    html = {
        template: (
            await stores.reports.build(
                ReportRequest(template, ReportSubject("package", root.id), "html")
            )
        ).content.decode()
        for template in TOGAF_IDS
    }

    vision = html["togaf-architecture-vision"]
    assert "Direction financière" in vision
    assert "est associé à" in vision  # the stakeholder x goal matrix
    definition = html["togaf-architecture-definition"]
    assert "Serveur de paie" in definition  # a sub-package is part of the package
    assert "Exploitation" in definition  # the attached document
    assert "Actuel → Cible" in definition
    specification = html["togaf-requirements-specification"]
    assert "REQ-7" in specification
    assert "Journal central" in specification  # realized from another package, still named
    plan = html["togaf-migration-plan"]
    assert "Lot migration" in plan
    assert "2026-06-01" in plan


class EngagementStores(Stores):
    """The same stores, with the engagements, their governance and a bucket double."""

    def __init__(self, engine: AsyncEngine) -> None:
        super().__init__(engine)
        sessions = create_session_factory(engine)
        graph = PostgresArchitectureRepository(sessions)
        self.engagements = EngagementService(
            PostgresEngagementRepository(sessions), self.architecture, self.packages
        )
        engagements = self.engagements
        packages = self.packages

        async def in_scope(engagement_id: UUID, package_id: UUID | None) -> bool:
            scope = (await engagements.get(engagement_id)).state.engagement.scope_package_id
            return await packages.contains(scope, package_id)

        async def scope_ids(package_id: UUID | None, _query: UUID | None) -> tuple[UUID, ...]:
            found = await self.architecture.list_elements(
                ElementFilter(package_id=package_id, include_subpackages=True, limit=1000)
            )
            return tuple(e.id for e in found)

        self.compliance = ComplianceService(
            PostgresComplianceRepository(sessions), self.architecture, engagement_scope=in_scope
        )
        self.requests = ChangeRequestService(
            PostgresChangeRequestRepository(sessions), self.architecture
        )
        self.bucket = InMemoryObjectStore()
        self.reports = ReportService(
            DiagramService(
                PostgresDiagramRepository(sessions),
                self.architecture,
                packages=PostgresPackageRepository(sessions),
            ),
            self.architecture,
            self.documents,
            FileService(self.bucket, metadata=None),
            packages=self.packages,
            requirements=RequirementService(graph),
            timeline=TimelineService(self.architecture, graph),
            engagements=self.engagements,
            compliance=self.compliance,
            change_requests=self.requests,
            analysis=AnalysisService(self.architecture, graph, scope_ids=scope_ids),
        )


async def test_the_engagement_reports_and_a_deliverable_through_the_real_stores(
    engine_at_head: AsyncEngine,
) -> None:
    stores = EngagementStores(engine_at_head)
    scope = (await stores.packages.create(name="Facturation")).package
    app = await stores.element(E.APPLICATION_COMPONENT, "Facturation")
    principle = await stores.element(E.PRINCIPLE, "Chiffrer au repos")
    await stores.packages.move_elements([app.id], scope.id)
    made = await stores.engagements.create(name="Refonte", scope_package_id=scope.id)
    engagement = (
        await stores.engagements.transition(
            made.state.engagement.id, EngagementAction.ACTIVATE, expected_revision=1
        )
    ).state.engagement
    await stores.compliance.create_review(title="Revue du socle", engagement_id=engagement.id)
    await stores.compliance.request_dispensation(
        subject_element_id=app.id,
        criterion_element_id=principle.id,
        justification="Migration en cours",
        expires_on=datetime.now(UTC).date() + timedelta(days=30),
        engagement_id=engagement.id,
    )
    await stores.requests.submit(title="Ajouter un canal", engagement_id=engagement.id)
    on = ReportSubject("engagement", engagement.id)

    assessment = (
        await stores.reports.build(ReportRequest("togaf-compliance-assessment", on, "html"))
    ).content.decode()
    evidence = await stores.element(E.DELIVERABLE, "Vision 2027")
    stored = await stores.reports.deposit(
        ReportRequest("togaf-architecture-vision", on, "html"),
        deliverable=DeliverableTarget(evidence.id, expected_revision=engagement.revision),
    )

    for text in ("Revue du socle", "Chiffrer au repos", "Ajouter un canal", "Orphelin"):
        assert text in assessment
    assert stored.key in stores.bucket.objects
    board = await stores.engagements.get(engagement.id)
    [linked] = board.state.deliverables
    assert linked.element_id == evidence.id
    assert board.state.engagement.revision == engagement.revision + 1
