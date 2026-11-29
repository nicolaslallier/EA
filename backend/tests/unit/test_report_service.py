"""The report use cases against in-memory stores, a frozen clock and a fake monotonic clock."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest

from ea.domain.archimate import ElementType, RelationshipType
from ea.domain.diagrams import DiagramNode
from ea.domain.errors import (
    AnalysisBusyError,
    DiagramNotFoundError,
    DocumentNotFoundError,
    FileStorageUnavailableError,
    NotAuthenticatedError,
    NotAuthorisedError,
    PackageNotFoundError,
    ReportBusyError,
    ReportFormatUnavailableError,
    ReportTooLargeError,
    UnknownReportTemplateError,
    UnsupportedReportSubjectError,
)
from ea.domain.model import Element
from ea.domain.ports import GraphView
from ea.domain.reports import (
    MAX_REPORT_DIAGRAMS,
    MAX_REPORT_ELEMENTS,
    MAX_REPORT_NODES,
    MAX_REPORT_PLATEAUS,
    REPORT_TIMEOUT_SECONDS,
    CoverageSection,
    PlateausSection,
    ReportModel,
    ReportRequest,
    ReportSubject,
    ReportTemplate,
)
from ea.domain.requirements import Coverage
from ea.domain.timeline import PlateauComparison
from ea.services.analysis import analysis_admission
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.diagrams import DiagramService
from ea.services.documents import DocumentService
from ea.services.files import FileService
from ea.services.packages import PackageService
from ea.services.reports import ReportService, report_admission
from ea.services.requirements import RequirementService
from ea.services.timeline import TimelineService
from tests.conftest import FIXED_NOW, InMemoryObjectStore, InMemoryRepository, a_reader

pytestmark = pytest.mark.asyncio


class Ticking:
    """A monotonic clock that moves `step` seconds every time it is read."""

    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


@pytest.fixture
def reports(
    diagram_service: DiagramService,
    service: ArchitectureService,
    document_service_without_an_index: DocumentService,
    file_service: FileService,
) -> ReportService:
    return ReportService(
        diagram_service,
        service,
        document_service_without_an_index,
        file_service,
        clock=lambda: FIXED_NOW,
        new_id=lambda: "ab12cd34",
    )


async def a_diagram(
    service: ArchitectureService, diagrams: DiagramService, *names: str, title: str = "Vente"
) -> tuple[object, list]:  # type: ignore[type-arg]
    elements = [
        await service.create_element(element_type=ElementType.APPLICATION_COMPONENT, name=name)
        for name in names
    ]
    diagram = await diagrams.create(name=title)
    await diagrams.replace_layout(
        diagram.id,
        revision=0,
        nodes=[DiagramNode(e.id, 10.0 * i, 10.0) for i, e in enumerate(elements)],
    )
    return diagram, elements


def request_for(
    diagram: object, fmt: str = "html", template: str = "fiche-diagramme"
) -> ReportRequest:
    return ReportRequest(template, ReportSubject("diagram", diagram.id), fmt)  # type: ignore[attr-defined,arg-type]


class TestListingTemplates:
    async def test_a_caller_sees_the_built_in_templates_and_the_formats_served(
        self, reports: ReportService
    ) -> None:
        assert [t.id for t in await reports.list_templates()] == [
            "fiche-diagramme",
            "inventaire-paquet",
            "togaf-architecture-vision",
            "togaf-architecture-definition",
            "togaf-requirements-specification",
            "togaf-migration-plan",
            "togaf-compliance-assessment",
        ]
        assert reports.formats == ("html",)

    async def test_nobody_calling_is_refused(
        self, reports: ReportService, nobody_calling: None
    ) -> None:
        with pytest.raises(NotAuthenticatedError):
            await reports.list_templates()


class TestBuilding:
    async def test_a_reader_gets_the_html_of_a_diagram_and_nothing_is_stored(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
        files_store: object,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "Facturation")

        with acting_as(a_reader()):
            rendered = await reports.build(request_for(diagram))

        assert rendered.content_type == "text/html; charset=utf-8"
        assert rendered.filename == "2026-09-07-vente-fiche-diagramme.html"
        assert b"Facturation" in rendered.content
        assert b"<svg" in rendered.content
        assert files_store.objects == {}  # type: ignore[attr-defined]

    async def test_markup_in_a_name_is_text_in_the_whole_report(
        self, service: ArchitectureService, diagram_service: DiagramService, reports: ReportService
    ) -> None:
        diagram, _ = await a_diagram(
            service, diagram_service, '<script>alert(1)</script> & "x"', title="<b>T</b>"
        )

        html = (await reports.build(request_for(diagram))).content.decode()

        assert "<script>" not in html
        assert "<b>T</b>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html

    async def test_a_diagram_without_elements_still_gives_a_report(
        self, diagram_service: DiagramService, reports: ReportService
    ) -> None:
        diagram = await diagram_service.create(name="Vide")

        html = (await reports.build(request_for(diagram))).content.decode()

        assert "Aucun élément." in html
        assert "Aucune relation." in html

    async def test_an_unknown_diagram_is_not_found(self, reports: ReportService) -> None:
        ghost = ReportRequest("fiche-diagramme", ReportSubject("diagram", uuid4()), "html")

        with pytest.raises(DiagramNotFoundError):
            await reports.build(ghost)

    async def test_an_unknown_template_is_refused(
        self, diagram_service: DiagramService, reports: ReportService
    ) -> None:
        diagram = await diagram_service.create(name="D")

        with pytest.raises(UnknownReportTemplateError):
            await reports.build(request_for(diagram, template="nope"))

    async def test_a_subject_the_template_does_not_take_is_refused(
        self, reports: ReportService
    ) -> None:
        request = ReportRequest("fiche-diagramme", ReportSubject("package", uuid4()), "html")

        with pytest.raises(UnsupportedReportSubjectError):
            await reports.build(request)

    async def test_a_format_the_deployment_cannot_produce_is_a_typed_refusal(
        self, diagram_service: DiagramService, reports: ReportService
    ) -> None:
        diagram = await diagram_service.create(name="D")

        with pytest.raises(ReportFormatUnavailableError, match="pdf"):
            await reports.build(request_for(diagram, "pdf"))

    async def test_nobody_calling_is_refused(
        self, reports: ReportService, nobody_calling: None
    ) -> None:
        ghost = ReportRequest("fiche-diagramme", ReportSubject("diagram", uuid4()), "html")

        with pytest.raises(NotAuthenticatedError):
            await reports.build(ghost)


class TestTheCeilings:
    async def test_past_500_elements_it_is_refused_not_truncated(
        self, service: ArchitectureService, diagram_service: DiagramService, reports: ReportService
    ) -> None:
        diagram, _ = await a_diagram(
            service, diagram_service, *[f"E{i}" for i in range(MAX_REPORT_ELEMENTS + 1)]
        )

        with pytest.raises(ReportTooLargeError, match="500") as caught:
            await reports.build(request_for(diagram))

        assert "narrow" in str(caught.value) or "split" in str(caught.value)

    async def test_exactly_500_elements_is_allowed(
        self, service: ArchitectureService, diagram_service: DiagramService, reports: ReportService
    ) -> None:
        diagram, _ = await a_diagram(
            service, diagram_service, *[f"E{i}" for i in range(MAX_REPORT_ELEMENTS)]
        )

        assert (await reports.build(request_for(diagram))).content

    async def test_documents_past_2_mib_in_total_are_refused(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        document_service_without_an_index: DocumentService,
        reports: ReportService,
    ) -> None:
        diagram, (element,) = await a_diagram(service, diagram_service, "Facturation")
        for number in range(3):  # 3 x 900 000 bytes > 2 MiB
            await document_service_without_an_index.attach_text(
                element.id, filename=f"d{number}.md", content="mot " * 225_000
            )

        with pytest.raises(ReportTooLargeError, match="2 MiB"):
            await reports.build(request_for(diagram))

    async def test_a_document_deleted_while_rendering_is_left_out_not_fatal(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        document_service_without_an_index: DocumentService,
        file_service: FileService,
    ) -> None:
        diagram, (element,) = await a_diagram(service, diagram_service, "Facturation")
        await document_service_without_an_index.attach_text(
            element.id, filename="r.md", content="# Run\n"
        )

        class Vanishing:
            async def list_for_element(self, element_id):  # type: ignore[no-untyped-def]
                return await document_service_without_an_index.list_for_element(element_id)

            async def get(self, document_id):  # type: ignore[no-untyped-def]
                raise DocumentNotFoundError("gone")

        reports = ReportService(diagram_service, service, Vanishing(), file_service)  # type: ignore[arg-type]

        html = (await reports.build(request_for(diagram))).content.decode()

        assert "Aucun document." in html
        assert "Facturation" in html

    async def test_a_slow_report_is_stopped_by_the_clock_not_by_sleeping(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A")
        slow = ReportService(diagram_service, service, None, file_service, monotonic=Ticking(31.0))

        with pytest.raises(ReportTooLargeError, match="30 seconds"):
            await slow.build(request_for(diagram))

    async def test_a_fast_clock_lets_it_through(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A")
        quick = ReportService(diagram_service, service, None, file_service, monotonic=Ticking(0.0))

        assert (await quick.build(request_for(diagram))).content


class TestOneAtATime:
    async def test_a_second_report_of_the_same_caller_is_refused_while_the_first_runs(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A")
        entered, release = threading.Event(), threading.Event()

        def blocking(model: ReportModel) -> bytes:
            entered.set()
            release.wait(5)
            return b"%PDF-fake"

        reports = ReportService(
            diagram_service,
            service,
            None,
            file_service,
            admission=report_admission(),
            extra_renderers={"pdf": blocking},
        )
        first = asyncio.create_task(reports.build(request_for(diagram, "pdf")))
        await asyncio.to_thread(entered.wait, 5)

        with pytest.raises(ReportBusyError):
            await reports.build(request_for(diagram))
        with acting_as(a_reader()):  # another caller is not held up
            assert (await reports.build(request_for(diagram))).content
        release.set()
        assert (await first).content == b"%PDF-fake"
        assert (await reports.build(request_for(diagram))).content  # the slot is free again

    async def test_a_refused_report_frees_the_slot(
        self, diagram_service: DiagramService, reports: ReportService
    ) -> None:
        diagram = await diagram_service.create(name="D")
        with pytest.raises(UnknownReportTemplateError):
            await reports.build(request_for(diagram, template="nope"))

        assert (await reports.build(request_for(diagram))).content


class TestDepositing:
    async def test_an_editor_deposits_under_reports_with_a_filled_record(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
        files_store: InMemoryObjectStore,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "Facturation")

        stored = await reports.deposit(request_for(diagram))

        key = "reports/2026/2026-09-07-vente-fiche-diagramme-ab12cd34.html"
        assert stored.key == key
        assert key in files_store.objects
        assert files_store.objects[key][1] == "text/html; charset=utf-8"
        record = stored.metadata
        assert record is not None
        assert record.uploaded_by == "editor"
        assert record.details.title == "Rapport Fiche de diagramme — Vente"
        assert record.details.tags == ("rapport", "fiche-diagramme")
        assert f"diagram:{diagram.id}" in record.details.description  # type: ignore[attr-defined]
        assert "v1" in record.details.description

    async def test_two_deposits_are_two_files(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
        files_store: InMemoryObjectStore,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A")
        ids = iter(["aaaaaaaa", "bbbbbbbb"])
        reports = ReportService(
            diagram_service,
            service,
            None,
            file_service,
            clock=lambda: FIXED_NOW,
            new_id=lambda: next(ids),
        )

        first = await reports.deposit(request_for(diagram))
        second = await reports.deposit(request_for(diagram))

        assert first.key != second.key
        assert len(files_store.objects) == 2

    async def test_a_reader_cannot_deposit_and_nothing_is_written(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
        files_store: InMemoryObjectStore,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A")

        with acting_as(a_reader()), pytest.raises(NotAuthorisedError):
            await reports.deposit(request_for(diagram))

        assert files_store.objects == {}

    async def test_a_report_past_the_ceiling_writes_no_object(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
        files_store: InMemoryObjectStore,
    ) -> None:
        diagram, _ = await a_diagram(
            service, diagram_service, *[f"E{i}" for i in range(MAX_REPORT_ELEMENTS + 1)]
        )

        with pytest.raises(ReportTooLargeError):
            await reports.deposit(request_for(diagram))

        assert files_store.objects == {}

    async def test_a_very_long_subject_still_fits_the_200_character_title(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A", title="D" * 200)

        stored = await reports.deposit(request_for(diagram))

        assert stored.metadata is not None
        assert len(stored.metadata.details.title) <= 200


class TestTheAuditLine:
    async def test_one_line_per_report_says_whether_it_was_deposited(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A")
        caplog.clear()
        with caplog.at_level(logging.INFO):
            await reports.build(request_for(diagram))
            await reports.deposit(request_for(diagram))

        lines = [r for r in caplog.records if getattr(r, "action", "") == "report_generated"]
        assert [line.deposited for line in lines] == [False, True]  # type: ignore[attr-defined]
        assert lines[0].template == "fiche-diagramme"  # type: ignore[attr-defined]
        assert lines[0].report_format == "html"  # type: ignore[attr-defined]
        assert lines[0].bytes > 0  # type: ignore[attr-defined]


def _package_request(package_id: UUID) -> ReportRequest:
    return ReportRequest("inventaire-paquet", ReportSubject("package", package_id), "html")


class TestPackages:
    async def test_a_package_report_covers_its_elements_and_its_diagrams(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        package_service: PackageService,
        file_service: FileService,
    ) -> None:
        package = await package_service.create(name="Finance", description="Le SI finance")
        inside = await service.create_element(
            element_type=ElementType.APPLICATION_COMPONENT, name="Facturation"
        )
        await service.create_element(
            element_type=ElementType.APPLICATION_COMPONENT, name="Hors-paquet"
        )
        await package_service.move_elements([inside.id], package.package.id)
        diagram = await diagram_service.create(name="Vue finance", package_id=package.package.id)
        await diagram_service.replace_layout(
            diagram.id, revision=0, nodes=[DiagramNode(inside.id, 10.0, 10.0)]
        )
        reports = ReportService(
            diagram_service, service, None, file_service, packages=package_service
        )

        html = (await reports.build(_package_request(package.package.id))).content.decode()

        assert "Finance" in html
        assert "Facturation" in html
        assert "Hors-paquet" not in html
        assert "<svg" in html

    async def test_the_sub_packages_are_part_of_the_package(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        package_service: PackageService,
        file_service: FileService,
    ) -> None:
        parent = await package_service.create(name="Finance")
        child = await package_service.create(name="Compta", parent_id=parent.package.id)
        element = await service.create_element(
            element_type=ElementType.APPLICATION_COMPONENT, name="Grand livre"
        )
        await package_service.move_elements([element.id], child.package.id)
        reports = ReportService(
            diagram_service, service, None, file_service, packages=package_service
        )

        built = await reports.build(_package_request(parent.package.id))

        assert b"Grand livre" in built.content

    async def test_more_than_500_elements_in_a_package_is_refused(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        package_service: PackageService,
        file_service: FileService,
    ) -> None:
        package = await package_service.create(name="Gros")
        made = [
            await service.create_element(
                element_type=ElementType.APPLICATION_COMPONENT, name=f"E{i}"
            )
            for i in range(MAX_REPORT_ELEMENTS + 1)
        ]
        for start in range(0, len(made), 100):  # a move takes at most 100 elements
            await package_service.move_elements(
                [e.id for e in made[start : start + 100]], package.package.id
            )
        reports = ReportService(
            diagram_service, service, None, file_service, packages=package_service
        )

        with pytest.raises(ReportTooLargeError, match="500"):
            await reports.build(_package_request(package.package.id))

    async def test_more_than_20_diagrams_is_refused(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        package_service: PackageService,
        file_service: FileService,
    ) -> None:
        package = await package_service.create(name="Vues")
        for i in range(MAX_REPORT_DIAGRAMS + 1):
            await diagram_service.create(name=f"D{i}", package_id=package.package.id)
        reports = ReportService(
            diagram_service, service, None, file_service, packages=package_service
        )

        with pytest.raises(ReportTooLargeError, match="20"):
            await reports.build(_package_request(package.package.id))

    async def test_an_unknown_package_is_not_found(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        package_service: PackageService,
        file_service: FileService,
    ) -> None:
        reports = ReportService(
            diagram_service, service, None, file_service, packages=package_service
        )

        with pytest.raises(PackageNotFoundError):
            await reports.build(_package_request(uuid4()))

    async def test_without_the_packages_service_the_kind_is_unsupported(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        reports = ReportService(diagram_service, service, None, file_service)

        with pytest.raises(UnsupportedReportSubjectError):
            await reports.build(_package_request(uuid4()))


class TestWhatIsBoundedBeforeItIsRead:
    async def test_a_diagram_with_more_links_than_the_ceiling_is_refused(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        diagram, (a, b) = await a_diagram(service, diagram_service, "A", "B")
        for _ in range(3):
            await service.connect(
                relationship_type=RelationshipType.ASSOCIATION, source_id=a.id, target_id=b.id
            )
        reports = ReportService(diagram_service, service, None, file_service, max_relationships=2)

        with pytest.raises(ReportTooLargeError, match="relationships"):
            await reports.build(request_for(diagram))

    async def test_the_graph_of_an_oversized_diagram_is_never_read(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        diagram, _ = await a_diagram(
            service, diagram_service, *[f"E{i}" for i in range(MAX_REPORT_ELEMENTS + 1)]
        )
        read: list[int] = []
        original = service.view_of

        async def spying(ids: Sequence[UUID], **kwargs: object) -> GraphView:
            read.append(len(ids))
            return await original(ids, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(service, "view_of", spying)

        with pytest.raises(ReportTooLargeError):
            await reports.build(request_for(diagram))

        assert read == []  # refused on the header's count, before the graph was read


class TestThePlaces:
    async def test_the_places_are_returned_whatever_happens(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        admission = report_admission()
        reports = ReportService(diagram_service, service, None, file_service, admission=admission)
        diagram = await diagram_service.create(name="D")
        with pytest.raises(UnknownReportTemplateError):
            await reports.build(request_for(diagram, template="nope"))
        await reports.build(request_for(diagram))

        assert admission.in_flight == 0

    async def test_the_global_ceiling_refuses_whoever_asks(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        admission = report_admission(limit=1)
        reports = ReportService(diagram_service, service, None, file_service, admission=admission)
        diagram = await diagram_service.create(name="D")

        async with admission.lease("someone-else"):
            with pytest.raises(ReportBusyError):
                await reports.build(request_for(diagram))


class TestDepositingWithoutABucket:
    async def test_no_bucket_is_a_typed_refusal_before_anything_is_built(
        self, service: ArchitectureService, diagram_service: DiagramService
    ) -> None:
        reports = ReportService(diagram_service, service, None, FileService(None, metadata=None))
        diagram = await diagram_service.create(name="D")

        with pytest.raises(FileStorageUnavailableError):
            await reports.deposit(request_for(diagram))


class TestTheOutputIsBoundedBeforeItIsSerialised:
    async def test_text_past_the_ceiling_is_refused_before_the_engine_runs(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        diagram = await diagram_service.create(name="Lourd")
        elements = [
            await service.create_element(
                element_type=ElementType.APPLICATION_COMPONENT,
                name=f"E{i}",
                description="x" * 1_000_000,  # the domain has no bound; the write doors do
            )
            for i in range(10)
        ]
        await diagram_service.replace_layout(
            diagram.id,
            revision=0,
            nodes=[DiagramNode(e.id, 10.0 * i, 10.0) for i, e in enumerate(elements)],
        )
        ran: list[int] = []

        def engine(model: ReportModel) -> bytes:
            ran.append(1)
            return b"%PDF"

        reports = ReportService(
            diagram_service, service, None, file_service, extra_renderers={"pdf": engine}
        )

        with pytest.raises(ReportTooLargeError, match="MiB of text"):
            await reports.build(request_for(diagram, "pdf"))

        assert ran == []

    async def test_a_client_that_hangs_up_does_not_free_the_place_of_a_running_thread(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        diagram, _ = await a_diagram(service, diagram_service, "A")
        entered, release = threading.Event(), threading.Event()

        def blocking(model: ReportModel) -> bytes:
            entered.set()
            release.wait(5)
            return b"%PDF-fake"

        admission = report_admission()
        reports = ReportService(
            diagram_service,
            service,
            None,
            file_service,
            admission=admission,
            extra_renderers={"pdf": blocking},
        )
        task = asyncio.create_task(reports.build(request_for(diagram, "pdf")))
        await asyncio.to_thread(entered.wait, 5)

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert admission.in_flight == 1  # the thread still runs: its place is still taken
        release.set()
        for _ in range(100):
            if admission.in_flight == 0:
                break
            await asyncio.sleep(0.01)
        assert admission.in_flight == 0

    async def test_a_thousand_and_one_boxes_never_reach_the_graph_read(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        reports: ReportService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        diagram, _ = await a_diagram(
            service, diagram_service, *[f"B{i}" for i in range(MAX_REPORT_ELEMENTS * 2 + 1)]
        )
        read: list[int] = []
        original = service.view_of

        async def spying(ids: Sequence[UUID], **kwargs: object) -> GraphView:
            read.append(len(ids))
            return await original(ids, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(service, "view_of", spying)

        with pytest.raises(ReportTooLargeError):
            await reports.build(request_for(diagram))

        assert read == []


class TestTheNodeCeilingStopsTheEngine:
    async def test_two_hundred_thousand_paragraphs_are_refused_without_starting_the_engine(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
        document_service_without_an_index: DocumentService,
    ) -> None:
        diagram, (element,) = await a_diagram(service, diagram_service, "A")
        await document_service_without_an_index.attach_text(
            element.id, filename="d.md", content="a\n\n" * 200_000
        )
        ran: list[int] = []

        def engine(model: ReportModel) -> bytes:
            ran.append(1)
            return b"%PDF"

        reports = ReportService(
            diagram_service,
            service,
            document_service_without_an_index,
            file_service,
            extra_renderers={"pdf": engine},
        )

        with pytest.raises(ReportTooLargeError, match="blocks"):
            await reports.build(request_for(diagram, "pdf"))

        assert ran == []


# --- The TOGAF deliverables (docs/adr/0088) ----------------------------------


def _togaf(template: str, package_id: UUID, fmt: str = "html") -> ReportRequest:
    return ReportRequest(template, ReportSubject("package", package_id), fmt)  # type: ignore[arg-type]


class Togaf:
    """A package and the services a TOGAF deliverable reads through."""

    def __init__(
        self,
        service: ArchitectureService,
        diagrams: DiagramService,
        packages: PackageService,
        files: FileService,
        documents: DocumentService,
        repository: InMemoryRepository,
    ) -> None:
        self.service = service
        self.packages = packages
        self.repository = repository
        self.requirements = RequirementService(repository)
        self.timeline = TimelineService(service, repository)
        self.clock = Ticking(0.0)
        self.reports = ReportService(
            diagrams,
            service,
            documents,
            files,
            packages=packages,
            requirements=self.requirements,
            timeline=self.timeline,
            monotonic=self.clock,
            clock=lambda: FIXED_NOW,
        )
        self.package_id: UUID | None = None

    async def package(self) -> UUID:
        if self.package_id is None:
            self.package_id = (await self.packages.create(name="Finance")).package.id
        return self.package_id

    async def inside(self, element_type: ElementType, name: str, **properties: str) -> Element:
        element = await self.service.create_element(
            element_type=element_type, name=name, properties=properties or None
        )
        await self.packages.move_elements([element.id], await self.package())
        return element


@pytest.fixture
def togaf(
    service: ArchitectureService,
    diagram_service: DiagramService,
    package_service: PackageService,
    file_service: FileService,
    document_service_without_an_index: DocumentService,
    repository: InMemoryRepository,
) -> Togaf:
    return Togaf(
        service,
        diagram_service,
        package_service,
        file_service,
        document_service_without_an_index,
        repository,
    )


class TestTheTogafDeliverables:
    async def test_a_reader_builds_a_togaf_report(self, togaf: Togaf) -> None:
        requirement = await togaf.inside(ElementType.REQUIREMENT, "Tracer les paiements")
        elsewhere = await togaf.service.create_element(
            element_type=ElementType.APPLICATION_COMPONENT, name="Journal central"
        )
        await togaf.service.connect(
            relationship_type=RelationshipType.REALIZATION,
            source_id=elsewhere.id,
            target_id=requirement.id,
        )
        await togaf.service.create_element(element_type=ElementType.REQUIREMENT, name="Ailleurs")

        with acting_as(a_reader()):
            built = await togaf.reports.build(
                _togaf("togaf-requirements-specification", await togaf.package())
            )

        html = built.content.decode()
        assert "Tracer les paiements" in html
        assert "Journal central" in html  # a design outside the package still counts
        assert "Ailleurs" not in html  # a requirement outside it is not listed
        assert built.filename == "2026-09-07-finance-togaf-requirements-specification.html"

    async def test_a_reader_cannot_deposit_one(
        self, togaf: Togaf, files_store: InMemoryObjectStore
    ) -> None:
        with acting_as(a_reader()), pytest.raises(NotAuthorisedError):
            await togaf.reports.deposit(_togaf("togaf-migration-plan", await togaf.package()))

        assert files_store.objects == {}

    async def test_an_editor_deposits_one_tagged_with_its_template(
        self, togaf: Togaf, files_store: InMemoryObjectStore
    ) -> None:
        stored = await togaf.reports.deposit(
            _togaf("togaf-architecture-vision", await togaf.package())
        )

        assert stored.key.startswith("reports/2026/2026-09-07-finance-togaf-architecture-vision-")
        assert stored.metadata is not None
        assert stored.metadata.details.tags == ("rapport", "togaf-architecture-vision")

    async def test_coverage_is_read_only_for_a_template_that_needs_it(
        self, togaf: Togaf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[int] = []
        original = togaf.requirements.coverage

        async def counting(**kwargs: str | None) -> Coverage:
            calls.append(1)
            return await original(**kwargs)

        monkeypatch.setattr(togaf.requirements, "coverage", counting)
        package = await togaf.package()

        await togaf.reports.build(_togaf("togaf-migration-plan", package))
        assert calls == []
        await togaf.reports.build(_togaf("togaf-architecture-vision", package))
        assert calls == [1]

    async def test_a_template_needing_coverage_without_a_requirement_service_is_unsupported(
        self,
        togaf: Togaf,
        monkeypatch: pytest.MonkeyPatch,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        reports = ReportService(
            diagram_service, service, None, file_service, packages=togaf.packages
        )
        package = await togaf.package()
        read = _spy_on(monkeypatch, togaf.packages, "list_packages")

        with pytest.raises(UnsupportedReportSubjectError, match="coverage"):
            await reports.build(_togaf("togaf-architecture-vision", package))

        assert read == []  # refused before the scope was read

    async def test_a_template_needing_plateaus_without_a_timeline_is_unsupported(
        self,
        togaf: Togaf,
        monkeypatch: pytest.MonkeyPatch,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
    ) -> None:
        reports = ReportService(
            diagram_service, service, None, file_service, packages=togaf.packages
        )
        package = await togaf.package()
        read = _spy_on(monkeypatch, togaf.packages, "list_packages")

        with pytest.raises(UnsupportedReportSubjectError, match="plateaus"):
            await reports.build(_togaf("togaf-migration-plan", package))

        assert read == []  # refused before the scope was read

    async def test_consecutive_plateaus_are_compared_in_order(
        self, togaf: Togaf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target = await togaf.inside(ElementType.PLATEAU, "Cible", valid_from="2028-01-01")
        current = await togaf.inside(ElementType.PLATEAU, "Actuel", valid_from="2026-01-01")
        middle = await togaf.inside(ElementType.PLATEAU, "Transition", valid_from="2027-01-01")
        app = await togaf.service.create_element(
            element_type=ElementType.APPLICATION_COMPONENT, name="Facturation v1"
        )
        await togaf.service.connect(
            relationship_type=RelationshipType.COMPOSITION,
            source_id=current.id,
            target_id=app.id,
        )
        pairs: list[tuple[UUID, UUID]] = []
        original = togaf.timeline.plateau_gap

        async def spying(a: UUID, b: UUID) -> PlateauComparison:
            pairs.append((a, b))
            return await original(a, b)

        monkeypatch.setattr(togaf.timeline, "plateau_gap", spying)

        html = (
            await togaf.reports.build(_togaf("togaf-migration-plan", await togaf.package()))
        ).content.decode()

        assert pairs == [(current.id, middle.id), (middle.id, target.id)]
        assert "Actuel → Transition" in html
        assert "Facturation v1" in html  # it leaves between the first two

    async def test_more_plateaus_than_the_ceiling_is_refused_before_any_comparison(
        self, togaf: Togaf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for i in range(MAX_REPORT_PLATEAUS + 1):
            await togaf.inside(ElementType.PLATEAU, f"P{i}")
        compared: list[int] = []

        async def never(a: UUID, b: UUID) -> PlateauComparison:
            compared.append(1)
            raise AssertionError

        monkeypatch.setattr(togaf.timeline, "plateau_gap", never)

        with pytest.raises(ReportTooLargeError, match=r"6 plateaus.*sub-package"):
            await togaf.reports.build(_togaf("togaf-migration-plan", await togaf.package()))

        assert compared == []

    async def test_six_plateaus_is_still_a_report(self, togaf: Togaf) -> None:
        for i in range(MAX_REPORT_PLATEAUS):
            await togaf.inside(ElementType.PLATEAU, f"P{i}", valid_from=f"202{i}-01-01")

        built = await togaf.reports.build(_togaf("togaf-migration-plan", await togaf.package()))

        assert b"P4 \xe2\x86\x92 P5" in built.content

    async def test_the_coverage_read_is_checked_against_the_deadline(
        self, togaf: Togaf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        original = togaf.requirements.coverage

        async def slow(**kwargs: str | None) -> Coverage:
            togaf.clock.now += REPORT_TIMEOUT_SECONDS + 1
            return await original(**kwargs)

        monkeypatch.setattr(togaf.requirements, "coverage", slow)
        for i in range(2):
            await togaf.inside(ElementType.PLATEAU, f"P{i}", valid_from=f"202{i}-01-01")
        compared = _spy_on(monkeypatch, togaf.timeline, "plateau_gap")
        # A template that reads the coverage, then the plateaus: the deadline passed during the
        # first read must stop the second before it starts.
        both = ReportTemplate(
            id="couverture-et-plateaux",
            version=1,
            title="T",
            subjects=frozenset({"package"}),
            sections=(CoverageSection("C"), PlateausSection("P")),
        )
        monkeypatch.setattr("ea.services.reports.template_by_id", lambda _id: both)

        with pytest.raises(ReportTooLargeError, match="30 seconds"):
            await togaf.reports.build(_togaf("couverture-et-plateaux", await togaf.package()))

        assert compared == []

    async def test_each_comparison_is_checked_against_the_deadline(
        self, togaf: Togaf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for i in range(3):
            await togaf.inside(ElementType.PLATEAU, f"P{i}", valid_from=f"202{i}-01-01")
        original = togaf.timeline.plateau_gap
        compared: list[int] = []

        async def slow(a: UUID, b: UUID) -> PlateauComparison:
            compared.append(1)
            togaf.clock.now += REPORT_TIMEOUT_SECONDS + 1
            return await original(a, b)

        monkeypatch.setattr(togaf.timeline, "plateau_gap", slow)

        with pytest.raises(ReportTooLargeError, match="30 seconds"):
            await togaf.reports.build(_togaf("togaf-migration-plan", await togaf.package()))

        assert compared == [1]  # the second comparison is never started

    async def test_a_definition_document_over_the_node_ceiling_is_refused_not_cut(
        self, togaf: Togaf, document_service_without_an_index: DocumentService
    ) -> None:
        element = await togaf.inside(ElementType.APPLICATION_COMPONENT, "Facturation")
        await document_service_without_an_index.attach_text(
            element.id, filename="long.md", content="a\n\n" * (MAX_REPORT_NODES + 1)
        )

        with pytest.raises(ReportTooLargeError, match="sub-package"):
            await togaf.reports.build(
                _togaf("togaf-architecture-definition", await togaf.package())
            )

    async def test_a_caller_with_two_analyses_in_flight_is_refused_its_coverage(
        self,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
        togaf: Togaf,
        repository: InMemoryRepository,
    ) -> None:
        """The double admission of docs/adr/0088 (P5-5): the coverage takes a place of the
        analyses besides the report's own, so a caller already running two analyses gets
        `analysis_busy` on its report - a refusal, never a wait."""
        analyses = analysis_admission()
        reports = ReportService(
            diagram_service,
            service,
            None,
            file_service,
            packages=togaf.packages,
            requirements=RequirementService(repository, admission=analyses),
            timeline=togaf.timeline,
            admission=report_admission(),
        )
        package = await togaf.package()

        async with analyses.lease("editor-1"), analyses.lease("editor-1"):
            with pytest.raises(AnalysisBusyError):
                await reports.build(_togaf("togaf-architecture-vision", package))
        built = await reports.build(_togaf("togaf-architecture-vision", package))

        assert built.content


def _spy_on(monkeypatch: pytest.MonkeyPatch, target: object, name: str) -> list[object]:
    """Record every call of `target.name`, then let it run."""
    calls: list[object] = []
    original = getattr(target, name)

    async def spying(*args: object, **kwargs: object) -> object:
        calls.append(args)
        return await original(*args, **kwargs)

    monkeypatch.setattr(target, name, spying)
    return calls


class TestWhatATogafDeliverableDoesNotRead:
    async def test_a_template_without_diagrams_neither_counts_nor_opens_them(
        self,
        togaf: Togaf,
        diagram_service: DiagramService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        package = await togaf.package()
        for i in range(MAX_REPORT_DIAGRAMS + 1):
            await diagram_service.create(name=f"D{i}", package_id=package)
        opened = _spy_on(monkeypatch, diagram_service, "open")
        listed = _spy_on(monkeypatch, diagram_service, "list_diagrams")

        built = await togaf.reports.build(_togaf("togaf-requirements-specification", package))

        assert built.content
        assert (opened, listed) == ([], [])

    async def test_a_template_with_diagrams_still_refuses_too_many(
        self, togaf: Togaf, diagram_service: DiagramService
    ) -> None:
        package = await togaf.package()
        for i in range(MAX_REPORT_DIAGRAMS + 1):
            await diagram_service.create(name=f"D{i}", package_id=package)

        with pytest.raises(ReportTooLargeError, match="20 diagrams"):
            await togaf.reports.build(_togaf("togaf-architecture-vision", package))


class TestAModelTooLargeForACoverage:
    async def test_it_is_refused_without_advising_a_sub_package(
        self,
        togaf: Togaf,
        service: ArchitectureService,
        diagram_service: DiagramService,
        file_service: FileService,
        repository: InMemoryRepository,
    ) -> None:
        for name in ("R1", "R2"):
            await service.create_element(element_type=ElementType.REQUIREMENT, name=name)
        reports = ReportService(
            diagram_service,
            service,
            None,
            file_service,
            packages=togaf.packages,
            requirements=RequirementService(repository, max_requirements=1),
            timeline=togaf.timeline,
        )

        with pytest.raises(ReportTooLargeError) as caught:
            await reports.build(_togaf("togaf-requirements-specification", await togaf.package()))

        message = str(caught.value)
        assert "whole model" in message
        assert "sub-package" not in message


class TestAPlateauDeletedWhileTheReportIsBuilt:
    async def test_its_comparison_is_skipped_and_the_report_is_made(
        self, togaf: Togaf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first = await togaf.inside(ElementType.PLATEAU, "Actuel", valid_from="2026-01-01")
        gone = await togaf.inside(ElementType.PLATEAU, "Transition", valid_from="2027-01-01")
        await togaf.inside(ElementType.PLATEAU, "Cible", valid_from="2028-01-01")
        original = togaf.timeline.plateau_gap
        deleted: list[UUID] = []

        async def deleting_first(a: UUID, b: UUID) -> PlateauComparison:
            if not deleted:
                await togaf.service.delete_element(gone.id)
                deleted.append(gone.id)
            return await original(a, b)

        monkeypatch.setattr(togaf.timeline, "plateau_gap", deleting_first)

        html = (
            await togaf.reports.build(_togaf("togaf-migration-plan", await togaf.package()))
        ).content.decode()

        assert first.name in html
        assert "Transition → Cible" not in html
        assert "Actuel → Transition" not in html
