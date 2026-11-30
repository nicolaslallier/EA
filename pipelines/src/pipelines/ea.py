"""`EaClient`: the pipeline's only door into the EA catalogue.

HTTP, and only HTTP — never `/mcp`, never a repository (see
`docs/adr/0028` and `CLAUDE.md`'s global constraint on this). A Prefect task
that writes here is retried (`retries=2`), so every write is idempotent: a
second `ensure_element` for the same type and name never creates a second
element, and a second `ensure_relationship` never creates a second link. The
client restates no ArchiMate rule — `metamodel()` reads the types the API
allows at the moment they are needed, exactly as the SPA does.

Bounds (the query limit, the shape of the error envelope) are read off
`backend/src/ea/api/schemas.py` and `backend/src/ea/api/errors.py` rather
than repeated from memory; `tests/test_ea_contract.py` checks every path,
parameter and field this module uses still exists in `backend/openapi.json`.
"""

from __future__ import annotations

import ssl
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NoReturn
from uuid import UUID

import httpx

from pipelines.auth import ClientCredentials
from pipelines.settings import Settings

#: `api/schemas.py`: `Limit = Annotated[int, Field(ge=1, le=200)]` — the API's
#: own maximum, shared by `GET /elements` and `GET /relationships`.
_PAGE_LIMIT = 200
#: `domain/packages.py`: `MAX_MOVE_BATCH`, the `maxItems` of `MoveElements.element_ids`.
_MOVE_BATCH = 100


@dataclass
class EaRefused(Exception):  # noqa: N818 -- exact name from the task interface
    """A 4xx the EA API returned for a request that retrying will not fix.

    Deliberately not `frozen=True`: a frozen dataclass exception raises
    `FrozenInstanceError` the moment something assigns its `__traceback__`,
    which happens as soon as it is raised through a `try`/`except`.
    """

    status: int
    code: str
    detail: str


@dataclass(frozen=True)
class Written:
    """The outcome of `ensure_element`."""

    id: UUID
    outcome: Literal["created", "existing", "completed"]


@dataclass(frozen=True)
class StaleReference:
    """An external reference whose cache is old — identified, never described.

    Only the id and where it points (target, kind): the cached title is a third party's text,
    and a flow has no use for it (docs/adr/0073).
    """

    id: UUID
    target: str
    kind: str


@dataclass(frozen=True)
class Found:
    """An element as `decouvrir-homelab` reads it back: what it compares, nothing else."""

    id: UUID
    element_type: str
    name: str
    properties: dict[str, str]
    package_id: UUID | None = None


@dataclass(frozen=True)
class Package:
    id: UUID
    name: str
    parent_id: UUID | None


@dataclass(frozen=True)
class Metamodel:
    """The type values a flow may pass to `ensure_element` / `ensure_relationship`."""

    element_types: tuple[str, ...]
    relationship_types: tuple[str, ...]


def _refused(response: httpx.Response) -> EaRefused:
    """Build `EaRefused` from a 4xx response's `{error, detail}` envelope.

    `api/errors.py` is the only source of that shape; a body that does not
    match it (never observed from this API, but not this client's job to
    assume) falls back to a code naming the status instead of guessing.
    """
    try:
        body = response.json()
        return EaRefused(response.status_code, body["error"], body["detail"])
    except (ValueError, KeyError, TypeError):
        return EaRefused(response.status_code, f"http_{response.status_code}", response.text)


def _raise_for_unexpected_status(response: httpx.Response) -> NoReturn:
    """Every 4xx becomes `EaRefused`; a 5xx is left as `httpx.HTTPStatusError`.

    Called only once a method has already handled the status codes the API
    contract promises for a success; reaching this with a 2xx would itself be
    a contract break, so it is treated the same as an unhandled 5xx.
    """
    if response.is_client_error:
        raise _refused(response)
    response.raise_for_status()
    raise AssertionError(f"unexpected status {response.status_code} from the EA API")


class EaClient:
    """A thin, idempotent wrapper over the EA catalogue's HTTP API."""

    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def close(self) -> None:
        """Close the connection pool, and the token client its `auth` holds."""
        self.http.close()
        if isinstance(self.http.auth, ClientCredentials):
            self.http.auth.close()

    def metamodel(self) -> Metamodel:
        """`GET /metamodel`, reduced to the type values a flow can pass back in."""
        response = self.http.get("/metamodel")
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        body = response.json()
        return Metamodel(
            element_types=tuple(entry["value"] for entry in body["element_types"]),
            relationship_types=tuple(entry["value"] for entry in body["relationship_types"]),
        )

    def ensure_element(
        self, element_type: str, name: str, description: str, source: str
    ) -> Written:
        """Create the element, or converge onto the one already there.

        `source` is recorded as `properties.ingested_from` on creation only —
        a `PATCH` never touches `properties`, which *replaces* the whole map
        (`domain/model.py`), so writing it here would erase whatever else the
        catalogue already holds on a match.
        """
        response = self.http.post(
            "/elements",
            json={
                "element_type": element_type,
                "name": name,
                "description": description,
                "properties": {"ingested_from": source},
            },
        )
        if response.status_code == httpx.codes.CREATED:
            return Written(UUID(response.json()["id"]), "created")
        if response.status_code != httpx.codes.CONFLICT:
            _raise_for_unexpected_status(response)
        return self._resolve_duplicate_element(response, element_type, name, description)

    def _resolve_duplicate_element(
        self, conflict: httpx.Response, element_type: str, name: str, description: str
    ) -> Written:
        """After a 409, find the element `POST /elements` refused to recreate.

        `search` is a case-insensitive substring match, so "Billing" also
        returns "Billing Portal" — only the item whose `name` is exactly equal
        counts as the one the create collided with. Not found on any page: the
        409 stands, raised as the caller would have seen it directly.
        """
        offset = 0
        while True:
            page_response = self.http.get(
                "/elements",
                params={
                    "element_type": element_type,
                    "search": name,
                    "limit": _PAGE_LIMIT,
                    "offset": offset,
                },
            )
            if page_response.status_code != httpx.codes.OK:
                _raise_for_unexpected_status(page_response)
            page = page_response.json()
            match = next((item for item in page["items"] if item["name"] == name), None)
            if match is not None:
                return self._complete_or_existing(match, description)
            offset += _PAGE_LIMIT
            if offset >= page["total"]:
                raise _refused(conflict)

    def _complete_or_existing(self, existing: dict[str, object], description: str) -> Written:
        element_id = UUID(str(existing["id"]))
        if existing["description"] or not description:
            return Written(element_id, "existing")
        response = self.http.patch(f"/elements/{element_id}", json={"description": description})
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        return Written(element_id, "completed")

    def stale_external_references(self, limit: int) -> list[StaleReference]:
        """`GET /external-references/stale`: the references whose cache is older than a day."""
        response = self.http.get("/external-references/stale", params={"limit": limit})
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        return [
            StaleReference(UUID(item["id"]), str(item["target"]), str(item["kind"]))
            for item in response.json()
        ]

    def refresh_external_reference(self, reference_id: UUID | str) -> bool:
        """`POST /external-references/{id}/refresh`; True when the line is fresh afterwards.

        The server asks the provider itself (this client holds no token for any of them). A
        provider that is down answers 200 with `stale: true`, which is not an error.
        """
        response = self.http.post(f"/external-references/{reference_id}/refresh")
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        return response.json()["stale"] is False

    def has_relationship(self, relationship_type: str, source_id: UUID, target_id: UUID) -> bool:
        """Whether that exact link, from `source_id` to `target_id`, is already there — a read."""
        offset = 0
        while True:
            response = self.http.get(
                "/relationships",
                params={
                    "element_id": str(source_id),
                    "relationship_type": relationship_type,
                    "limit": _PAGE_LIMIT,
                    "offset": offset,
                },
            )
            if response.status_code != httpx.codes.OK:
                _raise_for_unexpected_status(response)
            page = response.json()
            if any(
                UUID(item["source_id"]) == source_id and UUID(item["target_id"]) == target_id
                for item in page
            ):
                return True
            if len(page) < _PAGE_LIMIT:
                return False
            offset += _PAGE_LIMIT

    def ensure_relationship(
        self, relationship_type: str, source_id: UUID, target_id: UUID
    ) -> Literal["created", "existing"]:
        """Link the two elements, unless that exact link already exists."""
        if self.has_relationship(relationship_type, source_id, target_id):
            return "existing"
        response = self.http.post(
            "/relationships",
            json={
                "relationship_type": relationship_type,
                "source_id": str(source_id),
                "target_id": str(target_id),
            },
        )
        if response.status_code != httpx.codes.CREATED:
            _raise_for_unexpected_status(response)
        return "created"

    # --- decouvrir-homelab (docs/adr/0092) ---------------------------------------------

    def search_by_property(self, key: str, value: str) -> list[Found]:
        """`POST /elements/search` with one equality test on `properties[key]`, every page.

        A read, though a `POST`: the structured query is a body. No `as_of`, so an element
        whose `valid_until` is past is found too — which is how a retired one comes back.
        """
        found: list[Found] = []
        offset = 0
        while True:
            response = self.http.post(
                "/elements/search",
                json={
                    "version": 1,
                    "element_types": [],
                    "layers": [],
                    "text": None,
                    "package_id": None,
                    "include_subpackages": True,
                    "root_only": False,
                    "properties": [{"key": key, "op": "eq", "value": value}],
                    "relations": [],
                    "order": "created_at",
                    "limit": _PAGE_LIMIT,
                    "offset": offset,
                },
            )
            if response.status_code != httpx.codes.OK:
                _raise_for_unexpected_status(response)
            page = response.json()
            found += [_found(item) for item in page["items"]]
            offset += _PAGE_LIMIT
            if offset >= page["total"] or not page["items"]:
                return found

    def get_element(self, element_id: UUID | str) -> Found:
        response = self.http.get(f"/elements/{element_id}")
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        return _found(response.json())

    def create_element(
        self, element_type: str, name: str, description: str, properties: Mapping[str, str]
    ) -> UUID:
        """`POST /elements`, and nothing else: a 409 is the caller's to read, never adopted.

        Unlike `ensure_element`, an element of the same name is not taken over — it was
        written by someone else, and converging onto it would overwrite what they wrote.
        """
        response = self.http.post(
            "/elements",
            json={
                "element_type": element_type,
                "name": name,
                "description": description,
                "properties": dict(properties),
            },
        )
        if response.status_code != httpx.codes.CREATED:
            _raise_for_unexpected_status(response)
        return UUID(response.json()["id"])

    def patch_properties(
        self,
        element_id: UUID | str,
        changes: Mapping[str, str],
        remove: Iterable[str] = (),
    ) -> bool:
        """Read, merge, write the whole map back; False, and no write, when nothing changes.

        `PATCH /elements/{id}` *replaces* `properties`: sending only the changed keys would
        erase every other one. The merge here keeps them; what it cannot close is a person
        editing the same element between the read and the write — that write is lost, a race
        accepted and recorded in docs/adr/0092.
        """
        current = self.get_element(element_id).properties
        merged = {**current, **changes}
        for key in remove:
            merged.pop(key, None)
        if merged == current:
            return False
        response = self.http.patch(f"/elements/{element_id}", json={"properties": merged})
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        return True

    def packages(self) -> list[Package]:
        response = self.http.get("/packages")
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        return [
            Package(
                UUID(item["id"]),
                str(item["name"]),
                None if item["parent_id"] is None else UUID(item["parent_id"]),
            )
            for item in response.json()
        ]

    def find_package(self, path: Sequence[str]) -> UUID | None:
        """The package at `path` (names from the root), or None — a read only."""
        return _walk(self.packages(), path)[0]

    def ensure_package(self, path: Sequence[str]) -> UUID:
        """The package at `path`, creating whichever part of it is missing, top down."""
        if not path:
            msg = "a package path holds at least one name"
            raise ValueError(msg)
        tree = self.packages()
        found, parent, depth = _walk(tree, path)
        if found is not None:
            return found
        for name in path[depth:]:
            response = self.http.post(
                "/packages",
                json={"name": name, "parent_id": None if parent is None else str(parent)},
            )
            if response.status_code != httpx.codes.CREATED:
                _raise_for_unexpected_status(response)
            parent = UUID(response.json()["id"])
        return parent  # type: ignore[return-value]  # set by the loop: the path is not empty

    def move_elements(self, element_ids: Sequence[UUID | str], package_id: UUID) -> None:
        """`POST /elements/move`, `MAX_MOVE_BATCH` (100) at a time."""
        for start in range(0, len(element_ids), _MOVE_BATCH):
            batch = element_ids[start : start + _MOVE_BATCH]
            response = self.http.post(
                "/elements/move",
                json={"element_ids": [str(i) for i in batch], "package_id": str(package_id)},
            )
            if response.status_code != httpx.codes.NO_CONTENT:
                _raise_for_unexpected_status(response)

    def permitted_relationships(self, source_type: str, target_type: str) -> tuple[str, ...]:
        """`GET /metamodel/relationships`: what may run from one type to the other, strongest
        first — asked, never restated (CLAUDE.md, « The SPA holds no copy of the metamodel »)."""
        response = self.http.get(
            "/metamodel/relationships", params={"source": source_type, "target": target_type}
        )
        if response.status_code != httpx.codes.OK:
            _raise_for_unexpected_status(response)
        return tuple(str(value) for value in response.json())


def _found(item: Mapping[str, Any]) -> Found:
    return Found(
        UUID(str(item["id"])),
        str(item["element_type"]),
        str(item["name"]),
        {str(k): str(v) for k, v in item["properties"].items()},
        None if item.get("package_id") is None else UUID(str(item["package_id"])),
    )


def _walk(tree: Sequence[Package], path: Sequence[str]) -> tuple[UUID | None, UUID | None, int]:
    """Follow `path` down `tree`: (the package, or None; the deepest found; how deep).

    Names are compared case-folded, as the API refuses two siblings that differ by case only.
    """
    parent: UUID | None = None
    for depth, name in enumerate(path):
        match = next(
            (p.id for p in tree if p.parent_id == parent and p.name.casefold() == name.casefold()),
            None,
        )
        if match is None:
            return None, parent, depth
        parent = match
    return parent, parent, len(path)


def ea_client(settings: Settings) -> EaClient:
    """One pooled client for the EA API, carrying its base URL, timeout and token."""
    verify: ssl.SSLContext | bool = (
        ssl.create_default_context(cafile=settings.ca_cert) if settings.ca_cert else True
    )
    credentials = ClientCredentials(
        token_url=f"{settings.auth_issuer.rstrip('/')}/protocol/openid-connect/token",
        client_id=settings.ea_client_id,
        client_secret=settings.ea_client_secret.get_secret_value(),
        # Keycloak is behind the Infra NGINX, signed by the Infra CA — the same
        # certificate MinIO is reached with.
        # An SSLContext, not the path: httpx 0.28 deprecates `verify="<path>"`.
        http=httpx.Client(verify=verify, timeout=settings.ea_timeout_seconds),
    )
    return EaClient(
        httpx.Client(
            base_url=settings.ea_base_url, timeout=settings.ea_timeout_seconds, auth=credentials
        )
    )
