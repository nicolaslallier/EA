"""`POST /togaf/repository` end to end: statuses, the answer, the typed refusals."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio

from ea.core.config import Settings
from ea.domain.togaf import TOGAF_STEREOTYPES
from ea.main import create_app
from ea.services.architecture import ArchitectureService
from tests.conftest import (
    InMemoryPackages,
    InMemoryProfiles,
    StaticVerifier,
    a_reader,
    an_editor,
)

pytestmark = pytest.mark.asyncio

EDITOR, READER = "editor-token", "reader-token"


@pytest_asyncio.fixture
async def client(
    service: ArchitectureService, profiles: InMemoryProfiles, packages: InMemoryPackages
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        Settings(debug=True, auth_enabled=False),
        architecture_service=service,
        profiles=profiles,  # type: ignore[arg-type]
        packages=packages,  # type: ignore[arg-type]
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest_asyncio.fixture
async def secured(
    service: ArchitectureService,
    profiles: InMemoryProfiles,
    packages: InMemoryPackages,
    nobody_calling: None,
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        Settings(debug=True, auth_enabled=True),
        architecture_service=service,
        profiles=profiles,  # type: ignore[arg-type]
        packages=packages,  # type: ignore[arg-type]
        verifier=StaticVerifier({EDITOR: an_editor(), READER: a_reader()}),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def test_post_creates_and_answers_200_with_what_was_created(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/togaf/repository", json={})

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["packages"]) == 12
    assert body["packages"][0] == {
        "id": body["root_id"],
        "path": "Architecture Repository",
        "created": True,
    }
    assert body["profile"]["created"] is True
    assert body["profile"]["stereotypes_added"] == [s.name for s in TOGAF_STEREOTYPES]
    tree = (await client.get("/packages")).json()
    assert {p["path"] for p in tree} == {p["path"] for p in body["packages"]}


async def test_post_twice_answers_200_with_nothing_created(client: httpx.AsyncClient) -> None:
    first = (await client.post("/togaf/repository", json={"root_name": "EA"})).json()

    response = await client.post("/togaf/repository", json={"root_name": "EA"})

    assert response.status_code == 200
    body = response.json()
    assert body["root_id"] == first["root_id"]
    assert not any(p["created"] for p in body["packages"])
    assert body["profile"] == {
        "id": first["profile"]["id"],
        "created": False,
        "stereotypes_added": [],
    }


@pytest.mark.parametrize("root_name", ["   ", "", "A/B", "x" * 201, "a\x00b"])
async def test_a_root_name_that_is_not_a_package_name_is_a_422(
    client: httpx.AsyncClient, root_name: str
) -> None:
    response = await client.post("/togaf/repository", json={"root_name": root_name})

    assert response.status_code == 422, response.text
    assert (await client.get("/packages")).json() == []


async def test_an_unknown_field_is_refused(client: httpx.AsyncClient) -> None:
    response = await client.post("/togaf/repository", json={"parent_id": None})

    assert response.status_code == 422


async def test_without_a_token_it_is_401_and_a_reader_gets_403(
    secured: httpx.AsyncClient,
) -> None:
    anonymous = await secured.post("/togaf/repository", json={})
    reader = await secured.post(
        "/togaf/repository", json={}, headers={"Authorization": f"Bearer {READER}"}
    )
    editor = await secured.post(
        "/togaf/repository", json={}, headers={"Authorization": f"Bearer {EDITOR}"}
    )

    assert anonymous.status_code == 401
    assert (reader.status_code, reader.json()["error"]) == (403, "forbidden")
    assert editor.status_code == 200
