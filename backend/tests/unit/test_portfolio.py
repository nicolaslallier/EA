"""The radar, the capability map and the TIME portfolio, read from properties (docs/adr/0085)."""

from __future__ import annotations

import pytest

from ea.domain.analytics import FIT_SCALE, MATURITY_SCALE, STANDARD_STATUSES, TIME_DECISIONS
from ea.domain.archimate import ElementType as E
from ea.domain.archimate import RelationshipType as R
from ea.domain.portfolio import (
    FIT_THRESHOLD,
    Quadrant,
    SectorKind,
    build_capability_map,
    build_portfolio,
    build_radar,
    is_standard,
    quadrant_of,
)
from tests.support_analysis import a_link, a_stored_link, an_element


def standard(name: str, element_type: E = E.SYSTEM_SOFTWARE, **properties: str):  # type: ignore[no-untyped-def]
    return an_element(element_type, name, properties=properties)


def capability(name: str, **properties: str):  # type: ignore[no-untyped-def]
    return an_element(E.CAPABILITY, name, properties=properties)


def application(name: str, **properties: str):  # type: ignore[no-untyped-def]
    return an_element(E.APPLICATION_COMPONENT, name, properties=properties)


class TestTheRadar:
    def test_is_standard_is_exactly_what_becomes_a_blip(self) -> None:
        candidates = [
            standard("std", standard_status="standard"),
            standard("blank", standard_status="  "),
            standard("odd", standard_status="peut-être"),
            standard("none"),
            an_element(E.CAPABILITY, "cap", properties={"standard_status": "standard"}),
        ]

        assert [e.name for e in candidates if is_standard(e)] == ["std"]
        assert [b.name for b in build_radar(candidates).blips] == ["std"]

    def test_a_blip_sits_in_the_ring_of_its_status(self) -> None:
        radar = build_radar([standard("Kafka", standard_status="Contained")])

        (blip,) = radar.blips
        assert (blip.status, blip.ring) == ("contained", 2)
        assert radar.rings == STANDARD_STATUSES

    def test_the_level_follows_the_ring(self) -> None:
        radar = build_radar(
            [standard(f"s{rank}", standard_status=s) for rank, s in enumerate(STANDARD_STATUSES)]
        )

        assert [b.level for b in radar.blips] == [0, 1, 3, 4]

    def test_blips_are_grouped_by_element_type_and_ordered_by_name(self) -> None:
        radar = build_radar(
            [
                standard("Zookeeper", standard_status="retired"),
                standard("REST", E.TECHNOLOGY_SERVICE, standard_status="standard"),
                standard("Apache", standard_status="standard"),
            ]
        )

        assert [(s.key, s.kind) for s in radar.sectors] == [
            ("type:system_software", SectorKind.ELEMENT_TYPE),
            ("type:technology_service", SectorKind.ELEMENT_TYPE),
        ]
        assert [(b.sector, b.name) for b in radar.blips] == [
            ("type:system_software", "Apache"),
            ("type:system_software", "Zookeeper"),
            ("type:technology_service", "REST"),
        ]

    def test_a_category_overrides_the_sector(self) -> None:
        radar = build_radar(
            [
                standard("Kafka", standard_status="standard", standard_category=" Messagerie "),
                standard("PostgreSQL", standard_status="standard"),
            ]
        )

        assert [(s.key, s.kind, s.name) for s in radar.sectors] == [
            ("type:system_software", SectorKind.ELEMENT_TYPE, "system_software"),
            ("category:messagerie", SectorKind.CATEGORY, "Messagerie"),
        ]
        assert {b.name: b.sector for b in radar.blips} == {
            "Kafka": "category:messagerie",
            "PostgreSQL": "type:system_software",
        }

    def test_a_category_spelled_like_a_type_is_its_own_sector(self) -> None:
        radar = build_radar(
            [
                standard("jar", E.ARTIFACT, standard_status="standard"),
                standard("Kafka", standard_status="standard", standard_category="artifact"),
            ]
        )

        assert [(s.key, s.kind) for s in radar.sectors] == [
            ("type:artifact", SectorKind.ELEMENT_TYPE),
            ("category:artifact", SectorKind.CATEGORY),
        ]

    def test_categories_differing_by_case_are_one_sector(self) -> None:
        radar = build_radar(
            [
                standard("A", standard_status="standard", standard_category="Messagerie"),
                standard("B", standard_status="standard", standard_category="MESSAGERIE "),
            ]
        )

        assert [(s.key, s.name) for s in radar.sectors] == [("category:messagerie", "Messagerie")]
        assert {b.sector for b in radar.blips} == {"category:messagerie"}

    def test_a_technology_element_without_a_status_is_counted_unclassified_not_drawn(
        self,
    ) -> None:
        radar = build_radar(
            [
                standard("Nginx"),
                standard("Blank", standard_status="  "),
                standard("ok", standard_status="standard"),
            ]
        )

        assert [b.name for b in radar.blips] == ["ok"]
        assert (radar.total, radar.unclassified) == (3, 2)

    def test_an_unreadable_status_is_counted_and_named(self) -> None:
        odd = standard("Redis", standard_status="adopt")

        radar = build_radar([odd])

        assert radar.blips == ()
        assert [(u.element_id, u.name, u.keys) for u in radar.unreadable] == [
            (odd.id, "Redis", ("standard_status",))
        ]
        assert radar.unclassified == 0

    def test_an_element_outside_the_technology_layer_is_not_a_blip(self) -> None:
        radar = build_radar([application("CRM", standard_status="standard")])

        assert (radar.blips, radar.total) == ((), 0)

    def test_a_count_of_the_technology_elements_not_read_counts_as_unclassified(self) -> None:
        radar = build_radar([standard("ok", standard_status="standard")], technology_count=10)

        assert (radar.total, radar.unclassified) == (10, 9)


class TestTheCapabilityMap:
    def test_the_map_says_where_the_maturity_scale_tops_out(self) -> None:
        assert build_capability_map([], []).maturity_max == 5

    def test_a_capability_carries_its_current_and_target_maturity(self) -> None:
        (node,) = build_capability_map(
            [capability("Facturer", maturity_current="2", maturity_target="4")], []
        ).nodes

        assert (node.current, node.target) == (2, 4)

    def test_the_gap_is_target_minus_current(self) -> None:
        (node,) = build_capability_map(
            [capability("Facturer", maturity_current="1", maturity_target="4")], []
        ).nodes

        assert node.gap == 3

    def test_a_capability_without_a_target_has_no_gap(self) -> None:
        (node,) = build_capability_map([capability("Facturer", maturity_current="1")], []).nodes

        assert (node.target, node.gap, node.gap_level) == (None, None, None)

    def test_a_target_below_the_current_is_reported_not_hidden(self) -> None:
        result = build_capability_map(
            [capability("Facturer", maturity_current="4", maturity_target="2")], []
        )

        assert result.nodes[0].gap == -2
        assert result.regressions == 1

    def test_the_level_follows_the_maturity_rank(self) -> None:
        nodes = build_capability_map(
            [capability(f"c{m}", maturity_current=m) for m in MATURITY_SCALE], []
        ).nodes

        assert [n.current_level for n in nodes] == [0, 1, 2, 2, 3, 4]

    def test_a_capability_composed_by_another_is_its_child(self) -> None:
        parent = capability("Vendre")
        child = capability("Facturer")
        other = capability("Livrer")

        result = build_capability_map(
            [child, parent, other],
            [a_link(R.COMPOSITION, parent, child), a_link(R.AGGREGATION, parent, other)],
        )

        assert [(n.name, n.depth, n.parent_id) for n in result.nodes] == [
            ("Vendre", 0, None),
            ("Facturer", 1, parent.id),
            ("Livrer", 1, parent.id),
        ]

    def test_a_link_that_is_not_a_containment_makes_no_child(self) -> None:
        one, two = capability("A"), capability("B")

        result = build_capability_map([one, two], [a_link(R.SERVING, one, two)])

        assert [n.depth for n in result.nodes] == [0, 0]

    def test_a_containment_loop_terminates(self) -> None:
        a, b, c = capability("A"), capability("B"), capability("C")
        links = [
            a_stored_link(R.COMPOSITION, a, b),
            a_stored_link(R.COMPOSITION, b, c),
            a_stored_link(R.COMPOSITION, c, a),
        ]

        result = build_capability_map([a, b, c], links)

        assert sorted(n.name for n in result.nodes) == ["A", "B", "C"]
        assert len({n.element_id for n in result.nodes}) == 3
        assert any(n.parent_id is None for n in result.nodes)

    def test_a_second_parent_is_kept_aside_not_drawn_twice(self) -> None:
        one, two, child = capability("A"), capability("B"), capability("C")

        result = build_capability_map(
            [one, two, child],
            [a_link(R.COMPOSITION, two, child), a_link(R.AGGREGATION, one, child)],
        )

        assert [n.name for n in result.nodes].count("C") == 1
        assert next(n for n in result.nodes if n.name == "C").parent_id == one.id

    def test_unreadable_maturities_are_named(self) -> None:
        result = build_capability_map([capability("X", maturity_current="3,5")], [])

        assert result.nodes[0].current is None
        assert result.nodes[0].unreadable == ("maturity_current",)
        assert result.unreadable == 1

    def test_only_capabilities_are_drawn(self) -> None:
        result = build_capability_map([application("CRM", maturity_current="2")], [])

        assert result.nodes == ()

    def test_the_counts(self) -> None:
        result = build_capability_map(
            [
                capability("a", maturity_current="1", maturity_target="3"),
                capability("b", maturity_current="1"),
                capability("c"),
            ],
            [],
        )

        assert (result.total, result.assessed, result.targeted) == (3, 2, 1)


class TestTheTimeQuadrant:
    def test_high_technical_and_low_business_fit_is_tolerate(self) -> None:
        assert quadrant_of(business_fit=2, technical_fit=4) is Quadrant.TOLERATE

    def test_both_high_is_invest(self) -> None:
        assert quadrant_of(business_fit=5, technical_fit=4) is Quadrant.INVEST

    def test_high_business_and_low_technical_is_migrate(self) -> None:
        assert quadrant_of(business_fit=4, technical_fit=1) is Quadrant.MIGRATE

    def test_both_low_is_eliminate(self) -> None:
        assert quadrant_of(business_fit=1, technical_fit=2) is Quadrant.ELIMINATE

    def test_the_threshold_is_three_inclusive(self) -> None:
        assert FIT_THRESHOLD == 3
        assert quadrant_of(business_fit=3, technical_fit=3) is Quadrant.INVEST
        assert quadrant_of(business_fit=2, technical_fit=2) is Quadrant.ELIMINATE

    def test_the_quadrants_are_the_vocabulary_of_the_decision(self) -> None:
        assert tuple(q.value for q in Quadrant) == TIME_DECISIONS


class TestThePortfolio:
    def test_an_application_carries_its_scores_and_quadrant(self) -> None:
        (app,) = build_portfolio(
            [application("CRM", business_fit="4", technical_fit="2")]
        ).applications

        assert (app.business_fit, app.technical_fit, app.quadrant) == (4, 2, Quadrant.MIGRATE)

    def test_an_application_missing_a_score_has_no_quadrant(self) -> None:
        result = build_portfolio([application("CRM", business_fit="4")])

        assert result.applications[0].quadrant is None
        assert result.unscored == 1

    def test_a_decision_that_differs_from_the_computed_quadrant_diverges(self) -> None:
        result = build_portfolio(
            [
                application("A", business_fit="5", technical_fit="5", time_decision="Eliminate"),
                application("B", business_fit="5", technical_fit="5", time_decision="invest"),
                application("C", time_decision="migrate"),
            ]
        )

        assert [(a.name, a.decision, a.diverges) for a in result.applications] == [
            ("A", "eliminate", True),
            ("B", "invest", False),
            ("C", "migrate", False),
        ]
        assert result.diverging == 1

    def test_every_application_is_in_exactly_one_cell_of_the_grid(self) -> None:
        apps = [
            application(f"app-{b}-{t}", business_fit=b, technical_fit=t)
            for b in FIT_SCALE
            for t in FIT_SCALE
        ] + [application("twin", business_fit="3", technical_fit="3"), application("bare")]

        result = build_portfolio(apps)

        assert len(result.cells) == len(FIT_SCALE) ** 2
        placed = [i for cell in result.cells for i in cell.application_ids]
        scored = [a.element_id for a in result.applications if a.quadrant is not None]
        assert sorted(placed) == sorted(scored)
        twin = next(c for c in result.cells if (c.business_fit, c.technical_fit) == (3, 3))
        assert len(twin.application_ids) == 2

    def test_the_quadrant_counts(self) -> None:
        result = build_portfolio(
            [
                application("a", business_fit="5", technical_fit="5"),
                application("b", business_fit="1", technical_fit="1"),
                application("c", business_fit="1", technical_fit="1"),
            ]
        )

        assert result.quadrants == {
            Quadrant.TOLERATE: 0,
            Quadrant.INVEST: 1,
            Quadrant.MIGRATE: 0,
            Quadrant.ELIMINATE: 2,
        }

    @pytest.mark.parametrize("raw", ["0", "6", "3,5", "haut"])
    def test_an_unreadable_score_is_named(self, raw: str) -> None:
        result = build_portfolio([application("CRM", business_fit=raw, technical_fit="3")])

        assert result.applications[0].unreadable == ("business_fit",)
        assert result.applications[0].quadrant is None
        assert result.unreadable == 1

    def test_only_application_components_are_in_it(self) -> None:
        assert build_portfolio([standard("PG", business_fit="3")]).applications == ()

    def test_the_threshold_travels_with_the_answer(self) -> None:
        assert build_portfolio([]).threshold == FIT_THRESHOLD
