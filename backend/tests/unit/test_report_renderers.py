"""The report engines that need native libraries, and the policy that closes them."""

from __future__ import annotations

import io
import logging
import zipfile
from datetime import UTC, datetime
from typing import NoReturn
from uuid import uuid4

import pytest

import ea.repositories.report_renderers as renderers
from ea.domain.adm import Engagement, EngagementState, board_of
from ea.domain.archimate import ElementType, RelationshipType
from ea.domain.change_requests import ChangeRequest
from ea.domain.diagram_render import render_svg
from ea.domain.model import Element, Relationship
from ea.domain.quality import QualityReport
from ea.domain.report_templates import template_by_id
from ea.domain.reports import (
    Figure,
    Heading,
    MarkdownBlock,
    Paragraph,
    ReportModel,
    ReportScope,
    ScopedGovernance,
    ScopedTimeline,
    Table,
    build_model,
)
from ea.domain.requirements import compute_coverage
from ea.domain.timeline import PlateauComparison, diff_plateaus
from ea.repositories.report_renderers import (
    RefusingFetcher,
    available_renderers,
    docx_renderer,
    pdf_renderer,
)
from tests.unit.test_diagram_render import a_detail, an_element


def a_pdf_engine():  # type: ignore[no-untyped-def]
    try:
        return pdf_renderer()
    except (ImportError, OSError) as error:
        pytest.skip(f"WeasyPrint is not loadable here ({error}); see docs/adr/0062")


def model(*blocks: object) -> ReportModel:
    return ReportModel(title="Rapport", subtitle="Généré", blocks=tuple(blocks))  # type: ignore[arg-type]


class TestTheClosedFetcher:
    @pytest.mark.parametrize(
        "url",
        [
            "http://169.254.169.254/latest/meta-data",
            "https://example.org/pixel.png",
            "file:///etc/passwd",
            "data:text/plain;base64,AAAA",
            "ftp://host/x",
        ],
    )
    def test_nothing_is_ever_fetched(self, url: str) -> None:
        with pytest.raises(ValueError, match="refused"):
            RefusingFetcher().fetch(url)


class TestThePdf:
    def test_a_report_becomes_a_pdf(self) -> None:
        engine = a_pdf_engine()
        svg = render_svg(a_detail([(an_element(), 40, 40, 132, 46)]))

        pdf = engine(
            model(
                Heading(2, "Titre"),
                Paragraph("Texte"),
                Table(("Nom", "Type"), (("A", "x"),)),
                Figure(svg, "Vente"),
                MarkdownBlock("# Titre\n\n- a\n- b\n"),
            )
        )

        assert pdf.startswith(b"%PDF")
        assert len(pdf) > 1000

    def test_an_empty_report_is_still_a_pdf(self) -> None:
        assert a_pdf_engine()(model()).startswith(b"%PDF")

    def test_non_latin_names_do_not_break_the_rendering(self) -> None:
        engine = a_pdf_engine()

        pdf = engine(
            model(
                Heading(2, "Ελληνικά Кириллица 日本語"),
                Table(("Nom",), (("Σύστημα ΕΑ",), ("Система",), ("システム",))),  # noqa: RUF001 - non-Latin on purpose
            )
        )

        assert pdf.startswith(b"%PDF")

    def test_markup_and_remote_references_in_the_content_fetch_nothing(self) -> None:
        engine = a_pdf_engine()

        pdf = engine(
            model(
                Paragraph('<img src="http://127.0.0.1:9/x.png"> <script>1</script> & "q"'),
                MarkdownBlock("![x](http://127.0.0.1:9/y.png)\n\n<img src=file:///etc/passwd>"),
            )
        )

        assert pdf.startswith(b"%PDF")


class TestWhatIsOffered:
    def test_a_loadable_engine_is_offered(self) -> None:
        a_pdf_engine()

        assert "pdf" in available_renderers()

    def test_an_engine_that_cannot_load_is_left_out_and_said_in_the_log(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        def broken() -> None:
            raise OSError("cannot load library 'libgobject-2.0-0'")

        monkeypatch.setattr(renderers, "pdf_renderer", broken)

        with caplog.at_level(logging.WARNING):
            offered = available_renderers()

        assert "pdf" not in offered
        assert any(getattr(r, "action", "") == "report_format_unavailable" for r in caplog.records)


def document_xml(docx: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(docx)) as archive:
        assert "[Content_Types].xml" in archive.namelist()
        return archive.read("word/document.xml").decode()


class TestTheDocx:
    def test_a_report_becomes_a_zip_with_a_document(self) -> None:
        docx = docx_renderer()(
            model(
                Heading(2, "Titre"),
                Paragraph("Texte"),
                Table(("Nom", "Type"), (("Facturation", "Application Component"),)),
                MarkdownBlock("# Doc\n\n- a\n"),
            )
        )

        xml = document_xml(docx)
        assert docx.startswith(b"PK")
        assert "Facturation" in xml and "Titre" in xml

    def test_markup_in_a_name_is_text_in_the_document(self) -> None:
        xml = document_xml(
            docx_renderer()(model(Paragraph("<w:p>&</w:p>"), Table(("<b>",), (("</w:t>",),))))
        )

        assert "&lt;w:p&gt;&amp;&lt;/w:p&gt;" in xml
        assert "&lt;/w:t&gt;" in xml

    def test_characters_xml_forbids_do_not_break_it(self) -> None:
        xml = document_xml(docx_renderer()(model(Paragraph("A\x00B\x0bC"), Heading(2, "D\x1fE"))))

        assert "ABC" in xml and "DE" in xml

    def test_a_diagram_is_replaced_by_a_note_not_embedded(self) -> None:
        svg = render_svg(a_detail([(an_element("Facturation"), 40, 40, 132, 46)]))

        xml = document_xml(docx_renderer()(model(Figure(svg, "Vente"))))

        assert "Vente" in xml
        assert "<svg" not in xml and "&lt;svg" not in xml

    def test_an_empty_report_is_still_a_valid_document(self) -> None:
        assert document_xml(docx_renderer()(model())).startswith("<?xml")

    def test_non_latin_text_survives(self) -> None:
        xml = document_xml(docx_renderer()(model(Paragraph("Ελληνικά Кириллица 日本語"))))

        assert "Ελληνικά Кириллица 日本語" in xml


def test_docx_is_offered_with_the_pdf_engine_when_it_loads() -> None:
    assert "docx" in available_renderers()


class SpyFetcher(RefusingFetcher):
    """Records every URL the engine asked for; the parent refuses all of them."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: list[str] = []

    def fetch(self, url: str, headers: object = None) -> NoReturn:
        self.asked.append(url)
        super().fetch(url, headers)


class TestTheEngineNeverFetches:
    def test_every_kind_of_reference_is_asked_for_and_refused_and_the_pdf_is_made(self) -> None:
        a_pdf_engine()
        from weasyprint import HTML

        spy = SpyFetcher()
        html = (
            "<html><head><link rel=stylesheet href='http://127.0.0.1:9/a.css'>"
            "<style>@import url('http://127.0.0.1:9/b.css');"
            "@font-face{font-family:x;src:url('file:///etc/passwd')}</style></head>"
            "<body><img src='file:///etc/passwd'><img src='http://127.0.0.1:9/p.png'>"
            "<p>texte</p></body></html>"
        )

        pdf = HTML(string=html, url_fetcher=spy).write_pdf()

        assert pdf is not None
        assert bytes(pdf).startswith(b"%PDF")
        assert spy.asked, "the spy saw nothing: the test proves nothing"
        assert all(u.startswith(("http://127.0.0.1", "file://")) for u in spy.asked)

    def test_the_real_renderer_survives_references_in_the_model(self) -> None:
        engine = a_pdf_engine()

        pdf = engine(model(Paragraph("<img src='http://127.0.0.1:9/x.png'>")))

        assert pdf.startswith(b"%PDF")


def a_togaf_model(template_id: str) -> ReportModel:
    """A TOGAF deliverable over a small package: every section has something to print."""
    now = datetime(2026, 11, 29, tzinfo=UTC)

    def made(kind: ElementType, name: str, **properties: str) -> Element:
        return Element.create(element_type=kind, name=name, now=now, properties=properties)

    app = made(ElementType.APPLICATION_COMPONENT, "Facturation Ελληνικά")
    node = made(ElementType.NODE, "Serveur")
    requirement = made(ElementType.REQUIREMENT, "Tracer", req_id="REQ-1")
    a = made(ElementType.PLATEAU, "Actuel", valid_from="2026-01-01")
    b = made(ElementType.PLATEAU, "Cible", valid_from="2028-01-01")
    elements = (
        app,
        node,
        requirement,
        a,
        b,
        made(ElementType.STAKEHOLDER, "DAF"),
        made(ElementType.GOAL, "Réduire les délais"),
        made(ElementType.WORK_PACKAGE, "Lot 1", valid_from="2026-06-01"),
    )
    links = (
        Relationship.between(RelationshipType.SERVING, node, app, now=now),
        Relationship.between(RelationshipType.REALIZATION, app, requirement, now=now),
    )
    board = board_of(
        EngagementState(
            Engagement.create(
                name="Finance", scope_package_id=uuid4(), created_by_sub="alice", now=now
            ),
            (),
            (),
            (),
        )
    )
    request = ChangeRequest.submit(title="Ajouter un canal", requested_by_sub="bob", now=now)
    scope = ReportScope(
        "engagement",
        "Finance",
        "Le SI finance",
        (),
        elements,
        links,
        coverage=compute_coverage(elements, links),
        timeline=ScopedTimeline(
            (a, b), (PlateauComparison(a, b, diff_plateaus((app,), (app, node)), ()),)
        ),
        engagement=board,
        governance=ScopedGovernance(
            today=now.date(), change_requests=(request,), quality=QualityReport(()).counts
        ),
    )
    return build_model(template_by_id(template_id), scope, (), now=now)


TOGAF_IDS = (
    "togaf-architecture-vision",
    "togaf-architecture-definition",
    "togaf-requirements-specification",
    "togaf-migration-plan",
    "togaf-compliance-assessment",
)


class TestTheTogafDeliverables:
    @pytest.mark.parametrize("template_id", TOGAF_IDS)
    def test_every_togaf_template_serialises_to_docx(self, template_id: str) -> None:
        content = docx_renderer()(a_togaf_model(template_id))

        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            document = archive.read("word/document.xml").decode()
        assert "Finance" in document
        assert "Word ne porte pas les dessins" in document

    @pytest.mark.parametrize("template_id", TOGAF_IDS)
    def test_every_togaf_template_serialises_to_pdf(self, template_id: str) -> None:
        engine = a_pdf_engine()

        assert engine(a_togaf_model(template_id)).startswith(b"%PDF")
