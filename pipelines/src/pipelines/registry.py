"""Which flows this worker serves, how, and with what (docs/adr/0090).

One entry per flow: the flow, the name of its deployment, its schedule, the
settings it cannot run without and the parameters a scheduled run gets.
`PIPELINES_FLOWS` picks among them; adding a flow to the worker is adding an
entry here, and to the list a deployment serves.

The start is where a mistake is cheapest: a name that is not here, or a served
flow missing one of its settings, stops `python -m pipelines` with every
problem named — not the first scheduled run, hours later, in a log.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from prefect import Flow
from prefect.deployments.runner import RunnerDeployment
from prefect.schedules import Cron

from pipelines.catalogue import alimenter_catalogue
from pipelines.homelab import decouvrir_homelab
from pipelines.references import rafraichir_references
from pipelines.settings import ENV_PREFIX, MissingSettingError, Settings

#: Every schedule is read in the house's time, daylight saving included.
TIMEZONE = "America/Toronto"


class UnknownFlowError(ValueError):
    """`PIPELINES_FLOWS` names a flow the registry does not hold."""


@dataclass(frozen=True)
class Served:
    """How one flow is served: deployment, cron (None: by hand only), needs, parameters.

    `parameters` is read off the settings when the worker starts: what a scheduled run does
    may then change with a variable of the stack, not with a commit (`dry_run`, docs/adr/0092).
    """

    flow: Flow[Any, Any]
    deployment: str
    cron: str | None = None
    requires: tuple[str, ...] = ()
    parameters: Callable[[Settings], Mapping[str, object]] = lambda settings: {}


REGISTRY: dict[str, Served] = {
    served.flow.name: served
    for served in (
        # Off in production for now: the Infra's LiteLLM has no `smart`/`fast` aliases.
        Served(
            alimenter_catalogue,
            "manuel",
            requires=("litellm_api_key", "s3_access_key", "s3_secret_key"),
        ),
        Served(rafraichir_references, "quotidien", cron="0 5 * * *"),
        # Before the references, after nothing: the inventory is the Infra's (docs/adr/0092).
        Served(
            decouvrir_homelab,
            "quotidien",
            cron="0 4 * * *",
            requires=("inventory_token",),
            parameters=lambda settings: {"dry_run": settings.discovery_dry_run},
        ),
    )
}


def deployments(settings: Settings) -> list[RunnerDeployment]:
    """The deployments of `settings.flows`, in that order, each one run at a time."""
    names = list(dict.fromkeys(settings.flows))
    unknown = [name for name in names if name not in REGISTRY]
    if unknown:
        msg = (
            f"{ENV_PREFIX}FLOWS names {', '.join(unknown)}, "
            f"not among the flows of this worker: {', '.join(sorted(REGISTRY))}"
        )
        raise UnknownFlowError(msg)
    missing = [
        f"{name} needs {ENV_PREFIX}{setting.upper()}"
        for name in names
        for setting in REGISTRY[name].requires
        if getattr(settings, setting) is None
    ]
    if missing:
        raise MissingSettingError("; ".join(missing))
    return [_deployment(REGISTRY[name], settings) for name in names]


def _deployment(served: Served, settings: Settings) -> RunnerDeployment:
    schedules = [Cron(served.cron, timezone=TIMEZONE)] if served.cron else None
    deployment: RunnerDeployment = served.flow.to_deployment(  # type: ignore[assignment]  # sync context: not a coroutine
        name=served.deployment,
        schedules=schedules,
        concurrency_limit=1,
        parameters=dict(served.parameters(settings)),
    )
    return deployment
