"""`decouvrir-homelab`, run for real under a temporary Prefect server (docs/adr/0092).

The EA API is an in-memory double behind `httpx.MockTransport` that keeps what it is told, so a
second run reads what the first one wrote; the inventory is a fixed answer of the facade. No
socket leaves the machine (conftest.py).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import ArtifactFilter, ArtifactFilterFlowRunId
from prefect.settings import PREFECT_LOCAL_STORAGE_PATH, temporary_settings
from prefect.states import State
from prefect.testing.utilities import prefect_test_harness

from pipelines import homelab
from pipelines.discovery_ignore import IgnoreRule, parse_ignore
from pipelines.discovery_plan import DriftPolicy
from pipelines.ea import EaClient
from pipelines.inventory import Inventory, InventoryRefusedError

DAY = date(2026, 12, 1)

#: What the double's metamodel permits, per pair; a pair absent here permits association only.
PERMITTED: dict[tuple[str, str], list[str]] = {
    ("node", "system_software"): ["composition", "aggregation", "assignment", "association"],
    ("grouping", "system_software"): ["aggregation", "composition", "association"],
    ("artifact", "system_software"): ["realization", "association"],
}


def an_inventory(**environment: object) -> Inventory:
    body: dict[str, Any] = {
        "id": 7,
        "name": "Mac-mini",
        "status": "ok",
        "stacks": [{"name": "ea", "status": "running", "git_url": None}],
        "services": [
            {
                "compose_project": "ea",
                "compose_service": "api",
                "state": "running",
                "image_repository": "ghcr.io/nicolaslallier/ea-backend",
                "image_tag": "sha-1",
                "image_digest": None,
                "source_repository": None,
                "networks": ["infra-net"],
                "volumes": ["ea_data"],
                "ports": [],
            }
        ],
        "networks": [{"name": "infra-net", "driver": "bridge", "subnets": ["172.20.0.0/16"]}],
        "volumes": [{"name": "ea_data", "driver": "local"}],
    }
    body.update(environment)
    return Inventory.model_validate(
        {"version": 1, "generated_at": "2026-12-01T09:00:00Z", "environments": [body]}
    )


@dataclass
class FakeEa:
    """Enough of the EA API to be written to and read back."""

    elements: dict[str, dict[str, Any]] = field(default_factory=dict)
    packages: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, str]] = field(default_factory=list)
    refuse_patch: dict[str, tuple[int, str]] = field(default_factory=dict)
    frozen: bool = False
    refuse_links: bool = False
    #: The POST /elements numbered so (1-based) answers a 500, as a sick API would.
    fail_create_at: int | None = None
    refuse_metamodel: bool = False
    #: How many of the next POST /elements/move answer a 500.
    fail_moves: int = 0
    creates_seen: int = 0
    permitted: dict[tuple[str, str], list[str]] = field(default_factory=lambda: dict(PERMITTED))
    calls: list[tuple[str, str]] = field(default_factory=list)

    def writes(self) -> list[tuple[str, str]]:
        return [
            (method, path)
            for method, path in self.calls
            if method != "GET" and path != "/elements/search"
        ]

    def add(self, element_type: str, name: str, **properties: str) -> str:
        identifier = str(uuid4())
        self.elements[identifier] = {
            "id": identifier,
            "element_type": element_type,
            "name": name,
            "description": "",
            "properties": dict(properties),
            "package_id": None,
        }
        return identifier

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.calls.append((method, path))
        body = json.loads(request.content) if request.content else None
        if (method, path) == ("POST", "/elements/search"):
            (test,) = body["properties"]
            items = [
                e
                for e in self.elements.values()
                if e["properties"].get(test["key"]) == test["value"]
            ]
            page = items[body["offset"] : body["offset"] + body["limit"]]
            return httpx.Response(
                200, json={"items": page, "total": len(items), "limit": 200, "offset": 0}
            )
        if (method, path) == ("POST", "/elements"):
            self.creates_seen += 1
            if self.creates_seen == self.fail_create_at:
                return httpx.Response(500, json={"error": "internal_error", "detail": "boom"})
            if any(
                e["name"] == body["name"] and e["element_type"] == body["element_type"]
                for e in self.elements.values()
            ):
                return httpx.Response(409, json={"error": "duplicate", "detail": "taken"})
            identifier = self.add(body["element_type"], body["name"], **body["properties"])
            return httpx.Response(201, json=self.elements[identifier])
        if path.startswith("/elements/") and method in ("GET", "PATCH"):
            identifier = path.rsplit("/", 1)[1]
            if method == "PATCH":
                if identifier in self.refuse_patch:
                    status, code = self.refuse_patch[identifier]
                    return httpx.Response(status, json={"error": code, "detail": "no"})
                self.elements[identifier]["properties"] = body["properties"]
            return httpx.Response(200, json=self.elements[identifier])
        if (method, path) == ("GET", "/packages"):
            return httpx.Response(200, json=self.packages)
        if (method, path) == ("POST", "/packages"):
            package = {"id": str(uuid4()), "name": body["name"], "parent_id": body["parent_id"]}
            self.packages.append(package)
            return httpx.Response(201, json=package)
        if (method, path) == ("POST", "/elements/move"):
            if self.frozen:
                return httpx.Response(409, json={"error": "package_frozen", "detail": "v1"})
            if self.fail_moves:
                self.fail_moves -= 1
                return httpx.Response(500, json={"error": "internal_error", "detail": "down"})
            for identifier in body["element_ids"]:
                self.elements[identifier]["package_id"] = body["package_id"]
            return httpx.Response(204)
        if (method, path) == ("GET", "/metamodel/relationships"):
            if self.refuse_metamodel:
                return httpx.Response(403, json={"error": "not_authorised", "detail": "no"})
            pair = (request.url.params["source"], request.url.params["target"])
            return httpx.Response(200, json=self.permitted.get(pair, ["association"]))
        if (method, path) == ("GET", "/relationships"):
            element = request.url.params["element_id"]
            kind = request.url.params["relationship_type"]
            mine = [
                link
                for link in self.links
                if element in (link["source_id"], link["target_id"])
                and link["relationship_type"] == kind
            ]
            return httpx.Response(200, json=mine)
        if (method, path) == ("POST", "/relationships"):
            if self.refuse_links:
                return httpx.Response(422, json={"error": "invalid_relationship", "detail": "no"})
            self.links.append(body)
            return httpx.Response(201, json={"id": str(uuid4()), **body})
        raise AssertionError(f"unexpected {method} {path}")

    def path_of(self, element_id: str) -> str:
        by_id = {p["id"]: p for p in self.packages}
        names: list[str] = []
        current = self.elements[element_id]["package_id"]
        while current is not None:
            names.insert(0, by_id[current]["name"])
            current = by_id[current]["parent_id"]
        return " / ".join(names)


@pytest.fixture(scope="session")
def harness(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    storage = tmp_path_factory.mktemp("prefect-storage-homelab")
    with (
        pytest.MonkeyPatch.context() as patch,
        temporary_settings(updates={PREFECT_LOCAL_STORAGE_PATH: storage}),
    ):
        patch.setenv("DO_NOT_TRACK", "1")
        patch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "false")
        with prefect_test_harness():
            yield


@dataclass
class World:
    ea: FakeEa
    inventory: Inventory
    day: date = DAY
    ignore: tuple[IgnoreRule, ...] = ()


@pytest.fixture
def world(harness: None, monkeypatch: pytest.MonkeyPatch) -> World:
    state = World(FakeEa(), an_inventory())
    monkeypatch.setattr(
        homelab,
        "ea",
        lambda: EaClient(
            httpx.Client(transport=httpx.MockTransport(state.ea), base_url="http://ea")
        ),
    )
    monkeypatch.setattr(homelab, "read_inventory_now", lambda: state.inventory)
    monkeypatch.setattr(homelab, "today", lambda: state.day)
    monkeypatch.setattr(homelab, "policy", lambda: DriftPolicy(2, 0.3))
    monkeypatch.setattr(homelab, "ignored", lambda: state.ignore)
    return state


def rows(state: State[Any]) -> list[dict[str, str]]:
    with get_client(sync_client=True) as client:
        artifacts = client.read_artifacts(
            artifact_filter=ArtifactFilter(
                flow_run_id=ArtifactFilterFlowRunId(any_=[state.state_details.flow_run_id])
            )
        )
    (artifact,) = [a for a in artifacts if a.key == homelab.ARTIFACT]
    data = artifact.data
    return json.loads(data) if isinstance(data, str) else data  # type: ignore[no-any-return]


def run(dry_run: bool | None = None) -> State[Any]:
    if dry_run is None:
        return homelab.decouvrir_homelab(return_state=True)  # type: ignore[call-overload,no-any-return]
    return homelab.decouvrir_homelab(dry_run=dry_run, return_state=True)  # type: ignore[call-overload,no-any-return]


def test_a_dry_run_is_the_default_and_writes_nothing_but_lists_everything(world: World) -> None:
    state = run()

    assert state.is_completed()
    assert world.ea.writes() == []
    listed = rows(state)
    creates = [r for r in listed if r["action"] == "create"]
    assert len(creates) == 6 and {r["outcome"] for r in creates} == {"planned"}
    assert {r["element"] for r in listed if r["action"] == "file"} == {
        "Homelab / Découvert",
        "Homelab / Découvert / Mac-mini",
    }
    assert len([r for r in listed if r["action"].startswith("link:")]) == 5


def test_a_real_run_creates_files_and_links_through_the_rest_api(world: World) -> None:
    state = run(dry_run=False)

    assert state.is_completed()
    by_name = {e["name"]: e for e in world.ea.elements.values()}
    service = by_name["ea/api @ Mac-mini"]
    assert service["element_type"] == "system_software"
    assert service["properties"]["discovery_key"] == "portainer:env:7:service:ea/api"
    assert world.ea.path_of(service["id"]) == "Homelab / Découvert / Mac-mini"
    image = by_name["ghcr.io/nicolaslallier/ea-backend"]
    assert world.ea.path_of(image["id"]) == "Homelab / Découvert"
    kinds = {(link["relationship_type"], link["target_id"]) for link in world.ea.links}
    assert ("composition", service["id"]) in kinds
    assert ("realization", service["id"]) in kinds
    assert not any(path.startswith("/mcp") for _, path in world.ea.calls)
    assert not any(method == "DELETE" for method, _ in world.ea.calls)


def test_a_second_run_over_the_same_inventory_writes_nothing(world: World) -> None:
    run(dry_run=False)
    world.ea.calls.clear()

    state = run(dry_run=False)

    assert state.is_completed()
    assert world.ea.writes() == []
    assert rows(state) == []


def test_the_relationship_is_the_first_the_metamodel_permits(world: World) -> None:
    world.ea.permitted[("node", "system_software")] = ["assignment", "association"]

    run(dry_run=False)

    node = next(e for e in world.ea.elements.values() if e["element_type"] == "node")
    (link,) = [link for link in world.ea.links if link["source_id"] == node["id"]]
    assert link["relationship_type"] == "assignment"


def test_a_pair_the_metamodel_permits_nothing_for_is_a_row(world: World) -> None:
    world.ea.permitted[("node", "system_software")] = []

    state = run(dry_run=False)

    assert state.is_completed()
    refused = [r for r in rows(state) if r["outcome"] == "no_permitted_relationship"]
    assert len(refused) == 1


def test_a_name_a_person_already_gave_is_a_row_and_is_never_adopted(world: World) -> None:
    manual = world.ea.add("system_software", "ea/api @ Mac-mini", owner="Nicolas")

    state = run(dry_run=False)

    assert state.is_completed()
    assert world.ea.elements[manual]["properties"] == {"owner": "Nicolas"}
    (row,) = [r for r in rows(state) if r["element"] == "ea/api @ Mac-mini"]
    assert row["outcome"] == "duplicate"


def test_a_refused_update_is_a_row_and_the_run_goes_on(world: World) -> None:
    run(dry_run=False)
    service = next(e for e in world.ea.elements.values() if e["name"] == "ea/api @ Mac-mini")
    world.ea.refuse_patch[service["id"]] = (403, "not_authorised")
    world.inventory = an_inventory(
        services=[
            {
                **world.inventory.environments[0].services[0].model_dump(),
                "image_tag": "sha-2",
            }
        ]
    )

    state = run(dry_run=False)

    assert state.is_completed()
    (row,) = [r for r in rows(state) if r["action"].startswith("update")]
    assert (row["action"], row["outcome"]) == ("update:changed", "not_authorised")


def test_a_changed_tag_is_one_patch_that_keeps_what_a_person_wrote(world: World) -> None:
    run(dry_run=False)
    service = next(e for e in world.ea.elements.values() if e["name"] == "ea/api @ Mac-mini")
    service["properties"]["owner"] = "Nicolas"
    world.inventory = an_inventory(
        services=[
            {
                **world.inventory.environments[0].services[0].model_dump(),
                "image_tag": "sha-2",
            }
        ]
    )
    world.ea.calls.clear()

    run(dry_run=False)

    assert world.ea.writes() == [("PATCH", f"/elements/{service['id']}")]
    assert service["properties"]["image_tag"] == "sha-2"
    assert service["properties"]["owner"] == "Nicolas"


def test_an_unreachable_environment_changes_nothing_and_says_so(world: World) -> None:
    run(dry_run=False)
    world.inventory = an_inventory(
        status="unreachable", stacks=[], services=[], networks=[], volumes=[]
    )
    world.day = date(2027, 1, 1)
    world.ea.calls.clear()

    state = run(dry_run=False)

    assert world.ea.writes() == []
    assert [r["action"] for r in rows(state)] == ["notice:unreachable"]


def test_an_inventory_that_cannot_be_read_fails_the_run_before_any_write(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused() -> Inventory:
        raise InventoryRefusedError("the homelab inventory refused the token (401)")

    monkeypatch.setattr(homelab, "read_inventory_now", refused)
    monkeypatch.setattr(homelab.read_inventory, "retries", 0)

    state = run(dry_run=False)

    assert state.is_failed()
    assert world.ea.calls == []


def test_what_is_ignored_is_neither_created_nor_linked_and_a_row_counts_it(world: World) -> None:
    """docs/adr/0092, « Exclusions »: the service's volume goes with it (only it used it)."""
    world.ignore = parse_ignore("volume:ea_*")

    state = run(dry_run=False)

    assert state.is_completed()
    names = {element["name"] for element in world.ea.elements.values()}
    assert "ea_data @ Mac-mini" not in names
    assert "ea/api @ Mac-mini" in names
    notices = [r for r in rows(state) if r["action"] == "notice:ignored"]
    assert notices == [
        {
            "action": "notice:ignored",
            "element": "volume:ea_*",
            "key": "",
            "outcome": "1 object(s) of the inventory ignored",
        }
    ]


def test_the_flow_has_no_way_to_delete_anything() -> None:
    source = Path(homelab.__file__).read_text(encoding="utf-8")

    assert "delete" not in source.lower().replace("never delete", "")
    assert "DELETE" not in source


def test_a_dry_run_after_a_real_one_lists_only_what_is_new(world: World) -> None:
    run(dry_run=False)
    service = world.inventory.environments[0].services[0].model_dump()
    world.inventory = an_inventory(
        services=[service, {**service, "compose_service": "worker", "volumes": []}]
    )
    world.ea.calls.clear()

    state = run(dry_run=True)

    assert world.ea.writes() == []
    listed = rows(state)
    assert {r["element"] for r in listed if r["action"] == "create"} == {"ea/worker @ Mac-mini"}
    assert all("ea/worker" in r["element"] for r in listed if r["action"].startswith("link:"))


def test_filing_in_a_frozen_package_is_a_row(world: World) -> None:
    world.ea.frozen = True

    state = run(dry_run=False)

    assert state.is_completed()
    filed = [r for r in rows(state) if r["action"] == "file"]
    assert {r["outcome"] for r in filed} == {"package_frozen"}


def test_a_refused_link_is_a_row(world: World) -> None:
    world.ea.refuse_links = True

    state = run(dry_run=False)

    assert state.is_completed()
    links = [r for r in rows(state) if r["action"].startswith("link:")]
    assert len(links) == 5 and {r["outcome"] for r in links} == {"invalid_relationship"}


def test_a_create_retried_after_it_landed_finds_its_element_by_key(world: World) -> None:
    """A retry after a lost answer meets a 409: the element bearing the key is its own."""
    from pipelines.discovery_plan import plan

    (desired,) = [
        c.desired
        for c in plan(world.inventory, [], DAY, DriftPolicy(2, 0.3)).creates
        if c.desired.kind == "environment"
    ]
    mine = world.ea.add(desired.element_type, desired.name, **desired.properties)
    client = homelab.ea()

    with homelab._running(client):
        outcome = homelab.create_one.fn(desired)

    assert outcome == ("created", mine)


class TestTheSeams:
    def test_the_day_is_the_house_s(self) -> None:
        assert isinstance(homelab.today(), date)

    def test_the_policy_and_the_clients_are_read_from_the_settings(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
        monkeypatch.setenv("PIPELINES_INVENTORY_TOKEN", "t" * 40)
        monkeypatch.setenv("PIPELINES_DRIFT_GRACE_DAYS", "5")
        monkeypatch.setenv("PIPELINES_DRIFT_MAX_RATIO", "0.5")

        assert homelab.policy() == DriftPolicy(5, 0.5)
        assert homelab.ignored() == ()
        monkeypatch.setenv("PIPELINES_DISCOVERY_IGNORE", "network:a-*, image:b")
        assert homelab.ignored() == (IgnoreRule("network", "a-*"), IgnoreRule("image", "b"))
        homelab.ea().close()

    def test_the_inventory_is_read_once_and_the_client_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pipelines import inventory

        closed: list[bool] = []

        class Fake:
            def fetch(self) -> Inventory:
                return an_inventory()

            def close(self) -> None:
                closed.append(True)

        monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
        monkeypatch.setattr(homelab, "inventory_client", lambda settings: Fake())
        assert inventory.ROUTE == "/v1/inventory"

        assert homelab.read_inventory_now().environments[0].name == "Mac-mini"
        assert closed == [True]


def test_what_was_created_before_a_failure_is_filed_and_listed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B2: a create that fails for good stops the run — after the ones before it are filed."""
    world.ea.fail_create_at = 3
    monkeypatch.setattr(homelab.create_one, "retries", 0)

    state = run(dry_run=False)

    assert state.is_failed()
    created = list(world.ea.elements.values())
    assert len(created) == 2
    assert all(world.ea.path_of(e["id"]).startswith("Homelab / Découvert") for e in created)
    listed = rows(state)
    assert [r["outcome"] for r in listed if r["action"] == "create"] == ["created", "created"]
    assert {r["outcome"] for r in listed if r["action"] == "file"} == {"filed"}
    assert homelab.written(listed) == 4  # two creates, two packages filed


def test_a_metamodel_that_refuses_is_a_row_not_a_failure(world: World) -> None:
    world.ea.refuse_metamodel = True

    state = run(dry_run=False)

    assert state.is_completed()
    links = [r for r in rows(state) if r["action"] == "link"]
    assert len(links) == 5 and {r["outcome"] for r in links} == {"not_authorised"}


def test_an_element_left_at_the_root_is_filed_by_the_next_run_without_a_duplicate(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The API went down between the create and the move: the next night converges."""
    monkeypatch.setattr(homelab.file_in, "retries", 0)
    world.ea.fail_moves = 99

    first = run(dry_run=False)

    assert first.is_failed()
    created = list(world.ea.elements.values())
    assert len(created) == 6 and all(e["package_id"] is None for e in created)
    assert {r["outcome"] for r in rows(first) if r["action"] == "file"} == {"error"}

    world.ea.fail_moves = 0
    second = run(dry_run=False)

    assert second.is_completed()
    assert len(world.ea.elements) == 6
    assert all(world.ea.path_of(e["id"]).startswith("Homelab / Découvert") for e in created)
    assert {r["outcome"] for r in rows(second) if r["action"] == "file"} == {"filed"}


def test_a_dry_run_lists_the_filing_of_an_element_at_the_root_and_writes_nothing(
    world: World,
) -> None:
    run(dry_run=False)
    service = next(e for e in world.ea.elements.values() if e["name"] == "ea/api @ Mac-mini")
    service["package_id"] = None
    world.ea.calls.clear()

    state = run(dry_run=True)

    assert world.ea.writes() == []
    assert [(r["element"], r["outcome"]) for r in rows(state) if r["action"] == "file"] == [
        ("Homelab / Découvert / Mac-mini", "planned")
    ]


def test_an_element_a_person_moved_is_not_filed_again(world: World) -> None:
    run(dry_run=False)
    service = next(e for e in world.ea.elements.values() if e["name"] == "ea/api @ Mac-mini")
    service["package_id"] = world.ea.packages[0]["id"]
    world.ea.calls.clear()

    run(dry_run=False)

    assert world.ea.writes() == []


def test_a_filing_that_fails_does_not_stop_the_others_and_the_run_fails(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(homelab.file_in, "retries", 0)
    world.ea.fail_moves = 1

    state = run(dry_run=False)

    assert state.is_failed()
    filed = sorted(r["outcome"] for r in rows(state) if r["action"] == "file")
    assert filed == ["error", "filed"]
    assert any(r["action"].startswith("link") for r in rows(state)), (
        "a link does not depend on a package: the links are still written, the run fails after"
    )
