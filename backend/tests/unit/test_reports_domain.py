"""Templates, the closed substitution, and the model built from a scope."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from ea.domain.archimate import ElementType, Layer, RelationshipType
from ea.domain.archimate.viewpoints import ViewpointId
from ea.domain.diagrams import Diagram, DiagramDetail, DiagramNode
from ea.domain.errors import UnknownReportTemplateError
from ea.domain.model import Element, Relationship
from ea.domain.ports import GraphView
from ea.domain.report_templates import BUILT_IN_TEMPLATES, template_by_id
from ea.domain.reports import (
    MAX_REPORT_MATRIX_AXIS,
    NONE_CELL,
    Block,
    CatalogueSection,
    CoverageSection,
    DiagramSection,
    Figure,
    Heading,
    MarkdownBlock,
    MatrixSection,
    Paragraph,
    PlateausSection,
    ReportScope,
    ReportTemplate,
    ScopedDocument,
    ScopedTimeline,
    Section,
    Table,
    TextSection,
    build_model,
    chronological,
    coverage_within,
    report_filename,
    report_key,
    slugify,
    substitute,
)
from ea.domain.requirements import Coverage, compute_coverage
from ea.domain.timeline import PlateauComparison, diff_plateaus

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)


def an_element(name: str = "Facturation", description: str = "") -> Element:
    return Element.create(
        element_type=ElementType.APPLICATION_COMPONENT, name=name, now=NOW, description=description
    )


def a_scope(
    elements: tuple[Element, ...] = (),
    links: tuple[Relationship, ...] = (),
    name: str = "Vente",
    description: str = "",
) -> ReportScope:
    diagram = Diagram.create(name=name, description=description, now=NOW)
    nodes = tuple(DiagramNode(e.id, 10 * i, 10) for i, e in enumerate(elements))
    detail = DiagramDetail(diagram, nodes, GraphView(elements, links))
    return ReportScope(
        kind="diagram",
        name=name,
        description=description,
        diagrams=(detail,),
        elements=elements,
        relationships=links,
    )


SHEET = template_by_id("fiche-diagramme")


class TestTheTemplates:
    def test_the_diagram_sheet_is_built_in_and_takes_a_diagram(self) -> None:
        assert SHEET.subjects == frozenset({"diagram"})
        assert SHEET.version == 1
        assert "fiche-diagramme" in BUILT_IN_TEMPLATES

    def test_an_unknown_template_is_a_domain_refusal(self) -> None:
        with pytest.raises(UnknownReportTemplateError, match="nope"):
            template_by_id("nope")

    def test_a_template_with_an_unknown_field_cannot_exist(self) -> None:
        with pytest.raises(ValueError, match=r"subject\.secret"):
            ReportTemplate(
                id="x",
                version=1,
                title="X",
                subjects=frozenset({"diagram"}),
                sections=(TextSection("{{subject.secret}}"),),
            )


class TestTheClosedSubstitution:
    def test_known_fields_are_replaced(self) -> None:
        fields = {"name": "Vente", "description": "d", "kind": "diagram"}

        assert substitute("A {{subject.name}} / {{ subject.kind }}", fields) == "A Vente / diagram"

    def test_markdown_syntax_in_a_value_stays_literal(self) -> None:
        fields = {"name": "*x* [a](http://e) <b>", "description": "", "kind": "diagram"}

        out = substitute("{{subject.name}}", fields)

        assert out == r"\*x\* \[a\]\(http://e\) \<b\>"


class TestBuildingTheModel:
    def test_the_title_names_the_template_and_the_subject(self) -> None:
        model = build_model(SHEET, a_scope(), (), now=NOW)

        assert model.title == "Fiche de diagramme — Vente"
        assert "2026-10-10 12:00 UTC" in model.subtitle
        assert "fiche-diagramme v1" in model.subtitle

    def test_the_introduction_substitutes_the_subject_as_literal_text(self) -> None:
        model = build_model(SHEET, a_scope(name="**gras**"), (), now=NOW)

        intro = next(b for b in model.blocks if isinstance(b, MarkdownBlock))
        assert r"\*\*gras\*\*" in intro.source

    def test_an_empty_diagram_gives_honest_empty_sections(self) -> None:
        model = build_model(SHEET, a_scope(), (), now=NOW)

        texts = [b.text for b in model.blocks if isinstance(b, Paragraph)]
        assert texts == ["Aucun élément.", "Aucune relation.", "Aucun document."]
        assert any(isinstance(b, Figure) for b in model.blocks)

    def test_elements_are_tabulated_in_name_order(self) -> None:
        zebra, alpha = an_element("Zèbre"), an_element("Alpha", "premier")

        model = build_model(SHEET, a_scope((zebra, alpha)), (), now=NOW)

        table = next(b for b in model.blocks if isinstance(b, Table))
        assert table.headers == ("Nom", "Type", "Couche", "Description")
        assert [row[0] for row in table.rows] == ["Alpha", "Zèbre"]
        assert table.rows[0] == ("Alpha", "Application Component", "Application", "premier")

    def test_relations_are_grouped_by_type_with_both_ends_named(self) -> None:
        left, right = an_element("A"), an_element("B")
        link = Relationship.between(RelationshipType.ASSOCIATION, left, right, now=NOW)

        model = build_model(SHEET, a_scope((left, right), (link,)), (), now=NOW)

        assert Heading(3, "Association") in model.blocks
        tables = [b for b in model.blocks if isinstance(b, Table)]
        assert tables[-1].rows == (("A", "est associé à", "B"),)

    def test_documents_are_listed_under_their_element(self) -> None:
        docs = (ScopedDocument("Facturation", "runbook.md", "# Run\n"),)

        model = build_model(SHEET, a_scope((an_element(),)), docs, now=NOW)

        assert Heading(3, "Facturation — runbook.md") in model.blocks
        assert MarkdownBlock("# Run\n") in model.blocks

    def test_every_diagram_section_draws_each_diagram_of_the_scope(self) -> None:
        template = ReportTemplate(
            id="t",
            version=1,
            title="T",
            subjects=frozenset({"diagram"}),
            sections=(DiagramSection(),),
        )

        model = build_model(template, a_scope(), (), now=NOW)

        figures = [b for b in model.blocks if isinstance(b, Figure)]
        assert [f.caption for f in figures] == ["Vente"]
        assert figures[0].svg.startswith("<svg")


class TestNames:
    def test_a_subject_becomes_an_ascii_slug(self) -> None:
        assert slugify("Paysage d'été — SI/Finance") == "paysage-d-ete-si-finance"
        assert slugify("日本語") == "sujet"
        assert len(slugify("x" * 100)) == 40

    def test_the_key_is_under_reports_and_the_year(self) -> None:
        name = report_filename(
            now=NOW,
            subject_name="Vente",
            template_id="fiche-diagramme",
            fmt="pdf",
            unique="ab12cd34",
        )

        assert name == "2026-10-10-vente-fiche-diagramme-ab12cd34.pdf"
        assert report_key(name, NOW) == "reports/2026/2026-10-10-vente-fiche-diagramme-ab12cd34.pdf"

    def test_a_download_name_has_no_unique_part(self) -> None:
        name = report_filename(
            now=NOW, subject_name="Vente", template_id="fiche-diagramme", fmt="html"
        )

        assert name == "2026-10-10-vente-fiche-diagramme.html"


class TestThePackageTemplate:
    def test_the_inventory_takes_a_package_and_needs_no_documents(self) -> None:
        inventory = template_by_id("inventaire-paquet")

        assert inventory.subjects == frozenset({"package"})
        assert inventory.needs_documents is False

    def test_a_package_with_two_diagrams_draws_both(self) -> None:
        inventory = template_by_id("inventaire-paquet")
        scope = a_scope()
        two = ReportScope("package", "Finance", "", scope.diagrams * 2, (), ())

        model = build_model(inventory, two, (), now=NOW)

        assert len([b for b in model.blocks if isinstance(b, Figure)]) == 2
        assert model.title == "Inventaire d'un paquet — Finance"


class TestTheNodeCeiling:
    def test_a_markdown_of_many_blocks_weighs_many_nodes_whatever_its_bytes(self) -> None:
        from ea.domain.reports import MAX_REPORT_NODES, ReportModel, model_nodes

        source = "a\n\n" * 200_000
        model = ReportModel("t", "s", (MarkdownBlock(source),))

        assert len(source) < 1_000_000
        assert model_nodes(model) > MAX_REPORT_NODES

    def test_a_wide_table_weighs_its_cells(self) -> None:
        from ea.domain.reports import MAX_REPORT_NODES, ReportModel, model_nodes

        rows = tuple(tuple("x" for _ in range(300)) for _ in range(300))
        model = ReportModel("t", "s", (Table(tuple("h" for _ in range(300)), rows),))

        assert model_nodes(model) > MAX_REPORT_NODES

    def test_an_ordinary_report_is_far_below(self) -> None:
        from ea.domain.reports import MAX_REPORT_NODES, model_nodes

        model = build_model(SHEET, a_scope((an_element(),)), (), now=NOW)

        assert model_nodes(model) < MAX_REPORT_NODES / 100


# --- The sections of the TOGAF deliverables (docs/adr/0088) ------------------


def typed(element_type: ElementType, name: str, **properties: str) -> Element:
    return Element.create(element_type=element_type, name=name, now=NOW, properties=properties)


def link(kind: RelationshipType, source: Element, target: Element) -> Relationship:
    return Relationship.between(kind, source, target, now=NOW)


def one_section(section: Section, scope: ReportScope) -> list[Block]:
    template = ReportTemplate(
        id="t", version=1, title="T", subjects=frozenset({"package"}), sections=(section,)
    )
    return list(build_model(template, scope, (), now=NOW).blocks)


def package_scope(
    elements: tuple[Element, ...] = (),
    links: tuple[Relationship, ...] = (),
    **extra: object,
) -> ReportScope:
    return ReportScope("package", "Finance", "", (), elements, links, **extra)  # type: ignore[arg-type]


def tables(blocks: list[Block]) -> list[Table]:
    return [b for b in blocks if isinstance(b, Table)]


def paragraphs(blocks: list[Block]) -> list[str]:
    return [b.text for b in blocks if isinstance(b, Paragraph)]


STAKEHOLDERS = CatalogueSection(
    "Parties prenantes",
    element_types=frozenset({ElementType.STAKEHOLDER}),
    columns=("name", "description"),
    empty="Aucune partie prenante.",
)


class TestACatalogueSection:
    def test_a_catalogue_section_lists_only_its_element_types(self) -> None:
        cfo = typed(ElementType.STAKEHOLDER, "DAF")
        app = typed(ElementType.APPLICATION_COMPONENT, "Facturation")

        blocks = one_section(STAKEHOLDERS, package_scope((cfo, app)))

        assert blocks[0] == Heading(2, "Parties prenantes")
        assert tables(blocks)[0] == Table(("Nom", "Description"), (("DAF", ""),))

    def test_a_catalogue_section_with_nothing_says_so(self) -> None:
        blocks = one_section(STAKEHOLDERS, package_scope((typed(ElementType.NODE, "Serveur"),)))

        assert paragraphs(blocks) == ["Aucune partie prenante."]
        assert tables(blocks) == []

    def test_a_catalogue_is_ordered_by_name_then_id(self) -> None:
        names = ("zèbre", "Alpha", "alpha")
        elements = tuple(typed(ElementType.STAKEHOLDER, n) for n in names)

        rows = tables(one_section(STAKEHOLDERS, package_scope(elements)))[0].rows

        expected = sorted(elements, key=lambda e: (e.name.casefold(), str(e.id)))
        assert [r[0] for r in rows] == [e.name for e in expected]

    def test_a_catalogue_by_layer_takes_every_type_of_the_layer(self) -> None:
        section = CatalogueSection("Techno", layers=frozenset({Layer.TECHNOLOGY}))
        node = typed(ElementType.NODE, "Serveur")
        device = typed(ElementType.DEVICE, "Poste")
        app = typed(ElementType.APPLICATION_COMPONENT, "Facturation")

        rows = tables(one_section(section, package_scope((node, device, app))))[0].rows

        assert [r[0] for r in rows] == ["Poste", "Serveur"]

    def test_a_validity_column_reads_the_property_or_prints_a_dash(self) -> None:
        section = CatalogueSection(
            "Lots",
            element_types=frozenset({ElementType.WORK_PACKAGE}),
            columns=("name", "valid_from", "valid_until"),
        )
        dated = typed(ElementType.WORK_PACKAGE, "Lot 1", valid_from="2027-01-01")

        table = tables(one_section(section, package_scope((dated,))))[0]

        assert table.headers == ("Nom", "Début", "Fin")
        assert table.rows == (("Lot 1", "2027-01-01", NONE_CELL),)


APPS_BY_NODES = MatrixSection(
    "Applications et nœuds",
    rows=frozenset({ElementType.APPLICATION_COMPONENT}),
    cols=frozenset({ElementType.NODE}),
    empty="Pas de matrice.",
)


def _apps_and_nodes(apps: int, nodes: int) -> tuple[list[Element], list[Element]]:
    return (
        [typed(ElementType.APPLICATION_COMPONENT, f"App {i:02}") for i in range(apps)],
        [typed(ElementType.NODE, f"Nœud {i:02}") for i in range(nodes)],
    )


def _links_of(table: Table) -> set[tuple[str, str, str]]:
    """The links a matrix shows, whatever its shape: (source, verb, target)."""
    if table.headers == ("Source", "Relation", "Cible"):
        return {(s, v, t) for s, v, t in table.rows}
    found = set()
    for row in table.rows:
        for column, cell in zip(table.headers[1:], row[1:], strict=True):
            for verb in filter(None, cell.split("; ")):
                if verb.startswith("← "):
                    found.add((column, verb.removeprefix("← "), row[0]))
                else:
                    found.add((row[0], verb, column))
    return found


class TestAMatrixSection:
    def test_a_matrix_section_is_a_table_of_row_and_column_names(self) -> None:
        apps, nodes = _apps_and_nodes(2, 2)

        table = tables(one_section(APPS_BY_NODES, package_scope((*apps, *nodes))))[0]

        assert table.headers == ("", "Nœud 00", "Nœud 01")
        assert [row[0] for row in table.rows] == ["App 00", "App 01"]
        assert all(cell == "" for row in table.rows for cell in row[1:])

    def test_a_matrix_cell_names_every_relationship_between_the_pair(self) -> None:
        (app,), (node,) = _apps_and_nodes(1, 1)
        links = (
            link(RelationshipType.SERVING, node, app),
            link(RelationshipType.ASSOCIATION, app, node),
        )

        table = tables(one_section(APPS_BY_NODES, package_scope((app, node), links)))[0]

        assert table.rows == (("App 00", "est associé à; ← sert"),)

    def test_a_link_between_two_rows_is_not_in_the_matrix(self) -> None:
        (a, b), (node,) = _apps_and_nodes(2, 1)
        links = (link(RelationshipType.SERVING, a, b),)

        table = tables(one_section(APPS_BY_NODES, package_scope((a, b, node), links)))[0]

        assert _links_of(table) == set()

    def test_a_matrix_over_the_axis_ceiling_becomes_a_list_and_says_so(self) -> None:
        apps, nodes = _apps_and_nodes(MAX_REPORT_MATRIX_AXIS + 1, 1)
        links = (link(RelationshipType.SERVING, nodes[0], apps[0]),)

        blocks = one_section(APPS_BY_NODES, package_scope((*apps, *nodes), links))

        assert "au-delà de 30 par axe" in paragraphs(blocks)[0]
        assert tables(blocks)[0] == Table(
            ("Source", "Relation", "Cible"), (("Nœud 00", "sert", "App 00"),)
        )

    def test_a_matrix_over_the_ceiling_on_the_columns_too(self) -> None:
        apps, nodes = _apps_and_nodes(1, MAX_REPORT_MATRIX_AXIS + 1)

        blocks = one_section(APPS_BY_NODES, package_scope((*apps, *nodes)))

        assert "1 lignes et 31 colonnes" in paragraphs(blocks)[0]
        assert paragraphs(blocks)[1] == "Aucune relation."

    def test_a_matrix_over_the_ceiling_loses_no_link(self) -> None:
        apps, nodes = _apps_and_nodes(MAX_REPORT_MATRIX_AXIS, 3)
        links = (
            *(link(RelationshipType.SERVING, nodes[i % 3], app) for i, app in enumerate(apps)),
            link(RelationshipType.ASSOCIATION, apps[0], nodes[2]),
        )
        grid = tables(one_section(APPS_BY_NODES, package_scope((*apps, *nodes), links)))[0]
        extra = typed(ElementType.APPLICATION_COMPONENT, "App 99")

        listed = tables(one_section(APPS_BY_NODES, package_scope((*apps, extra, *nodes), links)))[0]

        assert grid.headers[0] == ""
        assert listed.headers == ("Source", "Relation", "Cible")
        assert _links_of(grid) == _links_of(listed)
        assert len(_links_of(grid)) == len(links)

    def test_a_matrix_without_one_of_its_axes_says_so(self) -> None:
        apps, _ = _apps_and_nodes(2, 0)

        blocks = one_section(APPS_BY_NODES, package_scope(tuple(apps)))

        assert paragraphs(blocks) == ["Pas de matrice."]

    def test_a_matrix_crosses_two_disjoint_sets(self) -> None:
        with pytest.raises(ValueError, match="disjoint"):
            MatrixSection(
                "x",
                rows=frozenset({ElementType.NODE}),
                cols=frozenset({ElementType.NODE}),
                empty="",
            )


def a_requirement(name: str, **properties: str) -> Element:
    return typed(ElementType.REQUIREMENT, name, **properties)


class TestACoverageSection:
    def _coverage(self) -> tuple[Coverage, Element, Element, Element]:
        inside = a_requirement("Tracer les paiements", req_id="REQ-1", req_status="approved")
        outside = a_requirement("Hors périmètre")
        design = typed(ElementType.APPLICATION_COMPONENT, "Journal (autre paquet)")
        links = (link(RelationshipType.REALIZATION, design, inside),)
        return compute_coverage((inside, outside, design), links), inside, outside, design

    def test_coverage_keeps_only_the_requirements_of_the_scope(self) -> None:
        coverage, inside, _, _ = self._coverage()

        kept = coverage_within(coverage, {inside.id})

        assert [t.requirement for t in kept.traces] == [inside]

    def test_a_design_outside_the_scope_is_still_named(self) -> None:
        coverage, inside, _, _ = self._coverage()
        scope = package_scope((inside,), coverage=coverage_within(coverage, {inside.id}))

        table = tables(one_section(CoverageSection("Traçabilité", view="traces"), scope))[0]

        assert table.rows == (
            ("REQ-1", "Tracer les paiements", "Journal (autre paquet)", NONE_CELL, "non vérifiée"),
        )

    def test_the_summary_gives_counts_and_rates(self) -> None:
        coverage, inside, _, _ = self._coverage()
        scope = package_scope((inside,), coverage=coverage_within(coverage, {inside.id}))

        rows = dict(tables(one_section(CoverageSection("Couverture"), scope))[0].rows)

        assert rows["Réalisées par une conception"] == "1"
        assert rows["Taux de conception"] == "100 %"
        assert rows["Taux de vérification"] == "0 %"

    def test_a_rate_over_no_active_requirement_prints_a_dash(self) -> None:
        rejected = a_requirement("Abandonnée", req_status="rejected")
        scope = package_scope((rejected,), coverage=compute_coverage((rejected,), ()))

        rows = dict(tables(one_section(CoverageSection("Couverture"), scope))[0].rows)

        assert rows["Actives (hors rejetées)"] == "0"
        assert rows["Taux de conception"] == NONE_CELL

    def test_a_coverage_section_without_coverage_says_it_was_not_read(self) -> None:
        blocks = one_section(CoverageSection("Couverture"), package_scope())

        assert paragraphs(blocks) == ["Couverture non lue."]

    def test_a_scope_without_requirements_says_so(self) -> None:
        scope = package_scope(coverage=compute_coverage((), ()))

        assert paragraphs(one_section(CoverageSection("C"), scope)) == [
            "Aucune exigence dans ce périmètre."
        ]

    def test_the_requirements_list_names_status_priority_and_source(self) -> None:
        req = a_requirement(
            "R", req_status="approved", req_priority="must", req_source="Audit 2026"
        )
        bare = typed(ElementType.CONSTRAINT, "C")
        scope = package_scope(coverage=compute_coverage((req, bare), ()))

        table = tables(one_section(CoverageSection("E", view="requirements"), scope))[0]

        assert table.rows == (
            (NONE_CELL, "R", "Requirement", "approuvée", "doit", "Audit 2026"),
            (NONE_CELL, "C", "Constraint", NONE_CELL, NONE_CELL, NONE_CELL),
        )

    def test_the_gaps_name_what_is_missing_and_only_that(self) -> None:
        designed = a_requirement("Conçue")
        bare = a_requirement("Nue")
        design = typed(ElementType.APPLICATION_COMPONENT, "App")
        coverage = compute_coverage(
            (designed, bare, design), (link(RelationshipType.REALIZATION, design, designed),)
        )

        table = tables(
            one_section(CoverageSection("É", view="gaps"), package_scope(coverage=coverage))
        )[0]

        assert set(table.rows) == {
            (NONE_CELL, "Conçue", "aucun test réussi ne la vérifie"),
            (NONE_CELL, "Nue", "aucune conception ne la réalise"),
        }

    def test_no_gap_says_so(self) -> None:
        rejected = a_requirement("Abandonnée", req_status="rejected")
        scope = package_scope(coverage=compute_coverage((rejected,), ()))

        assert paragraphs(one_section(CoverageSection("É", view="gaps"), scope)) == ["Aucun écart."]


def a_plateau(name: str, start: str = "", end: str = "") -> Element:
    properties = {k: v for k, v in (("valid_from", start), ("valid_until", end)) if v}
    return typed(ElementType.PLATEAU, name, **properties)


class TestAPlateausSection:
    def test_plateaus_are_printed_in_chronological_order(self) -> None:
        later = a_plateau("Cible", "2028-01-01")
        undated = a_plateau("Un jour")
        now = a_plateau("Actuel", "2026-01-01", "2027-12-31")
        timeline = ScopedTimeline(chronological((later, undated, now)))

        table = tables(one_section(PlateausSection("P"), package_scope(timeline=timeline)))[0]

        assert table.rows == (
            ("Actuel", "2026-01-01", "2027-12-31", NONE_CELL),
            ("Cible", "2028-01-01", "ouvert", NONE_CELL),
            ("Un jour", "ouvert", "ouvert", NONE_CELL),
        )

    def test_each_consecutive_pair_prints_what_leaves_arrives_and_stays(self) -> None:
        a, b = a_plateau("Actuel", "2026-01-01"), a_plateau("Cible", "2028-01-01")
        old, new, kept = (
            typed(ElementType.APPLICATION_COMPONENT, n) for n in ("Ancien", "Nouveau", "Gardé")
        )
        gap = typed(ElementType.GAP, "Écart Actuel → Cible")
        comparison = PlateauComparison(a, b, diff_plateaus((old, kept), (new, kept)), (gap,))
        timeline = ScopedTimeline((a, b), (comparison,))

        blocks = one_section(PlateausSection("É", view="gaps"), package_scope(timeline=timeline))

        assert Heading(3, "Actuel → Cible") in blocks
        assert tables(blocks)[0].rows == (
            ("sort", "Ancien", "Application Component"),
            ("arrive", "Nouveau", "Application Component"),
            ("reste", "Gardé", "Application Component"),
            ("écart dessiné", "Écart Actuel → Cible", "Gap"),
        )

    def test_a_cut_list_of_gaps_says_so(self) -> None:
        a, b = a_plateau("A"), a_plateau("B")
        gap = typed(ElementType.GAP, "Écart")
        comparison = PlateauComparison(a, b, diff_plateaus((), ()), (gap,), gaps_truncated=True)
        timeline = ScopedTimeline((a, b), (comparison,))

        blocks = one_section(PlateausSection("É", view="gaps"), package_scope(timeline=timeline))

        assert any("écarts dessinés" in text and "100" in text for text in paragraphs(blocks))

    def test_a_scope_with_one_plateau_prints_no_gap(self) -> None:
        timeline = ScopedTimeline((a_plateau("Seul"),))

        blocks = one_section(PlateausSection("É", view="gaps"), package_scope(timeline=timeline))

        assert "au moins deux plateaux" in paragraphs(blocks)[0]

    def test_two_empty_plateaus_say_so(self) -> None:
        a, b = a_plateau("A"), a_plateau("B")
        timeline = ScopedTimeline((a, b), (PlateauComparison(a, b, diff_plateaus((), ()), ()),))

        blocks = one_section(PlateausSection("É", view="gaps"), package_scope(timeline=timeline))

        assert paragraphs(blocks) == ["Aucun élément dans ces deux plateaux."]

    def test_no_plateau_says_so(self) -> None:
        scope = package_scope(timeline=ScopedTimeline(()))

        assert paragraphs(one_section(PlateausSection("P"), scope)) == [
            "Aucun plateau dans ce périmètre."
        ]

    def test_a_plateaus_section_without_a_timeline_says_it_was_not_read(self) -> None:
        assert paragraphs(one_section(PlateausSection("P"), package_scope())) == [
            "Plateaux non lus."
        ]


class TestADiagramSectionWithATitle:
    def test_it_draws_only_the_diagrams_of_its_viewpoints(self) -> None:
        detail = a_scope().diagrams[0]
        motivation = replace(
            detail, diagram=replace(detail.diagram, viewpoint=ViewpointId.MOTIVATION)
        )
        section = DiagramSection(title="Motivation", viewpoints=frozenset({ViewpointId.MOTIVATION}))
        scope = replace(package_scope(), diagrams=(detail, motivation))

        blocks = one_section(section, scope)

        assert blocks[0] == Heading(2, "Motivation")
        assert len([b for b in blocks if isinstance(b, Figure)]) == 1
        assert Heading(3, "Vente") in blocks

    def test_with_nothing_to_draw_it_says_so(self) -> None:
        section = DiagramSection(title="D", viewpoints=frozenset({ViewpointId.MOTIVATION}))

        blocks = one_section(section, replace(package_scope(), diagrams=a_scope().diagrams))

        assert paragraphs(blocks) == ["Aucun diagramme."]
