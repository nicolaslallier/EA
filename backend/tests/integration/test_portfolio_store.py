"""The radar, the capability map and the TIME portfolio over a real PostgreSQL (docs/adr/0085).

What the double cannot prove: that the type, layer and presence filters the readings hand to
the SQL select what the pure functions expect, and that the containment links come back.
"""

from __future__ import annotations

import pytest

from ea.domain.archimate import ElementType as E
from ea.domain.archimate import RelationshipType as R
from ea.domain.portfolio import Quadrant
from ea.repositories.architecture_store import PostgresArchitectureRepository
from ea.services.analysis import AnalysisService
from ea.services.architecture import ArchitectureService

pytestmark = [pytest.mark.integration, pytest.mark.postgres, pytest.mark.asyncio]


@pytest.fixture
def analysis(
    graph_service: ArchitectureService, graph_repository: PostgresArchitectureRepository
) -> AnalysisService:
    return AnalysisService(graph_service, graph_repository)


async def test_the_radar_reads_only_technology_elements_carrying_the_key(
    graph_service: ArchitectureService, analysis: AnalysisService
) -> None:
    create = graph_service.create_element
    await create(
        element_type=E.SYSTEM_SOFTWARE,
        name="PostgreSQL",
        properties={"standard_status": "Standard"},
    )
    await create(
        element_type=E.TECHNOLOGY_SERVICE, name="REST", properties={"standard_status": "emerging"}
    )
    await create(element_type=E.ARTIFACT, name="old.jar", properties={"standard_status": "retire"})
    await create(element_type=E.NODE, name="srv-01")
    await create(
        element_type=E.APPLICATION_COMPONENT, name="CRM", properties={"standard_status": "standard"}
    )

    radar = await analysis.technology_radar()

    assert [(b.name, b.status) for b in radar.blips] == [
        ("PostgreSQL", "standard"),
        ("REST", "emerging"),
    ]
    assert [u.name for u in radar.unreadable] == ["old.jar"]
    assert (radar.total, radar.unclassified) == (4, 1)


async def test_the_capability_hierarchy_follows_composition_and_aggregation(
    graph_service: ArchitectureService, analysis: AnalysisService
) -> None:
    create = graph_service.create_element
    sell = await create(element_type=E.CAPABILITY, name="Vendre")
    bill = await create(
        element_type=E.CAPABILITY,
        name="Facturer",
        properties={"maturity_current": "2", "maturity_target": "4"},
    )
    remind = await create(element_type=E.CAPABILITY, name="Relancer")
    ship = await create(element_type=E.CAPABILITY, name="Livrer")
    await graph_service.connect(
        relationship_type=R.COMPOSITION, source_id=sell.id, target_id=bill.id
    )
    await graph_service.connect(
        relationship_type=R.AGGREGATION, source_id=bill.id, target_id=remind.id
    )
    await graph_service.connect(
        relationship_type=R.ASSOCIATION, source_id=sell.id, target_id=ship.id
    )

    result = await analysis.capability_map()

    assert [(n.name, n.depth) for n in result.nodes] == [
        ("Livrer", 0),
        ("Vendre", 0),
        ("Facturer", 1),
        ("Relancer", 2),
    ]
    assert next(n for n in result.nodes if n.name == "Facturer").gap == 2


async def test_the_portfolio_reads_the_application_components(
    graph_service: ArchitectureService, analysis: AnalysisService
) -> None:
    await graph_service.create_element(
        element_type=E.APPLICATION_COMPONENT,
        name="CRM",
        properties={"business_fit": "5", "technical_fit": "1", "time_decision": "eliminate"},
    )
    await graph_service.create_element(element_type=E.APPLICATION_SERVICE, name="Billing API")

    result = await analysis.application_portfolio()

    assert [(a.name, a.quadrant, a.diverges) for a in result.applications] == [
        ("CRM", Quadrant.MIGRATE, True)
    ]
