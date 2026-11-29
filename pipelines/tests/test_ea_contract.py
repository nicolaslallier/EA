"""`EaClient` stays inside what `backend/openapi.json` actually promises.

Every (method, path) `EaClient` calls, and every field it reads or sends, is
checked against the committed OpenAPI schema — the single source of truth for
the front/back contract (CLAUDE.md). Read from the file rather than repeating
the shapes from memory: it is what `make openapi` writes off the real routes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

OPENAPI: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[2] / "backend" / "openapi.json").read_text(encoding="utf-8")
)


def _operation(method: str, path: str) -> dict[str, Any]:
    operation = OPENAPI["paths"][path][method]
    assert isinstance(operation, dict)
    return operation


def _param_names(operation: dict[str, Any]) -> set[str]:
    return {param["name"] for param in operation.get("parameters", [])}


def _schema(name: str) -> dict[str, Any]:
    schema = OPENAPI["components"]["schemas"][name]
    assert isinstance(schema, dict)
    return schema


def _ref_name(ref: dict[str, Any]) -> str:
    return str(ref["$ref"]).rsplit("/", 1)[-1]


def _request_body_schema(operation: dict[str, Any]) -> dict[str, Any]:
    ref = operation["requestBody"]["content"]["application/json"]["schema"]
    return _schema(_ref_name(ref))


def _response_schema(operation: dict[str, Any], status: str = "200") -> dict[str, Any]:
    body = operation["responses"][status]["content"]["application/json"]["schema"]
    if "$ref" in body:
        return _schema(_ref_name(body))
    assert body["type"] == "array"
    return _schema(_ref_name(body["items"]))


# --- GET /metamodel ---------------------------------------------------------


def test_metamodel_path_and_fields_exist() -> None:
    body = _response_schema(_operation("get", "/metamodel"))
    assert {"element_types", "relationship_types"} <= set(body["properties"])
    assert "value" in _schema("ElementTypeRead")["properties"]
    assert "value" in _schema("RelationshipTypeRead")["properties"]


# --- POST /elements ---------------------------------------------------------


def test_create_element_fields_and_success_status_exist() -> None:
    operation = _operation("post", "/elements")
    assert "201" in operation["responses"]
    body = _request_body_schema(operation)
    assert {"element_type", "name", "description", "properties"} <= set(body["properties"])
    created = _response_schema(operation, "201")
    assert "id" in created["properties"]


def test_create_element_declares_a_409_response() -> None:
    assert "409" in _operation("post", "/elements")["responses"]


# --- GET /elements (search after a 409) -------------------------------------


def test_list_elements_path_and_fields_exist() -> None:
    operation = _operation("get", "/elements")
    assert {"element_type", "search", "limit", "offset"} <= _param_names(operation)
    page = _response_schema(operation)
    assert {"items", "total"} <= set(page["properties"])
    item = _schema("ElementRead")
    assert {"id", "name", "description"} <= set(item["properties"])


# --- PATCH /elements/{element_id} -------------------------------------------


def test_update_element_description_field_exists() -> None:
    body = _request_body_schema(_operation("patch", "/elements/{element_id}"))
    assert "description" in body["properties"]
    # `properties` also exists on ElementUpdate, but EaClient never sends it in
    # a PATCH — it replaces the whole map (domain/model.py), never merges.
    assert "properties" in body["properties"]


# --- GET /relationships ------------------------------------------------------


def test_list_relationships_path_and_fields_exist() -> None:
    operation = _operation("get", "/relationships")
    assert {"element_id", "relationship_type", "limit", "offset"} <= _param_names(operation)
    item = _schema("RelationshipRead")
    assert {"source_id", "target_id"} <= set(item["properties"])


# --- POST /relationships ------------------------------------------------------


def test_create_relationship_fields_and_statuses_exist() -> None:
    operation = _operation("post", "/relationships")
    assert "201" in operation["responses"]
    assert "422" in operation["responses"]
    body = _request_body_schema(operation)
    assert {"relationship_type", "source_id", "target_id"} <= set(body["properties"])


# --- The 4xx envelope EaRefused is built from -------------------------------


def test_error_response_has_error_and_detail() -> None:
    # What EaRefused reads. An optional field beside them (`missing`, docs/adr/0083) is not ours.
    schema = _schema("ErrorResponse")
    assert {"error", "detail"} <= set(schema["properties"])
    assert {"error", "detail"} <= set(schema.get("required", []))


# --- The limit EaClient pages with is the API's own maximum ------------------


def test_elements_limit_maximum_is_200() -> None:
    limit_param = next(
        param for param in _operation("get", "/elements")["parameters"] if param["name"] == "limit"
    )
    assert limit_param["schema"]["maximum"] == 200


def test_relationships_limit_maximum_is_200() -> None:
    limit_param = next(
        param
        for param in _operation("get", "/relationships")["parameters"]
        if param["name"] == "limit"
    )
    assert limit_param["schema"]["maximum"] == 200


# --- decouvrir-homelab (docs/adr/0092) ---------------------------------------------------


def test_search_by_property_sends_a_whole_query_the_api_accepts() -> None:
    operation = _operation("post", "/elements/search")
    body = _request_body_schema(operation)
    sent = {
        "version",
        "element_types",
        "layers",
        "text",
        "package_id",
        "include_subpackages",
        "root_only",
        "properties",
        "relations",
        "order",
        "limit",
        "offset",
    }
    assert set(body["required"]) == sent, "every field is required: EaClient sends them all"
    assert body["properties"]["limit"]["maximum"] == 200
    assert body["properties"]["version"]["const"] == 1
    assert {"key", "op", "value"} == set(_schema("PropertyTestSchema")["properties"])
    assert "eq" in _schema("PropertyOp")["enum"]
    assert "created_at" in _schema("QueryOrder")["enum"]
    page = _response_schema(operation)
    assert {"items", "total"} <= set(page["properties"])


def test_an_element_is_read_with_its_type_and_properties() -> None:
    operation = _operation("get", "/elements/{element_id}")
    read = _response_schema(operation)
    assert {"id", "element_type", "name", "properties"} <= set(read["properties"])
    assert read["properties"]["properties"]["additionalProperties"] == {"type": "string"}


def test_a_patch_may_carry_the_whole_properties_map() -> None:
    body = _request_body_schema(_operation("patch", "/elements/{element_id}"))
    assert "properties" in body["properties"]


def test_packages_are_listed_and_created_under_a_parent() -> None:
    listed = _response_schema(_operation("get", "/packages"))
    assert {"id", "name", "parent_id"} <= set(listed["properties"])
    create = _operation("post", "/packages")
    assert "201" in create["responses"]
    assert {"name", "parent_id"} <= set(_request_body_schema(create)["properties"])


def test_elements_are_filed_by_batches_the_api_accepts() -> None:
    operation = _operation("post", "/elements/move")
    assert "204" in operation["responses"]
    body = _request_body_schema(operation)
    assert {"element_ids", "package_id"} <= set(body["properties"])
    assert body["properties"]["element_ids"]["maxItems"] == 100


def test_the_metamodel_answers_which_relationships_a_pair_permits() -> None:
    operation = _operation("get", "/metamodel/relationships")
    assert {"source", "target"} <= _param_names(operation)
    items = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert items["type"] == "array"
    assert _ref_name(items["items"]) == "RelationshipType"


def test_the_types_of_the_homelab_map_exist() -> None:
    """`discovery_plan` names these; a renamed one would be refused at the first create."""
    from pipelines.discovery_plan import COMPOSES, ELEMENT_TYPE, GROUPS, REALIZES, USES

    element_types = set(_schema("ElementType")["enum"])
    relationship_types = set(_schema("RelationshipType")["enum"])
    assert set(ELEMENT_TYPE.values()) <= element_types
    assert set(COMPOSES + GROUPS + REALIZES + USES) <= relationship_types


def test_a_link_is_read_with_both_of_its_ends() -> None:
    assert {"source_id", "target_id"} <= set(_schema("RelationshipRead")["properties"])
