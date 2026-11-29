"""The Standards Information Base, the capability map and the TIME portfolio (docs/adr/0085).

Three readings of `properties`, computed on demand and never stored, like every analysis
(docs/adr/0056): a stored radar would be a second truth, stale at the next edit.

- **The technology radar**: an element of the technology layer carrying `standard_status`
  is a blip; its ring is the rank of its status, its sector its element type — or its
  `standard_category`, when one is written.
- **The capability map**: a `capability` carries `maturity_current` and `maturity_target`
  (0..5); its children are the capabilities it composes or aggregates.
- **The TIME portfolio**: an `application_component` carries `business_fit` and
  `technical_fit` (1..5); its quadrant is computed from them (`FIT_THRESHOLD`), and
  `time_decision`, when written, is the decision a committee took — a disagreement is shown.

**The marker is the key, never a stereotype** (as `test_result`, docs/adr/0067): an element
without it is counted as unclassified, a value that does not read is counted and named, never
dropped. Every rule — the ring, the quadrant, the gap, the colour `level` — is decided here;
the SPA places and paints.

Pure: nothing here imports a framework, and time and randomness are not used.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final
from uuid import UUID

from ea.domain.analytics import (
    FIT_SCALE,
    MATURITY_SCALE,
    STANDARD_STATUSES,
    TIME_DECISIONS,
    rank_level,
    read_rank,
)
from ea.domain.archimate import ElementType, Layer, RelationshipType
from ea.domain.model import Element, Relationship

STATUS_PROPERTY: Final = "standard_status"
CATEGORY_PROPERTY: Final = "standard_category"
CURRENT_PROPERTY: Final = "maturity_current"
TARGET_PROPERTY: Final = "maturity_target"
BUSINESS_FIT_PROPERTY: Final = "business_fit"
TECHNICAL_FIT_PROPERTY: Final = "technical_fit"
DECISION_PROPERTY: Final = "time_decision"

#: A fit at or above this is "good" (1..5 scale, docs/adr/0085). Declared once, sent with the
#: answer, so the SPA draws the line where the server put it.
FIT_THRESHOLD: Final = 3

#: What one reading holds. Past one, the question is refused (a 422, "narrow to a package"),
#: never cut: a radar of the first 300 standards reads as the whole library.
MAX_RADAR_BLIPS: Final = 300
MAX_CAPABILITIES: Final = 500
MAX_PORTFOLIO_APPLICATIONS: Final = 500
MAX_CAPABILITY_LINKS: Final = 2000

#: The links that make a capability the child of another: the whole is the source.
CONTAINMENT: Final = frozenset({RelationshipType.COMPOSITION, RelationshipType.AGGREGATION})

_TYPE_ORDER: Final[Mapping[ElementType, int]] = MappingProxyType(
    {element_type: index for index, element_type in enumerate(ElementType)}
)


@dataclass(frozen=True, slots=True)
class Unreadable:
    """An element carrying a key of this reading whose value does not read."""

    element_id: UUID
    name: str
    keys: tuple[str, ...]


def _present(element: Element, key: str) -> str | None:
    raw = element.properties.get(key, "")
    return raw if raw.strip() else None


def _read(element: Element, key: str, unreadable: list[str]) -> int | None:
    """The rank of `key`'s value; `None` when absent or unreadable (then named in `unreadable`)."""
    raw = _present(element, key)
    if raw is None:
        return None
    rank = read_rank(key, raw)
    if rank is None:
        unreadable.append(key)
    return rank


def _name_key(element: Element) -> tuple[str, str]:
    return (element.name.casefold(), str(element.id))


# --- The technology radar ------------------------------------------------------------------


class SectorKind(StrEnum):
    ELEMENT_TYPE = "element_type"
    CATEGORY = "category"


@dataclass(frozen=True, slots=True)
class Sector:
    #: Qualified by its kind, so a category spelled like a type is not that type's sector:
    #: `type:<element type>` or `category:<the category, case folded>`.
    key: str
    kind: SectorKind
    #: The element type's value, or the category as first written (by element name).
    name: str


@dataclass(frozen=True, slots=True)
class Blip:
    element_id: UUID
    name: str
    element_type: ElementType
    status: str
    #: The rank of the status: 0 is the innermost ring.
    ring: int
    #: The `key` of its sector.
    sector: str
    level: int


@dataclass(frozen=True, slots=True)
class Radar:
    rings: tuple[str, ...]
    sectors: tuple[Sector, ...]
    blips: tuple[Blip, ...]
    #: Technology elements in the reading, with or without a status.
    total: int
    #: Technology elements with no status at all.
    unclassified: int
    unreadable: tuple[Unreadable, ...]


def is_technology(element: Element) -> bool:
    return element.element_type.layer is Layer.TECHNOLOGY


def _sector_of(element: Element) -> Sector:
    category = _present(element, CATEGORY_PROPERTY)
    if category is not None:
        written = category.strip()
        return Sector(f"category:{written.casefold()}", SectorKind.CATEGORY, written)
    value = element.element_type.value
    return Sector(f"type:{value}", SectorKind.ELEMENT_TYPE, value)


def _sector_order(sector: Sector) -> tuple[int, int, str]:
    if sector.kind is SectorKind.ELEMENT_TYPE:
        return (0, _TYPE_ORDER[ElementType(sector.name)], "")
    return (1, 0, sector.key)


def is_standard(element: Element) -> bool:
    """A technology element whose `standard_status` reads: what makes a blip."""
    raw = _present(element, STATUS_PROPERTY)
    return (
        is_technology(element) and raw is not None and read_rank(STATUS_PROPERTY, raw) is not None
    )


def build_radar(elements: Iterable[Element], *, technology_count: int | None = None) -> Radar:
    """The blips of the technology elements carrying a readable `standard_status`.

    `technology_count`, when given, is how many technology elements the reading holds in
    all — the elements handed here being only those that carry the key; without it, the
    technology elements handed here are the whole reading.
    """
    technology = sorted((e for e in elements if is_technology(e)), key=_name_key)
    placed: list[tuple[Sector, Element, int]] = []
    unreadable: list[Unreadable] = []
    for element in technology:
        bad: list[str] = []
        rank = _read(element, STATUS_PROPERTY, bad)
        if bad:
            unreadable.append(Unreadable(element.id, element.name, tuple(bad)))
        elif rank is not None:
            placed.append((_sector_of(element), element, rank))
    # One sector per key; its name is the first spelling met, elements being in name order.
    named: dict[str, Sector] = {}
    for sector, _, _ in placed:
        named.setdefault(sector.key, sector)
    sectors = sorted(named.values(), key=_sector_order)
    order = {sector.key: index for index, sector in enumerate(sectors)}
    placed.sort(key=lambda entry: (order[entry[0].key], _name_key(entry[1])))
    total = len(technology) if technology_count is None else technology_count
    return Radar(
        rings=STANDARD_STATUSES,
        sectors=tuple(sectors),
        blips=tuple(
            Blip(
                element_id=element.id,
                name=element.name,
                element_type=element.element_type,
                status=STANDARD_STATUSES[rank],
                ring=rank,
                sector=sector.key,
                level=rank_level(rank, len(STANDARD_STATUSES)),
            )
            for sector, element, rank in placed
        ),
        total=total,
        unclassified=max(0, total - len(placed) - len(unreadable)),
        unreadable=tuple(unreadable),
    )


# --- The capability map ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CapabilityNode:
    element_id: UUID
    name: str
    parent_id: UUID | None
    depth: int
    current: int | None
    target: int | None
    #: `target - current`; negative when the target is below what is there.
    gap: int | None
    current_level: int | None
    target_level: int | None
    gap_level: int | None
    unreadable: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CapabilityMap:
    #: Depth first: a parent, then its children by name.
    nodes: tuple[CapabilityNode, ...]
    total: int
    #: Capabilities with a readable current maturity.
    assessed: int
    #: Capabilities with a readable target.
    targeted: int
    #: Capabilities whose target is below their current maturity.
    regressions: int
    #: Capabilities with at least one unreadable maturity.
    unreadable: int
    #: The top of the maturity scale (its bottom is 0): sent so the SPA does not restate it.
    maturity_max: int


def _maturity_level(value: int | None) -> int | None:
    return None if value is None else rank_level(value, len(MATURITY_SCALE))


def _parents(
    capabilities: Sequence[Element], links: Iterable[Relationship]
) -> dict[UUID, UUID | None]:
    """One parent per capability, the first by name that does not close a loop."""
    by_id = {element.id: element for element in capabilities}
    candidates: dict[UUID, list[Element]] = {}
    for link in links:
        if (
            link.relationship_type in CONTAINMENT
            and link.source_id in by_id
            and link.target_id in by_id
            and link.source_id != link.target_id
        ):
            candidates.setdefault(link.target_id, []).append(by_id[link.source_id])
    parent: dict[UUID, UUID | None] = {element.id: None for element in capabilities}

    def above(start: UUID, wanted: UUID) -> bool:
        here: UUID | None = start
        while here is not None:  # terminates: no assignment ever closes a loop
            if here == wanted:
                return True
            here = parent[here]
        return False

    for element in capabilities:
        for candidate in sorted(candidates.get(element.id, ()), key=_name_key):
            if not above(candidate.id, element.id):
                parent[element.id] = candidate.id
                break
    return parent


def build_capability_map(
    elements: Iterable[Element], links: Iterable[Relationship]
) -> CapabilityMap:
    """The capabilities as a tree, with their maturity, the gap to the target, and a level each."""
    capabilities = sorted(
        (e for e in elements if e.element_type is ElementType.CAPABILITY), key=_name_key
    )
    parent = _parents(capabilities, links)
    children: dict[UUID | None, list[Element]] = {}
    for element in capabilities:
        children.setdefault(parent[element.id], []).append(element)

    nodes: list[CapabilityNode] = []

    def visit(element: Element, depth: int) -> None:
        bad: list[str] = []
        current = _read(element, CURRENT_PROPERTY, bad)
        target = _read(element, TARGET_PROPERTY, bad)
        gap = None if current is None or target is None else target - current
        nodes.append(
            CapabilityNode(
                element_id=element.id,
                name=element.name,
                parent_id=parent[element.id],
                depth=depth,
                current=current,
                target=target,
                gap=gap,
                current_level=_maturity_level(current),
                target_level=_maturity_level(target),
                gap_level=None if gap is None else _maturity_level(max(gap, 0)),
                unreadable=tuple(bad),
            )
        )
        for child in children.get(element.id, ()):
            visit(child, depth + 1)

    for root in children.get(None, ()):
        visit(root, 0)
    return CapabilityMap(
        nodes=tuple(nodes),
        total=len(nodes),
        assessed=sum(1 for n in nodes if n.current is not None),
        targeted=sum(1 for n in nodes if n.target is not None),
        regressions=sum(1 for n in nodes if n.gap is not None and n.gap < 0),
        unreadable=sum(1 for n in nodes if n.unreadable),
        maturity_max=int(MATURITY_SCALE[-1]),
    )


# --- The TIME portfolio ----------------------------------------------------------------------


class Quadrant(StrEnum):
    """Gartner's TIME, named as the decision a committee writes in `time_decision`."""

    TOLERATE = "tolerate"
    INVEST = "invest"
    MIGRATE = "migrate"
    ELIMINATE = "eliminate"


def quadrant_of(*, business_fit: int, technical_fit: int) -> Quadrant:
    """Technical high and business low: tolerate; both high: invest; business high and
    technical low: migrate; both low: eliminate. "High" is `FIT_THRESHOLD` or more."""
    business = business_fit >= FIT_THRESHOLD
    technical = technical_fit >= FIT_THRESHOLD
    if business:
        return Quadrant.INVEST if technical else Quadrant.MIGRATE
    return Quadrant.TOLERATE if technical else Quadrant.ELIMINATE


@dataclass(frozen=True, slots=True)
class Application:
    element_id: UUID
    name: str
    business_fit: int | None
    technical_fit: int | None
    #: Computed from the two fits; `None` when either is missing or unreadable.
    quadrant: Quadrant | None
    #: The decision written in `time_decision`, in its declared spelling.
    decision: str | None
    #: A decision is written and it is not the computed quadrant.
    diverges: bool
    unreadable: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PortfolioCell:
    business_fit: int
    technical_fit: int
    quadrant: Quadrant
    application_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class Portfolio:
    threshold: int
    applications: tuple[Application, ...]
    #: Every (business, technical) pair of the scale, each with the applications scored so.
    cells: tuple[PortfolioCell, ...]
    quadrants: Mapping[Quadrant, int]
    total: int
    #: Applications missing a fit (or with one unreadable): in no quadrant.
    unscored: int
    unreadable: int
    diverging: int


def _application(element: Element) -> Application:
    bad: list[str] = []
    business = _read(element, BUSINESS_FIT_PROPERTY, bad)
    technical = _read(element, TECHNICAL_FIT_PROPERTY, bad)
    decided = _read(element, DECISION_PROPERTY, bad)
    business_fit = None if business is None else int(FIT_SCALE[business])
    technical_fit = None if technical is None else int(FIT_SCALE[technical])
    quadrant = (
        quadrant_of(business_fit=business_fit, technical_fit=technical_fit)
        if business_fit is not None and technical_fit is not None
        else None
    )
    decision = None if decided is None else TIME_DECISIONS[decided]
    return Application(
        element_id=element.id,
        name=element.name,
        business_fit=business_fit,
        technical_fit=technical_fit,
        quadrant=quadrant,
        decision=decision,
        diverges=quadrant is not None and decision is not None and decision != quadrant.value,
        unreadable=tuple(bad),
    )


def build_portfolio(elements: Iterable[Element]) -> Portfolio:
    """The application components, each with its fits, quadrant and decision, and the grid."""
    applications = tuple(
        _application(element)
        for element in sorted(
            (e for e in elements if e.element_type is ElementType.APPLICATION_COMPONENT),
            key=_name_key,
        )
    )
    cells: list[PortfolioCell] = []
    for business in (int(value) for value in FIT_SCALE):
        for technical in (int(value) for value in FIT_SCALE):
            cells.append(
                PortfolioCell(
                    business_fit=business,
                    technical_fit=technical,
                    quadrant=quadrant_of(business_fit=business, technical_fit=technical),
                    application_ids=tuple(
                        a.element_id
                        for a in applications
                        if a.quadrant is not None
                        and (a.business_fit, a.technical_fit) == (business, technical)
                    ),
                )
            )
    return Portfolio(
        threshold=FIT_THRESHOLD,
        applications=applications,
        cells=tuple(cells),
        quadrants=MappingProxyType(
            {q: sum(1 for a in applications if a.quadrant is q) for q in Quadrant}
        ),
        total=len(applications),
        unscored=sum(1 for a in applications if a.quadrant is None),
        unreadable=sum(1 for a in applications if a.unreadable),
        diverging=sum(1 for a in applications if a.diverges),
    )
