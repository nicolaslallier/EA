"""The ArchiMate 3.2 metamodel: what an architecture element may be, and how
elements may be connected, and which of them a viewpoint shows.

Framework-free by construction — see `CLAUDE.md`, "Dependency direction".
"""

from ea.domain.archimate.relations import (
    AccessType,
    RelationshipCategory,
    RelationshipType,
)
from ea.domain.archimate.rules import (
    permits,
    permitted_relationships,
    permitted_targets,
    validate_relationship,
)
from ea.domain.archimate.taxonomy import Aspect, ElementKind, ElementType, Layer
from ea.domain.archimate.viewpoints import (
    ALWAYS_PERMITTED,
    VIEWPOINTS,
    Viewpoint,
    ViewpointCategory,
    ViewpointId,
    refuse_types_outside,
    viewpoint_refusal,
)

__all__ = [
    "ALWAYS_PERMITTED",
    "VIEWPOINTS",
    "AccessType",
    "Aspect",
    "ElementKind",
    "ElementType",
    "Layer",
    "RelationshipCategory",
    "RelationshipType",
    "Viewpoint",
    "ViewpointCategory",
    "ViewpointId",
    "permits",
    "permitted_relationships",
    "permitted_targets",
    "refuse_types_outside",
    "validate_relationship",
    "viewpoint_refusal",
]
