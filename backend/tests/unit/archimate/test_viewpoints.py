"""The viewpoints of Appendix C are reference data, so they are checked as data.

The identifiers are stored in `diagrams.viewpoint`: renaming one is a data
migration, which is why the full list of wire values is written out below.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from ea.domain.archimate import (
    ALWAYS_PERMITTED,
    VIEWPOINTS,
    ElementType,
    Layer,
    RelationshipType,
    Viewpoint,
    ViewpointCategory,
    ViewpointId,
)

_E = ElementType


def test_every_viewpoint_id_has_an_entry_and_no_entry_is_extra() -> None:
    assert set(VIEWPOINTS) == set(ViewpointId)
    for key, viewpoint in VIEWPOINTS.items():
        assert viewpoint.id is key


def test_there_are_twenty_five_viewpoints() -> None:
    """Appendix C of ArchiMate 3.2 — 13 basic ones, 4 motivation, 5 strategy, 3 migration."""
    assert len(VIEWPOINTS) == 25


def test_ids_are_stable_wire_values() -> None:
    """The value is a column value: renaming one breaks every diagram that declared it."""
    assert sorted(v.value for v in ViewpointId) == sorted(
        [
            "organization",
            "application_structure",
            "information_structure",
            "technology",
            "layered",
            "physical",
            "product",
            "application_usage",
            "technology_usage",
            "business_process_cooperation",
            "application_cooperation",
            "service_realization",
            "implementation_deployment",
            "stakeholder",
            "goal_realization",
            "requirements_realization",
            "motivation",
            "strategy",
            "capability",
            "value_stream",
            "outcome_realization",
            "resource",
            "project",
            "migration",
            "implementation_migration",
        ]
    )


def test_every_viewpoint_names_stakeholders_concerns_and_elements() -> None:
    for viewpoint in VIEWPOINTS.values():
        assert viewpoint.name
        assert viewpoint.stakeholders
        assert viewpoint.concerns
        assert viewpoint.element_types


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        (
            ViewpointCategory.COMPOSITION,
            {
                "organization",
                "application_structure",
                "information_structure",
                "technology",
                "layered",
                "physical",
            },
        ),
        (
            ViewpointCategory.SUPPORT,
            {"product", "application_usage", "technology_usage"},
        ),
        (
            ViewpointCategory.COOPERATION,
            {"business_process_cooperation", "application_cooperation"},
        ),
        (
            ViewpointCategory.REALIZATION,
            {"service_realization", "implementation_deployment"},
        ),
        (
            ViewpointCategory.MOTIVATION,
            {"stakeholder", "goal_realization", "requirements_realization", "motivation"},
        ),
        (
            ViewpointCategory.STRATEGY,
            {"strategy", "capability", "value_stream", "outcome_realization", "resource"},
        ),
        (
            ViewpointCategory.IMPLEMENTATION_MIGRATION,
            {"project", "migration", "implementation_migration"},
        ),
    ],
)
def test_a_category_holds_its_viewpoints(category: ViewpointCategory, expected: set[str]) -> None:
    assert {v.id.value for v in VIEWPOINTS.values() if v.category is category} == expected


@pytest.mark.parametrize("viewpoint", list(ViewpointId))
def test_junction_and_grouping_are_permitted_everywhere(viewpoint: ViewpointId) -> None:
    assert frozenset({_E.JUNCTION, _E.GROUPING}) == ALWAYS_PERMITTED
    for element_type in ALWAYS_PERMITTED:
        assert VIEWPOINTS[viewpoint].permits_element(element_type)
        assert element_type in VIEWPOINTS[viewpoint].permitted_element_types


def test_location_is_not_permitted_everywhere() -> None:
    assert not VIEWPOINTS[ViewpointId.STAKEHOLDER].permits_element(_E.LOCATION)
    assert VIEWPOINTS[ViewpointId.ORGANIZATION].permits_element(_E.LOCATION)


def test_the_organization_viewpoint_admits_an_actor_and_not_a_node() -> None:
    organization = VIEWPOINTS[ViewpointId.ORGANIZATION]
    assert organization.permits_element(_E.BUSINESS_ACTOR)
    assert not organization.permits_element(_E.NODE)


def test_the_layered_viewpoint_admits_every_element() -> None:
    assert VIEWPOINTS[ViewpointId.LAYERED].permitted_element_types == frozenset(ElementType)


def test_a_layer_group_is_expanded() -> None:
    """`$ApplicationElements$` of Archi: the nine application types."""
    cooperation = VIEWPOINTS[ViewpointId.APPLICATION_COOPERATION]
    assert set(ElementType.in_layer(Layer.APPLICATION)) <= cooperation.element_types
    assert not cooperation.permits_element(_E.BUSINESS_PROCESS)


def test_every_viewpoint_permits_the_eleven_relationship_types() -> None:
    for viewpoint in VIEWPOINTS.values():
        assert viewpoint.relationship_types == frozenset(RelationshipType)


def test_a_relationship_is_permitted_only_between_two_permitted_ends() -> None:
    organization = VIEWPOINTS[ViewpointId.ORGANIZATION]
    assert organization.permits_relationship(
        RelationshipType.ASSIGNMENT, _E.BUSINESS_ACTOR, _E.BUSINESS_ROLE
    )
    assert not organization.permits_relationship(
        RelationshipType.ASSOCIATION, _E.BUSINESS_ACTOR, _E.NODE
    )
    assert not organization.permits_relationship(
        RelationshipType.ASSOCIATION, _E.NODE, _E.BUSINESS_ACTOR
    )


def test_a_restricted_relationship_type_is_refused() -> None:
    narrowed: Viewpoint = replace(
        VIEWPOINTS[ViewpointId.ORGANIZATION],
        relationship_types=frozenset({RelationshipType.ASSIGNMENT}),
    )
    assert narrowed.permits_relationship(
        RelationshipType.ASSIGNMENT, _E.BUSINESS_ACTOR, _E.BUSINESS_ROLE
    )
    assert not narrowed.permits_relationship(
        RelationshipType.ASSOCIATION, _E.BUSINESS_ACTOR, _E.BUSINESS_ROLE
    )
