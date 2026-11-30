"""The homelab inventory: the Infra's facade, read with a bearer token, held to version 1.

The facade (`inventory/` of the Infra repository) is the only thing that reads Portainer; this
client reads the facade, behind `httpx.MockTransport` — never a socket. Its shape is the contract
of `plan-vague4.md` § 1.6, checked strictly: a field this flow does not know is refused, so a
change of contract stops the run instead of being half-understood.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from pipelines.inventory import (
    Inventory,
    InventoryClient,
    InventoryInvalidError,
    InventoryRefusedError,
    InventoryUnavailableError,
    inventory_client,
)
from pipelines.settings import Settings

THE_TOKEN = "inventory-token-0123456789abcdef0123456789"


def a_service(**over: object) -> dict[str, object]:
    service: dict[str, object] = {
        "compose_project": "ea",
        "compose_service": "api",
        "state": "running",
        "image_repository": "ghcr.io/nicolaslallier/ea-backend",
        "image_tag": "sha-abc",
        "image_digest": "sha256:" + "a" * 64,
        "source_repository": "https://github.com/nicolaslallier/EA",
        "networks": ["infra-net"],
        "volumes": ["ea_data"],
        "ports": [{"host_port": 8301, "container_port": 8000, "protocol": "tcp"}],
    }
    service.update(over)
    return service


def an_environment(**over: object) -> dict[str, object]:
    environment: dict[str, object] = {
        "id": 7,
        "name": "Mac-mini",
        "status": "ok",
        "stacks": [
            {"name": "ea", "status": "running", "git_url": "https://github.com/nicolaslallier/EA"}
        ],
        "services": [a_service()],
        "networks": [{"name": "infra-net", "driver": "bridge", "subnets": ["172.20.0.0/16"]}],
        "volumes": [{"name": "ea_data", "driver": "local"}],
    }
    environment.update(over)
    return environment


def an_inventory(**over: object) -> dict[str, object]:
    inventory: dict[str, object] = {
        "version": 1,
        "generated_at": "2026-12-01T09:00:00Z",
        "environments": [an_environment()],
    }
    inventory.update(over)
    return inventory


def _client(handler: Any) -> InventoryClient:
    return InventoryClient(
        httpx.Client(transport=httpx.MockTransport(handler), base_url="https://inventaire.test")
    )


def _answering(status: int, body: object) -> InventoryClient:
    return _client(lambda request: httpx.Response(status, json=body))


class TestTheShape:
    def test_the_answer_of_the_contract_is_read(self) -> None:
        inventory = Inventory.model_validate(an_inventory())

        (environment,) = inventory.environments
        assert environment.name == "Mac-mini" and environment.status == "ok"
        (service,) = environment.services
        assert service.compose_project == "ea" and service.ports[0].host_port == 8301
        assert environment.networks[0].subnets == ["172.20.0.0/16"]

    def test_the_nullable_fields_of_the_facade_are_accepted(self) -> None:
        """An image given by its id, a container without a source label, a stack not from git."""
        environment = an_environment(
            services=[
                a_service(
                    image_repository=None,
                    image_tag=None,
                    image_digest=None,
                    source_repository=None,
                )
            ],
            stacks=[{"name": "ea", "status": "running", "git_url": None}],
        )

        inventory = Inventory.model_validate(an_inventory(environments=[environment]))

        assert inventory.environments[0].services[0].image_repository is None
        assert inventory.environments[0].stacks[0].git_url is None

    def test_an_unreachable_environment_is_read(self) -> None:
        environment = an_environment(
            status="unreachable", stacks=[], services=[], networks=[], volumes=[]
        )

        inventory = Inventory.model_validate(an_inventory(environments=[environment]))

        assert inventory.environments[0].status == "unreachable"

    def test_another_version_is_refused(self) -> None:
        with pytest.raises(ValueError, match="version"):
            Inventory.model_validate(an_inventory(version=2))

    @pytest.mark.parametrize(
        "where",
        ["inventory", "environment", "service", "network", "volume", "stack", "port"],
    )
    def test_an_unknown_field_is_refused_wherever_it_is(self, where: str) -> None:
        body: dict[str, Any] = an_inventory()
        environment = body["environments"][0]
        target = {
            "inventory": body,
            "environment": environment,
            "service": environment["services"][0],
            "network": environment["networks"][0],
            "volume": environment["volumes"][0],
            "stack": environment["stacks"][0],
            "port": environment["services"][0]["ports"][0],
        }[where]
        target["Env"] = ["PASSWORD=x"]

        with pytest.raises(ValueError, match="Env"):
            Inventory.model_validate(body)

    def test_a_status_outside_the_contract_is_refused(self) -> None:
        with pytest.raises(ValueError, match="status"):
            Inventory.model_validate(an_inventory(environments=[an_environment(status="maybe")]))


class TestTheClient:
    def test_it_gets_the_one_route_with_the_bearer_token(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=an_inventory())

        client = InventoryClient(
            httpx.Client(
                transport=httpx.MockTransport(handler),
                base_url="https://inventaire.test",
                headers={"Authorization": f"Bearer {THE_TOKEN}"},
            )
        )

        inventory = client.fetch()

        (request,) = seen
        assert request.method == "GET" and request.url.path == "/v1/inventory"
        assert request.headers["Authorization"] == f"Bearer {THE_TOKEN}"
        assert inventory.environments[0].id == 7

    @pytest.mark.parametrize("status", [401, 403])
    def test_a_refused_token_is_a_clear_error_that_never_names_the_token(self, status: int) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(status, text=f"no: {request.headers['Authorization']}")

        client = InventoryClient(
            httpx.Client(
                transport=httpx.MockTransport(handler),
                base_url="https://inventaire.test",
                headers={"Authorization": f"Bearer {THE_TOKEN}"},
            )
        )

        with pytest.raises(InventoryRefusedError) as raised:
            client.fetch()

        assert str(status) in str(raised.value)
        assert "PIPELINES_INVENTORY_TOKEN" in str(raised.value)
        assert THE_TOKEN not in str(raised.value)

    @pytest.mark.parametrize("status", [404, 500, 502, 503])
    def test_a_facade_that_does_not_answer_is_unavailable(self, status: int) -> None:
        with pytest.raises(InventoryUnavailableError, match=str(status)):
            _answering(status, {"error": "portainer"}).fetch()

    def test_a_body_that_is_not_json_is_invalid(self) -> None:
        client = _client(lambda request: httpx.Response(200, text="<html>"))

        with pytest.raises(InventoryInvalidError):
            client.fetch()

    def test_a_body_outside_the_contract_is_invalid(self) -> None:
        with pytest.raises(InventoryInvalidError, match="version"):
            _answering(200, an_inventory(version=2)).fetch()

    def test_a_redirect_is_not_followed(self) -> None:
        """The token goes to the facade only, never to wherever a 3xx points."""
        client = _client(
            lambda request: httpx.Response(302, headers={"Location": "https://elsewhere.test/"})
        )

        with pytest.raises(InventoryUnavailableError, match="302"):
            client.fetch()


class TestTheFactory:
    def test_it_needs_the_token(self) -> None:
        settings = Settings(ea_client_secret="ea-secret")  # type: ignore[arg-type]

        with pytest.raises(ValueError, match="PIPELINES_INVENTORY_TOKEN"):
            inventory_client(settings)

    def test_it_carries_the_url_the_token_and_no_proxy_of_the_environment(self) -> None:
        settings = Settings(
            ea_client_secret="ea-secret",  # type: ignore[arg-type]
            inventory_token=THE_TOKEN,  # type: ignore[arg-type]
            inventory_url="https://inventaire.example.test/",
        )

        client = inventory_client(settings)
        try:
            assert str(client.http.base_url) == "https://inventaire.example.test"
            assert client.http.headers["Authorization"] == f"Bearer {THE_TOKEN}"
            assert client.http.follow_redirects is False
            assert client.http.trust_env is False
        finally:
            client.close()

    @pytest.mark.parametrize(
        "url", ["http://inventaire.example.test", "inventaire.example.test", "ftp://x.test"]
    )
    def test_a_url_that_is_not_https_is_refused_before_the_token_is_sent(self, url: str) -> None:
        settings = Settings(
            ea_client_secret="ea-secret",  # type: ignore[arg-type]
            inventory_token=THE_TOKEN,  # type: ignore[arg-type]
            inventory_url=url,
        )

        with pytest.raises(ValueError, match="https") as refused:
            inventory_client(settings)

        assert THE_TOKEN not in str(refused.value)

    def test_the_token_is_not_in_the_repr_of_the_settings(self) -> None:
        settings = Settings(
            ea_client_secret="ea-secret",  # type: ignore[arg-type]
            inventory_token=THE_TOKEN,  # type: ignore[arg-type]
        )

        assert THE_TOKEN not in repr(settings) + json.dumps(settings.model_dump(mode="json"))
