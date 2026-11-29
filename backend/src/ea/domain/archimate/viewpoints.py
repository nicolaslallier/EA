"""The example viewpoints of ArchiMate 3.2, Appendix C, as pure data.

A viewpoint says which concepts a view made for a given audience may show
(docs/adr/0081). It is reference data, like the taxonomy: no table holds it, and
a diagram that declares one stores only its identifier.

**Source.** The element lists are transcribed from `viewpoints.xml` of the Archi
project (archimatetool/archi, MIT, `com.archimatetool.model/model/viewpoints.xml`,
last changed in commit 4e1dbf4, 2022-09-19), which implements Appendix C. Its
`$ApplicationElements$`-style groups are expanded with Archi's own layer lists
(`ArchimateModelUtils`), which file every type in the same layer as `taxonomy.py`
(`product` in business, `value` and `meaning` in motivation, `material` in
physical, `gap` in implementation and migration), so a group is `in_layer`. A
viewpoint Archi lists with no concept (`layered`) admits every element. The
identifiers are Archi's, so a model exchanged with it names the same viewpoint
the same way. The stakeholders and concerns are the
standard's wording, not verified against the published text (see the ADR).

**Junction and grouping** are permitted in every viewpoint (`ALWAYS_PERMITTED`),
as in Archi: a connector and a visual grouping model nothing a viewpoint is about.
Location is not: Archi permits it only where Appendix C lists it.

**Relationships.** Appendix C lists elements, not relationships; every viewpoint
here permits the eleven types. The field exists so a narrower one is a data change.

An identifier is never renamed nor removed: `diagrams.viewpoint` stores it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from ea.domain.archimate.relations import RelationshipType
from ea.domain.archimate.taxonomy import ElementType, Layer
from ea.domain.errors import ViewpointViolationError

_E = ElementType


class ViewpointCategory(StrEnum):
    """How Appendix C groups its viewpoints: four kinds of basic ones, then three families."""

    COMPOSITION = "composition"
    SUPPORT = "support"
    COOPERATION = "cooperation"
    REALIZATION = "realization"
    MOTIVATION = "motivation"
    STRATEGY = "strategy"
    IMPLEMENTATION_MIGRATION = "implementation_migration"


class ViewpointId(StrEnum):
    """Every viewpoint of Appendix C. The value is the wire and storage form."""

    ORGANIZATION = "organization"
    APPLICATION_STRUCTURE = "application_structure"
    INFORMATION_STRUCTURE = "information_structure"
    TECHNOLOGY = "technology"
    LAYERED = "layered"
    PHYSICAL = "physical"
    PRODUCT = "product"
    APPLICATION_USAGE = "application_usage"
    TECHNOLOGY_USAGE = "technology_usage"
    BUSINESS_PROCESS_COOPERATION = "business_process_cooperation"
    APPLICATION_COOPERATION = "application_cooperation"
    SERVICE_REALIZATION = "service_realization"
    IMPLEMENTATION_DEPLOYMENT = "implementation_deployment"
    STAKEHOLDER = "stakeholder"
    GOAL_REALIZATION = "goal_realization"
    REQUIREMENTS_REALIZATION = "requirements_realization"
    MOTIVATION = "motivation"
    STRATEGY = "strategy"
    CAPABILITY = "capability"
    VALUE_STREAM = "value_stream"
    OUTCOME_REALIZATION = "outcome_realization"
    RESOURCE = "resource"
    PROJECT = "project"
    MIGRATION = "migration"
    IMPLEMENTATION_MIGRATION = "implementation_migration"


#: Permitted in every viewpoint, as in Archi: they connect or frame, they model nothing.
ALWAYS_PERMITTED: Final = frozenset({_E.JUNCTION, _E.GROUPING})

_EVERY_RELATIONSHIP: Final = frozenset(RelationshipType)


@dataclass(frozen=True, slots=True)
class Viewpoint:
    """One viewpoint: who it is for, what they worry about, and what it may show."""

    id: ViewpointId
    name: str
    category: ViewpointCategory
    stakeholders: tuple[str, ...]
    concerns: tuple[str, ...]
    #: As the standard lists them; `permitted_element_types` adds `ALWAYS_PERMITTED`.
    element_types: frozenset[ElementType]
    relationship_types: frozenset[RelationshipType] = _EVERY_RELATIONSHIP

    @property
    def permitted_element_types(self) -> frozenset[ElementType]:
        return self.element_types | ALWAYS_PERMITTED

    def permits_element(self, element_type: ElementType) -> bool:
        return element_type in self.permitted_element_types

    def permits_relationship(
        self,
        relationship_type: RelationshipType,
        source_type: ElementType,
        target_type: ElementType,
    ) -> bool:
        """A link is shown only if its type is permitted and both its ends are."""
        return (
            relationship_type in self.relationship_types
            and self.permits_element(source_type)
            and self.permits_element(target_type)
        )


# --- Archi's groups, expanded ------------------------------------------------

_STRATEGY = frozenset(ElementType.in_layer(Layer.STRATEGY))
_BUSINESS = frozenset(ElementType.in_layer(Layer.BUSINESS))
_APPLICATION = frozenset(ElementType.in_layer(Layer.APPLICATION))
_TECHNOLOGY = frozenset(ElementType.in_layer(Layer.TECHNOLOGY))
_PHYSICAL = frozenset(ElementType.in_layer(Layer.PHYSICAL))
_MOTIVATION = frozenset(ElementType.in_layer(Layer.MOTIVATION))
_IMPLEMENTATION_MIGRATION = frozenset(ElementType.in_layer(Layer.IMPLEMENTATION_MIGRATION))


def _of(*parts: Iterable[ElementType] | ElementType) -> frozenset[ElementType]:
    found: set[ElementType] = set()
    for part in parts:
        if isinstance(part, ElementType):
            found.add(part)
        else:
            found.update(part)
    return frozenset(found)


_C = ViewpointCategory
_V = ViewpointId

_ENTERPRISE_ARCHITECTS = "enterprise architects"
_MOTIVATION_AUDIENCE = (
    "stakeholders",
    "business managers",
    "enterprise and ICT architects",
    "business analysts",
    "requirements managers",
)
_STRATEGY_AUDIENCE = ("CxOs", "business managers", "enterprise and business architects")
_PROGRAMME_AUDIENCE = (
    "(operational) managers",
    "enterprise and ICT architects",
    "employees",
    "shareholders",
)

_LIBRARY: Final = (
    # --- Basic viewpoints: composition ---------------------------------------
    Viewpoint(
        _V.ORGANIZATION,
        "Organization",
        _C.COMPOSITION,
        (_ENTERPRISE_ARCHITECTS, "process and domain architects", "managers", "employees"),
        ("identification of competencies, authority, and responsibilities",),
        _of(
            _E.BUSINESS_ACTOR,
            _E.BUSINESS_COLLABORATION,
            _E.BUSINESS_INTERFACE,
            _E.BUSINESS_ROLE,
            _E.LOCATION,
        ),
    ),
    Viewpoint(
        _V.APPLICATION_STRUCTURE,
        "Application Structure",
        _C.COMPOSITION,
        (_ENTERPRISE_ARCHITECTS, "process and application architects"),
        ("application structure", "consistency and completeness", "reduction of complexity"),
        _of(
            _E.APPLICATION_COMPONENT,
            _E.APPLICATION_COLLABORATION,
            _E.APPLICATION_INTERFACE,
            _E.DATA_OBJECT,
        ),
    ),
    Viewpoint(
        _V.INFORMATION_STRUCTURE,
        "Information Structure",
        _C.COMPOSITION,
        ("domain and information architects",),
        (
            "structure and dependencies of the used data and information",
            "consistency and completeness",
        ),
        _of(_E.ARTIFACT, _E.BUSINESS_OBJECT, _E.DATA_OBJECT, _E.MEANING, _E.REPRESENTATION),
    ),
    Viewpoint(
        _V.TECHNOLOGY,
        "Technology",
        _C.COMPOSITION,
        ("infrastructure architects", "operational managers"),
        ("stability", "security", "dependencies", "costs of the infrastructure"),
        _of(_TECHNOLOGY, _E.LOCATION),
    ),
    Viewpoint(
        _V.LAYERED,
        "Layered",
        _C.COMPOSITION,
        (_ENTERPRISE_ARCHITECTS, "process, application, infrastructure and domain architects"),
        ("consistency", "reduction of complexity", "impact of change", "flexibility"),
        frozenset(ElementType),
    ),
    Viewpoint(
        _V.PHYSICAL,
        "Physical",
        _C.COMPOSITION,
        ("infrastructure architects", "operational managers"),
        ("relationships and dependencies between the physical environment and IT infrastructure",),
        _of(
            _PHYSICAL,
            _E.COMMUNICATION_NETWORK,
            _E.DEVICE,
            _E.LOCATION,
            _E.NODE,
            _E.PATH,
        ),
    ),
    # --- Basic viewpoints: support -------------------------------------------
    Viewpoint(
        _V.PRODUCT,
        "Product",
        _C.SUPPORT,
        ("product developers", "product managers", "process and domain architects"),
        ("product development", "value offered by the products of the enterprise"),
        _of(
            _APPLICATION,
            _E.ARTIFACT,
            _E.BUSINESS_ACTOR,
            _E.BUSINESS_COLLABORATION,
            _E.BUSINESS_EVENT,
            _E.BUSINESS_FUNCTION,
            _E.BUSINESS_INTERACTION,
            _E.BUSINESS_INTERFACE,
            _E.BUSINESS_OBJECT,
            _E.BUSINESS_PROCESS,
            _E.BUSINESS_ROLE,
            _E.BUSINESS_SERVICE,
            _E.CONTRACT,
            _E.MATERIAL,
            _E.PRODUCT,
            _E.TECHNOLOGY_SERVICE,
            _E.VALUE,
        ),
    ),
    Viewpoint(
        _V.APPLICATION_USAGE,
        "Application Usage",
        _C.SUPPORT,
        (_ENTERPRISE_ARCHITECTS, "process and application architects", "operational managers"),
        ("consistency and completeness", "reduction of complexity"),
        _of(
            _APPLICATION,
            _E.BUSINESS_ACTOR,
            _E.BUSINESS_COLLABORATION,
            _E.BUSINESS_EVENT,
            _E.BUSINESS_FUNCTION,
            _E.BUSINESS_INTERACTION,
            _E.BUSINESS_OBJECT,
            _E.BUSINESS_PROCESS,
            _E.BUSINESS_ROLE,
        ),
    ),
    Viewpoint(
        _V.TECHNOLOGY_USAGE,
        "Technology Usage",
        _C.SUPPORT,
        ("application and infrastructure architects", "operational managers"),
        ("dependencies", "performance", "scalability"),
        _of(
            _TECHNOLOGY,
            _E.APPLICATION_COMPONENT,
            _E.APPLICATION_COLLABORATION,
            _E.APPLICATION_EVENT,
            _E.APPLICATION_FUNCTION,
            _E.APPLICATION_INTERACTION,
            _E.APPLICATION_PROCESS,
        ),
    ),
    # --- Basic viewpoints: cooperation ---------------------------------------
    Viewpoint(
        _V.BUSINESS_PROCESS_COOPERATION,
        "Business Process Cooperation",
        _C.COOPERATION,
        ("process and domain architects", "operational managers"),
        (
            "dependencies between business processes",
            "consistency and completeness",
            "responsibilities",
        ),
        _of(
            _APPLICATION,
            _E.BUSINESS_ACTOR,
            _E.BUSINESS_COLLABORATION,
            _E.BUSINESS_EVENT,
            _E.BUSINESS_FUNCTION,
            _E.BUSINESS_INTERACTION,
            _E.BUSINESS_INTERFACE,
            _E.BUSINESS_OBJECT,
            _E.BUSINESS_PROCESS,
            _E.BUSINESS_ROLE,
            _E.BUSINESS_SERVICE,
            _E.LOCATION,
            _E.REPRESENTATION,
        ),
    ),
    Viewpoint(
        _V.APPLICATION_COOPERATION,
        "Application Cooperation",
        _C.COOPERATION,
        (_ENTERPRISE_ARCHITECTS, "process, application and domain architects"),
        (
            "relationships and dependencies between applications",
            "orchestration and choreography of services",
            "consistency and completeness",
            "reduction of complexity",
        ),
        _of(_APPLICATION, _E.LOCATION),
    ),
    # --- Basic viewpoints: realization ---------------------------------------
    Viewpoint(
        _V.SERVICE_REALIZATION,
        "Service Realization",
        _C.REALIZATION,
        ("process and domain architects", "product and operational managers"),
        ("added value of business processes", "consistency and completeness", "responsibilities"),
        _of(
            _APPLICATION,
            _E.BUSINESS_ACTOR,
            _E.BUSINESS_COLLABORATION,
            _E.BUSINESS_EVENT,
            _E.BUSINESS_FUNCTION,
            _E.BUSINESS_INTERACTION,
            _E.BUSINESS_INTERFACE,
            _E.BUSINESS_OBJECT,
            _E.BUSINESS_PROCESS,
            _E.BUSINESS_ROLE,
            _E.BUSINESS_SERVICE,
            _E.REPRESENTATION,
        ),
    ),
    Viewpoint(
        _V.IMPLEMENTATION_DEPLOYMENT,
        "Implementation and Deployment",
        _C.REALIZATION,
        ("application and domain architects",),
        (
            "structure of application platforms",
            "how they relate to supporting technology",
        ),
        # Deliberate departure from Archi's viewpoints.xml (docs/adr/0081): it leaves out
        # node, device, communication_network and technology_collaboration, which Appendix C
        # lists for this viewpoint; a deployment view without a node cannot be drawn.
        _of(
            _APPLICATION,
            _E.ARTIFACT,
            _E.COMMUNICATION_NETWORK,
            _E.DEVICE,
            _E.NODE,
            _E.PATH,
            _E.SYSTEM_SOFTWARE,
            _E.TECHNOLOGY_COLLABORATION,
            _E.TECHNOLOGY_FUNCTION,
            _E.TECHNOLOGY_INTERACTION,
            _E.TECHNOLOGY_INTERFACE,
            _E.TECHNOLOGY_PROCESS,
            _E.TECHNOLOGY_SERVICE,
        ),
    ),
    # --- Motivation ----------------------------------------------------------
    Viewpoint(
        _V.STAKEHOLDER,
        "Stakeholder",
        _C.MOTIVATION,
        _MOTIVATION_AUDIENCE,
        ("architecture mission and strategy", "motivation"),
        _of(_E.ASSESSMENT, _E.DRIVER, _E.GOAL, _E.OUTCOME, _E.STAKEHOLDER),
    ),
    Viewpoint(
        _V.GOAL_REALIZATION,
        "Goal Realization",
        _C.MOTIVATION,
        _MOTIVATION_AUDIENCE,
        ("architecture mission, strategy and tactics", "motivation"),
        _of(_E.CONSTRAINT, _E.GOAL, _E.OUTCOME, _E.PRINCIPLE, _E.REQUIREMENT),
    ),
    Viewpoint(
        _V.REQUIREMENTS_REALIZATION,
        "Requirements Realization",
        _C.MOTIVATION,
        _MOTIVATION_AUDIENCE,
        ("architecture strategy and tactics", "motivation"),
        _of(
            _E.CONSTRAINT,
            _E.GOAL,
            _E.MEANING,
            _E.OUTCOME,
            _E.PRINCIPLE,
            _E.REQUIREMENT,
            _E.VALUE,
            _STRATEGY,
            _BUSINESS,
            _APPLICATION,
            _TECHNOLOGY,
            _E.LOCATION,
        ),
    ),
    Viewpoint(
        _V.MOTIVATION,
        "Motivation",
        _C.MOTIVATION,
        _MOTIVATION_AUDIENCE,
        ("architecture mission, strategy and tactics", "motivation"),
        _MOTIVATION,
    ),
    # --- Strategy ------------------------------------------------------------
    Viewpoint(
        _V.STRATEGY,
        "Strategy",
        _C.STRATEGY,
        _STRATEGY_AUDIENCE,
        ("strategy development",),
        _of(_STRATEGY, _E.OUTCOME),
    ),
    Viewpoint(
        _V.CAPABILITY,
        "Capability Map",
        _C.STRATEGY,
        _STRATEGY_AUDIENCE,
        ("architecture strategy and tactics", "motivation"),
        _of(_E.CAPABILITY, _E.OUTCOME, _E.RESOURCE),
    ),
    Viewpoint(
        _V.VALUE_STREAM,
        "Value Stream",
        _C.STRATEGY,
        _STRATEGY_AUDIENCE,
        ("development of business strategy", "value creation for stakeholders"),
        _of(_E.CAPABILITY, _E.OUTCOME, _E.STAKEHOLDER, _E.VALUE_STREAM),
    ),
    Viewpoint(
        _V.OUTCOME_REALIZATION,
        "Outcome Realization",
        _C.STRATEGY,
        _STRATEGY_AUDIENCE,
        ("business-oriented results",),
        _of(
            _E.CAPABILITY,
            _E.MEANING,
            _E.OUTCOME,
            _E.RESOURCE,
            _E.VALUE,
            _E.VALUE_STREAM,
            _BUSINESS,
            _APPLICATION,
            _TECHNOLOGY,
            _E.LOCATION,
        ),
    ),
    Viewpoint(
        _V.RESOURCE,
        "Resource Map",
        _C.STRATEGY,
        _STRATEGY_AUDIENCE,
        ("architecture strategy and tactics", "motivation"),
        _of(_E.CAPABILITY, _E.RESOURCE, _E.WORK_PACKAGE),
    ),
    # --- Implementation and migration ----------------------------------------
    Viewpoint(
        _V.PROJECT,
        "Project",
        _C.IMPLEMENTATION_MIGRATION,
        _PROGRAMME_AUDIENCE,
        ("architecture vision and policies", "motivation"),
        _of(
            _E.BUSINESS_ACTOR,
            _E.BUSINESS_ROLE,
            _E.DELIVERABLE,
            _E.GOAL,
            _E.IMPLEMENTATION_EVENT,
            _E.OUTCOME,
            _E.WORK_PACKAGE,
        ),
    ),
    Viewpoint(
        _V.MIGRATION,
        "Migration",
        _C.IMPLEMENTATION_MIGRATION,
        (
            _ENTERPRISE_ARCHITECTS,
            "process, application, infrastructure and domain architects",
            "employees",
            "shareholders",
        ),
        ("history of models",),
        _of(_E.GAP, _E.PLATEAU),
    ),
    Viewpoint(
        _V.IMPLEMENTATION_MIGRATION,
        "Implementation and Migration",
        _C.IMPLEMENTATION_MIGRATION,
        _PROGRAMME_AUDIENCE,
        ("architecture vision and policies", "motivation", "consistency of the migration path"),
        _of(
            _BUSINESS,
            _APPLICATION,
            _TECHNOLOGY,
            _IMPLEMENTATION_MIGRATION,
            _E.CONSTRAINT,
            _E.GOAL,
            _E.LOCATION,
            _E.REQUIREMENT,
        ),
    ),
)

#: The library, by identifier, in the order of Appendix C.
VIEWPOINTS: Final[Mapping[ViewpointId, Viewpoint]] = {vp.id: vp for vp in _LIBRARY}


def viewpoint_refusal(viewpoint: Viewpoint, refused: Sequence[str], what: str) -> str:
    """Names the viewpoint, the refused types and how many: never an element's name."""
    return (
        f"the viewpoint {viewpoint.id.value!r} does not admit "
        f"{', '.join(sorted(set(refused)))} ({len(refused)} {what})"
    )


def refuse_types_outside(
    viewpoint: ViewpointId | None, element_types: Sequence[ElementType], what: str = "box(es)"
) -> None:
    """Raise `ViewpointViolationError` when a viewpoint is declared and a type is not in it."""
    if viewpoint is None:
        return
    declared = VIEWPOINTS[viewpoint]
    refused = [t.value for t in element_types if not declared.permits_element(t)]
    if refused:
        raise ViewpointViolationError(viewpoint_refusal(declared, refused, what))
