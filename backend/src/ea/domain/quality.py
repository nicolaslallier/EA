"""Quality rules over the model: orphans, duplicates, naming, missing data.

Pure functions of the elements and links they are given, each identified by a
stable `RuleCode` — a client, a pipeline and the SPA all branch on the code, so
a code is never renamed (docs/adr/0057). Nothing is stored: a stored
result would be a second truth that every edit of an element made stale.

A rule is a judgement about *this* model, not a fact of ArchiMate: what the
metamodel forbids is refused at write time, what it merely makes suspicious is
reported here. Messages name elements in French, since a person reads them.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Final
from uuid import UUID

from ea.domain.analytics import ANALYTIC_PROPERTIES, ReadingKind, read_number, read_rank
from ea.domain.archimate import VIEWPOINTS, ElementType, RelationshipType, ViewpointId, permits
from ea.domain.compliance import DispensationFact, DispensationState, is_expired
from ea.domain.exchange import Severity as Severity  # one gravity scale for the domain
from ea.domain.model import PROPERTY_KEY, Element, Relationship

#: Declared here and imported by `api/schemas.py` (a service cannot import the API).
MAX_FINDINGS: Final = 1000
#: How many elements one run takes; beyond it the scope is "too large" (422).
MAX_QUALITY_ELEMENTS: Final = 5000
#: How many links one run takes; the read stops one past it, so the refusal costs no more.
MAX_QUALITY_LINKS: Final = 50_000
#: How many boxes on diagrams declaring a viewpoint one run reads; one past it is refused.
MAX_QUALITY_PLACEMENTS: Final = 50_000
#: How many granted dispensations of the scope one run reads (docs/adr/0086); one past is refused.
MAX_QUALITY_DISPENSATIONS: Final = 5000
DEFAULT_SIMILARITY: Final = 0.9
#: Fewer letters than this is an acronym ("CRM", "SAP"), not shouting.
_MIN_SHOUTING_LETTERS: Final = 4


class RuleCode(StrEnum):
    ORPHAN = "orphan"
    DUPLICATE_PROBABLE = "duplicate_probable"
    NAMING = "naming"
    MISSING_PROPERTY = "missing_property"
    NO_DESCRIPTION = "no_description"
    INCONSISTENT_RELATIONSHIP = "inconsistent_relationship"
    UNREADABLE_PROPERTY = "unreadable_property"
    OUTSIDE_VIEWPOINT = "outside_viewpoint"
    DISPENSATION_EXPIRED = "dispensation_expired"


SEVERITY_OF: Final[Mapping[RuleCode, Severity]] = {
    RuleCode.ORPHAN: Severity.WARNING,
    RuleCode.DUPLICATE_PROBABLE: Severity.WARNING,
    RuleCode.NAMING: Severity.INFO,
    RuleCode.MISSING_PROPERTY: Severity.WARNING,
    RuleCode.NO_DESCRIPTION: Severity.INFO,
    RuleCode.INCONSISTENT_RELATIONSHIP: Severity.ERROR,
    RuleCode.UNREADABLE_PROPERTY: Severity.INFO,
    RuleCode.OUTSIDE_VIEWPOINT: Severity.WARNING,
    RuleCode.DISPENSATION_EXPIRED: Severity.WARNING,
}

#: Containers are not expected to be linked to anything.
_EXEMPT_FROM_ORPHAN: Final = frozenset(
    {ElementType.GROUPING, ElementType.LOCATION, ElementType.PLATEAU}
)


@dataclass(frozen=True, slots=True)
class Finding:
    rule: RuleCode
    severity: Severity
    element_id: UUID
    element_name: str
    message: str
    related_id: UUID | None = None
    related_name: str | None = None


@dataclass(frozen=True, slots=True)
class QualityParams:
    """The two knobs: how alike two names must be, and which properties a type must carry."""

    similarity: float = DEFAULT_SIMILARITY
    required_properties: Mapping[ElementType, frozenset[str]] = field(default_factory=dict)
    max_elements: int = MAX_QUALITY_ELEMENTS
    max_links: int = MAX_QUALITY_LINKS
    max_placements: int = MAX_QUALITY_PLACEMENTS
    max_dispensations: int = MAX_QUALITY_DISPENSATIONS

    @classmethod
    def from_settings(
        cls, similarity: float, required: Mapping[str, Sequence[str]]
    ) -> QualityParams:
        """Validate the environment's values; raises `ValueError` so boot fails loudly."""
        if not 0.0 <= similarity <= 1.0:
            msg = f"EA_QUALITY_SIMILARITY: similarity must be between 0 and 1, not {similarity}"
            raise ValueError(msg)
        parsed: dict[ElementType, frozenset[str]] = {}
        for type_name, keys in required.items():
            try:
                element_type = ElementType(type_name)
            except ValueError:
                msg = f"EA_QUALITY_REQUIRED names an unknown element type {type_name!r}"
                raise ValueError(msg) from None
            for key in keys:
                if not PROPERTY_KEY.match(key):
                    msg = f"EA_QUALITY_REQUIRED: {key!r} is not a plain property name"
                    raise ValueError(msg)
            parsed[element_type] = frozenset(keys)
        return cls(similarity=similarity, required_properties=parsed)


def _finding(
    rule: RuleCode, element: Element, message: str, related: Element | None = None
) -> Finding:
    return Finding(
        rule=rule,
        severity=SEVERITY_OF[rule],
        element_id=element.id,
        element_name=element.name,
        message=message,
        related_id=related.id if related else None,
        related_name=related.name if related else None,
    )


def _normalise(text: str) -> str:
    """Case, accents and punctuation folded away: `Café-API` and `cafe api` agree."""
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^0-9a-z]+", " ", bare.casefold()).split())


def check_orphans(
    elements: Sequence[Element], relationships: Sequence[Relationship]
) -> list[Finding]:
    """Elements with no link at all, in or out. `relationships` must touch the scope."""
    linked = {end for link in relationships for end in (link.source_id, link.target_id)}
    return [
        _finding(RuleCode.ORPHAN, element, f"« {element.name} » n'est relié à aucun élément.")
        for element in elements
        if element.element_type not in _EXEMPT_FROM_ORPHAN and element.id not in linked
    ]


def check_descriptions(elements: Sequence[Element]) -> list[Finding]:
    return [
        _finding(RuleCode.NO_DESCRIPTION, element, f"« {element.name} » n'a pas de description.")
        for element in elements
        if not element.description.strip()
    ]


def check_naming(elements: Sequence[Element]) -> list[Finding]:
    """One finding per element, listing every problem its name has."""
    findings: list[Finding] = []
    for element in elements:
        name = element.name
        problems: list[str] = []
        if not name.strip():
            problems.append("le nom est vide")
        if "  " in name:
            problems.append("le nom contient des espaces doubles")
        letters = [c for c in name if c.isalpha()]
        if len(letters) >= _MIN_SHOUTING_LETTERS and name == name.upper():
            problems.append("le nom est tout en capitales")
        type_names = {
            _normalise(element.element_type.label),
            _normalise(element.element_type.value),
        }
        if name.strip() and _normalise(name) in type_names:
            problems.append("le nom répète le type de l'élément")
        if problems:
            findings.append(
                _finding(RuleCode.NAMING, element, f"« {name.strip()} » : {' ; '.join(problems)}.")
            )
    return findings


def check_required_properties(
    elements: Sequence[Element], required: Mapping[ElementType, frozenset[str]]
) -> list[Finding]:
    findings: list[Finding] = []
    for element in elements:
        for key in sorted(required.get(element.element_type, ())):
            if not element.properties.get(key, "").strip():
                findings.append(
                    _finding(
                        RuleCode.MISSING_PROPERTY,
                        element,
                        f"« {element.name} » n'a pas de valeur pour « {key} ».",
                    )
                )
    return findings


def check_readable_properties(elements: Sequence[Element]) -> list[Finding]:
    """Values of the keys the dashboards read that they cannot read.

    The dashboards count such a value as `unreadable` instead of using it; this
    rule says *which* element carries it, so it can be fixed at the source.
    Writing the value is never refused: validating on write is a later project.
    """
    findings: list[Finding] = []
    for element in elements:
        for key, reading in ANALYTIC_PROPERTIES.items():
            raw = element.properties.get(key, "")
            if not raw.strip(" "):
                continue
            if reading.kind is ReadingKind.NUMBER:
                readable = read_number(raw) is not None
                expected = "un nombre (ex. 1200 ou 1 200,50)"
            else:
                readable = read_rank(key, raw) is not None
                expected = f"l'une de : {', '.join(reading.order)}"
            if not readable:
                findings.append(
                    _finding(
                        RuleCode.UNREADABLE_PROPERTY,
                        element,
                        f"« {element.name} » : la valeur « {raw.strip()} » de « {key} » "
                        f"n'est pas lisible ; attendu : {expected}.",
                    )
                )
    return findings


#: Fuzzy comparisons one run may make, in all. Pairwise similarity is quadratic: 5 000 names of
#: one type and initial are 12 million pairs, and a thread holds the GIL to the end of them.
#: Past the budget the rule stops and the report says so (`partial`). Deterministic by design:
#: the domain is pure, a count is reproducible where a deadline is not.
MAX_DUPLICATE_COMPARISONS: Final = 50_000
#: Only this many characters of a normalised name are compared fuzzily; equality is on the whole.
MAX_COMPARED_NAME: Final = 64


def _alike(one: str, other: str, similarity: float) -> bool:
    matcher = SequenceMatcher(None, one[:MAX_COMPARED_NAME], other[:MAX_COMPARED_NAME])
    # The two upper bounds are cheap and rule most pairs out before `ratio()`.
    return (
        matcher.real_quick_ratio() >= similarity
        and matcher.quick_ratio() >= similarity
        and matcher.ratio() >= similarity
    )


@dataclass(frozen=True, slots=True)
class DuplicateScan:
    findings: list[Finding]
    #: Fuzzy comparisons made (equal names cost none).
    comparisons: int
    #: True when the budget ran out: duplicates may exist that were not looked for.
    partial: bool


def scan_duplicates(elements: Sequence[Element], similarity: float) -> DuplicateScan:
    """Same type, names equal once normalised or at least `similarity` alike.

    Compared per (type, first normalised letter), so a thousand elements are
    not a million pairs. A typo in the *first* letter slips through — accepted:
    this is a warning, never an error, and the threshold is a setting. At most
    `MAX_DUPLICATE_COMPARISONS` fuzzy comparisons are made: then the scan stops, `partial`.
    """
    blocks: dict[tuple[ElementType, str], list[tuple[str, Element]]] = {}
    for element in sorted(elements, key=lambda e: (e.name, str(e.id))):
        normalised = _normalise(element.name)
        if normalised:
            blocks.setdefault((element.element_type, normalised[0]), []).append(
                (normalised, element)
            )
    findings: list[Finding] = []
    comparisons = 0
    for block in blocks.values():
        for index, (normalised, later) in enumerate(block):
            for earlier_normalised, earlier in block[:index]:
                if normalised != earlier_normalised:
                    if comparisons >= MAX_DUPLICATE_COMPARISONS:
                        return DuplicateScan(findings, comparisons, partial=True)
                    comparisons += 1
                    if not _alike(normalised, earlier_normalised, similarity):
                        continue
                findings.append(
                    _finding(
                        RuleCode.DUPLICATE_PROBABLE,
                        later,
                        f"« {later.name} » ressemble à « {earlier.name} ».",
                        earlier,
                    )
                )
                break
    return DuplicateScan(findings, comparisons, partial=False)


def check_duplicates(elements: Sequence[Element], similarity: float) -> list[Finding]:
    return scan_duplicates(elements, similarity).findings


#: Relationships that build the containment tree, and so must stay acyclic.
_CONTAINMENT: Final = frozenset({RelationshipType.COMPOSITION, RelationshipType.AGGREGATION})


def _containment_loops(relationships: Sequence[Relationship]) -> list[Relationship]:
    """The containment links that close a loop: back edges of a depth-first walk."""
    edges: dict[UUID, list[Relationship]] = {}
    for link in relationships:
        if link.relationship_type in _CONTAINMENT:
            edges.setdefault(link.source_id, []).append(link)
    on_path, done = 1, 2
    state: dict[UUID, int] = {}
    closing: list[Relationship] = []
    for start in sorted(edges, key=str):
        if start in state:
            continue
        state[start] = on_path
        stack = [(start, iter(edges.get(start, ())))]
        while stack:
            node, pending = stack[-1]
            edge = next(pending, None)
            if edge is None:
                state[node] = done
                stack.pop()
                continue
            seen = state.get(edge.target_id)
            if seen == on_path:
                closing.append(edge)
            elif seen is None:
                state[edge.target_id] = on_path
                stack.append((edge.target_id, iter(edges.get(edge.target_id, ()))))
    return closing


def check_relationships(
    elements: Sequence[Element], relationships: Sequence[Relationship]
) -> list[Finding]:
    """Links the metamodel would refuse today, and containment loops.

    The metamodel may have evolved since a link was stored, or an import may
    have let it through: either way the link exists, so it is reported — never
    deleted. A link whose end is outside `elements` is still judged, from the
    types it stores, and its far end is named by its type.
    """
    by_id = {element.id: element for element in elements}
    findings: list[Finding] = []
    flagged: set[UUID] = set()

    def name_of(end: UUID, stored_type: ElementType) -> str:
        known = by_id.get(end)
        return known.name if known else stored_type.value

    for link in relationships:
        if permits(
            link.relationship_type,
            link.source_type,
            link.target_type,
            same_element=link.source_id == link.target_id,
        ):
            continue
        flagged.add(link.id)
        source_name = name_of(link.source_id, link.source_type)
        target_name = name_of(link.target_id, link.target_type)
        findings.append(
            Finding(
                rule=RuleCode.INCONSISTENT_RELATIONSHIP,
                severity=Severity.ERROR,
                element_id=link.source_id,
                element_name=source_name,
                message=(
                    f"« {source_name} » {link.relationship_type.value} « {target_name} » : "
                    "le métamodèle ne permet plus ce lien."
                ),
                related_id=link.target_id,
                related_name=target_name,
            )
        )
    for link in _containment_loops(relationships):
        if link.id in flagged:
            continue
        source_name = name_of(link.source_id, link.source_type)
        target_name = name_of(link.target_id, link.target_type)
        findings.append(
            Finding(
                rule=RuleCode.INCONSISTENT_RELATIONSHIP,
                severity=Severity.ERROR,
                element_id=link.source_id,
                element_name=source_name,
                message=(
                    f"« {source_name} » {link.relationship_type.value} « {target_name} » "
                    "boucle : la hiérarchie de contenu se referme sur elle-même."
                ),
                related_id=link.target_id,
                related_name=target_name,
            )
        )
    return findings


@dataclass(frozen=True, slots=True)
class RuleCount:
    rule: RuleCode
    severity: Severity
    count: int


@dataclass(frozen=True, slots=True)
class QualityReport:
    findings: tuple[Finding, ...]
    #: True when a rule was cut short (the duplicate scan's budget): a clean count is not proof.
    partial: bool = False

    @property
    def counts(self) -> tuple[RuleCount, ...]:
        """One entry per rule, zeros included, so a screen can show what is clean."""
        tally = Counter(finding.rule for finding in self.findings)
        return tuple(RuleCount(rule, SEVERITY_OF[rule], tally.get(rule, 0)) for rule in RuleCode)


_SEVERITY_ORDER: Final = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


@dataclass(frozen=True, slots=True)
class ViewpointPlacement:
    """One box, on a drawn diagram that declares a viewpoint (docs/adr/0081)."""

    element_id: UUID
    diagram_id: UUID
    diagram_name: str
    viewpoint: ViewpointId


def check_viewpoints(
    elements: Sequence[Element], placements: Sequence[ViewpointPlacement]
) -> list[Finding]:
    """A box whose element type its diagram's viewpoint does not show: one per (box, diagram).

    Declaring a viewpoint on a populated diagram is allowed, and a box already there may stay
    (docs/adr/0081): this rule is what reports it. Centred on the element, so a scope applies.
    """
    by_id = {element.id: element for element in elements}
    found: list[Finding] = []
    for placed in placements:
        element = by_id.get(placed.element_id)
        viewpoint = VIEWPOINTS[placed.viewpoint]
        if element is None or viewpoint.permits_element(element.element_type):
            continue
        found.append(
            Finding(
                rule=RuleCode.OUTSIDE_VIEWPOINT,
                severity=SEVERITY_OF[RuleCode.OUTSIDE_VIEWPOINT],
                element_id=element.id,
                element_name=element.name,
                message=(
                    f"« {element.name} » ({element.element_type.label}) est posé sur "
                    f"« {placed.diagram_name} », dont le point de vue « {viewpoint.name} » "
                    "n'admet pas ce type."
                ),
                related_id=placed.diagram_id,
                related_name=placed.diagram_name,
            )
        )
    return found


def check_dispensations(
    elements: Sequence[Element], dispensations: Sequence[DispensationFact], today: date
) -> list[Finding]:
    """A dispensation granted and past its last day, reported on its subject (docs/adr/0086).

    "Expired" is computed, never a state (E6): nothing closes it, so the register would say
    "granted" for ever — this rule is what says otherwise. The criterion is the related element.
    """
    by_id = {element.id: element for element in elements}
    found: list[Finding] = []
    for fact in dispensations:
        subject = by_id.get(fact.subject_element_id) if fact.subject_element_id else None
        if (
            subject is None
            or fact.state is not DispensationState.GRANTED
            or not is_expired(fact.expires_on, today)
        ):
            continue
        found.append(
            Finding(
                rule=RuleCode.DISPENSATION_EXPIRED,
                severity=SEVERITY_OF[RuleCode.DISPENSATION_EXPIRED],
                element_id=subject.id,
                element_name=subject.name,
                message=(
                    f"La dérogation accordée à « {subject.name} » sur « {fact.criterion_name} » "
                    f"a expiré le {fact.expires_on.isoformat()} : la renouveler, la révoquer "
                    "ou rendre l'élément conforme."
                ),
                related_id=fact.criterion_element_id,
                related_name=fact.criterion_name,
            )
        )
    return found


def run_checks(
    elements: Sequence[Element],
    relationships: Sequence[Relationship],
    params: QualityParams,
    placements: Sequence[ViewpointPlacement] = (),
    dispensations: Sequence[DispensationFact] = (),
    today: date | None = None,
) -> QualityReport:
    """Every rule over the scope. `relationships` must be the links touching it, `placements`
    the boxes of the scope on diagrams that declare a viewpoint, `dispensations` the granted
    ones whose subject is in it, read against `today` — without a day, that rule is not run."""
    duplicates = scan_duplicates(elements, params.similarity)
    found = [
        *check_orphans(elements, relationships),
        *duplicates.findings,
        *check_naming(elements),
        *check_required_properties(elements, params.required_properties),
        *check_descriptions(elements),
        *check_readable_properties(elements),
        *check_relationships(elements, relationships),
        *check_viewpoints(elements, placements),
        *(check_dispensations(elements, dispensations, today) if today is not None else ()),
    ]
    found.sort(
        key=lambda f: (
            _SEVERITY_ORDER[f.severity],
            f.element_name.casefold(),
            f.rule.value,
            f.message,
        )
    )
    return QualityReport(findings=tuple(found), partial=duplicates.partial)


@dataclass(frozen=True, slots=True)
class QualityPage:
    #: The whole report, so counts describe the scope and not the filter.
    report: QualityReport
    findings: tuple[Finding, ...]
    next_cursor: int | None


def page_of(
    report: QualityReport,
    *,
    severity: Severity | None = None,
    code: RuleCode | None = None,
    limit: int = 100,
    cursor: int = 0,
) -> QualityPage:
    kept = [
        finding
        for finding in report.findings
        if (severity is None or finding.severity is severity)
        and (code is None or finding.rule is code)
    ]
    window = tuple(kept[cursor : cursor + limit])
    end = cursor + limit
    return QualityPage(report, window, end if end < len(kept) else None)
