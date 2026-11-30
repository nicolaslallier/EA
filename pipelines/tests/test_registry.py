"""The registry serves exactly `PIPELINES_FLOWS`, each flow with what it needs (docs/adr/0090)."""

from __future__ import annotations

import pytest
from prefect.schedules import Cron

from pipelines.catalogue import alimenter_catalogue
from pipelines.homelab import decouvrir_homelab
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


def test_the_registry_holds_the_three_flows_of_this_repository() -> None:
    assert REGISTRY["rafraichir-references"].flow is rafraichir_references
    assert REGISTRY["alimenter-catalogue"].flow is alimenter_catalogue
    assert REGISTRY["decouvrir-homelab"].flow is decouvrir_homelab


def test_it_serves_exactly_the_flows_it_is_told() -> None:
    served = deployments(_settings("rafraichir-references"))

    assert [d.flow_name for d in served] == ["rafraichir-references"]


def test_it_serves_them_in_the_order_given() -> None:
    served = deployments(_settings("rafraichir-references,alimenter-catalogue", **LLM_AND_S3))

    assert [d.flow_name for d in served] == ["rafraichir-references", "alimenter-catalogue"]


def test_an_unknown_flow_stops_the_start_and_lists_the_known_ones() -> None:
    with pytest.raises(UnknownFlowError, match="importer-depots") as refused:
        deployments(_settings("rafraichir-references,importer-depots"))

    assert "alimenter-catalogue" in str(refused.value)
    assert "decouvrir-homelab" in str(refused.value)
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
    settings = _settings("rafraichir-references")
    for name, served in REGISTRY.items():
        parameters = served.parameters(settings)
        assert served.flow.parameters.properties.keys() >= parameters.keys(), name


def test_the_homelab_is_discovered_every_night_before_the_references_are_refreshed() -> None:
    (deployment,) = deployments(_settings("decouvrir-homelab", inventory_token="t"))

    assert deployment.name == "quotidien"
    (schedule,) = deployment.schedules
    assert schedule.schedule.cron == "0 4 * * *"  # type: ignore[union-attr]
    assert schedule.schedule.timezone == "America/Toronto"  # type: ignore[union-attr]


def test_the_discovery_needs_its_inventory_token() -> None:
    with pytest.raises(MissingSettingError, match="PIPELINES_INVENTORY_TOKEN"):
        deployments(_settings("rafraichir-references,decouvrir-homelab"))


def test_a_scheduled_discovery_is_a_dry_run_until_the_setting_says_otherwise() -> None:
    """Read the artifact of a dry run in production first, then switch, without a commit."""
    (dry,) = deployments(_settings("decouvrir-homelab", inventory_token="t"))
    (real,) = deployments(
        Settings(
            flows="decouvrir-homelab",  # type: ignore[arg-type]
            ea_client_secret="ea-secret",  # type: ignore[arg-type]
            inventory_token="t",  # type: ignore[arg-type]
            discovery_dry_run=False,
        )
    )

    assert dry.parameters == {"dry_run": True}
    assert real.parameters == {"dry_run": False}


def test_a_manual_discovery_is_a_dry_run_unless_told_otherwise() -> None:
    assert decouvrir_homelab.parameters.properties["dry_run"]["default"] is True
