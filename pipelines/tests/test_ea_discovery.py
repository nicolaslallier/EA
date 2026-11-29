"""`EaClient`, the methods `decouvrir-homelab` needs (docs/adr/0092).

Read, merge, write back: `PATCH /elements/{id}` *replaces* the whole `properties` map, so the
client reads the element, changes only the keys it was given and sends the whole map back — and
sends nothing when nothing changes. Packages by path, created only when asked. The metamodel is
asked which relationship two types permit. And the client can delete nothing: a test reads its
source to say so.
"""

from __future__ import annotations

import ast
import inspect
import json
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from pipelines import ea
from pipelines.ea import EaClient, EaRefused, Found

ELEMENT_ID = uuid4()


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> EaClient:
    return EaClient(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://ea.test"))


def an_element(**over: object) -> dict[str, object]:
    element: dict[str, object] = {
        "id": str(ELEMENT_ID),
        "element_type": "system_software",
        "name": "ea/api @ Mac-mini",
        "description": "",
        "properties": {"source": "discovery", "discovery_key": "k", "owner": "Nicolas"},
        "package_id": None,
    }
    element.update(over)
    return element


def a_package(name: str, parent: UUID | None, path: str) -> dict[str, object]:
    return {
        "id": str(uuid4()),
        "name": name,
        "parent_id": None if parent is None else str(parent),
        "path": path,
    }


class Recorder:
    def __init__(self, answer: Callable[[httpx.Request], httpx.Response]) -> None:
        self.answer = answer
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer(request)

    def bodies(self, method: str) -> list[Any]:
        return [json.loads(r.content) for r in self.requests if r.method == method]


# --- search_by_property -------------------------------------------------------------------


def test_the_search_sends_one_equality_test_and_pages_to_the_total() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        offset = json.loads(request.content)["offset"]
        items = [an_element()] * (200 if offset == 0 else 1)
        return httpx.Response(
            200, json={"items": items, "total": 201, "limit": 200, "offset": offset}
        )

    recorder = Recorder(answer)

    found = _client(recorder).search_by_property("source", "discovery")

    assert len(found) == 201
    first, second = recorder.bodies("POST")
    assert recorder.requests[0].url.path == "/elements/search"
    assert first["properties"] == [{"key": "source", "op": "eq", "value": "discovery"}]
    assert first["version"] == 1 and first["limit"] == 200
    assert (first["offset"], second["offset"]) == (0, 200)
    assert found[0] == Found(
        ELEMENT_ID,
        "system_software",
        "ea/api @ Mac-mini",
        {"source": "discovery", "discovery_key": "k", "owner": "Nicolas"},
    )


def test_a_search_the_api_refuses_is_ea_refused() -> None:
    client = _client(lambda r: httpx.Response(422, json={"error": "invalid_query", "detail": "no"}))

    with pytest.raises(EaRefused):
        client.search_by_property("source", "discovery")


# --- patch_properties: read, merge, write the whole map back -------------------------------


def test_a_patch_keeps_every_key_it_was_not_given() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=an_element())
        return httpx.Response(200, json=an_element())

    recorder = Recorder(answer)

    written = _client(recorder).patch_properties(
        ELEMENT_ID, {"image_tag": "sha-2"}, remove=("discovery_key",)
    )

    assert written is True
    (body,) = recorder.bodies("PATCH")
    assert body == {"properties": {"source": "discovery", "image_tag": "sha-2", "owner": "Nicolas"}}
    assert recorder.requests[0].url.path == f"/elements/{ELEMENT_ID}"


def test_a_patch_that_changes_nothing_sends_nothing() -> None:
    recorder = Recorder(lambda r: httpx.Response(200, json=an_element()))

    written = _client(recorder).patch_properties(
        ELEMENT_ID, {"source": "discovery"}, remove=("absent_key",)
    )

    assert written is False
    assert [r.method for r in recorder.requests] == ["GET"]


@pytest.mark.parametrize(
    ("status", "code"), [(403, "not_authorised"), (409, "package_frozen"), (422, "invalid_cidr")]
)
def test_a_refused_patch_is_ea_refused(status: int, code: str) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=an_element())
        return httpx.Response(status, json={"error": code, "detail": "no"})

    with pytest.raises(EaRefused) as raised:
        _client(answer).patch_properties(ELEMENT_ID, {"image_tag": "sha-2"})

    assert (raised.value.status, raised.value.code) == (status, code)


def test_reading_a_missing_element_is_ea_refused() -> None:
    client = _client(lambda r: httpx.Response(404, json={"error": "not_found", "detail": "no"}))

    with pytest.raises(EaRefused):
        client.get_element(ELEMENT_ID)


# --- create_element: never adopts -----------------------------------------------------------


def test_a_create_returns_the_new_id() -> None:
    recorder = Recorder(lambda r: httpx.Response(201, json=an_element()))

    created = _client(recorder).create_element(
        "node", "docker @ Mac-mini", "d", {"source": "discovery"}
    )

    assert created == ELEMENT_ID
    (body,) = recorder.bodies("POST")
    assert body == {
        "element_type": "node",
        "name": "docker @ Mac-mini",
        "description": "d",
        "properties": {"source": "discovery"},
    }


def test_a_create_that_collides_with_a_name_is_refused_and_nothing_is_adopted() -> None:
    recorder = Recorder(
        lambda r: httpx.Response(409, json={"error": "duplicate_name", "detail": "taken"})
    )

    with pytest.raises(EaRefused) as raised:
        _client(recorder).create_element("node", "Mac-mini", "", {})

    assert raised.value.status == 409
    assert [r.method for r in recorder.requests] == ["POST"]


# --- packages ---------------------------------------------------------------------------


def test_a_package_is_found_by_its_path_whatever_its_case() -> None:
    root = uuid4()
    tree = [
        {**a_package("Homelab", None, "Homelab"), "id": str(root)},
        a_package("découvert", root, "Homelab / découvert"),
    ]
    recorder = Recorder(lambda r: httpx.Response(200, json=tree))

    found = _client(recorder).find_package(("Homelab", "Découvert"))

    assert found == UUID(str(tree[1]["id"]))
    assert _client(recorder).find_package(("Homelab", "Absent")) is None
    assert {r.method for r in recorder.requests} == {"GET"}


def test_ensure_package_creates_only_what_is_missing_under_its_parent() -> None:
    root = uuid4()
    tree = [{**a_package("Homelab", None, "Homelab"), "id": str(root)}]
    created: list[dict[str, Any]] = []
    ids: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=tree)
        body = json.loads(request.content)
        created.append(body)
        ids.append(str(uuid4()))
        return httpx.Response(201, json={**a_package(body["name"], None, ""), "id": ids[-1]})

    package = _client(answer).ensure_package(("Homelab", "Découvert", "Mac-mini"))

    assert [(c["name"], c["parent_id"]) for c in created] == [
        ("Découvert", str(root)),
        ("Mac-mini", ids[0]),
    ]
    assert package == UUID(ids[1])


def test_ensure_package_of_an_existing_path_writes_nothing() -> None:
    root = uuid4()
    tree = [{**a_package("Homelab", None, "Homelab"), "id": str(root)}]
    recorder = Recorder(lambda r: httpx.Response(200, json=tree))

    assert _client(recorder).ensure_package(("Homelab",)) == root
    assert {r.method for r in recorder.requests} == {"GET"}


def test_an_empty_package_path_is_refused_before_any_call() -> None:
    recorder = Recorder(lambda r: httpx.Response(500))

    with pytest.raises(ValueError, match="at least one name"):
        _client(recorder).ensure_package(())

    assert recorder.requests == []


def test_elements_are_filed_a_hundred_at_a_time() -> None:
    recorder = Recorder(lambda r: httpx.Response(204))
    package = uuid4()
    ids = [uuid4() for _ in range(150)]

    _client(recorder).move_elements(ids, package)

    first, second = recorder.bodies("POST")
    assert recorder.requests[0].url.path == "/elements/move"
    assert len(first["element_ids"]) == 100 and len(second["element_ids"]) == 50
    assert first["package_id"] == str(package)


def test_filing_in_a_frozen_package_is_ea_refused() -> None:
    client = _client(
        lambda r: httpx.Response(409, json={"error": "package_frozen", "detail": "v1"})
    )

    with pytest.raises(EaRefused):
        client.move_elements([uuid4()], uuid4())


# --- the metamodel decides which relationship ---------------------------------------------


def test_the_permitted_relationships_of_a_pair_are_asked() -> None:
    recorder = Recorder(lambda r: httpx.Response(200, json=["composition", "association"]))

    permitted = _client(recorder).permitted_relationships("node", "system_software")

    assert permitted == ("composition", "association")
    (request,) = recorder.requests
    assert request.url.path == "/metamodel/relationships"
    assert dict(request.url.params) == {"source": "node", "target": "system_software"}


def test_whether_a_link_exists_is_a_read() -> None:
    source, target = uuid4(), uuid4()
    page = [{"source_id": str(source), "target_id": str(target)}]
    recorder = Recorder(lambda r: httpx.Response(200, json=page))

    assert _client(recorder).has_relationship("association", source, target) is True
    assert _client(recorder).has_relationship("association", source, uuid4()) is False
    assert {r.method for r in recorder.requests} == {"GET"}


# --- never a deletion ---------------------------------------------------------------------


def test_the_client_has_no_way_to_delete_anything() -> None:
    """A flow that marks what disappeared must never be one edit away from removing it."""
    source = inspect.getsource(ea)
    tree = ast.parse(source)

    methods = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    assert not [name for name in methods if "delete" in name.lower() or "remove" in name.lower()]
    calls = [
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]
    assert "delete" not in calls
    assert "DELETE" not in source
    assert "request(" not in source, "a generic request could carry any method"
