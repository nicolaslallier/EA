"""`plan`: what the inventory asks of the catalogue — pure, the day handed in (docs/adr/0092).

`(inventory, known elements, today, policy) -> actions`. Nothing here reads a clock, a socket or
the EA API; the flow does, and hands the answers in. The idempotence the flow promises is proved
here: an inventory applied once, then planned again, asks for nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from pipelines.discovery_ignore import parse_ignore
from pipelines.discovery_plan import (
    IMAGES_PACKAGE,
    DriftPolicy,
    Known,
    Plan,
    environment_package,
    plan,
)
from pipelines.inventory import Inventory

DAY = date(2026, 12, 1)
POLICY = DriftPolicy(grace_days=2, max_ratio=0.3)


def a_service(project: str = "ea", service: str = "api", **over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "compose_project": project,
        "compose_service": service,
        "state": "running",
        "image_repository": f"ghcr.io/nicolaslallier/{project}-{service}",
        "image_tag": "sha-1",
        "image_digest": "sha256:" + "a" * 64,
        "source_repository": "https://github.com/nicolaslallier/EA",
        "networks": ["infra-net"],
        "volumes": ["ea_data"],
        "ports": [],
    }
    body.update(over)
    return body


def an_environment(
    services: list[dict[str, object]] | None = None, **over: object
) -> dict[str, object]:
    body: dict[str, object] = {
        "id": 7,
        "name": "Mac-mini",
        "status": "ok",
        "stacks": [{"name": "ea", "status": "running", "git_url": None}],
        "services": [a_service()] if services is None else services,
        "networks": [{"name": "infra-net", "driver": "bridge", "subnets": ["172.20.0.0/16"]}],
        "volumes": [{"name": "ea_data", "driver": "local"}],
    }
    body.update(over)
    return body


def inventory(*environments: dict[str, object]) -> Inventory:
    return Inventory.model_validate(
        {
            "version": 1,
            "generated_at": "2026-12-01T09:00:00Z",
            "environments": list(environments),
        }
    )


def empty_environment(**over: object) -> dict[str, object]:
    return an_environment(services=[], stacks=[], networks=[], volumes=[], **over)


def apply(done: Plan, known: list[Known]) -> list[Known]:
    """What the catalogue holds once the flow has carried `done` out, links aside.

    A created or re-filed element lands in its package: the package's path stands for its id.
    """
    by_id = {element.id: element for element in known}
    for filing in done.files:
        by_id[filing.element_id] = replace(
            by_id[filing.element_id], package_id=" / ".join(filing.package)
        )
    for update in done.updates:
        current = dict(by_id[update.element_id].properties)
        current.update(update.set)
        for key in update.remove:
            current.pop(key, None)
        by_id[update.element_id] = replace(by_id[update.element_id], properties=current)
    for number, create in enumerate(done.creates):
        element_id = f"new-{len(by_id)}-{number}"
        by_id[element_id] = Known(
            element_id,
            create.desired.element_type,
            create.desired.name,
            dict(create.desired.properties),
            package_id=" / ".join(create.desired.package),
        )
    return list(by_id.values())


def by_key(known: list[Known], key: str) -> Known:
    (found,) = [k for k in known if k.properties.get("discovery_key") == key]
    return found


def writes(done: Plan) -> int:
    return len(done.creates) + len(done.updates)


SERVICE_KEY = "portainer:env:7:service:ea/api"


class TestWhatIsDiscovered:
    def test_nothing_known_and_nothing_found_asks_for_nothing(self) -> None:
        done = plan(inventory(), [], DAY, POLICY)

        assert done == Plan((), (), (), ())

    def test_a_new_service_is_created_filed_and_linked(self) -> None:
        done = plan(inventory(an_environment()), [], DAY, POLICY)

        kinds = {c.desired.properties["discovery_key"]: c.desired for c in done.creates}
        assert set(kinds) == {
            "portainer:env:7",
            "portainer:env:7:stack:ea",
            SERVICE_KEY,
            "portainer:env:7:network:infra-net",
            "portainer:env:7:volume:ea_data",
            "image:ghcr.io/nicolaslallier/ea-api",
        }
        service = kinds[SERVICE_KEY]
        assert service.element_type == "system_software"
        assert service.name == "ea/api @ Mac-mini"
        assert service.package == environment_package("Mac-mini")
        assert service.package == ("Homelab", "Découvert", "Mac-mini")
        assert kinds["portainer:env:7"].element_type == "node"
        assert kinds["portainer:env:7:stack:ea"].element_type == "grouping"
        assert kinds["portainer:env:7:volume:ea_data"].element_type == "artifact"
        image = kinds["image:ghcr.io/nicolaslallier/ea-api"]
        assert image.element_type == "artifact" and image.package == IMAGES_PACKAGE
        pairs = {(link.source_key, link.target_key) for link in done.links}
        assert pairs == {
            ("portainer:env:7", SERVICE_KEY),
            ("portainer:env:7:stack:ea", SERVICE_KEY),
            ("image:ghcr.io/nicolaslallier/ea-api", SERVICE_KEY),
            (SERVICE_KEY, "portainer:env:7:network:infra-net"),
            (SERVICE_KEY, "portainer:env:7:volume:ea_data"),
        }

    def test_the_provenance_keys_are_written_as_strings(self) -> None:
        done = plan(inventory(an_environment()), [], DAY, POLICY)

        service = next(c.desired for c in done.creates if c.desired.name == "ea/api @ Mac-mini")
        assert service.properties == {
            "source": "discovery",
            "discovery_key": SERVICE_KEY,
            "discovery_kind": "service",
            "discovery_environment": "Mac-mini",
            "image_repository": "ghcr.io/nicolaslallier/ea-api",
            "image_tag": "sha-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_repository": "https://github.com/nicolaslallier/EA",
        }

    def test_a_network_carries_its_prefix_in_a_vrf_of_its_environment(self) -> None:
        """`172.18.0.0/16` on two hosts must not collide on `uq_elements_vrf_cidr`."""
        done = plan(inventory(an_environment()), [], DAY, POLICY)

        network = next(
            c.desired for c in done.creates if c.desired.element_type == "communication_network"
        )
        assert network.properties["cidr"] == "172.20.0.0/16"
        assert network.properties["vrf"] == "docker:Mac-mini"
        assert "ip_address" not in network.properties

    def test_a_network_without_a_subnet_carries_no_prefix(self) -> None:
        environment = an_environment(
            services=[a_service(networks=["host"])],
            networks=[{"name": "host", "driver": "host", "subnets": []}],
        )

        done = plan(inventory(environment), [], DAY, POLICY)

        network = next(
            c.desired for c in done.creates if c.desired.element_type == "communication_network"
        )
        assert "cidr" not in network.properties and "vrf" not in network.properties

    def test_a_prefix_is_written_in_its_canonical_spelling_and_a_bad_one_not_at_all(self) -> None:
        environment = an_environment(
            services=[a_service(networks=["a", "b"])],
            networks=[
                {"name": "a", "driver": "bridge", "subnets": ["10.1.2.3/24"]},
                {"name": "b", "driver": "bridge", "subnets": ["nonsense"]},
            ],
        )

        done = plan(inventory(environment), [], DAY, POLICY)

        networks = {
            c.desired.name: c.desired.properties
            for c in done.creates
            if c.desired.element_type == "communication_network"
        }
        assert networks["a @ Mac-mini"]["cidr"] == "10.1.2.0/24"
        assert "cidr" not in networks["b @ Mac-mini"]

    def test_an_anonymous_volume_is_not_modelled(self) -> None:
        anonymous = "f" * 64
        environment = an_environment(
            services=[a_service(volumes=[anonymous])],
            volumes=[{"name": anonymous, "driver": "local"}],
        )

        done = plan(inventory(environment), [], DAY, POLICY)

        assert not [c for c in done.creates if c.desired.properties["discovery_kind"] == "volume"]
        assert not [link for link in done.links if anonymous in link.target_key]

    def test_an_image_used_on_two_hosts_is_one_element(self) -> None:
        studio = an_environment(id=2, name="Mac-Studio")

        done = plan(inventory(an_environment(), studio), [], DAY, POLICY)

        images = [c for c in done.creates if c.desired.properties["discovery_kind"] == "image"]
        assert len(images) == 1
        assert "discovery_environment" not in images[0].desired.properties

    def test_a_service_without_an_image_name_has_no_image(self) -> None:
        environment = an_environment(
            services=[a_service(image_repository=None, image_tag=None, image_digest=None)]
        )

        done = plan(inventory(environment), [], DAY, POLICY)

        assert not [c for c in done.creates if c.desired.properties["discovery_kind"] == "image"]
        service = next(c for c in done.creates if c.desired.name == "ea/api @ Mac-mini")
        assert "image_repository" not in service.desired.properties

    def test_a_link_to_a_network_the_environment_does_not_list_is_not_planned(self) -> None:
        environment = an_environment(services=[a_service(networks=["ghost"], volumes=[])])

        done = plan(inventory(environment), [], DAY, POLICY)

        assert not [link for link in done.links if "ghost" in link.target_key]

    def test_each_link_says_which_types_it_prefers_and_ends_on_association(self) -> None:
        done = plan(inventory(an_environment()), [], DAY, POLICY)

        for link in done.links:
            assert link.preferences[-1] == "association", link
        node = next(link for link in done.links if link.source_key == "portainer:env:7")
        assert node.preferences[0] == "composition"
        stack = next(link for link in done.links if link.source_key.endswith(":stack:ea"))
        assert stack.preferences[0] == "aggregation"
        image = next(link for link in done.links if link.source_key.startswith("image:"))
        assert image.preferences[0] == "realization"

    def test_a_long_name_is_cut_to_what_the_api_accepts(self) -> None:
        environment = an_environment(services=[a_service(service="x" * 300, volumes=[])])

        done = plan(inventory(environment), [], DAY, POLICY)

        assert max(len(c.desired.name) for c in done.creates) <= 200

    def test_the_plan_is_the_same_whatever_the_order_of_the_inventory(self) -> None:
        services = [a_service(service="b"), a_service(service="a")]

        one = plan(inventory(an_environment(services=services)), [], DAY, POLICY)
        two = plan(inventory(an_environment(services=services[::-1])), [], DAY, POLICY)

        assert one == two


class TestIdempotence:
    def test_the_same_inventory_twice_writes_nothing_the_second_time(self) -> None:
        found = inventory(an_environment(), an_environment(id=2, name="Mac-Studio"))
        first = plan(found, [], DAY, POLICY)

        second = plan(found, apply(first, []), DAY + timedelta(days=1), POLICY)

        assert writes(first) > 0
        assert writes(second) == 0
        assert second.notices == ()
        assert second.links == first.links

    def test_a_changed_tag_is_one_update_of_one_key(self) -> None:
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        bumped = an_environment(services=[a_service(image_tag="sha-2")])

        done = plan(inventory(bumped), known, DAY, POLICY)

        assert done.creates == ()
        (update,) = done.updates
        assert update.element_id == by_key(known, SERVICE_KEY).id
        assert dict(update.set) == {"image_tag": "sha-2"}
        assert update.remove == ()
        assert update.reasons == ("changed",)

    def test_a_value_that_disappears_from_the_inventory_is_removed(self) -> None:
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        unlabelled = an_environment(services=[a_service(source_repository=None)])

        updates = {u.key: u for u in plan(inventory(unlabelled), known, DAY, POLICY).updates}

        assert set(updates) == {SERVICE_KEY, "image:ghcr.io/nicolaslallier/ea-api"}
        assert {u.remove for u in updates.values()} == {("source_repository",)}

    def test_what_a_person_wrote_beside_is_never_planned_away(self) -> None:
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        service = by_key(known, SERVICE_KEY)
        noted = replace(
            service, properties={**service.properties, "owner": "Nicolas", "vrf": "dmz"}
        )
        known = [noted if k.id == service.id else k for k in known]

        done = plan(inventory(an_environment()), known, DAY, POLICY)

        assert writes(done) == 0

    def test_a_renamed_element_keeps_its_name_and_its_identity(self) -> None:
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        service = by_key(known, SERVICE_KEY)
        known = [replace(k, name="API d'EA") if k.id == service.id else k for k in known]

        done = plan(inventory(an_environment()), known, DAY, POLICY)

        assert writes(done) == 0

    def test_an_element_of_a_known_key_is_found_whatever_its_name(self) -> None:
        """Identity is `discovery_key`, never the name (§ 1.5)."""
        known = [
            Known(
                "manual",
                "system_software",
                "ea/api @ Mac-mini",
                {"owner": "Nicolas"},
            )
        ]

        done = plan(inventory(an_environment()), known, DAY, POLICY)

        assert SERVICE_KEY in {c.desired.properties["discovery_key"] for c in done.creates}


def known_after(days: list[tuple[date, dict[str, Any]]]) -> list[Known]:
    """Run the flow day after day: each (day, environment) planned and applied in turn."""
    known: list[Known] = []
    for day, environment in days:
        known = apply(plan(inventory(environment), known, day, POLICY), known)
    return known


def many_services(count: int) -> list[dict[str, object]]:
    return [
        a_service(service=f"s{n}", networks=[], volumes=[], image_repository=None)
        for n in range(count)
    ]


def env_of(services: list[dict[str, object]]) -> dict[str, object]:
    return an_environment(services=services, stacks=[], networks=[], volumes=[])


class TestDrift:
    """Ten services, one goes: 1 in 11 known missing, under the 0.3 ceiling."""

    full = many_services(10)
    without = full[1:]
    gone = "portainer:env:7:service:ea/s0"

    def test_absent_on_day_j_is_marked_missing_since_j(self) -> None:
        known = known_after([(DAY, env_of(self.full))])

        (update,) = plan(inventory(env_of(self.without)), known, DAY, POLICY).updates

        assert update.element_id == by_key(known, self.gone).id
        assert dict(update.set) == {"discovery_missing_since": "2026-12-01"}
        assert update.reasons == ("missing",)

    def test_still_absent_before_the_grace_is_left_alone(self) -> None:
        known = known_after([(DAY, env_of(self.full)), (DAY, env_of(self.without))])

        done = plan(inventory(env_of(self.without)), known, DAY + timedelta(days=1), POLICY)

        assert writes(done) == 0

    def test_still_absent_after_the_grace_is_retired_on_the_day_it_went_missing(self) -> None:
        known = known_after([(DAY, env_of(self.full)), (DAY, env_of(self.without))])

        (update,) = plan(
            inventory(env_of(self.without)), known, DAY + timedelta(days=2), POLICY
        ).updates

        assert dict(update.set) == {
            "valid_until": "2026-12-01",
            "discovery_retired_on": "2026-12-03",
        }
        assert update.reasons == ("retired",)

    def test_a_retired_element_is_not_written_again(self) -> None:
        known = known_after(
            [
                (DAY, env_of(self.full)),
                (DAY, env_of(self.without)),
                (DAY + timedelta(days=2), env_of(self.without)),
            ]
        )

        done = plan(inventory(env_of(self.without)), known, DAY + timedelta(days=9), POLICY)

        assert writes(done) == 0

    def test_back_after_retirement_the_three_keys_are_removed(self) -> None:
        known = known_after(
            [
                (DAY, env_of(self.full)),
                (DAY, env_of(self.without)),
                (DAY + timedelta(days=2), env_of(self.without)),
            ]
        )

        (update,) = plan(
            inventory(env_of(self.full)), known, DAY + timedelta(days=3), POLICY
        ).updates

        assert sorted(update.remove) == [
            "discovery_missing_since",
            "discovery_retired_on",
            "valid_until",
        ]
        assert update.reasons == ("returned",)

    def test_back_within_the_grace_only_the_mark_is_removed(self) -> None:
        known = known_after([(DAY, env_of(self.full)), (DAY, env_of(self.without))])

        (update,) = plan(
            inventory(env_of(self.full)), known, DAY + timedelta(days=1), POLICY
        ).updates

        assert update.remove == ("discovery_missing_since",)
        assert update.reasons == ("returned",)

    def test_a_validity_a_person_wrote_is_never_undone(self) -> None:
        known = known_after([(DAY, env_of(self.full))])
        service = by_key(known, self.gone)
        dated = replace(service, properties={**service.properties, "valid_until": "2026-06-30"})
        known = [dated if k.id == service.id else k for k in known]

        done = plan(inventory(env_of(self.full)), known, DAY, POLICY)

        assert writes(done) == 0

    def test_a_validity_a_person_wrote_is_not_overwritten_by_a_retirement(self) -> None:
        known = known_after([(DAY, env_of(self.full)), (DAY, env_of(self.without))])
        service = by_key(known, self.gone)
        dated = replace(service, properties={**service.properties, "valid_until": "2026-06-30"})
        known = [dated if k.id == service.id else k for k in known]

        done = plan(inventory(env_of(self.without)), known, DAY + timedelta(days=5), POLICY)

        assert writes(done) == 0

    def test_a_mark_that_is_not_a_day_is_set_again_to_today(self) -> None:
        known = known_after([(DAY, env_of(self.full))])
        service = by_key(known, self.gone)
        broken = replace(
            service, properties={**service.properties, "discovery_missing_since": "hier"}
        )
        known = [broken if k.id == service.id else k for k in known]

        (update,) = plan(inventory(env_of(self.without)), known, DAY, POLICY).updates

        assert dict(update.set) == {"discovery_missing_since": "2026-12-01"}

    def test_an_unreachable_environment_touches_nothing_of_its_own(self) -> None:
        known = known_after([(DAY, env_of(self.full))])
        silent = empty_environment(status="unreachable")

        done = plan(inventory(silent), known, DAY + timedelta(days=30), POLICY)

        assert writes(done) == 0 and done.links == ()
        (notice,) = done.notices
        assert notice.kind == "unreachable" and notice.scope == "Mac-mini"

    def test_an_environment_gone_from_the_inventory_touches_nothing_either(self) -> None:
        known = known_after([(DAY, env_of(self.full))])

        done = plan(inventory(), known, DAY + timedelta(days=30), POLICY)

        assert writes(done) == 0
        (notice,) = done.notices
        assert notice.kind == "absent"

    def test_too_many_missing_at_once_marks_none_and_says_so(self) -> None:
        """Four of eleven gone at once (the node counts): a stopped Docker, not retirements."""
        known = known_after([(DAY, env_of(self.full))])

        done = plan(inventory(env_of(self.full[4:])), known, DAY, POLICY)

        assert writes(done) == 0
        (notice,) = done.notices
        assert notice.kind == "drift_suspended" and notice.scope == "Mac-mini"
        assert "4" in notice.detail and "11" in notice.detail

    def test_a_suspension_still_lets_a_returning_element_come_back(self) -> None:
        known = known_after(
            [
                (DAY, env_of(self.full)),
                (DAY, env_of(self.without)),
                (DAY + timedelta(days=2), env_of(self.without)),
            ]
        )

        done = plan(inventory(env_of(self.full[:1])), known, DAY + timedelta(days=3), POLICY)

        assert [u.reasons for u in done.updates] == [("returned",)]
        assert [n.kind for n in done.notices] == ["drift_suspended"]

    def test_the_drift_of_one_environment_does_not_reach_another(self) -> None:
        studio = an_environment(
            id=2, name="Mac-Studio", services=many_services(3), stacks=[], networks=[], volumes=[]
        )
        known = known_after([(DAY, an_environment())])
        known = apply(plan(inventory(an_environment(), studio), known, DAY, POLICY), known)

        done = plan(
            inventory(
                an_environment(), empty_environment(id=2, name="Mac-Studio", status="unreachable")
            ),
            known,
            DAY + timedelta(days=5),
            POLICY,
        )

        assert writes(done) == 0

    def test_an_image_no_reachable_environment_uses_is_marked_missing(self) -> None:
        services = [a_service(service=f"s{n}", networks=[], volumes=[]) for n in range(5)]
        known = known_after([(DAY, env_of(services))])
        left = [
            *services[:4],
            a_service(service="s4", networks=[], volumes=[], image_repository=None),
        ]

        done = plan(inventory(env_of(left)), known, DAY, POLICY)

        image = by_key(known, "image:ghcr.io/nicolaslallier/ea-s4")
        marked = [u for u in done.updates if u.element_id == image.id]
        assert [dict(u.set) for u in marked] == [{"discovery_missing_since": "2026-12-01"}]

    def test_an_image_is_not_marked_while_any_environment_is_in_doubt(self) -> None:
        services = [a_service(service=f"s{n}", networks=[], volumes=[]) for n in range(5)]
        known = known_after([(DAY, env_of(services))])
        left = [
            *services[:4],
            a_service(service="s4", networks=[], volumes=[], image_repository=None),
        ]
        doubt = empty_environment(id=2, name="Mac-Studio", status="unreachable")

        done = plan(inventory(env_of(left), doubt), known, DAY, POLICY)

        image = by_key(known, "image:ghcr.io/nicolaslallier/ea-s4")
        assert not [u for u in done.updates if u.element_id == image.id]


def test_a_known_element_without_a_key_of_this_flow_is_ignored() -> None:
    stray: Mapping[str, str] = {"source": "discovery", "discovery_key": "something:else"}
    known = [Known("x", "node", "x", stray), Known("y", "node", "y", {"source": "discovery"})]

    done = plan(inventory(), known, DAY, POLICY)

    assert writes(done) == 0


class TestOnlyWhatAServiceUses:
    """docs/adr/0092: a network, a volume, a stack or a node no service uses is not modelled."""

    def test_unused_networks_volumes_and_stacks_are_not_created(self) -> None:
        environment = an_environment(
            stacks=[
                {"name": "ea", "status": "running", "git_url": None},
                {"name": "arretee", "status": "stopped", "git_url": None},
            ],
            networks=[
                {"name": "infra-net", "driver": "bridge", "subnets": ["172.20.0.0/16"]},
                {"name": "bridge", "driver": "bridge", "subnets": ["172.17.0.0/16"]},
                {"name": "host", "driver": "host", "subnets": []},
                {"name": "none", "driver": "null", "subnets": []},
            ],
            volumes=[{"name": "ea_data", "driver": "local"}, {"name": "vieux", "driver": "local"}],
        )

        done = plan(inventory(environment), [], DAY, POLICY)

        names = {c.desired.name for c in done.creates}
        for unused in (
            "bridge @ Mac-mini",
            "host @ Mac-mini",
            "none @ Mac-mini",
            "vieux @ Mac-mini",
            "arretee @ Mac-mini",
        ):
            assert unused not in names
        assert {"infra-net @ Mac-mini", "ea_data @ Mac-mini", "ea @ Mac-mini"} <= names

    def test_a_node_without_any_service_is_not_created(self) -> None:
        done = plan(inventory(empty_environment()), [], DAY, POLICY)

        assert done.creates == ()

    def test_no_planned_element_is_left_without_a_link(self) -> None:
        """What `check_orphans` would report: an element no link touches."""
        environment = an_environment(
            services=[
                a_service(),
                a_service(service="worker", networks=[], volumes=[], image_repository=None),
            ],
            stacks=[
                {"name": "ea", "status": "running", "git_url": None},
                {"name": "seule", "status": "stopped", "git_url": None},
            ],
            networks=[
                {"name": "infra-net", "driver": "bridge", "subnets": ["172.20.0.0/16"]},
                {"name": "bridge", "driver": "bridge", "subnets": ["172.17.0.0/16"]},
            ],
            volumes=[{"name": "ea_data", "driver": "local"}, {"name": "vieux", "driver": "local"}],
        )
        studio = empty_environment(id=2, name="Mac-Studio")

        done = plan(inventory(environment, studio), [], DAY, POLICY)

        linked = {end for link in done.links for end in (link.source_key, link.target_key)}
        assert done.creates
        assert {c.desired.key for c in done.creates} <= linked

    def test_a_network_no_longer_used_drifts_like_anything_else(self) -> None:
        services = many_services(9)
        environment = an_environment(
            services=[*services, a_service(volumes=[])], stacks=[], volumes=[]
        )
        known = known_after([(DAY, environment)])
        unused = an_environment(
            services=[*services, a_service(networks=[], volumes=[])], stacks=[], volumes=[]
        )

        done = plan(inventory(unused), known, DAY, POLICY)

        network = by_key(known, "portainer:env:7:network:infra-net")
        marked = [u for u in done.updates if u.element_id == network.id]
        assert [dict(u.set) for u in marked] == [{"discovery_missing_since": "2026-12-01"}]


def test_an_image_of_an_environment_gone_from_the_inventory_is_never_marked() -> None:
    """B1: env 2 vanished from the answer altogether — a doubt, like `unreachable`.

    Five images in all, one gone: 0.2, under the ratio — only the doubt may protect it.
    """
    mini = env_of([a_service(service=f"s{n}", networks=[], volumes=[]) for n in range(4)])
    studio = an_environment(
        id=2,
        name="Mac-Studio",
        services=[a_service(project="seul", service="studio", networks=[], volumes=[])],
        stacks=[],
        networks=[],
        volumes=[],
    )
    known = known_after([(DAY, mini)])
    known = apply(plan(inventory(mini, studio), known, DAY, POLICY), known)

    done = plan(inventory(mini), known, DAY + timedelta(days=10), POLICY)

    image = by_key(known, "image:ghcr.io/nicolaslallier/seul-studio")
    assert not [u for u in done.updates if u.element_id == image.id]
    assert writes(done) == 0


class TestFilingConverges:
    """An element is filed whenever it has no package — not only the night it is created."""

    def test_a_known_element_left_at_the_root_is_filed(self) -> None:
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        service = by_key(known, SERVICE_KEY)
        image = by_key(known, "image:ghcr.io/nicolaslallier/ea-api")
        known = [
            replace(k, package_id=None) if k.id in (service.id, image.id) else k for k in known
        ]

        done = plan(inventory(an_environment()), known, DAY, POLICY)

        assert {(f.element_id, f.package) for f in done.files} == {
            (service.id, ("Homelab", "Découvert", "Mac-mini")),
            (image.id, ("Homelab", "Découvert")),
        }
        assert done.creates == () and done.updates == ()

    def test_an_element_a_person_moved_is_left_where_it_is(self) -> None:
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        service = by_key(known, SERVICE_KEY)
        known = [replace(k, package_id="ailleurs") if k.id == service.id else k for k in known]

        assert plan(inventory(an_environment()), known, DAY, POLICY).files == ()

    def test_a_retired_or_unreachable_element_is_filed_too(self) -> None:
        """Filing writes no fact: it is done even where drift would do nothing."""
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        service = by_key(known, SERVICE_KEY)
        known = [replace(k, package_id=None) if k.id == service.id else k for k in known]
        silent = empty_environment(status="unreachable")

        done = plan(inventory(silent), known, DAY, POLICY)

        assert [f.element_id for f in done.files] == [service.id]

    def test_once_filed_nothing_more_is_planned(self) -> None:
        known = apply(plan(inventory(an_environment()), [], DAY, POLICY), [])
        known = [replace(k, package_id=None) for k in known]
        known = apply(plan(inventory(an_environment()), known, DAY, POLICY), known)

        again = plan(inventory(an_environment()), known, DAY, POLICY)

        assert (again.creates, again.updates, again.files, again.notices) == ((), (), (), ())


def test_an_image_frozen_by_a_vanished_environment_says_so() -> None:
    mini = env_of([a_service(service=f"s{n}", networks=[], volumes=[]) for n in range(4)])
    studio = an_environment(
        id=2,
        name="Mac-Studio",
        services=[a_service(project="seul", service="studio", networks=[], volumes=[])],
        stacks=[],
        networks=[],
        volumes=[],
    )
    known = apply(plan(inventory(mini, studio), [], DAY, POLICY), [])

    done = plan(inventory(mini), known, DAY, POLICY)

    images = [n for n in done.notices if n.scope == "images"]
    assert [n.kind for n in images] == ["drift_suspended"]


def test_with_two_reachable_environments_an_image_no_one_uses_is_marked() -> None:
    mini = env_of([a_service(service=f"s{n}", networks=[], volumes=[]) for n in range(4)])
    studio = an_environment(
        id=2,
        name="Mac-Studio",
        services=[a_service(project="seul", service="studio", networks=[], volumes=[])],
        stacks=[],
        networks=[],
        volumes=[],
    )
    known = apply(plan(inventory(mini, studio), [], DAY, POLICY), [])
    studio_without = an_environment(
        id=2,
        name="Mac-Studio",
        services=[
            a_service(
                project="seul", service="studio", networks=[], volumes=[], image_repository=None
            )
        ],
        stacks=[],
        networks=[],
        volumes=[],
    )

    done = plan(inventory(mini, studio_without), known, DAY, POLICY)

    image = by_key(known, "image:ghcr.io/nicolaslallier/seul-studio")
    marked = [dict(u.set) for u in done.updates if u.element_id == image.id]
    assert marked == [{"discovery_missing_since": "2026-12-01"}]
    assert not [n for n in done.notices if n.scope == "images"]


# --- PIPELINES_DISCOVERY_IGNORE (docs/adr/0092, « Exclusions ») ---------------------------

#: The value set in OpenBao `infra/ea` after the merge.
PRODUCTION_IGNORE = parse_ignore(
    "network:portail-svc-tache-*, service:-/portail-svc-tache-*, "
    "image:ghcr.io/nicolaslallier/ai-execution"
)
EXECUTION = "ghcr.io/nicolaslallier/ai-execution"
LOCAL = "portainer:env:3"


def outside(name: str, image: str | None, networks: list[str]) -> dict[str, object]:
    """A container started outside any stack: project `-`, named after the container."""
    return a_service(
        "-",
        name,
        image_repository=image,
        image_tag="latest",
        image_digest=None,
        source_repository=None,
        networks=networks,
        volumes=[],
    )


def a_task(number: str, executor: str) -> list[dict[str, object]]:
    """What the Portail starts for one task: a network, its PostgreSQL, an executor."""
    network = f"portail-svc-tache-{number}"
    return [
        outside(f"{network}_db", "postgres", [network]),
        outside(executor, EXECUTION, [network]),
    ]


def local(fillers: int = 0) -> dict[str, object]:
    """The environment `local` as two real runs saw it: two tasks of the Portail running."""
    services = [
        outside("portainer_agent", "portainer/agent", ["bridge"]),
        outside("hindsight", "ghcr.io/nicolaslallier/hindsight", ["bridge"]),
        outside("portail-test-pg", "postgres", ["bridge"]),
        outside("rag-dev-postgres", "postgres", ["bridge"]),
        *a_task("41-1", "pedantic_napier"),
        *a_task("41-2", "eager_hermann"),
        *(outside(f"filler-{n}", "postgres", ["bridge"]) for n in range(fillers)),
    ]
    networks = [
        {"name": "bridge", "driver": "bridge", "subnets": ["172.17.0.0/16"]},
        {"name": "portail-svc-tache-41-1", "driver": "bridge", "subnets": ["172.30.1.0/24"]},
        {"name": "portail-svc-tache-41-2", "driver": "bridge", "subnets": ["172.30.2.0/24"]},
    ]
    return an_environment(
        id=3, name="local", services=services, stacks=[], networks=networks, volumes=[]
    )


#: The six elements the two runs created, and the executor's image beside them.
THE_SIX = {
    f"{LOCAL}:network:portail-svc-tache-41-1",
    f"{LOCAL}:network:portail-svc-tache-41-2",
    f"{LOCAL}:service:-/portail-svc-tache-41-1_db",
    f"{LOCAL}:service:-/portail-svc-tache-41-2_db",
    f"{LOCAL}:service:-/pedantic_napier",
    f"{LOCAL}:service:-/eager_hermann",
}


def created(done: Plan) -> set[str]:
    return {c.desired.key for c in done.creates}


class TestExclusions:
    def test_nothing_declared_leaves_out_nothing_and_says_nothing(self) -> None:
        done = plan(inventory(local()), [], DAY, POLICY)

        assert created(done) >= THE_SIX
        assert not [n for n in done.notices if n.kind == "ignored"]

    def test_the_production_value_leaves_out_exactly_the_six_and_the_executor_image(
        self,
    ) -> None:
        everything = created(plan(inventory(local()), [], DAY, POLICY))

        done = plan(inventory(local()), [], DAY, POLICY, ignore=PRODUCTION_IGNORE)

        assert everything - created(done) == {*THE_SIX, f"image:{EXECUTION}"}
        kept = created(done)
        for name in ("portainer_agent", "hindsight", "portail-test-pg", "rag-dev-postgres"):
            assert f"{LOCAL}:service:-/{name}" in kept
        assert "image:postgres" in kept, "still run by portail-test-pg and rag-dev-postgres"
        assert f"{LOCAL}:network:bridge" in kept

    def test_no_link_reaches_what_is_left_out(self) -> None:
        done = plan(inventory(local()), [], DAY, POLICY, ignore=PRODUCTION_IGNORE)

        ends = {key for link in done.links for key in (link.source_key, link.target_key)}
        assert not ends & {*THE_SIX, f"image:{EXECUTION}"}
        assert ends <= created(done)

    def test_a_notice_counts_what_each_rule_left_out(self) -> None:
        done = plan(inventory(local()), [], DAY, POLICY, ignore=PRODUCTION_IGNORE)

        ignored = {n.scope: n.detail for n in done.notices if n.kind == "ignored"}
        assert ignored == {
            "network:portail-svc-tache-*": "2 object(s) of the inventory ignored",
            "service:-/portail-svc-tache-*": "2 object(s) of the inventory ignored",
            f"image:{EXECUTION}": "2 object(s) of the inventory ignored",
        }

    def test_a_rule_that_matches_nothing_says_so_too(self) -> None:
        """A typo in OpenBao is read in the artifact, not guessed from an absence."""
        done = plan(inventory(local()), [], DAY, POLICY, ignore=parse_ignore("network:nope-*"))

        (notice,) = [n for n in done.notices if n.kind == "ignored"]
        assert notice.scope == "network:nope-*"
        assert notice.detail.startswith("0 ")

    def test_a_service_matched_by_two_rules_is_counted_once_by_the_first(self) -> None:
        rules = parse_ignore(f"service:-/pedantic_*, image:{EXECUTION}")

        done = plan(inventory(local()), [], DAY, POLICY, ignore=rules)

        ignored = {n.scope: n.detail for n in done.notices if n.kind == "ignored"}
        assert ignored["service:-/pedantic_*"].startswith("1 ")
        assert ignored[f"image:{EXECUTION}"].startswith("1 ")

    def test_a_service_left_out_by_its_image_is_left_out_whole(self) -> None:
        done = plan(inventory(local()), [], DAY, POLICY, ignore=parse_ignore(f"image:{EXECUTION}"))

        kept = created(done)
        assert f"{LOCAL}:service:-/pedantic_napier" not in kept
        assert f"image:{EXECUTION}" not in kept
        # Its network is still the database's: used by a service that is kept, so kept.
        assert f"{LOCAL}:network:portail-svc-tache-41-1" in kept

    def test_a_network_used_only_by_services_left_out_is_not_created(self) -> None:
        """B3: only what a service uses is modelled — a service that is left out uses nothing."""
        rules = parse_ignore(f"service:-/portail-svc-tache-*, image:{EXECUTION}")

        done = plan(inventory(local()), [], DAY, POLICY, ignore=rules)

        assert not {k for k in created(done) if ":network:portail-svc-tache-" in k}

    def test_a_network_left_out_is_not_linked_from_a_kept_service(self) -> None:
        done = plan(
            inventory(local()), [], DAY, POLICY, ignore=parse_ignore("network:portail-svc-*")
        )

        assert f"{LOCAL}:service:-/pedantic_napier" in created(done)
        targets = {
            link.target_key
            for link in done.links
            if link.source_key == f"{LOCAL}:service:-/pedantic_napier"
        }
        assert not {t for t in targets if ":network:" in t}

    def test_a_volume_left_out_is_not_created(self) -> None:
        done = plan(
            inventory(an_environment()), [], DAY, POLICY, ignore=parse_ignore("volume:ea_*")
        )

        assert "portainer:env:7:volume:ea_data" not in created(done)
        assert "portainer:env:7:service:ea/api" in created(done)

    def test_a_stack_whose_every_service_is_left_out_is_not_created(self) -> None:
        done = plan(
            inventory(an_environment()), [], DAY, POLICY, ignore=parse_ignore("service:ea/*")
        )

        assert created(done) == set(), "no service left: no node, no stack, nothing it used"

    def test_a_service_without_an_image_is_not_matched_by_an_image_rule(self) -> None:
        environment = an_environment(services=[a_service(image_repository=None)])

        done = plan(inventory(environment), [], DAY, POLICY, ignore=parse_ignore("image:*"))

        assert SERVICE_KEY in created(done)

    def test_once_applied_a_second_run_writes_nothing(self) -> None:
        first = plan(inventory(local()), [], DAY, POLICY, ignore=PRODUCTION_IGNORE)
        known = apply(first, [])

        again = plan(inventory(local()), known, DAY, POLICY, ignore=PRODUCTION_IGNORE)

        assert writes(again) == 0


class TestWhatWasAlreadyThereAndIsNowLeftOut:
    """Already in EA, then left out: ordinary drift — marked, retired after the grace, kept."""

    def known(self) -> list[Known]:
        """Two real runs before the rule, ~116 active elements in `local` (prod's count)."""
        return apply(plan(inventory(local(fillers=104)), [], DAY, POLICY), [])

    def test_the_environment_holds_as_many_as_production(self) -> None:
        active = [k for k in self.known() if k.properties["discovery_key"].startswith(LOCAL)]
        assert len(active) == 116

    def test_six_left_out_of_116_are_marked_missing_without_suspending_the_drift(self) -> None:
        done = plan(
            inventory(local(fillers=104)), self.known(), DAY, POLICY, ignore=PRODUCTION_IGNORE
        )

        assert not [n for n in done.notices if n.kind == "drift_suspended"]
        marked = {u.key for u in done.updates if u.reasons == ("missing",)}
        assert marked == {*THE_SIX, f"image:{EXECUTION}"}
        assert all(u.set == {"discovery_missing_since": DAY.isoformat()} for u in done.updates)
        assert done.creates == ()

    def test_after_the_grace_they_are_retired_and_never_deleted(self) -> None:
        known = self.known()
        environment = local(fillers=104)
        for day in (DAY, DAY + timedelta(days=2)):
            done = plan(inventory(environment), known, day, POLICY, ignore=PRODUCTION_IGNORE)
            known = apply(done, known)

        assert {u.key for u in done.updates if u.reasons == ("retired",)} == {
            *THE_SIX,
            f"image:{EXECUTION}",
        }
        for key in THE_SIX:
            element = by_key(known, key)
            assert element.properties["valid_until"] == DAY.isoformat()
            assert (
                element.properties["discovery_retired_on"] == (DAY + timedelta(days=2)).isoformat()
            )

    def test_a_massive_exclusion_suspends_the_drift_of_its_environment_and_says_so(
        self,
    ) -> None:
        """Over `max_ratio` left out at once looks like a stopped Docker: nothing is marked.
        The ADR says what to do then — a wider ratio for one grace period, or by hand."""
        known = apply(plan(inventory(local()), [], DAY, POLICY), [])

        done = plan(inventory(local()), known, DAY, POLICY, ignore=PRODUCTION_IGNORE)

        assert [n.scope for n in done.notices if n.kind == "drift_suspended"] == ["local"]
        assert not [u for u in done.updates if u.key.startswith(LOCAL)]
