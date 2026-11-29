"""The homelab inventory: what Portainer runs, read through the Infra's facade (docs/adr/0092).

`GET <PIPELINES_INVENTORY_URL>/v1/inventory`, `Authorization: Bearer <PIPELINES_INVENTORY_TOKEN>`
— the one route of the Infra's `homelab-inventory`, which alone holds a Portainer key and answers
a sanitised JSON (no `Env`, no host path, no container id). This worker never talks to Portainer.

The models below are the contract (`plan-vague4.md` § 1.6, `version: 1`), held strictly: every
model forbids a field it does not declare, and another version is refused. A change of contract
then stops the run with a message naming the field, instead of a flow that half-understands it
and writes a half-true model.

No retry here: the facade caches Portainer for 60 s, and the flow's task retries the call.
"""

from __future__ import annotations

import ssl
from datetime import datetime
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from pipelines.settings import ENV_PREFIX, Settings

ROUTE = "/v1/inventory"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Port(_Strict):
    host_port: int
    container_port: int
    protocol: str


class Service(_Strict):
    """A compose service (`project/service`), never a container: its id changes on every deploy.

    A container without compose labels comes as project `-`, named after the container.
    """

    compose_project: str
    compose_service: str
    state: str
    image_repository: str | None
    image_tag: str | None
    image_digest: str | None
    source_repository: str | None
    networks: list[str]
    volumes: list[str]
    ports: list[Port]


class Network(_Strict):
    name: str
    driver: str
    subnets: list[str]


class Volume(_Strict):
    name: str
    driver: str


class Stack(_Strict):
    name: str
    status: str
    git_url: str | None


class Environment(_Strict):
    """A Portainer environment. `unreachable`: its lists are empty, and say nothing."""

    id: int
    name: str
    status: Literal["ok", "unreachable"]
    stacks: list[Stack]
    services: list[Service]
    networks: list[Network]
    volumes: list[Volume]


class Inventory(_Strict):
    version: Literal[1]
    generated_at: datetime
    environments: list[Environment]


class InventoryError(RuntimeError):
    """The inventory could not be read; the message never carries the token."""


class InventoryRefusedError(InventoryError):
    """401 or 403: the token is wrong, or not the facade's."""


class InventoryUnavailableError(InventoryError):
    """Any other answer than a 200: the facade, its NGINX or Portainer behind it."""


class InventoryInvalidError(InventoryError):
    """A 200 whose body is not the contract this flow reads."""


class InventoryClient:
    """The facade, read once per run."""

    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def close(self) -> None:
        self.http.close()

    def fetch(self) -> Inventory:
        response = self.http.get(ROUTE)
        if response.status_code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
            msg = (
                f"the homelab inventory refused the token ({response.status_code}): "
                f"is {ENV_PREFIX}INVENTORY_TOKEN the facade's HOMELAB_INVENTORY_TOKEN?"
            )
            raise InventoryRefusedError(msg)
        if response.status_code != httpx.codes.OK:
            msg = f"the homelab inventory answered {response.status_code}"
            raise InventoryUnavailableError(msg)
        try:
            return Inventory.model_validate_json(response.content)
        except ValidationError as error:
            # The fields at fault, never the values: an inventory is not a secret, but a
            # message is not the place to copy one.
            where = "; ".join(
                f"{'.'.join(str(part) for part in e['loc']) or 'body'}: {e['type']}"
                for e in error.errors()[:5]
            )
            msg = f"the homelab inventory is not version 1 of the contract ({where})"
            raise InventoryInvalidError(msg) from None


def inventory_client(settings: Settings) -> InventoryClient:
    """The facade's client: its URL, its token, the Infra CA, no redirect, no proxy."""
    token = settings.require("inventory_token")
    if not settings.inventory_url.lower().startswith("https://"):
        # The token is a bearer: over plain HTTP anyone on the LAN would read it.
        msg = f"{ENV_PREFIX}INVENTORY_URL must be an https:// address"
        raise ValueError(msg)
    verify: ssl.SSLContext | bool = (
        ssl.create_default_context(cafile=settings.ca_cert) if settings.ca_cert else True
    )
    return InventoryClient(
        httpx.Client(
            base_url=settings.inventory_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token.get_secret_value()}"},
            verify=verify,
            timeout=settings.ea_timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        )
    )
