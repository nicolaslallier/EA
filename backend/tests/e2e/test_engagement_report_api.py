"""A report on an ADM engagement, and a report deposited as its deliverable, end to end
(docs/adr/0089). In-memory stores; a hand-written template of the TOGAF shape."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio

from ea.core.config import Settings
from ea.main import create_app
from ea.services.architecture import ArchitectureService
from tests.conftest import (
    InMemoryChangeRequests,
    InMemoryCompliance,
    InMemoryDiagrams,
    InMemoryEngagements,
    InMemoryFileMetadata,
    InMemoryObjectStore,
    InMemoryPackages,
    InMemoryRepository,
)

pytestmark = pytest.mark.asyncio

VISION = "togaf-architecture-vision"
ASSESSMENT = "togaf-compliance-assessment"


@pytest_asyncio.fixture
async def client(
    service: ArchitectureService,
    diagrams: InMemoryDiagrams,
    packages: InMemoryPackages,
    engagements: InMemoryEngagements,
    compliance: InMemoryCompliance,
    change_requests: InMemoryChangeRequests,
    files_store: InMemoryObjectStore,
    files_metadata: InMemoryFileMetadata,
    repository: InMemoryRepository,
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        Settings(debug=True, auth_enabled=False),
        architecture_service=service,
        diagrams=diagrams,
        packages=packages,  # type: ignore[arg-type]
        engagements=engagements,  # type: ignore[arg-type]
        compliance=compliance,  # type: ignore[arg-type]
        change_requests=change_requests,  # type: ignore[arg-type]
        files=files_store,
        file_metadata=files_metadata,
        report_renderers={},
        requirements=repository,  # type: ignore[arg-type]
        timeline=repository,  # type: ignore[arg-type]
        analysis=repository,  # type: ignore[arg-type]
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def an_active_engagement(client: httpx.AsyncClient) -> dict[str, Any]:
    package = await client.post("/packages", json={"name": "Facturation"})
    assert package.status_code == 201, package.text
    made = await client.post(
        "/engagements", json={"name": "Refonte", "scope_package_id": package.json()["id"]}
    )
    assert made.status_code == 201, made.text
    active = await client.post(
        f"/engagements/{made.json()['id']}/transitions",
        json={"action": "activate", "expected_revision": made.json()["revision"]},
    )
    assert active.status_code == 200, active.text
    return dict(active.json())


async def an_evidence(client: httpx.AsyncClient) -> str:
    made = await client.post(
        "/elements", json={"element_type": "deliverable", "name": "Vision 2027"}
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def a_deposit(engagement: dict[str, Any], **deliverable: object) -> dict[str, Any]:
    body: dict[str, Any] = {
        "template": VISION,
        "subject": {"kind": "engagement", "id": engagement["id"]},
        "format": "html",
    }
    if deliverable:
        body["deliverable"] = deliverable
    return body


async def test_a_report_on_an_engagement_is_rendered(client: httpx.AsyncClient) -> None:
    engagement = await an_active_engagement(client)

    response = await client.get(
        "/reports/render",
        params={
            "template": VISION,
            "subject_kind": "engagement",
            "subject_id": engagement["id"],
            "format": "html",
        },
    )

    assert response.status_code == 200, response.text
    assert "Refonte" in response.text
    assert "Phase préliminaire" in response.text


async def test_depositing_as_a_deliverable_returns_the_file_and_the_engagement_shows_it(
    client: httpx.AsyncClient, files_store: InMemoryObjectStore
) -> None:
    engagement = await an_active_engagement(client)
    evidence = await an_evidence(client)

    response = await client.post(
        "/reports",
        json=a_deposit(engagement, element_id=evidence, expected_revision=engagement["revision"]),
    )

    assert response.status_code == 201, response.text
    assert response.json()["key"] in files_store.objects
    board = (await client.get(f"/engagements/{engagement['id']}")).json()
    [linked] = board["deliverables"]
    assert (linked["kind"], linked["element_id"]) == ("architecture_vision", evidence)


async def test_a_stale_revision_is_a_409_before_anything_is_stored(
    client: httpx.AsyncClient, files_store: InMemoryObjectStore
) -> None:
    engagement = await an_active_engagement(client)
    evidence = await an_evidence(client)

    response = await client.post(
        "/reports", json=a_deposit(engagement, element_id=evidence, expected_revision=1)
    )

    assert response.status_code == 409, response.text
    assert response.json()["error"] == "engagement_stale"
    assert files_store.objects == {}


async def test_a_link_that_fails_after_the_deposit_is_a_typed_409(
    client: httpx.AsyncClient,
    files_store: InMemoryObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ea.services.engagements import EngagementService

    engagement = await an_active_engagement(client)
    evidence = await an_evidence(client)

    async def refused(*_: object, **__: object) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(EngagementService, "link_deliverable", refused)
    response = await client.post(
        "/reports",
        json=a_deposit(engagement, element_id=evidence, expected_revision=engagement["revision"]),
    )

    assert response.status_code == 409, response.text
    assert response.json()["error"] == "deliverable_link_failed"
    [key] = files_store.objects
    assert key in response.json()["detail"]
    assert "database" not in response.json()["detail"]


async def test_the_deliverable_body_is_closed(client: httpx.AsyncClient) -> None:
    engagement = await an_active_engagement(client)
    response = await client.post(
        "/reports",
        json=a_deposit(engagement, element_id=await an_evidence(client), expected_revision=0),
    )
    assert response.status_code == 422


async def test_the_compliance_assessment_of_an_engagement_reads_its_registers(
    client: httpx.AsyncClient,
) -> None:
    engagement = await an_active_engagement(client)
    review = await client.post(
        "/compliance/reviews", json={"title": "Revue du socle", "engagement_id": engagement["id"]}
    )
    assert review.status_code == 201, review.text

    response = await client.get(
        "/reports/render",
        params={
            "template": ASSESSMENT,
            "subject_kind": "engagement",
            "subject_id": engagement["id"],
            "format": "html",
        },
    )

    assert response.status_code == 200, response.text
    for chapter in ("Revues de conformité", "Revue du socle", "Aucune dérogation.", "Orphelin"):
        assert chapter in response.text


async def test_the_compliance_assessment_takes_no_package(client: httpx.AsyncClient) -> None:
    package = await client.post("/packages", json={"name": "Seul"})
    response = await client.get(
        "/reports/render",
        params={
            "template": ASSESSMENT,
            "subject_kind": "package",
            "subject_id": package.json()["id"],
            "format": "html",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"] == "unsupported_subject"
