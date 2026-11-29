"""The TOGAF deliverables built against a real PostgreSQL (docs/adr/0088).

What the in-memory doubles cannot prove: that a package seeded through the real stores - its
sub-packages, its plateaus and their members, a requirement realized from another package -
gives every TOGAF template a report, with the coverage read on the whole model and narrowed
to the package, and the plateaus compared through the real recursive reads.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from ea.db.postgres import create_session_factory
from ea.domain.archimate import ElementType as E
from ea.domain.archimate import RelationshipType as R
from ea.domain.model import Element
from ea.domain.reports import ReportRequest, ReportSubject
from ea.repositories.architecture_store import PostgresArchitectureRepository
from ea.repositories.diagram_store import PostgresDiagramRepository
from ea.repositories.document_store import PostgresDocumentRepository
from ea.repositories.package_store import PostgresPackageRepository
from ea.services.architecture import ArchitectureService
from ea.services.diagrams import DiagramService
from ea.services.documents import DocumentService
from ea.services.files import FileService
from ea.services.packages import PackageService
from ea.services.reports import ReportService
from ea.services.requirements import RequirementService
from ea.services.timeline import TimelineService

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
