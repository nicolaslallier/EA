"""What a report is: a template, a scope read from the catalogue, and the neutral
document built from the two.

Pure (docs/adr/0062). Three serialisers turn the one
`ReportModel` into HTML, PDF or DOCX, so the content logic exists once. Templates
are code, not evaluated text: the only substitution is `{{subject.<field>}}`
from a closed table, and the value is escaped as markdown.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Final, Literal
from uuid import UUID

from ea.domain.adm import (
    Board,
    Deliverable,
    DeliverableKind,
    DeliverableState,
    EngagementStatus,
    Phase,
    PhaseState,
)
from ea.domain.archimate import ElementType, Layer, RelationshipType
from ea.domain.archimate.viewpoints import ViewpointId
from ea.domain.change_requests import ChangeClass, ChangeRequest, ChangeRequestState
from ea.domain.compliance import (
    ComplianceReview,
    ContractView,
    Dispensation,
    DispensationState,
    ReviewOutcome,
    ReviewResult,
    ReviewState,
)
from ea.domain.diagram_render import render_svg, verb_of
from ea.domain.diagrams import DiagramDetail
from ea.domain.model import Element, Relationship
from ea.domain.quality import RuleCode, RuleCount, Severity
from ea.domain.requirements import (
    SOURCE_PROPERTY,
    UNSET,
    Coverage,
    Gap,
    RequirementTrace,
    Verification,
)
from ea.domain.timeline import (
    MAX_GAPS_LISTED,
    Lifespan,
    PlateauComparison,
    PlateauSummary,
    sort_plateaus,
)

MAX_REPORT_ELEMENTS: Final = 500
MAX_REPORT_RELATIONSHIPS: Final = 2000
#: Bytes of text (names, descriptions, documents, drawings) a report may carry: the write doors
#: cap a description at 2000 characters, the domain does not; a serialiser costs what it holds.
MAX_REPORT_TEXT_BYTES: Final = 8 * 1024 * 1024
#: Blocks, table cells and markdown blocks a report may hold. The cost of a PDF follows the
#: number of nodes, not the bytes (600 KB of one-letter paragraphs took 96 s and 3.9 GB).
MAX_REPORT_NODES: Final = 12_000
MAX_REPORT_DIAGRAMS: Final = 20
#: Boxes drawn in all, over every diagram of a package.
MAX_REPORT_BOXES: Final = 1000
MAX_REPORT_DOCUMENT_BYTES: Final = 2 * 1024 * 1024
REPORT_TIMEOUT_SECONDS: Final = 30.0
#: Rows or columns a matrix is drawn as a grid with; past it on either axis, the same links are
#: listed (Source, Relation, Cible) - a matrix changes shape, it is never cut (docs/adr/0088).
MAX_REPORT_MATRIX_AXIS: Final = 30
#: Plateaus a report compares, pair by pair: counted on the scope already read, before the
#: first comparison (docs/adr/0088).
MAX_REPORT_PLATEAUS: Final = 6

ReportFormat = Literal["html", "pdf", "docx"]
SubjectKind = Literal["package", "diagram", "query", "engagement"]
REPORT_FORMATS: Final[tuple[ReportFormat, ...]] = ("html", "pdf", "docx")
CONTENT_TYPES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "html": "text/html; charset=utf-8",
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
)
SUBJECT_FIELDS: Final = ("name", "description", "kind")


@dataclass(frozen=True, slots=True)
class ReportSubject:
    kind: SubjectKind
    id: UUID


@dataclass(frozen=True, slots=True)
class ReportRequest:
    template_id: str
    subject: ReportSubject
    format: ReportFormat


# --- Sections ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TextSection:
    markdown: str


@dataclass(frozen=True, slots=True)
class ElementTableSection:
    columns: tuple[Literal["name", "type", "layer", "description"], ...]
    title: str = "Éléments"


@dataclass(frozen=True, slots=True)
class DiagramSection:
    """The diagram of the subject, or every diagram of a package.

    With a `title`, the section has a heading and says `empty` when it draws nothing; with
    `viewpoints`, it draws only the diagrams that declare one of them (docs/adr/0081).
    """

    title: str | None = None
    viewpoints: frozenset[ViewpointId] | None = None
    empty: str = "Aucun diagramme."

    def draws(self, detail: DiagramDetail) -> bool:
        return self.viewpoints is None or detail.diagram.viewpoint in self.viewpoints


@dataclass(frozen=True, slots=True)
class RelationsSection:
    title: str = "Relations"


@dataclass(frozen=True, slots=True)
class DocumentsSection:
    title: str = "Documents"


type CatalogueColumn = Literal["name", "type", "layer", "description", "valid_from", "valid_until"]


@dataclass(frozen=True, slots=True)
class CatalogueSection:
    """The elements of the scope of some types or layers, in a table (docs/adr/0088)."""

    title: str
    element_types: frozenset[ElementType] = frozenset()
    layers: frozenset[Layer] = frozenset()
    columns: tuple[CatalogueColumn, ...] = ("name", "type", "description")
    empty: str = "Aucun élément."

    def admits(self, element: Element) -> bool:
        return element.element_type in self.element_types or (
            element.element_type.layer in self.layers
        )


@dataclass(frozen=True, slots=True)
class MatrixSection:
    """The links between two sets of elements of the scope, a grid while both axes fit.

    Past `MAX_REPORT_MATRIX_AXIS` on either axis the same links are listed, after a sentence
    saying so: a matrix cut at 30 rows would read as a complete one (docs/adr/0088).
    """

    title: str
    rows: frozenset[ElementType]
    cols: frozenset[ElementType]
    empty: str

    def __post_init__(self) -> None:
        if self.rows & self.cols:
            msg = "a matrix crosses two disjoint sets of element types"
            raise ValueError(msg)


type CoverageView = Literal["summary", "requirements", "traces", "gaps"]


@dataclass(frozen=True, slots=True)
class CoverageSection:
    """The requirements coverage of the scope (docs/adr/0067): rates, list, traces or gaps."""

    title: str
    view: CoverageView = "summary"


type PlateauView = Literal["plateaus", "gaps"]


@dataclass(frozen=True, slots=True)
class PlateausSection:
    """The plateaus of the scope, in order, or what changes between consecutive ones."""

    title: str
    view: PlateauView = "plateaus"


type PhasesView = Literal["phases", "deliverables"]


@dataclass(frozen=True, slots=True)
class PhasesSection:
    """The phases of the engagement reported on, or its expected deliverables (docs/adr/0089).

    Printed only on an engagement: on a package the chapter is left out, heading included —
    a package has no phases, so nothing is missing from the model.
    """

    title: str
    view: PhasesView = "phases"


type GovernanceView = Literal["reviews", "dispensations", "contracts", "change_requests", "quality"]


@dataclass(frozen=True, slots=True)
class ComplianceSection:
    """One register of the engagement's governance (docs/adr/0086, 0087), or the quality
    findings of its scope counted by rule (docs/adr/0057) — read through their services."""

    title: str
    view: GovernanceView


type Section = (
    TextSection
    | ElementTableSection
    | DiagramSection
    | RelationsSection
    | DocumentsSection
    | CatalogueSection
    | MatrixSection
    | CoverageSection
    | PlateausSection
    | PhasesSection
    | ComplianceSection
)

type TemplateFamily = Literal["general", "togaf"]

_PLACEHOLDER: Final = re.compile(r"\{\{\s*subject\.(\w+)\s*\}\}")
_MARKDOWN_SPECIALS: Final = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~&])")


def substitute(text: str, fields: Mapping[str, str]) -> str:
    """Replace `{{subject.<field>}}` from a closed table; the value stays literal text."""

    def one(match: re.Match[str]) -> str:
        field = match.group(1)
        if field not in SUBJECT_FIELDS:
            msg = f"unknown template field subject.{field}"
            raise ValueError(msg)
        return _MARKDOWN_SPECIALS.sub(r"\\\1", fields[field])

    return _PLACEHOLDER.sub(one, text)


@dataclass(frozen=True, slots=True)
class ReportTemplate:
    """Shaped as a stored row would be (id, version, definition), so editable
    templates later add a table without changing this type."""

    id: str
    version: int
    title: str
    subjects: frozenset[SubjectKind]
    sections: tuple[Section, ...]
    family: TemplateFamily = "general"
    #: The TOGAF deliverable a template produces (docs/adr/0084), `None` for a general one.
    deliverable_kind: DeliverableKind | None = None

    def __post_init__(self) -> None:
        blank = dict.fromkeys(SUBJECT_FIELDS, "")
        for section in self.sections:
            if isinstance(section, TextSection):
                substitute(section.markdown, blank)  # raises on an unknown field

    @property
    def needs_documents(self) -> bool:
        return any(isinstance(section, DocumentsSection) for section in self.sections)

    @property
    def needs_diagrams(self) -> bool:
        return any(isinstance(section, DiagramSection) for section in self.sections)

    @property
    def needs_coverage(self) -> bool:
        return any(isinstance(section, CoverageSection) for section in self.sections)

    @property
    def needs_plateaus(self) -> bool:
        return any(isinstance(section, PlateausSection) for section in self.sections)

    @property
    def needs_governance(self) -> bool:
        return any(isinstance(section, ComplianceSection) for section in self.sections)


DIAGRAM_SHEET: Final = ReportTemplate(
    id="fiche-diagramme",
    version=1,
    title="Fiche de diagramme",
    subjects=frozenset({"diagram"}),
    sections=(
        TextSection(
            "Ce rapport décrit le diagramme **{{subject.name}}**.\n\n{{subject.description}}"
        ),
        DiagramSection(),
        ElementTableSection(columns=("name", "type", "layer", "description")),
        RelationsSection(),
        DocumentsSection(),
    ),
)

PACKAGE_INVENTORY: Final = ReportTemplate(
    id="inventaire-paquet",
    version=1,
    title="Inventaire d'un paquet",
    subjects=frozenset({"package"}),
    sections=(
        TextSection("Inventaire du paquet **{{subject.name}}**.\n\n{{subject.description}}"),
        ElementTableSection(columns=("name", "type", "layer", "description")),
        RelationsSection(),
        DiagramSection(),
    ),
)

# --- Scope read by the service ---------------------------------------------


@dataclass(frozen=True, slots=True)
class ScopedDocument:
    element_name: str
    filename: str
    markdown: str


@dataclass(frozen=True, slots=True)
class ReportScope:
    kind: SubjectKind
    name: str
    description: str
    diagrams: tuple[DiagramDetail, ...]
    elements: tuple[Element, ...]
    relationships: tuple[Relationship, ...]
    #: Read only for a template that needs it, and already narrowed to the scope.
    coverage: Coverage | None = None
    timeline: ScopedTimeline | None = None
    #: The engagement reported on, its phases and deliverables: set on an engagement only.
    engagement: Board | None = None
    #: Read only for a template that needs it, on an engagement (docs/adr/0089).
    governance: ScopedGovernance | None = None


@dataclass(frozen=True, slots=True)
class ScopedTimeline:
    """The plateaus of a scope, earliest first, and each consecutive pair compared."""

    plateaus: tuple[Element, ...]
    comparisons: tuple[PlateauComparison, ...] = field(default=())


def chronological(plateaus: Iterable[Element]) -> tuple[Element, ...]:
    """Plateaus earliest first, an undated one last, then by name (`sort_plateaus`'s order)."""
    summaries = (PlateauSummary(p, Lifespan.read_tolerant(p.properties), 0) for p in plateaus)
    return tuple(summary.element for summary in sort_plateaus(summaries))


def coverage_within(coverage: Coverage, element_ids: Collection[UUID]) -> Coverage:
    """The traces whose requirement is in the scope; a design or a test outside it is kept.

    The coverage is computed on the whole model, then narrowed: computed on the scope alone, a
    requirement realized by an element of another package would read as a gap (docs/adr/0088).
    """
    return Coverage(tuple(t for t in coverage.traces if t.requirement.id in element_ids))


@dataclass(frozen=True, slots=True)
class ScopedReview:
    review: ComplianceReview
    result: ReviewResult


@dataclass(frozen=True, slots=True)
class ScopedGovernance:
    """The engagement's registers as their services read them, and the quality run of its
    scope, every one read whole — a register past its ceiling is refused, never cut."""

    today: date
    reviews: tuple[ScopedReview, ...] = ()
    dispensations: tuple[Dispensation, ...] = ()
    contracts: tuple[ContractView, ...] = ()
    change_requests: tuple[ChangeRequest, ...] = ()
    quality: tuple[RuleCount, ...] = ()
    #: A rule was cut short (the duplicate scan's budget): a zero there proves nothing.
    quality_partial: bool = False


@dataclass(frozen=True, slots=True)
class DeliverableTarget:
    """Where a deposited report goes besides the bucket: the element that evidences the
    template's deliverable on the engagement reported on, at the revision read (docs/adr/0089).
    """

    element_id: UUID
    expected_revision: int


# --- The neutral document ---------------------------------------------------


@dataclass(frozen=True, slots=True)
class Heading:
    level: int
    text: str


@dataclass(frozen=True, slots=True)
class Paragraph:
    text: str


@dataclass(frozen=True, slots=True)
class MarkdownBlock:
    source: str


@dataclass(frozen=True, slots=True)
class Table:
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True, slots=True)
class Figure:
    """An SVG drawing already escaped by `render_svg`, and its caption."""

    svg: str
    caption: str


type Block = Heading | Paragraph | MarkdownBlock | Table | Figure


@dataclass(frozen=True, slots=True)
class ReportModel:
    title: str
    subtitle: str
    blocks: tuple[Block, ...]


type Renderer = Callable[[ReportModel], bytes]


@dataclass(frozen=True, slots=True)
class RenderedReport:
    content: bytes
    content_type: str
    filename: str
    duration_ms: int
    subject_name: str


_COLUMN_HEADERS: Final = {
    "name": "Nom",
    "type": "Type",
    "layer": "Couche",
    "description": "Description",
    "valid_from": "Début",
    "valid_until": "Fin",
}
#: What a cell says when the model says nothing.
NONE_CELL: Final = "—"


def _layer_label(element: Element) -> str:
    return element.element_type.layer.value.replace("_", " ").capitalize()


def _cell(element: Element, column: str) -> str:
    match column:
        case "name":
            return element.name
        case "type":
            return element.element_type.label
        case "layer":
            return _layer_label(element)
        case "valid_from" | "valid_until":
            return element.properties.get(column, "").strip() or NONE_CELL
        case _:
            return element.description


def _diagrams(section: DiagramSection, details: Sequence[DiagramDetail]) -> list[Block]:
    drawn = [detail for detail in details if section.draws(detail)]
    blocks: list[Block] = []
    if section.title is not None:
        blocks.append(Heading(2, section.title))
        if not drawn:
            blocks.append(Paragraph(section.empty))
    level = 2 if section.title is None else 3
    for detail in drawn:
        blocks += [
            Heading(level, detail.diagram.name),
            Figure(render_svg(detail), detail.diagram.name),
        ]
    return blocks


def _catalogue(section: CatalogueSection, ordered: Sequence[Element]) -> list[Block]:
    listed = [element for element in ordered if section.admits(element)]
    if not listed:
        return [Heading(2, section.title), Paragraph(section.empty)]
    return [
        Heading(2, section.title),
        Table(
            headers=tuple(_COLUMN_HEADERS[c] for c in section.columns),
            rows=tuple(tuple(_cell(e, c) for c in section.columns) for e in listed),
        ),
    ]


def _matrix(
    section: MatrixSection, ordered: Sequence[Element], relationships: Sequence[Relationship]
) -> list[Block]:
    rows = [e for e in ordered if e.element_type in section.rows]
    cols = [e for e in ordered if e.element_type in section.cols]
    blocks: list[Block] = [Heading(2, section.title)]
    if not rows or not cols:
        return [*blocks, Paragraph(section.empty)]
    on_rows = {e.id for e in rows}
    on_cols = {e.id for e in cols}
    links = [
        r
        for r in relationships
        if (r.source_id in on_rows and r.target_id in on_cols)
        or (r.source_id in on_cols and r.target_id in on_rows)
    ]
    if len(rows) > MAX_REPORT_MATRIX_AXIS or len(cols) > MAX_REPORT_MATRIX_AXIS:
        names = {e.id: e.name for e in (*rows, *cols)}
        blocks.append(
            Paragraph(
                f"{len(rows)} lignes et {len(cols)} colonnes : au-delà de "
                f"{MAX_REPORT_MATRIX_AXIS} par axe, la matrice est donnée en liste, "
                "avec tous ses liens."
            )
        )
        if not links:
            return [*blocks, Paragraph("Aucune relation.")]
        listed = sorted((names[r.source_id], verb_of(r), names[r.target_id]) for r in links)
        return [*blocks, Table(("Source", "Relation", "Cible"), tuple(listed))]
    cells: dict[tuple[UUID, UUID], list[str]] = {}
    for r in links:
        if r.source_id in on_rows:
            cells.setdefault((r.source_id, r.target_id), []).append(verb_of(r))
        else:
            cells.setdefault((r.target_id, r.source_id), []).append(f"← {verb_of(r)}")
    blocks.append(
        Paragraph(
            "Chaque case nomme les relations de la ligne vers la colonne ; "
            "« ← » marque une relation de la colonne vers la ligne."
        )
    )
    blocks.append(
        Table(
            headers=("", *(c.name for c in cols)),
            rows=tuple(
                (row.name, *("; ".join(sorted(cells.get((row.id, c.id), []))) for c in cols))
                for row in rows
            ),
        )
    )
    return blocks


_STATUS_LABELS: Final = {
    "proposed": "proposée",
    "approved": "approuvée",
    "implemented": "mise en œuvre",
    "verified": "vérifiée",
    "rejected": "rejetée",
    UNSET: NONE_CELL,
}
_PRIORITY_LABELS: Final = {
    "must": "doit",
    "should": "devrait",
    "could": "pourrait",
    UNSET: NONE_CELL,
}
_VERIFICATION_LABELS: Final = {
    Verification.VERIFIED: "vérifiée",
    Verification.FAILING: "en échec",
    Verification.UNVERIFIED: "non vérifiée",
}
_GAP_LABELS: Final = {
    Gap.DESIGN: "aucune conception ne la réalise",
    Gap.VERIFICATION: "aucun test réussi ne la vérifie",
}


def _percent(rate: float | None) -> str:
    return NONE_CELL if rate is None else f"{round(rate * 100)} %"


def _names(elements: Iterable[Element]) -> str:
    return ", ".join(e.name for e in elements) or NONE_CELL


def _identifier(trace: RequirementTrace) -> str:
    return trace.identifier or NONE_CELL


def _coverage(section: CoverageSection, coverage: Coverage | None) -> list[Block]:
    blocks: list[Block] = [Heading(2, section.title)]
    if coverage is None:
        return [*blocks, Paragraph("Couverture non lue.")]
    if not coverage.traces:
        return [*blocks, Paragraph("Aucune exigence dans ce périmètre.")]
    match section.view:
        case "summary":
            rows: tuple[tuple[str, ...], ...] = (
                ("Exigences et contraintes", str(coverage.total)),
                ("Actives (hors rejetées)", str(coverage.active)),
                ("Réalisées par une conception", str(coverage.designed)),
                ("Vérifiées", str(coverage.verified)),
                ("En échec", str(coverage.failing)),
                ("Non vérifiées", str(coverage.unverified)),
                ("Taux de conception", _percent(coverage.design_rate)),
                ("Taux de vérification", _percent(coverage.verification_rate)),
            )
            return [*blocks, Table(("Indicateur", "Valeur"), rows)]
        case "requirements":
            rows = tuple(
                (
                    _identifier(t),
                    t.requirement.name,
                    t.requirement.element_type.label,
                    _STATUS_LABELS[t.status],
                    _PRIORITY_LABELS[t.priority],
                    t.requirement.properties.get(SOURCE_PROPERTY, "").strip() or NONE_CELL,
                )
                for t in coverage.traces
            )
            headers: tuple[str, ...] = (
                "Identifiant",
                "Exigence",
                "Type",
                "Statut",
                "Priorité",
                "Source",
            )
            return [*blocks, Table(headers, rows)]
        case "traces":
            rows = tuple(
                (
                    _identifier(t),
                    t.requirement.name,
                    _names(t.designed_by),
                    _names(t.tested_by),
                    _VERIFICATION_LABELS[t.verification],
                )
                for t in coverage.traces
            )
            headers = ("Identifiant", "Exigence", "Conçue par", "Testée par", "Vérification")
            return [*blocks, Table(headers, rows)]
        case "gaps":
            gaps = [t for t in coverage.traces if t.gap is not Gap.NONE]
            if not gaps:
                return [*blocks, Paragraph("Aucun écart.")]
            rows = tuple((_identifier(t), t.requirement.name, _GAP_LABELS[t.gap]) for t in gaps)
            return [*blocks, Table(("Identifiant", "Exigence", "Écart"), rows)]


def _day(day: date | None) -> str:
    return day.isoformat() if day is not None else "ouvert"


def _plateaus(section: PlateausSection, timeline: ScopedTimeline | None) -> list[Block]:
    blocks: list[Block] = [Heading(2, section.title)]
    if timeline is None:
        return [*blocks, Paragraph("Plateaux non lus.")]
    if section.view == "plateaus":
        if not timeline.plateaus:
            return [*blocks, Paragraph("Aucun plateau dans ce périmètre.")]
        rows: list[tuple[str, ...]] = []
        for plateau in timeline.plateaus:
            lifespan = Lifespan.read_tolerant(plateau.properties)
            rows.append(
                (
                    plateau.name,
                    _day(lifespan.start),
                    _day(lifespan.end),
                    plateau.description or NONE_CELL,
                )
            )
        return [*blocks, Table(("Plateau", "Début", "Fin", "Description"), tuple(rows))]
    if not timeline.comparisons:
        return [
            *blocks,
            Paragraph("Aucun écart : il faut au moins deux plateaux dans ce périmètre."),
        ]
    for comparison in timeline.comparisons:
        blocks.append(Heading(3, f"{comparison.a.name} → {comparison.b.name}"))
        moves = (
            ("sort", comparison.diff.only_in_a),
            ("arrive", comparison.diff.only_in_b),
            ("reste", comparison.diff.common),
            ("écart dessiné", comparison.gaps),
        )
        moved = [(move, e.name, e.element_type.label) for move, found in moves for e in found]
        if not moved:
            blocks.append(Paragraph("Aucun élément dans ces deux plateaux."))
        else:
            blocks.append(Table(("Mouvement", "Élément", "Type"), tuple(moved)))
        if comparison.gaps_truncated:
            blocks.append(
                Paragraph(
                    f"Plus de {MAX_GAPS_LISTED} écarts dessinés entre ces deux plateaux : "
                    "seuls les premiers, par nom, sont listés."
                )
            )
    return blocks


# --- The engagement and its governance (docs/adr/0089) ----------------------
# Translation tables, the same words as the SPA's (`admLabels.ts`, `complianceLabels.ts`):
# a document is read by people, a code is not. Exhaustive, so a value added to an enum fails
# the test that builds every view rather than printing a raw code.

PHASE_LABELS: Final[Mapping[Phase, str]] = {
    Phase.PRELIMINARY: "Phase préliminaire",
    Phase.A: "Phase A — Vision d'architecture",
    Phase.B: "Phase B — Architecture métier",
    Phase.C: "Phase C — Systèmes d'information",
    Phase.D: "Phase D — Architecture technologique",
    Phase.E: "Phase E — Opportunités et solutions",
    Phase.F: "Phase F — Planification de la migration",
    Phase.G: "Phase G — Gouvernance de la mise en œuvre",
    Phase.H: "Phase H — Gestion du changement",
    Phase.REQUIREMENTS: "Gestion des exigences",
}
_PHASE_STATES: Final[Mapping[PhaseState, str]] = {
    PhaseState.NOT_STARTED: "Pas commencée",
    PhaseState.IN_PROGRESS: "En cours",
    PhaseState.COMPLETED: "Terminée",
    PhaseState.SKIPPED: "Passée",
}
_ENGAGEMENT_STATUSES: Final[Mapping[EngagementStatus, str]] = {
    EngagementStatus.DRAFT: "Brouillon",
    EngagementStatus.ACTIVE: "Actif",
    EngagementStatus.CLOSED: "Clos",
    EngagementStatus.CANCELLED: "Annulé",
}
DELIVERABLE_LABELS: Final[Mapping[DeliverableKind, str]] = {
    DeliverableKind.ARCHITECTURE_VISION: "Vision d'architecture",
    DeliverableKind.STATEMENT_OF_ARCHITECTURE_WORK: "Énoncé de travail d'architecture",
    DeliverableKind.ARCHITECTURE_DEFINITION_DOCUMENT: "Document de définition de l'architecture",
    DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION: (
        "Spécification des exigences d'architecture"
    ),
    DeliverableKind.ARCHITECTURE_ROADMAP: "Feuille de route d'architecture",
    DeliverableKind.IMPLEMENTATION_MIGRATION_PLAN: "Plan de mise en œuvre et de migration",
    DeliverableKind.ARCHITECTURE_CONTRACT: "Contrat d'architecture",
    DeliverableKind.COMPLIANCE_ASSESSMENT: "Évaluation de conformité",
    DeliverableKind.CHANGE_REQUEST: "Demande de changement",
}
_DELIVERABLE_STATES: Final[Mapping[DeliverableState, str]] = {
    DeliverableState.EXPECTED: "Attendu",
    DeliverableState.DRAFT: "Brouillon",
    DeliverableState.IN_REVIEW: "En revue",
    DeliverableState.ACCEPTED: "Accepté",
    DeliverableState.WAIVED: "Dispensé",
}
_REVIEW_STATES: Final[Mapping[ReviewState, str]] = {
    ReviewState.DRAFT: "Brouillon",
    ReviewState.SUBMITTED: "Soumise",
    ReviewState.APPROVED: "Approuvée",
    ReviewState.REJECTED: "Rejetée",
}
_OUTCOMES: Final[Mapping[ReviewOutcome, str]] = {
    ReviewOutcome.NOT_ASSESSED: "Non évaluée",
    ReviewOutcome.CONFORMANT: "Conforme",
    ReviewOutcome.CONFORMANT_WITH_DISPENSATIONS: "Conforme avec dérogations",
    ReviewOutcome.NON_CONFORMANT: "Non conforme",
}
_DISPENSATION_STATES: Final[Mapping[DispensationState, str]] = {
    DispensationState.REQUESTED: "Demandée",
    DispensationState.GRANTED: "Accordée",
    DispensationState.REFUSED: "Refusée",
    DispensationState.REVOKED: "Révoquée",
    DispensationState.SUPERSEDED: "Remplacée",
}
#: A contract's signature is its element's review, read as the register serves it (a string).
_APPROVALS: Final[Mapping[str, str]] = {
    "draft": "Brouillon",
    "in_review": "En revue",
    "approved": "Approuvé (signé)",
}
_CHANGE_STATES: Final[Mapping[ChangeRequestState, str]] = {
    ChangeRequestState.SUBMITTED: "Soumise",
    ChangeRequestState.ASSESSED: "Évaluée",
    ChangeRequestState.APPROVED: "Approuvée",
    ChangeRequestState.REJECTED: "Rejetée",
    ChangeRequestState.CLOSED: "Close",
}
_CHANGE_CLASSES: Final[Mapping[ChangeClass, str]] = {
    ChangeClass.SIMPLIFICATION: "Simplification",
    ChangeClass.INCREMENTAL: "Incrémental",
    ChangeClass.REARCHITECTING: "Ré-architecture",
}
_RULES: Final[Mapping[RuleCode, str]] = {
    RuleCode.ORPHAN: "Orphelin",
    RuleCode.DUPLICATE_PROBABLE: "Doublon probable",
    RuleCode.NAMING: "Nommage",
    RuleCode.MISSING_PROPERTY: "Propriété manquante",
    RuleCode.NO_DESCRIPTION: "Sans description",
    RuleCode.INCONSISTENT_RELATIONSHIP: "Relation incohérente",
    RuleCode.UNREADABLE_PROPERTY: "Valeur illisible",
    RuleCode.OUTSIDE_VIEWPOINT: "Hors point de vue",
    RuleCode.DISPENSATION_EXPIRED: "Dérogation expirée",
}
_SEVERITIES: Final[Mapping[Severity, str]] = {
    Severity.ERROR: "Erreur",
    Severity.WARNING: "Avertissement",
    Severity.INFO: "Information",
}


def _evidence(deliverable: Deliverable) -> str:
    if deliverable.element_id is None:
        return f"Dispensé : {deliverable.waived_reason or NONE_CELL}"
    return deliverable.element_name or NONE_CELL


def _phases(section: PhasesSection, board: Board | None) -> list[Block]:
    if board is None:
        return []  # a package has no phases: the chapter is the engagement's alone
    blocks: list[Block] = [Heading(2, section.title)]
    engagement = board.state.engagement
    if section.view == "phases":
        status = _ENGAGEMENT_STATUSES[engagement.status]
        blocks.append(Paragraph(f"Statut de l'engagement : {status}."))
        rows: tuple[tuple[str, ...], ...] = tuple(
            (
                PHASE_LABELS[row.phase],
                _PHASE_STATES[row.state],
                str(row.iteration) if row.iteration else NONE_CELL,
                ", ".join(DELIVERABLE_LABELS[kind] for kind in row.missing) or NONE_CELL,
            )
            for row in board.phases
        )
        return [*blocks, Table(("Phase", "État", "Itération", "Livrables manquants"), rows)]
    rows = tuple(
        (
            DELIVERABLE_LABELS[row.kind],
            _DELIVERABLE_STATES[row.state],
            "; ".join(_evidence(d) for d in board.state.deliverables if d.kind is row.kind)
            or NONE_CELL,
        )
        for row in board.kinds
    )
    return [*blocks, Table(("Livrable", "État", "Pièces"), rows)]


def _governance(section: ComplianceSection, governance: ScopedGovernance | None) -> list[Block]:
    blocks: list[Block] = [Heading(2, section.title)]
    if governance is None:
        return [*blocks, Paragraph("Non lu : ce chapitre se remplit sur un engagement.")]
    match section.view:
        case "reviews":
            if not governance.reviews:
                return [*blocks, Paragraph("Aucune revue de conformité.")]
            headers: tuple[str, ...] = (
                "Revue",
                "Sujet",
                "État",
                "Résultat",
                "Non-conformités couvertes",
                "Non-conformités non couvertes",
            )
            rows: tuple[tuple[str, ...], ...] = tuple(
                (
                    r.review.title,
                    r.review.subject_name or "L'engagement",
                    _REVIEW_STATES[r.review.state],
                    _OUTCOMES[r.result.outcome],
                    str(r.result.covered),
                    str(r.result.uncovered),
                )
                for r in governance.reviews
            )
        case "dispensations":
            if not governance.dispensations:
                return [*blocks, Paragraph("Aucune dérogation.")]
            headers = ("Sujet", "Critère", "État", "Échéance", "En vigueur")
            rows = tuple(
                (
                    d.subject_name,
                    d.criterion_name,
                    _DISPENSATION_STATES[d.state],
                    d.expires_on.isoformat(),
                    "oui" if d.in_force(governance.today) else "non",
                )
                for d in governance.dispensations
            )
        case "contracts":
            if not governance.contracts:
                return [*blocks, Paragraph("Aucun contrat d'architecture.")]
            headers = ("Contrat", "Signature", "Début", "Fin")
            rows = tuple(
                (
                    c.name,
                    _APPROVALS.get(c.approval, c.approval),
                    c.valid_from or NONE_CELL,
                    c.valid_until or NONE_CELL,
                )
                for c in governance.contracts
            )
        case "change_requests":
            if not governance.change_requests:
                return [*blocks, Paragraph("Aucune demande de changement.")]
            headers = ("Demande", "État", "Classement", "Éléments touchés")
            rows = tuple(
                (
                    c.title,
                    _CHANGE_STATES[c.state],
                    _CHANGE_CLASSES[c.classification] if c.classification else NONE_CELL,
                    str(len(c.elements)),
                )
                for c in governance.change_requests
            )
        case "quality":
            headers = ("Règle", "Gravité", "Constats")
            rows = tuple(
                (_RULES[c.rule], _SEVERITIES[c.severity], str(c.count)) for c in governance.quality
            )
            if governance.quality_partial:
                blocks.append(
                    Paragraph(
                        "La recherche des doublons a été écourtée : un compte nul n'y prouve rien."
                    )
                )
    return [*blocks, Table(headers, rows)]


def build_model(
    template: ReportTemplate,
    scope: ReportScope,
    documents: Sequence[ScopedDocument],
    *,
    now: datetime,
) -> ReportModel:
    """The neutral document for `template` over `scope`: pure, ordered, deterministic."""
    fields = {"name": scope.name, "description": scope.description, "kind": scope.kind}
    names = {element.id: element.name for element in scope.elements}
    ordered = sorted(scope.elements, key=lambda e: (e.name.casefold(), str(e.id)))
    blocks: list[Block] = []
    for section in template.sections:
        match section:
            case TextSection():
                blocks.append(MarkdownBlock(substitute(section.markdown, fields)))
            case DiagramSection():
                blocks += _diagrams(section, scope.diagrams)
            case CatalogueSection():
                blocks += _catalogue(section, ordered)
            case MatrixSection():
                blocks += _matrix(section, ordered, scope.relationships)
            case CoverageSection():
                blocks += _coverage(section, scope.coverage)
            case PlateausSection():
                blocks += _plateaus(section, scope.timeline)
            case ElementTableSection():
                blocks.append(Heading(2, section.title))
                if not ordered:
                    blocks.append(Paragraph("Aucun élément."))
                else:
                    blocks.append(
                        Table(
                            headers=tuple(_COLUMN_HEADERS[c] for c in section.columns),
                            rows=tuple(
                                tuple(_cell(e, c) for c in section.columns) for e in ordered
                            ),
                        )
                    )
            case RelationsSection():
                blocks.append(Heading(2, section.title))
                if not scope.relationships:
                    blocks.append(Paragraph("Aucune relation."))
                order = list(RelationshipType)
                for kind in sorted(
                    {r.relationship_type for r in scope.relationships}, key=order.index
                ):
                    rows = sorted(
                        (
                            names.get(r.source_id, "(hors périmètre)"),
                            verb_of(r),
                            names.get(r.target_id, "(hors périmètre)"),
                        )
                        for r in scope.relationships
                        if r.relationship_type is kind
                    )
                    blocks += [
                        Heading(3, kind.value.replace("_", " ").capitalize()),
                        Table(("Source", "Relation", "Cible"), tuple(rows)),
                    ]
            case PhasesSection():
                blocks += _phases(section, scope.engagement)
            case ComplianceSection():
                blocks += _governance(section, scope.governance)
            case DocumentsSection():
                blocks.append(Heading(2, section.title))
                if not documents:
                    blocks.append(Paragraph("Aucun document."))
                for document in documents:
                    blocks += [
                        Heading(3, f"{document.element_name} — {document.filename}"),
                        MarkdownBlock(document.markdown),
                    ]
    return ReportModel(
        title=f"{template.title} — {scope.name}",
        subtitle=(f"Généré le {now:%Y-%m-%d %H:%M} UTC — modèle {template.id} v{template.version}"),
        blocks=tuple(blocks),
    )


def scope_text_bytes(scope: ReportScope) -> int:
    """What the names and descriptions of a scope weigh, counted before anything is built."""
    return sum(len(e.name) + len(e.description) for e in scope.elements)


def model_text_bytes(model: ReportModel) -> int:
    """What a built model weighs: its text, its tables and its drawings."""
    total = len(model.title) + len(model.subtitle)
    for block in model.blocks:
        match block:
            case Heading() | Paragraph():
                total += len(block.text)
            case MarkdownBlock():
                total += len(block.source)
            case Table():
                total += sum(len(h) for h in block.headers)
                total += sum(len(cell) for row in block.rows for cell in row)
            case Figure():
                total += len(block.svg) + len(block.caption)
    return total


def model_nodes(model: ReportModel) -> int:
    """How many things a serialiser must lay out: blocks, table cells, markdown lines.

    A markdown line stands for a block (a paragraph, a list item, a code line): the source is
    counted, never rendered, so the count is cheap and the engine is not started to learn it.
    """
    total = 0
    for block in model.blocks:
        match block:
            case Table():
                total += 1 + len(block.headers) + sum(len(row) + 1 for row in block.rows)
            case MarkdownBlock():
                total += 1 + sum(1 for line in block.source.splitlines() if line.strip())
            case _:
                total += 1
    return total


# --- File names -------------------------------------------------------------


def slugify(text: str, *, limit: int = 40) -> str:
    """An ASCII slug: accents folded, anything else collapsed to `-`; `sujet` if nothing is left."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")[:limit].strip("-")
    return slug or "sujet"


def report_filename(
    *, now: datetime, subject_name: str, template_id: str, fmt: str, unique: str = ""
) -> str:
    parts = [f"{now:%Y-%m-%d}", slugify(subject_name), template_id]
    if unique:
        parts.append(unique)
    return f"{'-'.join(parts)}.{fmt}"


def report_key(filename: str, now: datetime) -> str:
    return f"reports/{now:%Y}/{filename}"
