"""The TOGAF deliverables as built-in report templates (docs/adr/0088)."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from ea.domain.adm import DeliverableKind
from ea.domain.archimate import ElementType
from ea.domain.model import Element
from ea.domain.report_html import to_html
from ea.domain.report_templates import BUILT_IN_TEMPLATES, template_by_id
from ea.domain.reports import (
    SUBJECT_FIELDS,
    MarkdownBlock,
    Paragraph,
    RelationsSection,
    ReportScope,
    ScopedTimeline,
    TextSection,
    build_model,
    model_nodes,
)
from ea.domain.requirements import compute_coverage
from ea.domain.togaf_reports import TOGAF_TEMPLATES

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
#: The four that take a package, and the Compliance Assessment, an engagement's only.
PACKAGE_IDS = [
    "togaf-architecture-vision",
    "togaf-architecture-definition",
    "togaf-requirements-specification",
    "togaf-migration-plan",
]
TOGAF_IDS = [*PACKAGE_IDS, "togaf-compliance-assessment"]


def an_empty_package(name: str = "Finance") -> ReportScope:
    return ReportScope(
        "package",
        name,
        "",
        (),
        (),
        (),
        coverage=compute_coverage((), ()),
        timeline=ScopedTimeline(()),
    )


class TestTheLibrary:
    def test_every_togaf_template_is_listed_once(self) -> None:
        listed = [t.id for t in BUILT_IN_TEMPLATES.values() if t.family == "togaf"]

        assert listed == TOGAF_IDS
        assert [t.id for t in TOGAF_TEMPLATES] == TOGAF_IDS

    def test_the_general_templates_stay_general(self) -> None:
        assert template_by_id("fiche-diagramme").family == "general"
        assert template_by_id("fiche-diagramme").deliverable_kind is None

    def test_each_names_the_deliverable_it_produces(self) -> None:
        kinds = [template_by_id(i).deliverable_kind for i in TOGAF_IDS]

        assert kinds == [
            DeliverableKind.ARCHITECTURE_VISION,
            DeliverableKind.ARCHITECTURE_DEFINITION_DOCUMENT,
            DeliverableKind.ARCHITECTURE_REQUIREMENTS_SPECIFICATION,
            DeliverableKind.IMPLEMENTATION_MIGRATION_PLAN,
            DeliverableKind.COMPLIANCE_ASSESSMENT,
        ]

    @pytest.mark.parametrize("template_id", TOGAF_IDS)
    def test_template_ids_fit_the_api_pattern(self, template_id: str) -> None:
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", template_id)
        assert len(template_id) <= 64

    @pytest.mark.parametrize("template_id", PACKAGE_IDS)
    def test_a_togaf_template_takes_a_package_or_an_engagement(self, template_id: str) -> None:
        assert template_by_id(template_id).subjects == frozenset({"package", "engagement"})

    def test_the_compliance_assessment_takes_an_engagement_only(self) -> None:
        assessment = template_by_id("togaf-compliance-assessment")

        assert assessment.subjects == frozenset({"engagement"})
        assert assessment.needs_governance
        assert not any(template_by_id(i).needs_governance for i in PACKAGE_IDS)

    def test_what_each_one_reads_beyond_the_scope(self) -> None:
        needs = {
            i: (
                template_by_id(i).needs_coverage,
                template_by_id(i).needs_plateaus,
                template_by_id(i).needs_documents,
            )
            for i in TOGAF_IDS
        }

        assert needs == {
            "togaf-architecture-vision": (True, False, False),
            "togaf-architecture-definition": (False, True, True),
            "togaf-requirements-specification": (True, False, False),
            "togaf-migration-plan": (False, True, False),
            "togaf-compliance-assessment": (True, False, False),
        }


class TestBuilding:
    @pytest.mark.parametrize("template_id", PACKAGE_IDS)
    def test_every_togaf_template_builds_over_an_empty_package(self, template_id: str) -> None:
        model = build_model(template_by_id(template_id), an_empty_package(), (), now=NOW)

        assert model.title.endswith("— Finance")
        assert any(isinstance(b, Paragraph) and b.text.startswith("Aucun") for b in model.blocks)
        assert not any(
            isinstance(b, Paragraph) and b.text.endswith("non lue.") for b in model.blocks
        )

    @pytest.mark.parametrize("template", TOGAF_TEMPLATES, ids=TOGAF_IDS)
    def test_every_text_section_uses_only_known_subject_fields(self, template: object) -> None:
        for section in template.sections:  # type: ignore[attr-defined]
            if isinstance(section, TextSection):
                used = set(re.findall(r"\{\{\s*subject\.(\w+)\s*\}\}", section.markdown))
                assert used <= set(SUBJECT_FIELDS)
                assert "name" in used

    @pytest.mark.parametrize("template_id", TOGAF_IDS)
    def test_the_introduction_says_word_carries_no_drawing(self, template_id: str) -> None:
        model = build_model(template_by_id(template_id), an_empty_package(), (), now=NOW)

        intro = next(b for b in model.blocks if isinstance(b, MarkdownBlock))
        assert "Word ne porte pas les dessins" in intro.source

    def test_the_definition_document_carries_no_full_relations_section(self) -> None:
        definition = template_by_id("togaf-architecture-definition")

        assert not any(isinstance(s, RelationsSection) for s in definition.sections)

    @pytest.mark.parametrize("template_id", TOGAF_IDS)
    def test_a_person_s_text_in_a_name_stays_text(self, template_id: str) -> None:
        hostile = "<script>alert(1)</script> **x**"
        elements = (
            Element.create(element_type=ElementType.STAKEHOLDER, name=hostile, now=NOW),
            Element.create(element_type=ElementType.REQUIREMENT, name=hostile, now=NOW),
            Element.create(element_type=ElementType.WORK_PACKAGE, name=hostile, now=NOW),
        )
        scope = ReportScope(
            "package",
            hostile,
            hostile,
            (),
            elements,
            (),
            coverage=compute_coverage(elements, ()),
            timeline=ScopedTimeline(()),
        )

        html = to_html(build_model(template_by_id(template_id), scope, (), now=NOW))

        assert "<script>" not in html
        assert "&lt;script&gt;" in html


class TestTheNodeCeiling:
    def test_model_nodes_counts_a_matrix_by_its_cells(self) -> None:
        definition = template_by_id("togaf-architecture-definition")
        apps = [
            Element.create(element_type=ElementType.APPLICATION_COMPONENT, name=f"A{i}", now=NOW)
            for i in range(10)
        ]
        nodes = [
            Element.create(element_type=ElementType.NODE, name=f"N{i}", now=NOW) for i in range(10)
        ]
        bare = build_model(definition, an_empty_package(), (), now=NOW)
        scope = ReportScope(
            "package",
            "Finance",
            "",
            (),
            (*apps, *nodes),
            (),
            coverage=None,
            timeline=ScopedTimeline(()),
        )

        model = build_model(definition, scope, (), now=NOW)

        # Two catalogues of ten rows (heading kept, "Aucun" replaced by a 3-column table) and
        # one 10x10 grid with its header row, its row labels and the sentence that reads it.
        catalogue = (1 + 3 + 10 * 4) - 1
        grid = (1 + (1 + 11 + 10 * 12)) - 1
        assert model_nodes(model) - model_nodes(bare) == 2 * catalogue + grid
