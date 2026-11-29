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


ALL = [t.value for t in ElementType]

#: The element types each viewpoint lists, transcribed from Archi's viewpoints.xml (commit
#: 4e1dbf4e, its groups expanded), before ALWAYS_PERMITTED is added. A change here is a
#: change of what diagrams accept: it is made on purpose, with its reason, or not at all.
EXPECTED_ELEMENT_TYPES: dict[str, list[str]] = {
    "organization": [
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_interface",
        "location",
    ],
    "application_structure": [
        "application_component",
        "application_collaboration",
        "application_interface",
        "data_object",
    ],
    "information_structure": [
        "meaning",
        "business_object",
        "representation",
        "data_object",
        "artifact",
    ],
    "technology": [
        "node",
        "device",
        "system_software",
        "technology_collaboration",
        "technology_interface",
        "path",
        "communication_network",
        "technology_function",
        "technology_process",
        "technology_interaction",
        "technology_event",
        "technology_service",
        "artifact",
        "location",
    ],
    # Archi lists no concept for it: every type, the ALL row below.
    "layered": ALL,
    "physical": [
        "node",
        "device",
        "path",
        "communication_network",
        "equipment",
        "facility",
        "distribution_network",
        "material",
        "location",
    ],
    "product": [
        "value",
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_interface",
        "business_process",
        "business_function",
        "business_interaction",
        "business_event",
        "business_service",
        "business_object",
        "contract",
        "product",
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
        "technology_service",
        "artifact",
        "material",
    ],
    "application_usage": [
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_process",
        "business_function",
        "business_interaction",
        "business_event",
        "business_object",
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
    ],
    "technology_usage": [
        "application_component",
        "application_collaboration",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "node",
        "device",
        "system_software",
        "technology_collaboration",
        "technology_interface",
        "path",
        "communication_network",
        "technology_function",
        "technology_process",
        "technology_interaction",
        "technology_event",
        "technology_service",
        "artifact",
    ],
    "business_process_cooperation": [
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_interface",
        "business_process",
        "business_function",
        "business_interaction",
        "business_event",
        "business_service",
        "business_object",
        "representation",
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
        "location",
    ],
    "application_cooperation": [
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
        "location",
    ],
    "service_realization": [
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_interface",
        "business_process",
        "business_function",
        "business_interaction",
        "business_event",
        "business_service",
        "business_object",
        "representation",
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
    ],
    # Deliberate departure from Archi (docs/adr/0081): its viewpoints.xml leaves out
    # node, device, communication_network and technology_collaboration, which Appendix C
    # lists here; a deployment viewpoint without a node cannot be drawn.
    "implementation_deployment": [
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
        "system_software",
        "technology_interface",
        "path",
        "technology_function",
        "technology_process",
        "technology_interaction",
        "technology_service",
        "artifact",
        "node",
        "device",
        "communication_network",
        "technology_collaboration",
    ],
    "stakeholder": ["stakeholder", "driver", "assessment", "goal", "outcome"],
    "goal_realization": ["goal", "outcome", "principle", "requirement", "constraint"],
    "requirements_realization": [
        "goal",
        "outcome",
        "principle",
        "requirement",
        "constraint",
        "meaning",
        "value",
        "resource",
        "capability",
        "course_of_action",
        "value_stream",
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_interface",
        "business_process",
        "business_function",
        "business_interaction",
        "business_event",
        "business_service",
        "business_object",
        "contract",
        "representation",
        "product",
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
        "node",
        "device",
        "system_software",
        "technology_collaboration",
        "technology_interface",
        "path",
        "communication_network",
        "technology_function",
        "technology_process",
        "technology_interaction",
        "technology_event",
        "technology_service",
        "artifact",
        "location",
    ],
    "motivation": [
        "stakeholder",
        "driver",
        "assessment",
        "goal",
        "outcome",
        "principle",
        "requirement",
        "constraint",
        "meaning",
        "value",
    ],
    "strategy": ["outcome", "resource", "capability", "course_of_action", "value_stream"],
    "capability": ["outcome", "resource", "capability"],
    "value_stream": ["stakeholder", "outcome", "capability", "value_stream"],
    "outcome_realization": [
        "outcome",
        "meaning",
        "value",
        "resource",
        "capability",
        "value_stream",
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_interface",
        "business_process",
        "business_function",
        "business_interaction",
        "business_event",
        "business_service",
        "business_object",
        "contract",
        "representation",
        "product",
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
        "node",
        "device",
        "system_software",
        "technology_collaboration",
        "technology_interface",
        "path",
        "communication_network",
        "technology_function",
        "technology_process",
        "technology_interaction",
        "technology_event",
        "technology_service",
        "artifact",
        "location",
    ],
    "resource": ["resource", "capability", "work_package"],
    "project": [
        "goal",
        "outcome",
        "business_actor",
        "business_role",
        "work_package",
        "deliverable",
        "implementation_event",
    ],
    "migration": ["plateau", "gap"],
    "implementation_migration": [
        "goal",
        "requirement",
        "constraint",
        "business_actor",
        "business_role",
        "business_collaboration",
        "business_interface",
        "business_process",
        "business_function",
        "business_interaction",
        "business_event",
        "business_service",
        "business_object",
        "contract",
        "representation",
        "product",
        "application_component",
        "application_collaboration",
        "application_interface",
        "application_function",
        "application_interaction",
        "application_process",
        "application_event",
        "application_service",
        "data_object",
        "node",
        "device",
        "system_software",
        "technology_collaboration",
        "technology_interface",
        "path",
        "communication_network",
        "technology_function",
        "technology_process",
        "technology_interaction",
        "technology_event",
        "technology_service",
        "artifact",
        "work_package",
        "deliverable",
        "implementation_event",
        "plateau",
        "gap",
        "location",
    ],
}


def test_the_table_names_every_viewpoint() -> None:
    assert set(EXPECTED_ELEMENT_TYPES) == {v.value for v in ViewpointId}


@pytest.mark.parametrize("viewpoint", list(ViewpointId))
def test_each_viewpoint_lists_exactly_its_element_types(viewpoint: ViewpointId) -> None:
    assert sorted(t.value for t in VIEWPOINTS[viewpoint].element_types) == sorted(
        EXPECTED_ELEMENT_TYPES[viewpoint.value]
    )


def test_implementation_deployment_admits_the_nodes_archi_leaves_out() -> None:
    deployment = VIEWPOINTS[ViewpointId.IMPLEMENTATION_DEPLOYMENT]
    for element_type in (
        _E.NODE,
        _E.DEVICE,
        _E.COMMUNICATION_NETWORK,
        _E.TECHNOLOGY_COLLABORATION,
    ):
        assert deployment.permits_element(element_type), element_type
