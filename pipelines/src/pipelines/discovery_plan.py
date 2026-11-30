"""What the homelab inventory asks of the catalogue — pure, the day handed in (docs/adr/0092).

`plan(inventory, known, today, policy)` compares what Portainer runs (through the Infra's facade)
with the elements an earlier run of `decouvrir-homelab` left in EA, and answers with actions:
create, update a few properties, link. No clock, no socket, no EA: the flow reads those and
hands them in, so every rule below is tested without a server.

**Identity is `discovery_key`, never the name.** A person may rename a discovered element; the
next run still finds it. An element written by hand that bears the name the flow would give is
*not* adopted: the create is refused by the API and the flow says so.

**Only the flow's own keys are compared and written** (`OWNED`, per kind), never a key a person
wrote beside them: the flow reads, merges and writes the whole map back (`EaClient`), and a key
that is not its own is never in what it changes.

**The ArchiMate map** (`plan-vague4.md` § 1.5): a Portainer environment is a `node`, a stack a
`grouping`, a compose service `system_software`, an image an `artifact` (one per repository,
whatever the host), a network a `communication_network` carrying `cidr` and `vrf` (never a
container's address), a named volume an `artifact`. Only what a service uses is modelled — no
node without a service, no stack, network or volume no service is on — so nothing planned is an
orphan. Which relationship links two of them is not decided here: each link carries an order of
preference, and the flow takes the first the metamodel permits — `association` last.

**Drift in two steps, never on a doubt.** Absent from a reachable environment: marked
`discovery_missing_since`. Still absent `grace_days` later: retired — `valid_until` is the day it
went missing, `discovery_retired_on` today. Back: the marks go, and `valid_until` only if this flow
set it. An environment that is unreachable, or no longer in the inventory, changes nothing of its
own; above `max_ratio` of a scope missing at once, nothing is marked and a notice says so.

**What the deployment leaves out is never planned** (`PIPELINES_DISCOVERY_IGNORE`,
`pipelines.discovery_ignore`): a network, a volume or a service whose name a rule matches, and a
service whose image repository one does — whole. A service left out uses nothing, so a network or
a volume only such services were on is not created either. What was already in EA and is now left
out drifts like anything that vanished: marked, then retired, never deleted. A notice per rule
counts what it left out.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

from pipelines.discovery_ignore import IgnoreRule, Target
from pipelines.inventory import Environment, Inventory, Service

SOURCE: Final = "discovery"
PACKAGE_ROOT: Final = ("Homelab", "Découvert")
#: An image belongs to no single host: it is filed one level up, beside the environments.
IMAGES_PACKAGE: Final = PACKAGE_ROOT
#: `ElementCreate.name` (`api/schemas.py`): at most 200 characters.
MAX_NAME: Final = 200

KEY: Final = "discovery_key"
KIND: Final = "discovery_kind"
ENVIRONMENT: Final = "discovery_environment"
MISSING_SINCE: Final = "discovery_missing_since"
RETIRED_ON: Final = "discovery_retired_on"
VALID_UNTIL: Final = "valid_until"

_BASE: Final = ("source", KEY, KIND, ENVIRONMENT)
_IMAGE: Final = ("image_repository", "image_tag", "image_digest", "source_repository")
#: The keys this flow owns, per kind — compared, written and removed by it, and only these.
OWNED: Final[Mapping[str, tuple[str, ...]]] = {
    "environment": _BASE,
    "stack": (*_BASE, "source_repository"),
    "service": (*_BASE, *_IMAGE),
    "image": ("source", KEY, KIND, "image_repository", "source_repository"),
    "network": (*_BASE, "cidr", "vrf"),
    "volume": _BASE,
}

Kind = Literal["environment", "stack", "service", "image", "network", "volume"]
Reason = Literal["changed", "missing", "retired", "returned"]

ELEMENT_TYPE: Final[Mapping[str, str]] = {
    "environment": "node",
    "stack": "grouping",
    "service": "system_software",
    "image": "artifact",
    "network": "communication_network",
    "volume": "artifact",
}
_ENV_KEY = re.compile(r"^portainer:env:(\d+)(?::|$)")
#: Docker names an anonymous volume with 64 hexadecimal digits: noise, not architecture.
_ANONYMOUS = re.compile(r"^[0-9a-f]{64}$")

#: Strongest first; `association` closes every list, the one ArchiMate always permits.
COMPOSES: Final = ("composition", "aggregation", "assignment", "association")
GROUPS: Final = ("aggregation", "composition", "association")
REALIZES: Final = ("realization", "association")
USES: Final = ("association",)


@dataclass(frozen=True)
class DriftPolicy:
    grace_days: int
    max_ratio: float


@dataclass(frozen=True)
class Known:
    """An element of the catalogue, as the flow reads it back."""

    id: str
    element_type: str
    name: str
    properties: Mapping[str, str]
    #: None: at the root — never filed, whatever stopped the night that created it.
    package_id: str | None = None


@dataclass(frozen=True)
class Desired:
    """An element the inventory says should exist."""

    key: str
    kind: Kind
    element_type: str
    name: str
    description: str
    properties: Mapping[str, str]
    package: tuple[str, ...]


@dataclass(frozen=True)
class Create:
    desired: Desired


@dataclass(frozen=True)
class Update:
    """A few keys of one element: set these, remove those — one write, whatever the reasons."""

    element_id: str
    key: str
    name: str
    set: Mapping[str, str]
    remove: tuple[str, ...]
    reasons: tuple[Reason, ...]


@dataclass(frozen=True)
class File:
    """An element of this flow at the root, to be filed where it belongs."""

    element_id: str
    key: str
    name: str
    package: tuple[str, ...]


@dataclass(frozen=True)
class Link:
    source_key: str
    target_key: str
    source_type: str
    target_type: str
    preferences: tuple[str, ...]


@dataclass(frozen=True)
class Notice:
    """Something the run decided not to do, and why: an environment, or `images`."""

    scope: str
    kind: Literal["unreachable", "absent", "drift_suspended", "ignored"]
    detail: str


@dataclass(frozen=True)
class Plan:
    creates: tuple[Create, ...]
    updates: tuple[Update, ...]
    links: tuple[Link, ...]
    notices: tuple[Notice, ...]
    files: tuple[File, ...] = ()


def environment_package(name: str) -> tuple[str, ...]:
    return (*PACKAGE_ROOT, name)


def plan(
    inventory: Inventory,
    known: Sequence[Known],
    today: date,
    policy: DriftPolicy,
    ignore: Sequence[IgnoreRule] = (),
) -> Plan:
    """The actions that make the catalogue say what the inventory says, less what is ignored."""
    ignored: dict[IgnoreRule, int] = dict.fromkeys(ignore, 0)
    desired, links = _desired(inventory, ignored)
    by_key = _known_by_key(known)
    creates = tuple(Create(d) for key, d in sorted(desired.items()) if key not in by_key)

    reachable = {e.id for e in inventory.environments if e.status == "ok"}
    listed = {e.id: e.name for e in inventory.environments}
    notices: list[Notice] = [
        Notice(e.name, "unreachable", "Portainer did not reach this environment: nothing changed")
        for e in sorted(inventory.environments, key=lambda e: e.id)
        if e.status != "ok"
    ]
    notices += [
        Notice(str(rule), "ignored", f"{count} object(s) of the inventory ignored")
        for rule, count in ignored.items()
    ]
    scopes: dict[str, list[Known]] = {}
    for key, element in by_key.items():
        scope = _scope_of(key)
        if scope is not None:
            scopes.setdefault(scope, []).append(element)

    updates: list[Update] = []
    for scope in sorted(scopes):
        members = scopes[scope]
        if scope == "images":
            # An image may run on any host: one in doubt — unreachable, or known to EA and
            # gone from the answer altogether — and no image is marked.
            vanished = any(other != "images" and int(other) not in listed for other in scopes)
            certain = (
                bool(inventory.environments) and len(reachable) == len(listed) and not vanished
            )
            label = "images"
            if vanished and any(
                m.properties[KEY] not in desired and RETIRED_ON not in m.properties for m in members
            ):
                notices.append(
                    Notice(
                        label,
                        "drift_suspended",
                        "an environment known to EA is gone from the inventory: no image marked",
                    )
                )
        else:
            env_id = int(scope)
            if env_id not in listed:
                name = members[0].properties.get(ENVIRONMENT, scope)
                notices.append(
                    Notice(name, "absent", "no longer in the inventory: nothing changed")
                )
                continue
            if env_id not in reachable:
                continue
            certain, label = True, listed[env_id]
        missing = [
            m
            for m in members
            if m.properties[KEY] not in desired and RETIRED_ON not in m.properties
        ]
        active = [m for m in members if RETIRED_ON not in m.properties]
        drift = certain
        if certain and missing and len(missing) / len(active) > policy.max_ratio:
            drift = False
            notices.append(
                Notice(
                    label,
                    "drift_suspended",
                    f"{len(missing)} of {len(active)} known objects missing at once, over "
                    f"{policy.max_ratio:g}: none marked",
                )
            )
        for member in sorted(members, key=lambda m: m.properties[KEY]):
            update = _update(member, desired.get(member.properties[KEY]), today, policy, drift)
            if update is not None:
                updates.append(update)

    present = set(desired)
    files = tuple(
        File(element.id, key, element.name, package)
        for key, element in sorted(by_key.items())
        if element.package_id is None and (package := _package_of(element)) is not None
    )
    return Plan(
        creates=creates,
        updates=tuple(updates),
        links=tuple(
            sorted(
                {link for link in links if {link.source_key, link.target_key} <= present},
                key=lambda link: (link.source_key, link.target_key),
            )
        ),
        notices=tuple(notices),
        files=files,
    )


def _package_of(element: Known) -> tuple[str, ...] | None:
    """Where an element of this flow belongs: its environment's package, or the images'."""
    if element.properties.get(KIND) == "image":
        return IMAGES_PACKAGE
    environment = element.properties.get(ENVIRONMENT)
    return environment_package(environment) if environment else None


def _known_by_key(known: Iterable[Known]) -> dict[str, Known]:
    """Elements of this flow by their key; the first one wins if a key was ever written twice."""
    found: dict[str, Known] = {}
    for element in known:
        key = element.properties.get(KEY)
        if key and _scope_of(key) is not None and key not in found:
            found[key] = element
    return found


def _scope_of(key: str) -> str | None:
    """`images`, an environment id, or None for a key this flow did not write."""
    if key.startswith("image:"):
        return "images"
    match = _ENV_KEY.match(key)
    return match.group(1) if match else None


def _update(
    element: Known, wanted: Desired | None, today: date, policy: DriftPolicy, drift: bool
) -> Update | None:
    current = element.properties
    to_set: dict[str, str] = {}
    to_remove: list[str] = []
    reasons: list[Reason] = []
    if wanted is not None:
        for key in OWNED[wanted.kind]:
            value = wanted.properties.get(key)
            if value is None and key in current:
                to_remove.append(key)
            elif value is not None and current.get(key) != value:
                to_set[key] = value
        if to_set or to_remove:
            reasons.append("changed")
        if RETIRED_ON in current:
            to_remove += [MISSING_SINCE, RETIRED_ON]
            if VALID_UNTIL in current:
                to_remove.append(VALID_UNTIL)
            reasons.append("returned")
        elif MISSING_SINCE in current:
            to_remove.append(MISSING_SINCE)
            reasons.append("returned")
    elif drift and RETIRED_ON not in current:
        since = _day(current.get(MISSING_SINCE))
        if since is None:
            to_set[MISSING_SINCE] = today.isoformat()
            reasons.append("missing")
        elif (today - since).days >= policy.grace_days and VALID_UNTIL not in current:
            # A `valid_until` a person wrote is theirs: the flow neither overwrites it nor,
            # having never set it, will ever take it away.
            to_set[VALID_UNTIL] = since.isoformat()
            to_set[RETIRED_ON] = today.isoformat()
            reasons.append("retired")
    if not reasons:
        return None
    return Update(
        element_id=element.id,
        key=current[KEY],
        name=element.name,
        set=to_set,
        remove=tuple(to_remove),
        reasons=tuple(reasons),
    )


def _day(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


# --- What the inventory says should exist -------------------------------------------------


def _desired(
    inventory: Inventory, ignored: dict[IgnoreRule, int]
) -> tuple[dict[str, Desired], set[Link]]:
    desired: dict[str, Desired] = {}
    links: set[Link] = set()
    for environment in sorted(inventory.environments, key=lambda e: e.id):
        if environment.status == "ok":
            _environment(environment, desired, links, ignored)
    return desired, links


def _first_rule(
    ignored: Mapping[IgnoreRule, int], *candidates: tuple[Target, str | None]
) -> IgnoreRule | None:
    """The first rule, in the order written, that matches one of the candidate names."""
    for rule in ignored:
        if any(name is not None and rule.matches(t, name) for t, name in candidates):
            return rule
    return None


def _environment(
    environment: Environment,
    desired: dict[str, Desired],
    links: set[Link],
    ignored: dict[IgnoreRule, int],
) -> None:
    name = environment.name
    root = f"portainer:env:{environment.id}"
    package = environment_package(name)

    def add(kind: Kind, key: str, label: str, what: str, extra: Mapping[str, str | None]) -> None:
        properties = {"source": SOURCE, KEY: key, KIND: kind, ENVIRONMENT: name}
        properties.update({k: v for k, v in extra.items() if v})
        desired[key] = Desired(
            key=key,
            kind=kind,
            element_type=ELEMENT_TYPE[kind],
            name=_named(label),
            description=f"Découvert par decouvrir-homelab : {what} de l'environnement "
            f"Portainer {name}.",
            properties=properties,
            package=package,
        )

    def link(source: str, target: str, preferences: tuple[str, ...]) -> None:
        links.add(
            Link(
                source,
                target,
                desired[source].element_type,
                desired[target].element_type,
                preferences,
            )
        )

    # What the deployment leaves out (PIPELINES_DISCOVERY_IGNORE): a service by its name or its
    # image, whole; a network or a volume by its name. Each is counted once, by the first rule
    # that matches it — and a network or a volume only if a service is on it, since nothing
    # else would have been created anyway.
    services: list[Service] = []
    for service in environment.services:
        rule = _first_rule(
            ignored,
            ("service", f"{service.compose_project}/{service.compose_service}"),
            ("image", service.image_repository),
        )
        if rule is None:
            services.append(service)
        else:
            ignored[rule] += 1
    on_any = {n for s in environment.services for n in s.networks}
    with_any = {v for s in environment.services for v in s.volumes}
    left_out: set[tuple[Target, str]] = set()
    used_by_any: tuple[tuple[Target, list[str]], ...] = (
        ("network", sorted(on_any)),
        ("volume", sorted(v for v in with_any if not _ANONYMOUS.match(v))),
    )
    for target, names in used_by_any:
        for used in names:
            rule = _first_rule(ignored, (target, used))
            if rule is not None:
                ignored[rule] += 1
                left_out.add((target, used))

    # Only what a service uses is modelled (docs/adr/0092): a node with no service, a stack
    # that groups none, a network or a volume no service is on would each be an orphan. A
    # service left out uses nothing.
    if not services:
        return
    used_projects = {s.compose_project for s in services}
    used_networks = {n for s in services for n in s.networks if ("network", n) not in left_out}
    used_volumes = {v for s in services for v in s.volumes if ("volume", v) not in left_out}

    add("environment", root, f"docker @ {name}", "le moteur Docker", {})
    stacks: dict[str, str] = {}
    for stack in environment.stacks:
        if stack.name not in used_projects:
            continue
        key = f"{root}:stack:{stack.name}"
        add(
            "stack",
            key,
            f"{stack.name} @ {name}",
            f"la pile {stack.name}",
            {"source_repository": stack.git_url},
        )
        stacks[stack.name] = key
    networks: dict[str, str] = {}
    for network in environment.networks:
        if network.name not in used_networks:
            continue
        key = f"{root}:network:{network.name}"
        cidr = next((c for c in map(_prefix, network.subnets) if c is not None), None)
        add(
            "network",
            key,
            f"{network.name} @ {name}",
            f"le réseau Docker {network.name}",
            {"cidr": cidr, "vrf": f"docker:{name}" if cidr else None},
        )
        networks[network.name] = key
    volumes: dict[str, str] = {}
    for volume in environment.volumes:
        if _ANONYMOUS.match(volume.name) or volume.name not in used_volumes:
            continue
        key = f"{root}:volume:{volume.name}"
        add("volume", key, f"{volume.name} @ {name}", f"le volume Docker {volume.name}", {})
        volumes[volume.name] = key
    for service in sorted(services, key=lambda s: (s.compose_project, s.compose_service)):
        label = f"{service.compose_project}/{service.compose_service}"
        key = f"{root}:service:{label}"
        add(
            "service",
            key,
            f"{label} @ {name}",
            f"le service compose {label}",
            {
                "image_repository": service.image_repository,
                "image_tag": service.image_tag,
                "image_digest": service.image_digest,
                "source_repository": service.source_repository,
            },
        )
        link(root, key, COMPOSES)
        if service.compose_project in stacks:
            link(stacks[service.compose_project], key, GROUPS)
        if service.image_repository:
            link(_image(service, desired), key, REALIZES)
        for network_name in service.networks:
            if network_name in networks:
                link(key, networks[network_name], USES)
        for volume_name in service.volumes:
            if volume_name in volumes:
                link(key, volumes[volume_name], USES)


def _image(service: Service, desired: dict[str, Desired]) -> str:
    """The one element of an image repository, whichever host runs it, first source wins."""
    repository = service.image_repository or ""
    key = f"image:{repository}"
    current = desired.get(key)
    source = service.source_repository
    if current is None or (source and "source_repository" not in current.properties):
        properties = {"source": SOURCE, KEY: key, KIND: "image", "image_repository": repository}
        if source:
            properties["source_repository"] = source
        desired[key] = Desired(
            key=key,
            kind="image",
            element_type=ELEMENT_TYPE["image"],
            name=_named(repository),
            description=f"Découvert par decouvrir-homelab : l'image {repository}.",
            properties=properties,
            package=IMAGES_PACKAGE,
        )
    return key


def _prefix(subnet: str) -> str | None:
    """The canonical spelling the API stores (`docs/adr/0020`), or None for what is not one."""
    try:
        return ipaddress.ip_network(subnet.strip(), strict=False).with_prefixlen
    except ValueError:
        return None


def _named(label: str) -> str:
    return label if len(label) <= MAX_NAME else label[: MAX_NAME - 1] + "…"
