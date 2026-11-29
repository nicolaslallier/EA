"""The TOGAF Architecture Repository as a tree of packages, and the TOGAF profile.

Reference data, like the taxonomy: the eight components of the Architecture Repository of the
TOGAF Standard, 10th Edition (C220, *Introduction and Core Concepts*, §3.11, figure 3-5), with the
three levels of the Architecture Landscape below it, filed as packages; and the profile "TOGAF",
whose stereotypes label a `principle` and a `stakeholder` with the properties TOGAF expects
on them (docs/adr/0082), and a `capability`, an `application_component` and the technology
standards with the keys the radar, the capability map and the TIME portfolio read
(docs/adr/0085).

A package carries no ArchiMate meaning (docs/adr/0042): this tree only files what an architect
models. The names are TOGAF's own, in English, because they are what is looked for in the
standard; the descriptions are French. **A name is never changed here**: the planning matches
by name, so renaming one would make the next run create a second package beside the first.

Nothing here imports a framework or a driver, per `CLAUDE.md`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from ea.domain.analytics import FIT_SCALE, MATURITY_SCALE, STANDARD_STATUSES, TIME_DECISIONS
from ea.domain.archimate import ElementType
from ea.domain.packages import Package, validate_package_name
from ea.domain.profiles import (
    MAX_PROPERTY_VALUE_LENGTH,
    PROFILE_FORMAT,
    IconKey,
    Profile,
    PropertyKind,
    StereotypeProperty,
)

DEFAULT_ROOT_NAME: Final = "Architecture Repository"
TOGAF_PROFILE_NAME: Final = "TOGAF"


@dataclass(frozen=True, slots=True)
class RepositoryNode:
    """One package of the skeleton: its TOGAF name, a sentence, what goes below it."""

    name: str
    description: str
    children: tuple[RepositoryNode, ...] = ()


LANDSCAPE_LEVELS: Final = (
    "Strategic Architectures",
    "Segment Architectures",
    "Capability Architectures",
)

REPOSITORY_TREE: Final[tuple[RepositoryNode, ...]] = (
    RepositoryNode(
        "Architecture Metamodel",
        "L'application du cadre d'architecture propre à l'organisation, dont le métamodèle du "
        "contenu.",
    ),
    RepositoryNode(
        "Architecture Capability",
        "Les paramètres, structures et processus qui soutiennent la gouvernance du référentiel.",
    ),
    RepositoryNode(
        "Architecture Landscape",
        "La représentation des actifs déployés dans l'entreprise à un moment donné, à plusieurs "
        "niveaux d'abstraction.",
        (
            RepositoryNode(
                "Strategic Architectures",
                "Vue d'ensemble de long terme, pour la direction et la planification.",
            ),
            RepositoryNode(
                "Segment Architectures",
                "Portefeuilles de programmes et d'initiatives d'un domaine de l'entreprise.",
            ),
            RepositoryNode(
                "Capability Architectures",
                "Le détail d'une capacité livrée, au niveau d'un projet.",
            ),
        ),
    ),
    RepositoryNode(
        "Standards Library",
        "Les normes auxquelles les nouvelles architectures doivent se conformer : normes "
        "d'industrie, produits et services retenus, services partagés déjà en place.",
    ),
    RepositoryNode(
        "Reference Library",
        "Lignes directrices, gabarits, patrons et autres références réutilisables pour "
        "accélérer les nouvelles architectures.",
    ),
    RepositoryNode(
        "Governance Repository",
        "La trace de l'activité de gouvernance dans toute l'entreprise.",
    ),
    RepositoryNode(
        "Architecture Requirements Repository",
        "Les exigences d'architecture autorisées, convenues avec l'Architecture Board.",
    ),
    RepositoryNode(
        "Solutions Landscape",
        "Les briques de solution (SBB) planifiées ou déployées qui soutiennent l'Architecture "
        "Landscape.",
    ),
)

REPOSITORY_COMPONENTS: Final = tuple(node.name for node in REPOSITORY_TREE)

ROOT_DESCRIPTION: Final = (
    "Architecture Repository TOGAF 10 : les huit composants du référentiel, créés par EA."
)


def repository_names(root_name: str) -> tuple[str, ...]:
    """Every name the skeleton holds, the root's included, in no particular order."""
    names = [root_name.strip()]
    for node in REPOSITORY_TREE:
        names.append(node.name)
        names.extend(child.name for child in node.children)
    return tuple(names)


@dataclass(frozen=True, slots=True)
class PlannedPackage:
    """One package of the skeleton: there already (`existing_id`), or to create."""

    path: tuple[str, ...]
    description: str
    existing_id: UUID | None

    @property
    def name(self) -> str:
        return self.path[-1]


def plan_repository(
    packages: Mapping[UUID, Package], keys: Mapping[str, str], root_name: str
) -> tuple[PlannedPackage, ...]:
    """What the skeleton needs under `root_name` at the top of the tree, parents first.

    An existing package is the skeleton's when it sits under the same parent and its name has
    the same comparison key (`keys`, the database's `lower()`, asked by the caller): the rule
    the sibling-uniqueness index enforces, so the plan never creates what the database would
    refuse. Nothing existing is renamed, moved or described again. Below a package to create,
    nothing can exist, and everything is planned.
    """
    root = validate_package_name(root_name)

    def child_of(parent_id: UUID | None, name: str) -> UUID | None:
        wanted = keys[name]
        return next(
            (
                package.id
                for package in packages.values()
                if package.parent_id == parent_id and keys.get(package.name) == wanted
            ),
            None,
        )

    plan: list[PlannedPackage] = []

    def visit(
        node_path: tuple[str, ...],
        description: str,
        parent_id: UUID | None,
        parent_exists: bool,
        children: tuple[RepositoryNode, ...],
    ) -> None:
        found = child_of(parent_id, node_path[-1]) if parent_exists else None
        plan.append(PlannedPackage(node_path, description, found))
        for child in children:
            visit(
                (*node_path, child.name),
                child.description,
                found,
                found is not None,
                child.children,
            )

    visit((root,), ROOT_DESCRIPTION, None, True, REPOSITORY_TREE)
    return tuple(plan)


# --- The profile ------------------------------------------------------------------------------

_LONG_TEXT: Final = (
    f"Au plus {MAX_PROPERTY_VALUE_LENGTH} caractères, comme toute propriété : un texte plus long "
    "va dans la documentation de l'élément ou dans un document markdown attaché."
)
_LEVELS: Final = ("low", "medium", "high")


@dataclass(frozen=True, slots=True)
class StereotypeSpec:
    """A stereotype the profile ships: what `ProfileService.add_stereotype` is given."""

    name: str
    base_type: ElementType
    icon_key: IconKey
    properties: tuple[StereotypeProperty, ...]
    colour: str | None = None


PRINCIPLE_STEREOTYPE: Final = StereotypeSpec(
    name="Principe TOGAF",
    base_type=ElementType.PRINCIPLE,
    icon_key=IconKey.DOCUMENT,
    properties=(
        StereotypeProperty(
            key="statement",
            label="Énoncé",
            required=True,
            help="La règle, en une ou deux phrases sans ambiguïté.",
        ),
        StereotypeProperty(
            key="rationale",
            label="Justification",
            required=True,
            help="Pourquoi : le bénéfice pour l'entreprise, en termes métier.",
        ),
        StereotypeProperty(
            key="implications",
            label="Implications",
            required=True,
            help=f"Ce que le principe exige : ressources, coûts, activités. {_LONG_TEXT}",
        ),
    ),
)

STAKEHOLDER_STEREOTYPE: Final = StereotypeSpec(
    name="Partie prenante TOGAF",
    base_type=ElementType.STAKEHOLDER,
    icon_key=IconKey.USER,
    properties=(
        StereotypeProperty(
            key="concerns",
            label="Préoccupations",
            required=True,
            help="Ce qui compte pour elle dans l'architecture.",
        ),
        StereotypeProperty(
            key="power",
            label="Pouvoir",
            kind=PropertyKind.ENUM,
            allowed_values=_LEVELS,
            help="Sa capacité d'influer sur l'architecture (grille pouvoir / intérêt).",
        ),
        StereotypeProperty(
            key="interest",
            label="Intérêt",
            kind=PropertyKind.ENUM,
            allowed_values=_LEVELS,
            help="Combien l'architecture la touche (grille pouvoir / intérêt).",
        ),
    ),
)

# The labels of the radar, the capability map and the TIME portfolio (docs/adr/0085). Their
# enumerations are the vocabularies the analyses read, imported, never restated: a stereotype
# refuses a value outside them on every write, which `ANALYTIC_PROPERTIES` alone does not.

ASSESSED_CAPABILITY_STEREOTYPE: Final = StereotypeSpec(
    name="Capacité évaluée",
    base_type=ElementType.CAPABILITY,
    icon_key=IconKey.GEAR,
    properties=(
        StereotypeProperty(
            key="maturity_current",
            label="Maturité actuelle",
            required=True,
            kind=PropertyKind.ENUM,
            allowed_values=MATURITY_SCALE,
            help="De 0 (absente) à 5 (optimisée).",
        ),
        StereotypeProperty(
            key="maturity_target",
            label="Maturité cible",
            required=True,
            kind=PropertyKind.ENUM,
            allowed_values=MATURITY_SCALE,
            help="La maturité visée, de 0 à 5 ; l'écart se lit sur la carte de capacités.",
        ),
    ),
)

PORTFOLIO_APPLICATION_STEREOTYPE: Final = StereotypeSpec(
    name="Application du portefeuille",
    base_type=ElementType.APPLICATION_COMPONENT,
    icon_key=IconKey.API,
    properties=(
        StereotypeProperty(
            key="business_fit",
            label="Adéquation métier",
            required=True,
            kind=PropertyKind.ENUM,
            allowed_values=FIT_SCALE,
            help="De 1 à 5 : 3 ou plus est une bonne adéquation (grille TIME).",
        ),
        StereotypeProperty(
            key="technical_fit",
            label="Adéquation technique",
            required=True,
            kind=PropertyKind.ENUM,
            allowed_values=FIT_SCALE,
            help="De 1 à 5 : 3 ou plus est une bonne adéquation (grille TIME).",
        ),
        StereotypeProperty(
            key="time_decision",
            label="Décision TIME",
            kind=PropertyKind.ENUM,
            allowed_values=TIME_DECISIONS,
            help="La décision prise (tolerate, invest, migrate, eliminate), comparée au quadrant.",
        ),
    ),
)

#: A stereotype has one base type (docs/adr/0070): one per type a standard is modelled as.
STANDARD_BASE_TYPES: Final = (
    (ElementType.SYSTEM_SOFTWARE, "logiciel système", IconKey.SERVER),
    (ElementType.TECHNOLOGY_SERVICE, "service technologique", IconKey.CLOUD),
    (ElementType.ARTIFACT, "artefact", IconKey.DOCUMENT),
    (ElementType.TECHNOLOGY_INTERFACE, "interface technologique", IconKey.API),
)

STANDARD_STEREOTYPES: Final = tuple(
    StereotypeSpec(
        name=f"Standard technologique ({label})",
        base_type=base_type,
        icon_key=icon,
        properties=(
            StereotypeProperty(
                key="standard_status",
                label="Statut du standard",
                required=True,
                kind=PropertyKind.ENUM,
                allowed_values=STANDARD_STATUSES,
                help="emerging, standard, contained ou retired : l'anneau du radar.",
            ),
            StereotypeProperty(
                key="standard_category",
                label="Catégorie",
                help="Le secteur du radar ; sans elle, le secteur est le type de l'élément.",
            ),
        ),
    )
    for base_type, label, icon in STANDARD_BASE_TYPES
)

TOGAF_STEREOTYPES: Final = (
    PRINCIPLE_STEREOTYPE,
    STAKEHOLDER_STEREOTYPE,
    ASSESSED_CAPABILITY_STEREOTYPE,
    PORTFOLIO_APPLICATION_STEREOTYPE,
    *STANDARD_STEREOTYPES,
)


def togaf_profile_document() -> dict[str, Any]:
    """The profile as `ProfileService.import_profile` reads it (`profile_format` 1)."""
    return {
        "profile_format": PROFILE_FORMAT,
        "name": TOGAF_PROFILE_NAME,
        "description": (
            "Les stéréotypes de TOGAF 10 : principes, parties prenantes, capacités évaluées, "
            "applications du portefeuille et standards technologiques."
        ),
        "stereotypes": [
            {
                "name": spec.name,
                "base_type": spec.base_type.value,
                "colour": spec.colour,
                "icon_key": spec.icon_key.value,
                "properties": [
                    {
                        "key": p.key,
                        "label": p.label,
                        "required": p.required,
                        "kind": p.kind.value,
                        "allowed_values": list(p.allowed_values),
                        "template": p.template,
                        "help": p.help,
                    }
                    for p in spec.properties
                ],
            }
            for spec in TOGAF_STEREOTYPES
        ],
    }


def missing_stereotypes(profile: Profile) -> tuple[StereotypeSpec, ...]:
    """The shipped stereotypes the profile does not hold **by name**.

    One that is there is never compared with what is shipped: a person may have edited it, and
    their edits are kept (docs/adr/0082).
    """
    present = {stereotype.name for stereotype in profile.stereotypes}
    return tuple(spec for spec in TOGAF_STEREOTYPES if spec.name not in present)


# --- What a run did ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RepositoryPackage:
    id: UUID
    path: str
    created: bool


@dataclass(frozen=True, slots=True)
class TogafProfileOutcome:
    id: UUID
    created: bool
    stereotypes_added: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TogafRepository:
    """What `TogafService.bootstrap` created, and what was already there."""

    root_id: UUID
    packages: tuple[RepositoryPackage, ...]
    profile: TogafProfileOutcome
