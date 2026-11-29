"""A diagram that declares a viewpoint keeps to it (docs/adr/0081).

What is refused is *adding* a box the viewpoint does not admit, or a route for a
link whose type it does not admit; what is already there stays, is listed as
outside the viewpoint, and is the quality rule's to report.
"""

from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

import pytest

from ea.domain.archimate import VIEWPOINTS, ElementType, RelationshipType, ViewpointId
from ea.domain.audit import diagram_view
from ea.domain.diagram_objects import DiagramEdge
from ea.domain.diagrams import Diagram, DiagramNode
from ea.domain.errors import NotAuthorisedError, ViewpointViolationError
from ea.domain.model import Element
from ea.domain.packages import UNSET
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.diagrams import DiagramService
from tests.conftest import FIXED_NOW, a_reader, lay_out

_E = ElementType


async def an_element(
    service: ArchitectureService, element_type: ElementType, name: str | None = None
) -> Element:
    return await service.create_element(
        element_type=element_type, name=name or f"{element_type.value}-{uuid4().hex[:6]}"
    )


class TestTheDiagramItself:
    def test_a_diagram_is_created_without_a_viewpoint_by_default(self) -> None:
        assert Diagram.create(name="Vue", now=FIXED_NOW).viewpoint is None

    def test_revise_keeps_the_viewpoint_when_it_is_left_out(self) -> None:
        diagram = Diagram.create(name="Vue", now=FIXED_NOW, viewpoint=ViewpointId.ORGANIZATION)
        assert diagram.revise(now=FIXED_NOW, name="Autre").viewpoint is ViewpointId.ORGANIZATION
        assert diagram.revise(now=FIXED_NOW, viewpoint=UNSET).viewpoint is ViewpointId.ORGANIZATION

    def test_revise_to_none_removes_the_viewpoint(self) -> None:
        diagram = Diagram.create(name="Vue", now=FIXED_NOW, viewpoint=ViewpointId.ORGANIZATION)
        assert diagram.revise(now=FIXED_NOW, viewpoint=None).viewpoint is None

    def test_the_audit_view_of_a_diagram_names_its_viewpoint(self) -> None:
        diagram = Diagram.create(name="Vue", now=FIXED_NOW, viewpoint=ViewpointId.TECHNOLOGY)
        assert diagram_view(diagram)["viewpoint"] == "technology"
        assert diagram_view(Diagram.create(name="Vue", now=FIXED_NOW))["viewpoint"] is None


@pytest.mark.asyncio
class TestPlacing:
    async def test_a_box_outside_the_viewpoint_is_refused_when_added(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        node = await an_element(service, _E.NODE)
        diagram = await diagram_service.create(name="Org", viewpoint=ViewpointId.ORGANIZATION)

        with pytest.raises(ViewpointViolationError):
            await lay_out(diagram_service, diagram.id, [DiagramNode(node.id, 0, 0)])

        assert (await diagram_service.get(diagram.id)).revision == 0

    async def test_the_refusal_names_the_types_and_no_element_name(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        node = await an_element(service, _E.NODE, "Serveur-secret")
        device = await an_element(service, _E.DEVICE, "Poste-secret")
        actor = await an_element(service, _E.BUSINESS_ACTOR)
        diagram = await diagram_service.create(name="Org", viewpoint=ViewpointId.ORGANIZATION)

        with pytest.raises(ViewpointViolationError) as refused:
            await lay_out(
                diagram_service,
                diagram.id,
                [DiagramNode(n.id, 0, 0) for n in (node, device, actor)],
            )

        message = str(refused.value)
        assert "organization" in message
        assert "node" in message and "device" in message
        assert "2" in message
        assert "secret" not in message

    async def test_a_box_already_stored_outside_the_viewpoint_can_still_be_moved(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        node = await an_element(service, _E.NODE)
        diagram = await diagram_service.create(name="Org")
        await lay_out(diagram_service, diagram.id, [DiagramNode(node.id, 0, 0)])
        await diagram_service.update(diagram.id, viewpoint=ViewpointId.ORGANIZATION)

        revision = await lay_out(diagram_service, diagram.id, [DiagramNode(node.id, 50, 50)])

        assert revision == 2

    async def test_a_diagram_without_viewpoint_accepts_any_type(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        node = await an_element(service, _E.NODE)
        actor = await an_element(service, _E.BUSINESS_ACTOR)
        diagram = await diagram_service.create(name="Libre")

        assert await lay_out(
            diagram_service, diagram.id, [DiagramNode(node.id, 0, 0), DiagramNode(actor.id, 9, 9)]
        )

    async def test_junction_and_grouping_are_always_accepted(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        grouping = await an_element(service, _E.GROUPING)
        diagram = await diagram_service.create(name="Mig", viewpoint=ViewpointId.MIGRATION)

        assert await lay_out(diagram_service, diagram.id, [DiagramNode(grouping.id, 0, 0)])

    async def test_declaring_a_viewpoint_on_a_populated_diagram_is_accepted(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        node = await an_element(service, _E.NODE)
        diagram = await diagram_service.create(name="Org")
        await lay_out(diagram_service, diagram.id, [DiagramNode(node.id, 0, 0)])

        updated = await diagram_service.update(diagram.id, viewpoint=ViewpointId.ORGANIZATION)

        assert updated.viewpoint is ViewpointId.ORGANIZATION
        assert (await diagram_service.get(diagram.id)).revision == 1

    async def test_leaving_the_viewpoint_out_of_an_update_keeps_it(
        self, diagram_service: DiagramService
    ) -> None:
        diagram = await diagram_service.create(name="Org", viewpoint=ViewpointId.ORGANIZATION)

        updated = await diagram_service.update(diagram.id, name="Organisation")

        assert updated.viewpoint is ViewpointId.ORGANIZATION

    async def test_opening_lists_the_boxes_outside_the_viewpoint(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        node = await an_element(service, _E.NODE)
        actor = await an_element(service, _E.BUSINESS_ACTOR)
        diagram = await diagram_service.create(name="Org")
        await lay_out(
            diagram_service, diagram.id, [DiagramNode(node.id, 0, 0), DiagramNode(actor.id, 9, 9)]
        )
        await diagram_service.update(diagram.id, viewpoint=ViewpointId.ORGANIZATION)

        opened = await diagram_service.open(diagram.id)

        assert opened.diagram.viewpoint is ViewpointId.ORGANIZATION
        assert opened.outside_viewpoint == frozenset({node.id})
        assert {n.element_id for n in opened.nodes} == {node.id, actor.id}

    async def test_a_diagram_without_viewpoint_has_nothing_outside(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        node = await an_element(service, _E.NODE)
        diagram = await diagram_service.create(name="Libre")
        await lay_out(diagram_service, diagram.id, [DiagramNode(node.id, 0, 0)])

        assert (await diagram_service.open(diagram.id)).outside_viewpoint == frozenset()

    async def test_a_reader_cannot_set_a_viewpoint(self, diagram_service: DiagramService) -> None:
        diagram = await diagram_service.create(name="Org")

        with acting_as(a_reader()), pytest.raises(NotAuthorisedError):
            await diagram_service.update(diagram.id, viewpoint=ViewpointId.ORGANIZATION)


@pytest.fixture
def narrowed_organization(monkeypatch: pytest.MonkeyPatch) -> None:
    """Appendix C narrows no relationship; a viewpoint made for the test does."""
    monkeypatch.setitem(
        VIEWPOINTS,  # type: ignore[arg-type]
        ViewpointId.ORGANIZATION,
        replace(
            VIEWPOINTS[ViewpointId.ORGANIZATION],
            relationship_types=frozenset({RelationshipType.ASSIGNMENT}),
        ),
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("narrowed_organization")
class TestRelationships:
    async def _two_linked(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> tuple[Diagram, Element, Element]:
        actor = await an_element(service, _E.BUSINESS_ACTOR)
        role = await an_element(service, _E.BUSINESS_ROLE)
        diagram = await diagram_service.create(name="Org", viewpoint=ViewpointId.ORGANIZATION)
        await lay_out(
            diagram_service, diagram.id, [DiagramNode(actor.id, 0, 0), DiagramNode(role.id, 9, 9)]
        )
        return diagram, actor, role

    async def test_a_route_for_a_relationship_outside_the_viewpoint_is_refused(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        diagram, actor, role = await self._two_linked(service, diagram_service)
        link = await service.connect(
            relationship_type=RelationshipType.ASSOCIATION, source_id=actor.id, target_id=role.id
        )

        with pytest.raises(ViewpointViolationError, match="association"):
            await lay_out(
                diagram_service,
                diagram.id,
                [DiagramNode(actor.id, 0, 0), DiagramNode(role.id, 9, 9)],
                edges=[DiagramEdge(link.id)],
            )

    async def test_opening_hides_relationships_the_viewpoint_does_not_admit(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        diagram, actor, role = await self._two_linked(service, diagram_service)
        kept = await service.connect(
            relationship_type=RelationshipType.ASSIGNMENT, source_id=actor.id, target_id=role.id
        )
        await service.connect(
            relationship_type=RelationshipType.ASSOCIATION, source_id=actor.id, target_id=role.id
        )

        opened = await diagram_service.open(diagram.id)

        assert [r.id for r in opened.graph.relationships] == [kept.id]
