"""The registry serves exactly `PIPELINES_FLOWS`, each flow with what it needs (docs/adr/0090)."""

from __future__ import annotations

import pytest
from prefect.schedules import Cron

from pipelines.catalogue import alimenter_catalogue
from pipelines.references import rafraichir_references
from pipelines.registry import (
    REGISTRY,
    TIMEZONE,
    UnknownFlowError,
    deployments,
)
from pipelines.settings import MissingSettingError, Settings

LLM_AND_S3 = {
    "litellm_api_key": "litellm-key",
    "s3_access_key": "s3-access",
    "s3_secret_key": "s3-secret",
}


def _settings(flows: str, **secrets: str) -> Settings:
    return Settings(flows=flows, ea_client_secret="ea-secret", **secrets)  # type: ignore[arg-type]


def test_every_entry_is_registered_under_its_flow_name() -> None:
    """A flow is found by the name Prefect shows: `PIPELINES_FLOWS` cannot name it otherwise."""
    for name, served in REGISTRY.items():
        assert served.flow.name == name


def test_the_registry_holds_the_two_flows_of_this_repository() -> None:
    assert REGISTRY["rafraichir-references"].flow is rafraichir_references
    assert REGISTRY["alimenter-catalogue"].flow is alimenter_catalogue


def test_it_serves_exactly_the_flows_it_is_told() -> None:
    served = deployments(_settings("rafraichir-references"))

    assert [d.flow_name for d in served] == ["rafraichir-references"]


def test_it_serves_them_in_the_order_given() -> None:
    served = deployments(_settings("rafraichir-references,alimenter-catalogue", **LLM_AND_S3))

    assert [d.flow_name for d in served] == ["rafraichir-references", "alimenter-catalogue"]


def test_an_unknown_flow_stops_the_start_and_lists_the_known_ones() -> None:
    with pytest.raises(UnknownFlowError, match="decouvrir-homelab") as refused:
        deployments(_settings("rafraichir-references,decouvrir-homelab"))

    assert "alimenter-catalogue" in str(refused.value)
    assert "rafraichir-references" in str(refused.value)


def test_a_flow_without_its_settings_stops_the_start_naming_every_variable() -> None:
    """`alimenter-catalogue` needs LiteLLM and MinIO; production serves neither."""
    with pytest.raises(MissingSettingError) as refused:
        deployments(_settings("rafraichir-references,alimenter-catalogue"))

    message = str(refused.value)
    assert "alimenter-catalogue" in message
    for variable in (
        "PIPELINES_LITELLM_API_KEY",
        "PIPELINES_S3_ACCESS_KEY",
        "PIPELINES_S3_SECRET_KEY",
    ):
        assert variable in message


def test_a_flow_served_twice_is_served_once() -> None:
    served = deployments(_settings("rafraichir-references,rafraichir-references"))

    assert len(served) == 1


def test_every_deployment_runs_one_at_a_time() -> None:
    served = deployments(_settings("rafraichir-references,alimenter-catalogue", **LLM_AND_S3))

    for deployment in served:
        assert deployment.concurrency_limit == 1, deployment.name


def test_references_are_refreshed_every_morning_in_montreal_time() -> None:
    (deployment,) = deployments(_settings("rafraichir-references"))

    assert deployment.name == "quotidien"
    (schedule,) = deployment.schedules
    assert schedule.schedule.cron == "0 5 * * *"  # type: ignore[union-attr]
    assert schedule.schedule.timezone == "America/Toronto"  # type: ignore[union-attr]
    assert schedule.active is True


def test_the_catalogue_feed_stays_manual() -> None:
    (deployment,) = deployments(_settings("alimenter-catalogue", **LLM_AND_S3))

    assert deployment.name == "manuel"
    assert not deployment.schedules


def test_every_scheduled_entry_is_a_valid_cron_in_the_one_timezone() -> None:
    assert TIMEZONE == "America/Toronto"
    for name, served in REGISTRY.items():
        if served.cron is not None:
            Cron(served.cron, timezone=TIMEZONE)  # raises on a malformed expression
            assert served.deployment != "manuel", name
        else:
            assert served.deployment == "manuel", name


def test_an_entry_hands_its_parameters_to_the_deployment() -> None:
    """A scheduled run is not a manual one: a flow with `dry_run` gets it from here."""
    for name, served in REGISTRY.items():
        assert served.flow.parameters.properties.keys() >= served.parameters.keys(), name
