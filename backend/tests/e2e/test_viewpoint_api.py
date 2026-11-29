"""The viewpoints over HTTP (docs/adr/0081): the library, a diagram that declares one,
the typed refusal, who may do what, and the quality rule's link to the diagram."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio

from ea.core.config import Settings
from ea.domain.archimate import ElementType, ViewpointId
from ea.domain.generated_views import QuerySource
from ea.domain.quality import ViewpointPlacement
from ea.main import create_app
from ea.services.architecture import ArchitectureService
from tests.conftest import (
    InMemoryDiagrams,
    InMemoryPackages,
    InMemoryRepository,
    InMemoryViewSources,
    StaticVerifier,
    a_reader,
    an_editor,
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client(
    service: ArchitectureService,
    repository: InMemoryRepository,
    diagrams: InMemoryDiagrams,
    packages: InMemoryPackages,
    view_sources: InMemoryViewSources,
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        Settings(debug=True, auth_enabled=False),
        architecture_service=service,
        analysis=repository,
        diagrams=diagrams,  # type: ignore[arg-type]
        packages=packages,  # type: ignore[arg-type]
        view_sources=view_sources,  # type: ignore[arg-type]
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def an_element(client: httpx.AsyncClient, element_type: str, name: str) -> str:
    response = await client.post("/elements", json={"element_type": element_type, "name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def layout(*element_ids: str, revision: int = 0) -> dict[str, Any]:
    return {
        "revision": revision,
        "nodes": [
            {
                "element_id": e,
                "x": 10.0 * i,
                "y": 20.0,
                "width": 200.0,
                "height": 80.0,
                "parent_object_id": None,
                "z": 0,
            }
            for i, e in enumerate(element_ids)
        ],
        "objects": [],
        "edges": [],
    }


class TestTheLibrary:
    async def test_the_viewpoints_are_listed_with_their_effective_element_types(
        self, client: httpx.AsyncClient
    ) -> None:
        response = await client.get("/metamodel/viewpoints")

        assert response.status_code == 200
        body = response.json()
        assert [v["id"] for v in body] == [v.value for v in ViewpointId]
        organization = next(v for v in body if v["id"] == "organization")
        assert organization["name"] == "Organization"
        assert organization["category"] == "composition"
        assert organization["stakeholders"] and organization["concerns"]
        assert set(organization["element_types"]) == {
            "business_actor",
            "business_collaboration",
            "business_interface",
            "business_role",
            "location",
            "junction",
            "grouping",
        }
        assert len(organization["relationship_types"]) == 11

    async def test_the_element_types_are_in_metamodel_order(
        self, client: httpx.AsyncClient
    ) -> None:
        body = (await client.get("/metamodel/viewpoints")).json()
        layered = next(v for v in body if v["id"] == "layered")

        assert layered["element_types"] == [t.value for t in ElementType]

    async def test_permitted_relationships_narrowed_by_a_viewpoint(
        self, client: httpx.AsyncClient
    ) -> None:
        pair = {"source": "business_actor", "target": "node"}
        anywhere = await client.get("/metamodel/relationships", params=pair)
        organization = await client.get(
            "/metamodel/relationships", params={**pair, "viewpoint": "organization"}
        )
        inside = await client.get(
            "/metamodel/relationships",
            params={
                "source": "business_actor",
                "target": "business_role",
                "viewpoint": "organization",
            },
        )

        assert anywhere.json() != []
        assert organization.json() == []
        assert "assignment" in inside.json()

    async def test_an_unknown_viewpoint_is_a_422(self, client: httpx.AsyncClient) -> None:
        response = await client.get(
            "/metamodel/relationships",
            params={"source": "node", "target": "node", "viewpoint": "nope"},
        )
        created = await client.post("/diagrams", json={"name": "X", "viewpoint": "nope"})

        assert response.status_code == 422
        assert created.status_code == 422


class TestADiagramDeclaringOne:
    async def test_a_diagram_is_created_and_read_with_its_viewpoint(
        self, client: httpx.AsyncClient
    ) -> None:
        created = await client.post("/diagrams", json={"name": "Org", "viewpoint": "organization"})

        assert created.status_code == 201, created.text
        assert created.json()["viewpoint"] == "organization"
        opened = (await client.get(f"/diagrams/{created.json()['id']}")).json()
        assert opened["viewpoint"] == "organization"
        assert opened["outside_viewpoint_element_ids"] == []
        listed = (await client.get("/diagrams")).json()
        assert listed[0]["viewpoint"] == "organization"

    async def test_patch_distinguishes_absent_from_null(self, client: httpx.AsyncClient) -> None:
        created = (
            await client.post("/diagrams", json={"name": "Org", "viewpoint": "organization"})
        ).json()
        url = f"/diagrams/{created['id']}"

        renamed = await client.patch(url, json={"name": "Organisation"})
        cleared = await client.patch(url, json={"viewpoint": None})
        declared = await client.patch(url, json={"viewpoint": "technology"})

        assert renamed.json()["viewpoint"] == "organization"
        assert cleared.json()["viewpoint"] is None
        assert declared.json()["viewpoint"] == "technology"

    async def test_placing_outside_the_viewpoint_is_422_outside_viewpoint(
        self, client: httpx.AsyncClient
    ) -> None:
        node = await an_element(client, "node", "srv-01")
        created = (
            await client.post("/diagrams", json={"name": "Org", "viewpoint": "organization"})
        ).json()

        response = await client.put(f"/diagrams/{created['id']}/layout", json=layout(node))

        assert response.status_code == 422
        assert response.json()["error"] == "outside_viewpoint"
        assert "srv-01" not in response.text

    async def test_a_box_already_there_is_listed_as_outside(
        self, client: httpx.AsyncClient
    ) -> None:
        node = await an_element(client, "node", "srv-01")
        created = (await client.post("/diagrams", json={"name": "Org"})).json()
        url = f"/diagrams/{created['id']}"
        assert (await client.put(f"{url}/layout", json=layout(node))).status_code == 204
        await client.patch(url, json={"viewpoint": "organization"})

        opened = (await client.get(url)).json()

        assert opened["outside_viewpoint_element_ids"] == [node]

    async def test_a_generated_view_takes_a_viewpoint(
        self, client: httpx.AsyncClient, view_sources: InMemoryViewSources
    ) -> None:
        app = await an_element(client, "application_component", "Appli")
        actor = await an_element(client, "business_actor", "Client")
        query_id = uuid4()
        view_sources.answers[QuerySource(query_id)] = [UUID(app), UUID(actor)]

        response = await client.post(
            "/diagrams/generate",
            json={
                "name": "Coop",
                "source": {"query_id": str(query_id), "package_id": None, "recursive": False},
                "viewpoint": "application_cooperation",
            },
        )

        assert response.status_code == 201, response.text
        assert response.json()["viewpoint"] == "application_cooperation"
        assert [e["id"] for e in response.json()["elements"]] == [app]


class TestWhoMay:
    async def test_a_reader_reads_viewpoints_and_cannot_patch_one(
        self,
        service: ArchitectureService,
        diagrams: InMemoryDiagrams,
        packages: InMemoryPackages,
        nobody_calling: None,
    ) -> None:
        verifier = StaticVerifier({"reader": a_reader(), "editor": an_editor()})
        app = create_app(
            Settings(debug=True, auth_enabled=True),
            architecture_service=service,
            diagrams=diagrams,  # type: ignore[arg-type]
            packages=packages,  # type: ignore[arg-type]
            verifier=verifier,
        )
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            anonymous = await client.get("/metamodel/viewpoints")
            read = await client.get(
                "/metamodel/viewpoints", headers={"Authorization": "Bearer reader"}
            )
            created = await client.post(
                "/diagrams", json={"name": "Org"}, headers={"Authorization": "Bearer editor"}
            )
            patched = await client.patch(
                f"/diagrams/{created.json()['id']}",
                json={"viewpoint": "organization"},
                headers={"Authorization": "Bearer reader"},
            )

        assert anonymous.status_code == 401
        assert read.status_code == 200
        assert patched.status_code == 403


class TestTheQualityRule:
    async def test_the_quality_report_carries_the_fix_hint_to_the_diagram(
        self, client: httpx.AsyncClient, repository: InMemoryRepository
    ) -> None:
        node = await an_element(client, "node", "srv-01")
        diagram_id = uuid4()
        repository.placements.append(
            ViewpointPlacement(
                element_id=next(iter(repository.elements)),
                diagram_id=diagram_id,
                diagram_name="Organisation",
                viewpoint=ViewpointId.ORGANIZATION,
            )
        )

        body = (await client.get("/quality", params={"code": "outside_viewpoint"})).json()

        (finding,) = body["findings"]
        assert finding["element_id"] == node
        assert finding["related_id"] == str(diagram_id)
        assert finding["fix_hint"] == f"/diagrammes?diagram={diagram_id}"
