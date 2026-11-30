"""`decouvrir-homelab`: make the Technology layer of EA say what the homelab runs (docs/adr/0092).

Every night, read the Infra's inventory (what Portainer runs, sanitised by its facade), read back
what earlier runs wrote (`source=discovery`), plan (`discovery_plan.plan`, pure), and carry the
plan out through the EA REST API — never `/mcp`, never a repository (docs/adr/0028):

* **Create what is new, file it, link it.** A created element is filed under
  `Homelab / Découvert / <environment>` (images one level up), the package made if missing. The
  relationship of each link is the first of its preferences that `GET /metamodel/relationships`
  permits for the two types — asked, never restated.
* **Write only what changed.** A few keys of one element, read, merged and written back whole
  (`EaClient.patch_properties`); nothing at all when nothing changed. A second run over the same
  inventory writes nothing.
* **Never delete.** What disappeared is marked, then retired with `valid_until` — `EaClient` has
  no method that could do more.
* **A refusal is a line, not a failure.** An approved element (403), a frozen package
  (409 `package_frozen`), a name a person already gave to another element (409 `duplicate`: never
  adopted) — each is a row of the table artifact, and the run goes on. An inventory that cannot
  be read fails the run before anything is written; an API failing midway fails it too, but the
  rows already written stay in the artifact and what was created is filed first.
* **What the deployment names is left out** (`PIPELINES_DISCOVERY_IGNORE`): never created nor
  linked, one `notice:ignored` row per rule counting what it left out; what was already in EA
  drifts like anything that vanished.
* **`dry_run`, true by default**, reads everything, writes nothing, and lists in the artifact
  what a real run would do. The scheduled deployment takes it from `PIPELINES_DISCOVERY_DRY_RUN`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from prefect import flow, get_run_logger, task
from prefect.artifacts import create_table_artifact
from prefect.cache_policies import NONE

from pipelines.discovery_ignore import IgnoreRule, parse_ignore
from pipelines.discovery_plan import (
    KEY,
    SOURCE,
    Desired,
    DriftPolicy,
    Known,
    Link,
    Plan,
    Update,
    plan,
)
from pipelines.ea import EaClient, EaRefused, ea_client
from pipelines.inventory import Inventory, inventory_client
from pipelines.settings import Settings

ARTIFACT = "decouvrir-homelab"
_RETRY_DELAYS: list[float] = [2, 10]
_TIMEZONE = ZoneInfo("America/Toronto")

_run: ContextVar[EaClient] = ContextVar("decouvrir_homelab_run")

Row = dict[str, str]


# --- The seams tests replace ---------------------------------------------------------------


def _settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # the secrets come from the environment


def ea() -> EaClient:
    return ea_client(_settings())


def read_inventory_now() -> Inventory:
    with closing(inventory_client(_settings())) as client:
        return client.fetch()


def policy() -> DriftPolicy:
    settings = _settings()
    return DriftPolicy(settings.drift_grace_days, settings.drift_max_ratio)


def ignored() -> tuple[IgnoreRule, ...]:
    """What the deployment leaves out (`PIPELINES_DISCOVERY_IGNORE`), already read at start."""
    return parse_ignore(_settings().discovery_ignore)


def today() -> date:
    """The house's day: a run at 04:00 in Montréal is that day, whatever UTC says."""
    return datetime.now(_TIMEZONE).date()


# --- One task per step, retried for the network between the worker and EA -----------------


@task(retries=2, retry_delay_seconds=_RETRY_DELAYS, cache_policy=NONE)
def read_inventory() -> Inventory:
    return read_inventory_now()


@task(retries=2, retry_delay_seconds=_RETRY_DELAYS, cache_policy=NONE)
def read_known() -> list[Known]:
    return [
        Known(
            str(found.id),
            found.element_type,
            found.name,
            found.properties,
            None if found.package_id is None else str(found.package_id),
        )
        for found in _run.get().search_by_property("source", SOURCE)
    ]


@task(retries=2, retry_delay_seconds=_RETRY_DELAYS, cache_policy=NONE)
def create_one(desired: Desired) -> tuple[str, str | None]:
    """`(outcome, id)`. A 409 after a retry may be this very element: it is looked up by key."""
    client = _run.get()
    try:
        return "created", str(
            client.create_element(
                desired.element_type, desired.name, desired.description, desired.properties
            )
        )
    except EaRefused as refusal:
        if refusal.status == 409:
            mine = client.search_by_property(KEY, desired.key)
            if mine:
                return "created", str(mine[0].id)
        return refusal.code, None


@task(retries=2, retry_delay_seconds=_RETRY_DELAYS, cache_policy=NONE)
def update_one(update: Update) -> str:
    try:
        written = _run.get().patch_properties(update.element_id, update.set, update.remove)
    except EaRefused as refusal:
        return refusal.code
    return "updated" if written else "unchanged"


@task(retries=2, retry_delay_seconds=_RETRY_DELAYS, cache_policy=NONE)
def file_in(path: tuple[str, ...], element_ids: list[str]) -> str:
    client = _run.get()
    try:
        package = client.ensure_package(path)
        client.move_elements(element_ids, package)
    except EaRefused as refusal:
        return refusal.code
    return "filed"


@task(retries=2, retry_delay_seconds=_RETRY_DELAYS, cache_policy=NONE)
def permitted(source_type: str, target_type: str) -> tuple[str, ...] | str:
    """The relationships the metamodel permits for the pair, or the code of its refusal."""
    try:
        return _run.get().permitted_relationships(source_type, target_type)
    except EaRefused as refusal:
        return refusal.code


@task(retries=2, retry_delay_seconds=_RETRY_DELAYS, cache_policy=NONE)
def link_one(relationship_type: str, source_id: str, target_id: str, dry_run: bool) -> str:
    client = _run.get()
    try:
        if dry_run:
            exists = client.has_relationship(relationship_type, UUID(source_id), UUID(target_id))
            return "existing" if exists else "planned"
        return client.ensure_relationship(relationship_type, UUID(source_id), UUID(target_id))
    except EaRefused as refusal:
        return refusal.code


# --- The flow ------------------------------------------------------------------------------


@flow(name="decouvrir-homelab")
def decouvrir_homelab(dry_run: bool = True) -> None:
    """Converge the Technology layer of EA onto the inventory; `dry_run` writes nothing."""
    logger = get_run_logger()
    rows: list[Row] = []
    try:
        found = read_inventory()
        with closing(ea()) as client, _running(client):
            known = read_known()
            done = plan(found, known, today(), policy(), ignored())
            _carry_out(done, known, dry_run, rows)
    finally:
        # `rows` is filled in place: a run that fails halfway still lists what it did.
        logger.info(
            "decouvrir-homelab: %d row(s), %d write(s)%s",
            len(rows),
            written(rows),
            " (dry run: nothing written)" if dry_run else "",
        )
        create_table_artifact(
            rows,
            key=ARTIFACT,
            description=(
                "Découverte du homelab — passage à blanc, rien n'est écrit"
                if dry_run
                else "Découverte du homelab"
            ),
        )


_WRITTEN = frozenset({"created", "updated", "filed"})


def written(rows: list[Row]) -> int:
    """How many rows of the artifact are a write that happened (a link created counts)."""
    return sum(row["outcome"] in _WRITTEN for row in rows)


@contextmanager
def _running(client: EaClient) -> Iterator[None]:
    token = _run.set(client)
    try:
        yield
    finally:
        _run.reset(token)


def _carry_out(done: Plan, known: list[Known], dry_run: bool, rows: list[Row]) -> None:
    """Carry `done` out, appending to `rows` as it goes — never building a list it returns."""
    rows += [
        _row(f"notice:{notice.kind}", notice.scope, "", notice.detail) for notice in done.notices
    ]
    ids: dict[str, str] = {k.properties[KEY]: k.id for k in known if KEY in k.properties}
    # Whatever is at the root is filed: what an earlier night created and could not file (the
    # API restarting, the worker killed, an answer lost) converges here. What a person moved
    # has a package and is not touched.
    to_file: dict[tuple[str, ...], list[str]] = {}
    for filing in done.files:
        to_file.setdefault(filing.package, []).append(filing.element_id)

    pending: BaseException | None = None
    try:
        for create in done.creates:
            desired = create.desired
            if dry_run:
                rows.append(_row("create", desired.name, desired.key, "planned"))
                to_file.setdefault(desired.package, [])
                continue
            outcome, element_id = create_one(desired)
            rows.append(_row("create", desired.name, desired.key, outcome))
            if element_id is not None:
                ids[desired.key] = element_id
                to_file.setdefault(desired.package, []).append(element_id)
    except BaseException as error:  # filed below first, then raised again
        pending = error
    failures = _file_all(to_file, dry_run, rows)
    if pending is not None:
        raise pending

    for update in done.updates:
        what = "+".join(update.reasons)
        outcome = "planned" if dry_run else update_one(update)
        if outcome != "unchanged":
            rows.append(_row(f"update:{what}", update.name, update.key, outcome))

    names = {c.desired.key: c.desired.name for c in done.creates}
    names.update({k.properties[KEY]: k.name for k in known if KEY in k.properties})
    choices: dict[tuple[str, str], tuple[str, ...] | str] = {}
    for link in done.links:
        rows += _link(link, ids, names, choices, dry_run)
    if failures:  # neither an update nor a link needs a package: the run fails after them
        raise failures[0]


def _file_all(
    to_file: Mapping[tuple[str, ...], list[str]], dry_run: bool, rows: list[Row]
) -> list[Exception]:
    """File each package's elements; one that fails is a row, and the others are still filed."""
    failures: list[Exception] = []
    for path, element_ids in sorted(to_file.items()):
        if dry_run:
            outcome = "planned"
        else:
            try:
                outcome = file_in(path, element_ids)
            except Exception as error:  # the next night files it: it is still at the root
                failures.append(error)
                outcome = "error"
        rows.append(_row("file", " / ".join(path), "", outcome))
    return failures


def _link(
    link: Link,
    ids: Mapping[str, str],
    names: Mapping[str, str],
    choices: dict[tuple[str, str], tuple[str, ...] | str],
    dry_run: bool,
) -> list[Row]:
    pair = (link.source_type, link.target_type)
    if pair not in choices:
        choices[pair] = permitted(*pair)
    source_name = names.get(link.source_key, link.source_key)
    label = f"{source_name} -> {names.get(link.target_key, link.target_key)}"
    answer = choices[pair]
    if isinstance(answer, str):
        return [_row("link", label, link.source_key, answer)]
    chosen = next((r for r in link.preferences if r in answer), None)
    if chosen is None:
        return [_row("link", label, link.source_key, "no_permitted_relationship")]
    source_id, target_id = ids.get(link.source_key), ids.get(link.target_key)
    if source_id is None or target_id is None:
        # An end not created yet (dry run) is planned; one whose create was refused already
        # has its row, so the link says nothing more.
        return [_row(f"link:{chosen}", label, link.source_key, "planned")] if dry_run else []
    outcome = link_one(chosen, source_id, target_id, dry_run)
    return (
        [] if outcome == "existing" else [_row(f"link:{chosen}", label, link.source_key, outcome)]
    )


def _row(action: str, element: str, key: str, outcome: str) -> Row:
    return {"action": action, "element": element, "key": key, "outcome": outcome}
