"""The TOGAF deliverables as report templates, over a package or an ADM engagement
(docs/adr/0088, 0089).

Each one is a composition of sections over the neutral `ReportModel` of docs/adr/0062: a
catalogue, a matrix, a coverage and a timeline are all tables, so no serialiser learns a new
block. The narrative comes from what the model already holds - the subject's description, the
descriptions of its elements, the documents attached to them - and a chapter with nothing to
say prints « Aucun … »: the document shows what the model lacks, it does not invent it.

On an engagement the scope is its package, and the vision and the migration plan add the
engagement's phases and deliverables; the Compliance Assessment takes an engagement only, since
its registers are the engagement's (docs/adr/0089).

A Word file carries no drawing (docs/adr/0062, point 9): each diagram becomes a note pointing
to the HTML or the PDF, and the introductions say so.
"""

from __future__ import annotations

from typing import Final

from ea.domain.adm import DeliverableKind
from ea.domain.archimate import ElementType, Layer
from ea.domain.archimate.viewpoints import ViewpointId
from ea.domain.reports import (
    CatalogueSection,
    ComplianceSection,
    CoverageSection,
    DiagramSection,
    DocumentsSection,
    MatrixSection,
    PhasesSection,
    PlateausSection,
    ReportTemplate,
    SubjectKind,
    TextSection,
)

#: A package, or an engagement — whose scope is its package (docs/adr/0089).
_SCOPES: Final[frozenset[SubjectKind]] = frozenset({"package", "engagement"})

_WORD_NOTE: Final = (
    "La version Word ne porte pas les dessins des diagrammes : ils figurent dans les "
    "versions HTML et PDF de ce document."
)


def _introduction(what: str, chapters: str) -> TextSection:
    return TextSection(
        f"{what} — **{{{{subject.name}}}}**.\n\n"
        "{{subject.description}}\n\n"
        f"{chapters} Chaque chapitre est lu dans le modèle au moment de la génération ; "
        "un chapitre vide dit ce qui manque au modèle, il ne l'invente pas.\n\n"
        f"{_WORD_NOTE}"
    )


_PRINCIPLES: Final = CatalogueSection(
    "Principes",
    element_types=frozenset({ElementType.PRINCIPLE}),
    columns=("name", "description"),
    empty="Aucun principe.",
)

ARCHITECTURE_VISION: Final = ReportTemplate(
    id="togaf-architecture-vision",
    version=2,
    title="Vision d'architecture (TOGAF)",
    subjects=_SCOPES,
    family="togaf",
    deliverable_kind=DeliverableKind.ARCHITECTURE_VISION,
    sections=(
        _introduction(
            "Vision d'architecture",
            "Elle rassemble les parties prenantes, leurs pilotes, les buts et les résultats "
            "visés, et les principes qui encadrent le travail.",
        ),
        PhasesSection("Phases de l'engagement", view="phases"),
        PhasesSection("Livrables attendus", view="deliverables"),
        CatalogueSection(
            "Parties prenantes",
            element_types=frozenset({ElementType.STAKEHOLDER}),
            columns=("name", "description"),
            empty="Aucune partie prenante.",
        ),
        CatalogueSection(
            "Pilotes, buts et résultats",
            element_types=frozenset({ElementType.DRIVER, ElementType.GOAL, ElementType.OUTCOME}),
            columns=("name", "type", "description"),
            empty="Aucun pilote, but ni résultat.",
        ),
        _PRINCIPLES,
        MatrixSection(
            "Parties prenantes et buts",
            rows=frozenset({ElementType.STAKEHOLDER}),
            cols=frozenset({ElementType.GOAL}),
            empty="Aucune partie prenante ou aucun but : pas de matrice.",
        ),
        DiagramSection(
            title="Diagrammes de motivation et de stratégie",
            viewpoints=frozenset(
                {
                    ViewpointId.STAKEHOLDER,
                    ViewpointId.GOAL_REALIZATION,
                    ViewpointId.MOTIVATION,
                    ViewpointId.OUTCOME_REALIZATION,
                    ViewpointId.STRATEGY,
                    ViewpointId.CAPABILITY,
                    ViewpointId.VALUE_STREAM,
                }
            ),
            empty=(
                "Aucun diagramme : un diagramme du paquet figure ici s'il déclare un point de "
                "vue de motivation ou de stratégie."
            ),
        ),
        CoverageSection("Exigences de haut niveau", view="summary"),
    ),
)

ARCHITECTURE_DEFINITION: Final = ReportTemplate(
    id="togaf-architecture-definition",
    version=2,
    title="Document de définition d'architecture (TOGAF)",
    subjects=_SCOPES,
    family="togaf",
    deliverable_kind=DeliverableKind.ARCHITECTURE_DEFINITION_DOCUMENT,
    sections=(
        _introduction(
            "Document de définition d'architecture",
            "Il décrit l'architecture couche par couche, les liens entre applications, "
            "fonctions et infrastructure, et le passage d'un plateau à l'autre. Les liens y "
            "sont donnés en matrices et non en liste complète, pour qu'un paquet de taille "
            "ordinaire tienne dans un document.",
        ),
        _PRINCIPLES,
        CatalogueSection(
            "Architecture stratégique",
            layers=frozenset({Layer.STRATEGY}),
            empty="Aucun élément de stratégie.",
        ),
        CatalogueSection(
            "Architecture métier",
            layers=frozenset({Layer.BUSINESS}),
            empty="Aucun élément métier.",
        ),
        CatalogueSection(
            "Architecture des données et des applications",
            layers=frozenset({Layer.APPLICATION}),
            empty="Aucun élément applicatif.",
        ),
        CatalogueSection(
            "Architecture technologique",
            layers=frozenset({Layer.TECHNOLOGY, Layer.PHYSICAL}),
            empty="Aucun élément technologique.",
        ),
        MatrixSection(
            "Applications et fonctions ou processus métier",
            rows=frozenset({ElementType.APPLICATION_COMPONENT}),
            cols=frozenset({ElementType.BUSINESS_FUNCTION, ElementType.BUSINESS_PROCESS}),
            empty="Aucune application ou aucune fonction ni processus métier : pas de matrice.",
        ),
        MatrixSection(
            "Applications et nœuds",
            rows=frozenset({ElementType.APPLICATION_COMPONENT}),
            cols=frozenset({ElementType.NODE}),
            empty="Aucune application ou aucun nœud : pas de matrice.",
        ),
        DiagramSection(title="Diagrammes"),
        PlateausSection("Plateaux", view="plateaus"),
        PlateausSection("Écarts entre plateaux", view="gaps"),
        DocumentsSection(),
    ),
)

REQUIREMENTS_SPECIFICATION: Final = ReportTemplate(
    id="togaf-requirements-specification",
    version=2,
    title="Spécification des exigences d'architecture (TOGAF)",
    subjects=_SCOPES,
    family="togaf",
    deliverable_kind=DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
    sections=(
        _introduction(
            "Spécification des exigences d'architecture",
            "Elle liste les exigences et les contraintes du paquet, ce qui les réalise et ce "
            "qui les vérifie. La couverture est celle du modèle entier : une conception rangée "
            "dans un autre paquet compte, et elle est nommée.",
        ),
        CoverageSection("Exigences et contraintes", view="requirements"),
        CoverageSection("Couverture", view="summary"),
        CoverageSection("Traçabilité", view="traces"),
        CoverageSection("Écarts de conception et de vérification", view="gaps"),
    ),
)

MIGRATION_PLAN: Final = ReportTemplate(
    id="togaf-migration-plan",
    version=2,
    title="Plan de mise en œuvre et de migration (TOGAF)",
    subjects=_SCOPES,
    family="togaf",
    deliverable_kind=DeliverableKind.IMPLEMENTATION_MIGRATION_PLAN,
    sections=(
        _introduction(
            "Plan de mise en œuvre et de migration",
            "Il donne les plateaux dans l'ordre, ce qui change de l'un au suivant, et les "
            "lots de travail et livrables qui portent ce changement.",
        ),
        PhasesSection("Phases de l'engagement", view="phases"),
        PlateausSection("Plateaux", view="plateaus"),
        PlateausSection("Écarts entre plateaux consécutifs", view="gaps"),
        CatalogueSection(
            "Lots de travail et livrables",
            element_types=frozenset({ElementType.WORK_PACKAGE, ElementType.DELIVERABLE}),
            columns=("name", "type", "valid_from", "valid_until", "description"),
            empty="Aucun lot de travail ni livrable.",
        ),
        MatrixSection(
            "Lots de travail et plateaux",
            rows=frozenset({ElementType.WORK_PACKAGE}),
            cols=frozenset({ElementType.PLATEAU}),
            empty="Aucun lot de travail ou aucun plateau : pas de matrice.",
        ),
    ),
)

COMPLIANCE_ASSESSMENT: Final = ReportTemplate(
    id="togaf-compliance-assessment",
    version=1,
    title="Évaluation de conformité (TOGAF)",
    subjects=frozenset({"engagement"}),
    family="togaf",
    deliverable_kind=DeliverableKind.COMPLIANCE_ASSESSMENT,
    sections=(
        _introduction(
            "Évaluation de conformité",
            "Elle rassemble la couverture des exigences du périmètre et ses écarts, les revues "
            "de conformité de l'engagement avec leur résultat du jour, les dérogations, les "
            "contrats d'architecture, les demandes de changement et les constats du contrôle "
            "qualité, comptés par règle.",
        ),
        CoverageSection("Synthèse de couverture", view="summary"),
        CoverageSection("Écarts", view="gaps"),
        ComplianceSection("Revues de conformité", "reviews"),
        ComplianceSection("Dérogations", "dispensations"),
        ComplianceSection("Contrats d'architecture", "contracts"),
        ComplianceSection("Demandes de changement", "change_requests"),
        ComplianceSection("Constats qualité par règle", "quality"),
    ),
)

#: In the order `GET /report-templates` lists them, after the general ones.
TOGAF_TEMPLATES: Final = (
    ARCHITECTURE_VISION,
    ARCHITECTURE_DEFINITION,
    REQUIREMENTS_SPECIFICATION,
    MIGRATION_PLAN,
    COMPLIANCE_ASSESSMENT,
)
