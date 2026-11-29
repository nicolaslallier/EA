"""The `Maison` starter model of `docs/modeles/maison/` (docs/adr/0091).

The files are imported by a person through *Échanges*, so nothing here runs them: this
suite reads them the way the import does (`parse_csv`, the profile and template
validators) and holds them to three promises. Every type and every link is one the
metamodel permits — read from `domain/archimate`, never asserted from memory. The two
sets fit together: the strategy set only names elements of its own or of the motivation
set, which is imported first. And **nothing personal is versioned**: no figure anywhere in
the sets (identifiers, names, descriptions, property keys and values, links included) but a
`progress` of `0`, none in the texts of the profile and the template, and every file of the
folder frozen by its SHA-256 — changing one is a deliberate edit of `FROZEN`, read in review.
Real goals, amounts and dates are typed into EA, never into this repository.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ea.api.schemas import DiagramTemplateCreate, ProfileDocument
from ea.domain.analytics import ANALYTIC_PROPERTIES, GOAL_STATUSES, read_number, read_rank
from ea.domain.archimate import ElementType, RelationshipType
from ea.domain.archimate.rules import permitted_relationships
from ea.domain.archimate.viewpoints import ViewpointId, refuse_types_outside
from ea.domain.diagram_templates import MAX_SLOTS, MAX_TEMPLATE_LINKS, check_body, parse_body
from ea.domain.exchange import ExchangeElement, ExchangeModel, ExchangeRelationship
from ea.domain.profiles import PropertyKind, profile_from_document
from ea.domain.timeline import validate_lifespan_properties
from ea.formats.csv_files import parse_csv

MODEL = Path(__file__).parents[3] / "docs" / "modeles" / "maison"
#: In the order they are imported: the strategy set links to the motivation set.
SETS = ("motivation", "strategie")
FIGURE = re.compile(r"[0-9]")
#: The folder, file by file, and the SHA-256 of each: a whitelist of its exact content.
FROZEN: dict[str, str] = {
    "LISEZMOI.md": "8881b43384694c58bdc9a00fe7bb9195dcbbad5f0dbfb2f56eacd2dca285ecfd",
    "modele-de-diagramme.json": "bff3d4cbf1ab0aacc3c90fcf1166283217955674da08abf2f0f9c982c04d250c",
    "motivation/elements.csv": "fb60cd6f1f299d3e254ecf085493f3784b65ef68cb14accf89ee70a78a6f6c94",
    "motivation/properties.csv": "d01d9ee548fad28211e82d0a914cd6f161ebc6add94d2f1b1bd1299c135e0a6a",
    "motivation/relations.csv": "f29beff1f89ddf182675997fc8a2cdfcd7a5fe247fb13799e5488d4d2992a3b9",
    "profil-maison.json": "3f4ad4eb2655468334c5d3e770e177ed6a9b9ae386459b0bb3dbd42bd4d4e56b",
    "strategie/elements.csv": "382991184db24241ffa3403d6c6a29e1a1679ed3f88c7494026ab06df4da2563",
    "strategie/properties.csv": "3bdc77e1307adf9be51216d5348b5b44de675574f92c2156b25400b5e6232764",
    "strategie/relations.csv": "7d2eb90bb5e9b7672b1380549d947aeaddf79d0557d74692304b09096e2b0129",
}
NOW = datetime(2026, 11, 29, tzinfo=UTC)


def read_set(name: str) -> ExchangeModel:
    folder = MODEL / name
    return parse_csv(
        (folder / "elements.csv").read_bytes(),
        (folder / "relations.csv").read_bytes(),
        (folder / "properties.csv").read_bytes(),
    )


@pytest.fixture(scope="module")
def sets() -> dict[str, ExchangeModel]:
    return {name: read_set(name) for name in SETS}


def every_element(sets: dict[str, ExchangeModel]) -> list[ExchangeElement]:
    return [element for name in SETS for element in sets[name].elements]


def every_link(sets: dict[str, ExchangeModel]) -> list[ExchangeRelationship]:
    return [link for name in SETS for link in sets[name].relationships]


def load_json(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((MODEL / name).read_text(encoding="utf-8"))
    return loaded


class TestTheSetsRead:
    @pytest.mark.parametrize("name", SETS)
    def test_every_row_reads_and_nothing_is_said_about_it(
        self, sets: dict[str, ExchangeModel], name: str
    ) -> None:
        model = sets[name]

        assert model.unreadable == ()
        assert [issue.code for issue in model.issues] == []
        assert model.elements and model.relationships

    def test_an_identifier_names_one_thing_across_both_sets(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        ids = [e.identifier for e in every_element(sets)] + [r.identifier for r in every_link(sets)]
        assert [i for i, n in Counter(ids).items() if n > 1] == []

    def test_a_name_is_used_once_per_type_as_the_catalogue_requires(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        keys = Counter((e.element_type, e.name.strip().lower()) for e in every_element(sets))
        assert [key for key, n in keys.items() if n > 1] == []

    def test_no_application_component_it_comes_from_the_repositories(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        types = {e.element_type for e in every_element(sets)}
        assert ElementType.APPLICATION_COMPONENT not in types
        assert types == {
            ElementType.STAKEHOLDER,
            ElementType.DRIVER,
            ElementType.GOAL,
            ElementType.OUTCOME,
            ElementType.PRINCIPLE,
            ElementType.CAPABILITY,
            ElementType.COURSE_OF_ACTION,
        }


class TestEveryLinkIsOneTheMetamodelPermits:
    def test_each_end_is_in_its_own_set_or_in_one_imported_before(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        known: set[str] = set()
        for name in SETS:
            known |= {e.identifier for e in sets[name].elements}
            loose = [
                link.identifier
                for link in sets[name].relationships
                if link.source not in known or link.target not in known
            ]
            assert loose == [], name

    def test_each_link_is_permitted_between_its_two_types(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        types = {e.identifier: e.element_type for e in every_element(sets)}
        refused = [
            link.identifier
            for link in every_link(sets)
            if link.relationship_type
            not in permitted_relationships(types[link.source], types[link.target])
        ]
        assert refused == []

    def test_the_chain_is_the_one_the_adr_records(self, sets: dict[str, ExchangeModel]) -> None:
        types = {e.identifier: e.element_type for e in every_element(sets)}
        chain = {
            (types[link.source], link.relationship_type, types[link.target])
            for link in every_link(sets)
        }
        assert chain == {
            (ElementType.STAKEHOLDER, RelationshipType.ASSOCIATION, ElementType.DRIVER),
            (ElementType.DRIVER, RelationshipType.INFLUENCE, ElementType.GOAL),
            (ElementType.OUTCOME, RelationshipType.REALIZATION, ElementType.GOAL),
            (ElementType.COURSE_OF_ACTION, RelationshipType.REALIZATION, ElementType.OUTCOME),
            (ElementType.CAPABILITY, RelationshipType.REALIZATION, ElementType.COURSE_OF_ACTION),
            (ElementType.CAPABILITY, RelationshipType.REALIZATION, ElementType.PRINCIPLE),
        }

    def test_a_capability_realizes_a_course_of_action_and_does_not_aggregate_into_one(
        self,
    ) -> None:
        """Archi's 3.2 matrix (docs/adr/0091): realization, never aggregation, either way."""
        allowed = permitted_relationships(ElementType.CAPABILITY, ElementType.COURSE_OF_ACTION)
        assert RelationshipType.REALIZATION in allowed

    def test_no_containment_between_strategy_elements_is_used(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        containment = {RelationshipType.AGGREGATION, RelationshipType.COMPOSITION}
        contained = [
            link.identifier for link in every_link(sets) if link.relationship_type in containment
        ]
        assert contained == []

    def test_no_element_is_left_without_a_link(self, sets: dict[str, ExchangeModel]) -> None:
        linked = {end for link in every_link(sets) for end in (link.source, link.target)}
        assert [e.name for e in every_element(sets) if e.identifier not in linked] == []


class TestNothingPersonalIsVersioned:
    """Open question 5 of the programme: `Maison` is readable by every account of the realm."""

    def test_the_folder_holds_exactly_the_frozen_files(self) -> None:
        found = sorted(str(path.relative_to(MODEL)) for path in MODEL.rglob("*") if path.is_file())
        assert found == sorted(FROZEN)

    @pytest.mark.parametrize("name", sorted(FROZEN))
    def test_each_file_is_the_one_reviewed(self, name: str) -> None:
        assert hashlib.sha256((MODEL / name).read_bytes()).hexdigest() == FROZEN[name]

    def test_no_figure_in_an_identifier_a_name_a_description_or_a_documentation(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        texts = [
            text
            for e in every_element(sets)
            for text in (e.identifier, e.name, e.description, e.documentation)
        ] + [text for link in every_link(sets) for text in (link.identifier, link.name)]
        assert [text for text in texts if FIGURE.search(text)] == []

    def test_no_figure_in_a_property_of_a_link(self, sets: dict[str, ExchangeModel]) -> None:
        figures = [
            (link.identifier, key)
            for link in every_link(sets)
            for key, value in link.properties.items()
            if FIGURE.search(key) or FIGURE.search(value)
        ]
        assert figures == []

    def test_no_figure_in_a_property_but_a_progress_of_zero(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        figures = [
            (e.name, key)
            for e in every_element(sets)
            for key, value in e.properties.items()
            if FIGURE.search(key) or (FIGURE.search(value) and (key, value) != ("progress", "0"))
        ]
        assert figures == []

    def test_every_goal_starts_at_zero_and_not_started(
        self, sets: dict[str, ExchangeModel]
    ) -> None:
        goals = [e for e in every_element(sets) if e.element_type is ElementType.GOAL]

        assert goals
        assert {e.properties.get("progress") for e in goals} == {"0"}
        assert {e.properties.get("goal_status") for e in goals} == {GOAL_STATUSES[0]}

    def test_no_date_is_versioned(self, sets: dict[str, ExchangeModel]) -> None:
        dated = [
            e.name for e in every_element(sets) if {"valid_from", "valid_until"} & set(e.properties)
        ]
        assert dated == []

    @pytest.mark.parametrize("name", ["profil-maison.json", "modele-de-diagramme.json"])
    def test_no_figure_in_the_texts_of_the_profile_and_the_template(self, name: str) -> None:
        texts: list[str] = []

        def walk(node: object, key: str = "") -> None:
            if isinstance(node, dict):
                texts.extend(node)
                if node.get("key") == "progress":  # the one list of figures: percentages
                    node = {k: v for k, v in node.items() if k != "allowed_values"}
                for k, v in node.items():
                    walk(v, k)
            elif isinstance(node, list):
                for v in node:
                    walk(v, key)
            elif isinstance(node, str) and key not in {"template", "colour"}:
                texts.append(node)

        walk(load_json(name))
        assert texts
        assert [text for text in texts if FIGURE.search(text)] == []


class TestTheSetMeetsTheRulesOfTheDeployment:
    def test_every_element_has_a_description(self, sets: dict[str, ExchangeModel]) -> None:
        assert [e.name for e in every_element(sets) if not e.description.strip()] == []

    def test_a_principle_states_itself_and_its_reason(self, sets: dict[str, ExchangeModel]) -> None:
        """The deployment's `EA_QUALITY_REQUIRED` asks `statement` and `rationale` of one."""
        principles = [e for e in every_element(sets) if e.element_type is ElementType.PRINCIPLE]
        assert principles
        for principle in principles:
            assert principle.properties.get("statement", "").strip(), principle.name
            assert principle.properties.get("rationale", "").strip(), principle.name

    def test_every_analytic_value_reads(self, sets: dict[str, ExchangeModel]) -> None:
        unreadable = [
            (e.name, key)
            for e in every_element(sets)
            for key, value in e.properties.items()
            if key in ANALYTIC_PROPERTIES
            and read_rank(key, value) is None
            and read_number(value) is None
        ]
        assert unreadable == []

    def test_the_properties_pass_the_rules_of_time(self, sets: dict[str, ExchangeModel]) -> None:
        for element in every_element(sets):
            assert validate_lifespan_properties(element.properties) == element.properties


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    return ProfileDocument.model_validate(load_json("profil-maison.json")).model_dump(mode="python")


@pytest.fixture(scope="module")
def request_body() -> DiagramTemplateCreate:
    return DiagramTemplateCreate.model_validate(load_json("modele-de-diagramme.json"))


class TestTheProfile:
    def test_it_is_a_document_the_import_accepts(self, document: dict[str, Any]) -> None:
        profile = profile_from_document(document, now=NOW)

        assert profile.name == "Maison"
        assert [(s.name, s.base_type) for s in profile.stereotypes] == [
            ("Objectif personnel", ElementType.GOAL)
        ]

    def test_the_status_it_offers_is_the_one_the_dashboard_reads(
        self, document: dict[str, Any]
    ) -> None:
        props = {
            p.key: p for p in profile_from_document(document, now=NOW).stereotypes[0].properties
        }

        assert props["goal_status"].kind is PropertyKind.ENUM
        assert props["goal_status"].allowed_values == GOAL_STATUSES
        assert props["goal_status"].required and props["progress"].required

    def test_every_progress_it_offers_is_a_percentage(self, document: dict[str, Any]) -> None:
        props = {
            p.key: p for p in profile_from_document(document, now=NOW).stereotypes[0].properties
        }
        values = [read_number(v) for v in props["progress"].allowed_values]

        assert values[0] == 0 and values[-1] == 100
        assert all(v is not None and 0 <= v <= 100 for v in values)

    def test_the_starter_goals_fit_the_profile(
        self, sets: dict[str, ExchangeModel], document: dict[str, Any]
    ) -> None:
        stereotype = profile_from_document(document, now=NOW).stereotypes[0]
        for goal in (e for e in every_element(sets) if e.element_type is ElementType.GOAL):
            for prop in stereotype.properties:
                value = goal.properties.get(prop.key)
                assert value is not None or not prop.required, (goal.name, prop.key)
                if value is not None and prop.kind is PropertyKind.ENUM:
                    assert value in prop.allowed_values, (goal.name, prop.key)


class TestTheDiagramTemplate:
    def test_it_is_a_body_the_library_accepts(self, request_body: DiagramTemplateCreate) -> None:
        body = parse_body(request_body.body.raw())
        check_body(body)

        assert len(body.slots) <= MAX_SLOTS and len(body.links) <= MAX_TEMPLATE_LINKS

    def test_its_links_are_the_chain_and_the_application_realizing_a_capability(
        self, sets: dict[str, ExchangeModel], request_body: DiagramTemplateCreate
    ) -> None:
        body = parse_body(request_body.body.raw())
        slot_type = {slot.key: slot.element_type for slot in body.slots}
        drawn = {
            (slot_type[link.source_key], link.relationship_type, slot_type[link.target_key])
            for link in body.links
        }
        types = {e.identifier: e.element_type for e in every_element(sets)}
        imported = {
            (types[link.source], link.relationship_type, types[link.target])
            for link in every_link(sets)
        }

        assert drawn - imported == {
            (
                ElementType.APPLICATION_COMPONENT,
                RelationshipType.REALIZATION,
                ElementType.CAPABILITY,
            )
        }
        assert imported <= drawn

    def test_the_layered_viewpoint_admits_every_slot(
        self, request_body: DiagramTemplateCreate
    ) -> None:
        body = parse_body(request_body.body.raw())
        refuse_types_outside(ViewpointId.LAYERED, [slot.element_type for slot in body.slots])
