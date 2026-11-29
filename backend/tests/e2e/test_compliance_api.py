"""`/compliance`, `/dispensations` and `/change-requests` end to end: the roles, the typed
refusals, the register's filter and the quality rule they feed (docs/adr/0086, 0087)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio

from ea.core.config import Settings
from ea.domain.change_requests import (
    MAX_CHANGE_ASSESSMENT,
    MAX_CHANGE_DESCRIPTION,
    MAX_CHANGE_TITLE,
)
from ea.domain.compliance import (
    MAX_ASSESSMENT_COMMENT,
    MAX_CONDITIONS,
    MAX_DECISION_NOTE,
    MAX_DISPENSATION_DAYS,
    MAX_JUSTIFICATION,
    MAX_REVIEW_SUMMARY,
    MAX_REVIEW_TITLE,
    DispensationState,
)
from ea.main import create_app
from ea.services.architecture import ArchitectureService
from tests.conftest import (
    InMemoryChangeRequests,
    InMemoryCompliance,
    InMemoryEngagements,
    InMemoryPackages,
    InMemoryRepository,
    StaticVerifier,
    a_reader,
    an_approver,
    an_editor,
)

pytestmark = pytest.mark.asyncio

EDITOR, READER, APPROVER, OTHER = "editor-token", "reader-token", "approver-token", "other"


def today() -> date:
    return datetime.now(UTC).date()


@pytest.fixture
def stores(
    service: ArchitectureService,
    repository: InMemoryRepository,
    packages: InMemoryPackages,
    engagements: InMemoryEngagements,
    compliance: InMemoryCompliance,
    change_requests: InMemoryChangeRequests,
) -> dict[str, Any]:
    return {
        "architecture_service": service,
        "analysis": repository,
        "packages": packages,
        "engagements": engagements,
        "compliance": compliance,
        "change_requests": change_requests,
    }


@pytest_asyncio.fixture
async def client(stores: dict[str, Any]) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(Settings(debug=True, auth_enabled=False), **stores)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest_asyncio.fixture
async def secured(stores: dict[str, Any], nobody_calling: None) -> AsyncIterator[httpx.AsyncClient]:
    verifier = StaticVerifier(
        {
            EDITOR: an_editor(),
            READER: a_reader(),
            APPROVER: an_approver(),
            OTHER: an_approver(subject="approver-2", username="autre"),
        }
    )
    app = create_app(Settings(debug=True, auth_enabled=True), verifier=verifier, **stores)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


def as_(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def an_element(client: httpx.AsyncClient, kind: str, name: str, **headers: str) -> str:
    made = await client.post(
        "/elements", json={"element_type": kind, "name": name}, headers=headers
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def the_pair(client: httpx.AsyncClient, **headers: str) -> tuple[str, str]:
    return (
        await an_element(client, "application_component", "CRM", **headers),
        await an_element(client, "principle", "Données maîtres uniques", **headers),
    )


class TestTheCatalogue:
    async def test_the_six_levels_and_the_three_classes(self, client: httpx.AsyncClient) -> None:
        body = (await client.get("/compliance/levels")).json()
        assert body["levels"] == [
            "irrelevant",
            "consistent",
            "compliant",
            "conformant",
            "fully_conformant",
            "non_conformant",
        ]
        assert len(body["change_classes"]) == 3
        assert "principle" in body["criterion_types"]

    async def test_the_bounds_of_every_text_are_served(self, client: httpx.AsyncClient) -> None:
        """Review M4: the SPA reads them here rather than restating them."""
        body = (await client.get("/compliance/levels")).json()
        assert body["max_dispensation_days"] == MAX_DISPENSATION_DAYS
        assert body["text_limits"] == {
            "review_title": MAX_REVIEW_TITLE,
            "review_summary": MAX_REVIEW_SUMMARY,
            "assessment_comment": MAX_ASSESSMENT_COMMENT,
            "decision_note": MAX_DECISION_NOTE,
            "justification": MAX_JUSTIFICATION,
            "conditions": MAX_CONDITIONS,
            "change_title": MAX_CHANGE_TITLE,
            "change_description": MAX_CHANGE_DESCRIPTION,
            "change_assessment": MAX_CHANGE_ASSESSMENT,
        }


class TestReviews:
    async def test_a_review_is_written_read_and_listed(self, client: httpx.AsyncClient) -> None:
        crm, principle = await the_pair(client)

        made = await client.post(
            "/compliance/reviews",
            json={
                "title": "Revue CRM",
                "subject_element_id": crm,
                "assessments": [{"criterion_element_id": principle, "level": "non_conformant"}],
            },
        )
        assert made.status_code == 201, made.text
        review = made.json()
        assert review["outcome"] == "non_conformant"

        patched = await client.patch(
            f"/compliance/reviews/{review['id']}",
            json={"expected_revision": review["revision"], "summary": "Périmètre CRM"},
        )
        assert patched.status_code == 200, patched.text
        replaced = await client.put(
            f"/compliance/reviews/{review['id']}/assessments",
            json={
                "expected_revision": patched.json()["revision"],
                "assessments": [{"criterion_element_id": principle, "level": "compliant"}],
            },
        )
        assert replaced.json()["outcome"] == "conformant"
        listed = (await client.get("/compliance/reviews", params={"element_id": crm})).json()
        assert listed["total"] == 1
        read = await client.get(f"/compliance/reviews/{review['id']}")
        assert read.json()["summary"] == "Périmètre CRM"
        deleted = await client.delete(f"/compliance/reviews/{review['id']}")
        assert deleted.status_code == 204
        assert (await client.get(f"/compliance/reviews/{review['id']}")).status_code == 404

    async def test_a_wrong_criterion_and_a_stale_revision_are_typed(
        self, client: httpx.AsyncClient
    ) -> None:
        crm, _ = await the_pair(client)
        wrong = await client.post(
            "/compliance/reviews",
            json={
                "title": "x",
                "subject_element_id": crm,
                "assessments": [{"criterion_element_id": crm, "level": "compliant"}],
            },
        )
        assert wrong.status_code == 422
        assert wrong.json()["error"] == "invalid_governance"

        made = (
            await client.post("/compliance/reviews", json={"title": "x", "subject_element_id": crm})
        ).json()
        stale = await client.patch(
            f"/compliance/reviews/{made['id']}", json={"expected_revision": 9, "title": "y"}
        )
        assert stale.status_code == 409
        assert stale.json()["error"] == "governance_stale"

    async def test_only_another_approver_decides(self, secured: httpx.AsyncClient) -> None:
        crm, principle = await the_pair(secured, **as_(APPROVER))
        made = (
            await secured.post(
                "/compliance/reviews",
                json={
                    "title": "Revue",
                    "subject_element_id": crm,
                    "assessments": [{"criterion_element_id": principle, "level": "conformant"}],
                },
                headers=as_(APPROVER),
            )
        ).json()
        submitted = await secured.post(
            f"/compliance/reviews/{made['id']}/transitions",
            json={"action": "submit", "expected_revision": made["revision"]},
            headers=as_(APPROVER),
        )
        assert submitted.status_code == 200, submitted.text
        revision = submitted.json()["revision"]

        editor = await secured.post(
            f"/compliance/reviews/{made['id']}/transitions",
            json={"action": "approve", "expected_revision": revision},
            headers=as_(EDITOR),
        )
        own = await secured.post(
            f"/compliance/reviews/{made['id']}/transitions",
            json={"action": "approve", "expected_revision": revision},
            headers=as_(APPROVER),
        )
        other = await secured.post(
            f"/compliance/reviews/{made['id']}/transitions",
            json={"action": "approve", "expected_revision": revision, "note": "comité"},
            headers=as_(OTHER),
        )

        assert editor.status_code == 403
        assert own.status_code == 403
        assert own.json()["error"] == "self_decision"
        assert other.status_code == 200, other.text
        assert other.json()["state"] == "approved"

    async def test_without_a_token_nothing_is_read_and_a_reader_writes_nothing(
        self, secured: httpx.AsyncClient
    ) -> None:
        assert (await secured.get("/compliance/reviews")).status_code == 401
        assert (await secured.get("/dispensations")).status_code == 401
        assert (await secured.get("/change-requests")).status_code == 401
        assert (await secured.get("/compliance/reviews", headers=as_(READER))).status_code == 200
        refused = await secured.post("/change-requests", json={"title": "x"}, headers=as_(READER))
        assert refused.status_code == 403


class TestTheRegister:
    async def test_a_request_is_granted_by_another_approver(
        self, secured: httpx.AsyncClient
    ) -> None:
        crm, principle = await the_pair(secured, **as_(EDITOR))
        asked = await secured.post(
            "/dispensations",
            json={
                "subject_element_id": crm,
                "criterion_element_id": principle,
                "justification": "Fournisseur en retard",
                "expires_on": (today() + timedelta(days=30)).isoformat(),
            },
            headers=as_(EDITOR),
        )
        assert asked.status_code == 201, asked.text
        dispensation = asked.json()
        assert dispensation["state"] == "requested"

        by_editor = await secured.post(
            f"/dispensations/{dispensation['id']}/decision",
            json={"decision": "grant", "expected_revision": 1},
            headers=as_(EDITOR),
        )
        granted = await secured.post(
            f"/dispensations/{dispensation['id']}/decision",
            json={"decision": "grant", "expected_revision": 1},
            headers=as_(APPROVER),
        )

        assert by_editor.status_code == 403
        assert granted.status_code == 200, granted.text
        assert granted.json()["in_force"] is True
        read = await secured.get(f"/dispensations/{dispensation['id']}", headers=as_(READER))
        assert read.json()["state"] == "granted"

    async def test_a_past_or_far_day_is_a_422(self, client: httpx.AsyncClient) -> None:
        crm, principle = await the_pair(client)
        for day in (today(), today() + timedelta(days=800)):
            refused = await client.post(
                "/dispensations",
                json={
                    "subject_element_id": crm,
                    "criterion_element_id": principle,
                    "justification": "x",
                    "expires_on": day.isoformat(),
                },
            )
            assert refused.status_code == 422, refused.text

    async def test_the_expired_filter_and_the_quality_rule_read_today(
        self, client: httpx.AsyncClient, compliance: InMemoryCompliance
    ) -> None:
        crm, principle = await the_pair(client)
        asked = (
            await client.post(
                "/dispensations",
                json={
                    "subject_element_id": crm,
                    "criterion_element_id": principle,
                    "justification": "x",
                    "expires_on": (today() + timedelta(days=5)).isoformat(),
                },
            )
        ).json()
        # Time passing, written into the register the way the database would hold it.
        stored = next(iter(compliance.dispensations.values()))
        compliance.dispensations[stored.id] = replace(
            stored, state=DispensationState.GRANTED, expires_on=today() - timedelta(days=1)
        )

        expired = (await client.get("/dispensations", params={"expired": "true"})).json()
        current = (await client.get("/dispensations", params={"expired": "false"})).json()
        quality = (await client.get("/quality")).json()

        assert [d["id"] for d in expired["items"]] == [asked["id"]]
        assert expired["items"][0]["expired"] is True
        assert current["total"] == 0
        codes = [f["rule"] for f in quality["findings"]]
        assert "dispensation_expired" in codes

    async def test_an_absent_dispensation_is_a_404(self, client: httpx.AsyncClient) -> None:
        missing = await client.get("/dispensations/00000000-0000-0000-0000-000000000000")
        assert missing.status_code == 404


class TestChangeRequests:
    async def test_a_request_travels_to_its_close(self, secured: httpx.AsyncClient) -> None:
        crm = await an_element(secured, "application_component", "CRM", **as_(EDITOR))
        made = await secured.post(
            "/change-requests",
            json={"title": "Remplacer le CRM", "element_ids": [crm]},
            headers=as_(EDITOR),
        )
        assert made.status_code == 201, made.text
        request = made.json()
        assessed = await secured.post(
            f"/change-requests/{request['id']}/assessment",
            json={"classification": "incremental", "expected_revision": 1},
            headers=as_(EDITOR),
        )
        assert assessed.json()["consequence"] == "partial_cycle"
        approved = await secured.post(
            f"/change-requests/{request['id']}/decision",
            json={"action": "approve", "expected_revision": assessed.json()["revision"]},
            headers=as_(APPROVER),
        )
        assert approved.status_code == 200, approved.text
        closed = await secured.post(
            f"/change-requests/{request['id']}/close",
            json={"expected_revision": approved.json()["revision"]},
            headers=as_(EDITOR),
        )
        assert closed.json()["state"] == "closed"
        listed = (await secured.get("/change-requests", headers=as_(READER))).json()
        assert listed["total"] == 1
        read = await secured.get(f"/change-requests/{request['id']}", headers=as_(READER))
        assert read.json()["elements"][0]["name"] == "CRM"

    async def test_an_absent_request_is_a_404(self, client: httpx.AsyncClient) -> None:
        missing = await client.get("/change-requests/00000000-0000-0000-0000-000000000000")
        assert missing.status_code == 404


class TestTheEngagementBoard:
    async def test_the_register_feeds_the_two_deliverables(self, client: httpx.AsyncClient) -> None:
        package = (await client.post("/packages", json={"name": "Facturation"})).json()
        engagement = (
            await client.post(
                "/engagements", json={"name": "Refonte", "scope_package_id": package["id"]}
            )
        ).json()
        await client.post(
            "/compliance/reviews", json={"title": "Revue", "engagement_id": engagement["id"]}
        )
        await client.post(
            "/change-requests", json={"title": "Changer", "engagement_id": engagement["id"]}
        )

        board = (await client.get(f"/engagements/{engagement['id']}")).json()

        states = {
            k["kind"]: k["state"]
            for k in board["kinds"]
            if k["kind"] in ("compliance_assessment", "change_request")
        }
        assert states == {"compliance_assessment": "draft", "change_request": "draft"}


class TestContracts:
    async def test_a_contract_element_is_listed_with_its_review(
        self, client: httpx.AsyncClient
    ) -> None:
        await an_element(client, "contract", "Contrat facturation")

        body = (await client.get("/compliance/contracts")).json()

        assert body["total"] == 1
        [contract] = body["items"]
        assert (contract["name"], contract["approval_state"], contract["engagements"]) == (
            "Contrat facturation",
            "draft",
            [],
        )


class TestTheScopeOfARequest:
    """Regression (security review, lot 4): an engagement cited by a dispensation must hold its
    subject, and citing it never excuses the engagement's reviews."""

    async def test_a_subject_outside_the_engagement_is_a_422(
        self, client: httpx.AsyncClient
    ) -> None:
        package = (await client.post("/packages", json={"name": "Facturation"})).json()
        engagement = (
            await client.post(
                "/engagements", json={"name": "Refonte", "scope_package_id": package["id"]}
            )
        ).json()
        crm, principle = await the_pair(client)  # CRM is filed nowhere: outside the scope
        body = {
            "subject_element_id": crm,
            "criterion_element_id": principle,
            "justification": "x",
            "expires_on": (today() + timedelta(days=10)).isoformat(),
            "engagement_id": engagement["id"],
        }

        refused = await client.post("/dispensations", json=body)
        moved = await client.post(
            "/elements/move", json={"element_ids": [crm], "package_id": package["id"]}
        )
        assert moved.status_code == 204, moved.text
        accepted = await client.post("/dispensations", json=body)

        assert refused.status_code == 422, refused.text
        assert refused.json()["error"] == "invalid_governance"
        assert accepted.status_code == 201, accepted.text
