"""`/adm/catalogue` and `/engagements` end to end: statuses, the board, the typed refusals."""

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
    InMemoryEngagements,
    InMemoryPackages,
    StaticVerifier,
    a_reader,
    an_approver,
    an_editor,
)

pytestmark = pytest.mark.asyncio

EDITOR, READER, APPROVER = "editor-token", "reader-token", "approver-token"


def _app(
    service: ArchitectureService,
    packages: InMemoryPackages,
    engagements: InMemoryEngagements,
    *,
    auth: bool,
) -> Any:
    return create_app(
        Settings(debug=True, auth_enabled=auth),
        architecture_service=service,
        packages=packages,  # type: ignore[arg-type]
        engagements=engagements,  # type: ignore[arg-type]
        verifier=StaticVerifier({EDITOR: an_editor(), READER: a_reader(), APPROVER: an_approver()})
        if auth
        else None,
    )


@pytest_asyncio.fixture
async def client(
    service: ArchitectureService, packages: InMemoryPackages, engagements: InMemoryEngagements
) -> AsyncIterator[httpx.AsyncClient]:
    app = _app(service, packages, engagements, auth=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest_asyncio.fixture
async def secured(
    service: ArchitectureService,
    packages: InMemoryPackages,
    engagements: InMemoryEngagements,
    nobody_calling: None,
) -> AsyncIterator[httpx.AsyncClient]:
    app = _app(service, packages, engagements, auth=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


def as_(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def an_engagement(client: httpx.AsyncClient, **headers: str) -> dict[str, Any]:
    package = await client.post("/packages", json={"name": "Facturation"}, headers=headers)
    assert package.status_code == 201, package.text
    made = await client.post(
        "/engagements",
        json={"name": "Refonte", "scope_package_id": package.json()["id"]},
        headers=headers,
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def an_active_engagement(client: httpx.AsyncClient, **headers: str) -> dict[str, Any]:
    made = await an_engagement(client, **headers)
    active = await client.post(
        f"/engagements/{made['id']}/transitions",
        json={"action": "activate", "expected_revision": made["revision"]},
        headers=headers,
    )
    assert active.status_code == 200, active.text
    return dict(active.json())


async def test_the_catalogue_is_served(client: httpx.AsyncClient) -> None:
    response = await client.get("/adm/catalogue")

    assert response.status_code == 200
    body = response.json()
    assert [p["phase"] for p in body["phases"]] == [
        "preliminary",
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
        "g",
        "h",
        "requirements_management",
    ]
    contract = next(d for d in body["deliverables"] if d["kind"] == "architecture_contract")
    assert contract["evidence_types"] == ["contract"]


async def test_a_draft_is_created_then_activated_with_its_board(
    client: httpx.AsyncClient,
) -> None:
    board = await an_active_engagement(client)

    assert board["status"] == "active"
    assert board["scope_path"] == "Facturation"
    phases = {p["phase"]: p for p in board["phases"]}
    assert phases["requirements_management"]["state"] == "in_progress"
    assert phases["a"]["actions"] == [
        {"action": "start", "needs_approver": False},
        {"action": "skip", "needs_approver": False},
    ]
    assert {"action": "close", "needs_approver": True} in board["actions"]
    listed = (await client.get("/engagements", params={"status": "active"})).json()
    assert listed["total"] == 1
    assert listed["items"][0]["in_progress"] == []


async def test_401_without_a_token(secured: httpx.AsyncClient) -> None:
    for answered in (
        await secured.get("/engagements"),
        await secured.get("/adm/catalogue"),
    ):
        assert answered.status_code == 401


async def test_403_for_a_reader_who_advances(secured: httpx.AsyncClient) -> None:
    board = await an_active_engagement(secured, **as_(EDITOR))

    read = await secured.get(f"/engagements/{board['id']}", headers=as_(READER))
    refused = await secured.post(
        f"/engagements/{board['id']}/phases/a/transitions",
        json={"action": "start", "expected_revision": board["revision"]},
        headers=as_(READER),
    )

    assert read.status_code == 200
    assert refused.status_code == 403
    assert refused.json()["error"] == "forbidden"


async def test_closing_is_the_approvers(secured: httpx.AsyncClient) -> None:
    active = await an_active_engagement(secured, **as_(EDITOR))
    waived = await secured.post(
        f"/engagements/{active['id']}/deliverables",
        json={
            "kind": "architecture_requirements_specification",
            "waived_reason": "portées par le programme",
            "expected_revision": active["revision"],
        },
        headers=as_(EDITOR),
    )
    board = waived.json()

    by_editor = await secured.post(
        f"/engagements/{board['id']}/transitions",
        json={"action": "close", "expected_revision": board["revision"]},
        headers=as_(EDITOR),
    )
    by_approver = await secured.post(
        f"/engagements/{board['id']}/transitions",
        json={"action": "close", "expected_revision": board["revision"]},
        headers=as_(APPROVER),
    )

    assert by_editor.status_code == 403
    assert by_approver.status_code == 200, by_approver.text
    assert by_approver.json()["status"] == "closed"


async def test_cancelling_an_active_engagement_is_the_approvers(
    secured: httpx.AsyncClient,
) -> None:
    board = await an_active_engagement(secured, **as_(EDITOR))
    body = {"action": "cancel", "expected_revision": board["revision"]}

    by_editor = await secured.post(
        f"/engagements/{board['id']}/transitions", json=body, headers=as_(EDITOR)
    )
    by_approver = await secured.post(
        f"/engagements/{board['id']}/transitions", json=body, headers=as_(APPROVER)
    )

    assert by_editor.status_code == 403
    assert by_approver.status_code == 200, by_approver.text
    assert by_approver.json()["status"] == "cancelled"
    assert {"action": "cancel", "needs_approver": True} in board["actions"]


async def test_an_editor_cancels_a_draft(secured: httpx.AsyncClient) -> None:
    draft = await an_engagement(secured, **as_(EDITOR))

    cancelled = await secured.post(
        f"/engagements/{draft['id']}/transitions",
        json={"action": "cancel", "expected_revision": draft["revision"]},
        headers=as_(EDITOR),
    )

    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"


async def test_422_phase_incomplete_lists_what_is_missing(client: httpx.AsyncClient) -> None:
    board = await an_active_engagement(client)
    started = await client.post(
        f"/engagements/{board['id']}/phases/a/transitions",
        json={"action": "start", "expected_revision": board["revision"]},
    )

    refused = await client.post(
        f"/engagements/{board['id']}/phases/a/transitions",
        json={
            "action": "complete",
            "expected_revision": started.json()["revision"],
            "note": "note confidentielle",
        },
    )

    assert refused.status_code == 422
    body = refused.json()
    assert body["error"] == "phase_incomplete"
    assert body["missing"] == ["architecture_vision", "statement_of_architecture_work"]
    assert "confidentielle" not in refused.text


async def test_closing_waits_for_the_requirements_specification(
    client: httpx.AsyncClient,
) -> None:
    board = await an_active_engagement(client)

    refused = await client.post(
        f"/engagements/{board['id']}/transitions",
        json={"action": "close", "expected_revision": board["revision"]},
    )

    assert refused.status_code == 422
    assert refused.json()["missing"] == ["architecture_requirements_specification"]


async def test_409_engagement_stale(client: httpx.AsyncClient) -> None:
    board = await an_active_engagement(client)

    refused = await client.post(
        f"/engagements/{board['id']}/phases/b/transitions",
        json={"action": "start", "expected_revision": board["revision"] - 1},
    )

    assert refused.status_code == 409
    assert refused.json()["error"] == "engagement_stale"


async def test_a_waiver_then_its_removal(client: httpx.AsyncClient) -> None:
    board = await an_active_engagement(client)

    waived = await client.post(
        f"/engagements/{board['id']}/deliverables",
        json={
            "kind": "architecture_vision",
            "waived_reason": "vision du programme",
            "expected_revision": board["revision"],
        },
    )
    assert waived.status_code == 201, waived.text
    [deliverable] = waived.json()["deliverables"]
    assert deliverable["state"] == "waived"

    removed = await client.delete(
        f"/engagements/{board['id']}/deliverables/{deliverable['id']}",
        params={"expected_revision": waived.json()["revision"]},
    )
    assert removed.status_code == 200
    assert removed.json()["deliverables"] == []


async def test_a_deliverable_is_an_element_or_a_waiver(client: httpx.AsyncClient) -> None:
    board = await an_active_engagement(client)

    refused = await client.post(
        f"/engagements/{board['id']}/deliverables",
        json={"kind": "architecture_vision", "expected_revision": board["revision"]},
    )

    assert refused.status_code == 422


async def test_a_refusal_never_echoes_the_note(client: httpx.AsyncClient) -> None:
    board = await an_active_engagement(client)

    refused = await client.post(
        f"/engagements/{board['id']}/phases/requirements_management/transitions",
        json={
            "action": "complete",
            "expected_revision": board["revision"],
            "note": "secret-de-projet",
        },
    )

    assert refused.status_code == 409
    assert refused.json()["error"] == "invalid_transition"
    assert "secret-de-projet" not in refused.text


async def test_an_unknown_engagement_is_a_404(client: httpx.AsyncClient) -> None:
    missing = await client.get("/engagements/00000000-0000-0000-0000-000000000000")

    assert missing.status_code == 404
    assert missing.json()["error"] == "not_found"


async def test_a_draft_is_deleted_an_active_one_is_not(client: httpx.AsyncClient) -> None:
    active = await an_active_engagement(client)
    refused = await client.delete(f"/engagements/{active['id']}")
    assert refused.status_code == 409

    draft = await client.post(
        "/engagements",
        json={"name": "Brouillon", "scope_package_id": active["scope_package_id"]},
    )
    assert (await client.delete(f"/engagements/{draft.json()['id']}")).status_code == 204


async def test_the_update_needs_the_revision(client: httpx.AsyncClient) -> None:
    board = await an_active_engagement(client)

    renamed = await client.patch(
        f"/engagements/{board['id']}",
        json={"name": "Refonte 2", "expected_revision": board["revision"]},
    )

    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Refonte 2"
    assert renamed.json()["revision"] == board["revision"] + 1


async def test_stakeholders_and_principles_are_named_over_http(
    client: httpx.AsyncClient,
) -> None:
    made = await an_active_engagement(client)
    people = await client.post("/elements", json={"element_type": "stakeholder", "name": "DSI"})
    rule = await client.post("/elements", json={"element_type": "principle", "name": "Réutiliser"})

    named = await client.put(
        f"/engagements/{made['id']}/stakeholders",
        json={"element_ids": [people.json()["id"]], "expected_revision": made["revision"]},
    )
    assert named.status_code == 200, named.text
    ruled = await client.put(
        f"/engagements/{made['id']}/principles",
        json={"element_ids": [rule.json()["id"]], "expected_revision": named.json()["revision"]},
    )

    assert ruled.status_code == 200, ruled.text
    assert [m["name"] for m in ruled.json()["stakeholders"]] == ["DSI"]
    assert [m["name"] for m in ruled.json()["principles"]] == ["Réutiliser"]


async def test_an_element_is_linked_as_a_deliverable_over_http(
    client: httpx.AsyncClient,
) -> None:
    made = await an_active_engagement(client)
    vision = await client.post("/elements", json={"element_type": "deliverable", "name": "Vision"})

    linked = await client.post(
        f"/engagements/{made['id']}/deliverables",
        json={
            "kind": "architecture_vision",
            "element_id": vision.json()["id"],
            "expected_revision": made["revision"],
        },
    )

    assert linked.status_code == 201, linked.text
    assert [d["element_name"] for d in linked.json()["deliverables"]] == ["Vision"]


async def test_completing_g_goes_through_the_approvers_door(secured: httpx.AsyncClient) -> None:
    made = await an_active_engagement(secured, **as_(EDITOR))
    started = await secured.post(
        f"/engagements/{made['id']}/phases/g/transitions",
        json={"action": "start", "expected_revision": made["revision"]},
        headers=as_(EDITOR),
    )
    assert started.status_code == 200, started.text

    by_editor = await secured.post(
        f"/engagements/{made['id']}/phases/g/transitions",
        json={"action": "complete", "expected_revision": started.json()["revision"]},
        headers=as_(EDITOR),
    )
    by_approver = await secured.post(
        f"/engagements/{made['id']}/phases/g/transitions",
        json={"action": "complete", "expected_revision": started.json()["revision"]},
        headers=as_(APPROVER),
    )

    assert by_editor.status_code == 403
    # The approver reaches the phase's checkpoint: G waits for its compliance assessment.
    assert by_approver.status_code == 422, by_approver.text
    assert by_approver.json()["error"] == "phase_incomplete"
