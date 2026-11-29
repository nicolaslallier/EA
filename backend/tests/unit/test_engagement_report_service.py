"""The report service on an engagement: its scope, its governance, a deposit as a deliverable
(docs/adr/0089). In-memory stores, a frozen clock, hand-written templates of the TOGAF shape."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from uuid import UUID, uuid4

import pytest

from ea.domain.adm import DeliverableKind, Engagement, EngagementAction, Phase, PhaseAction
from ea.domain.archimate import ElementType
from ea.domain.errors import (
    DeliverableLinkFailedError,
    EngagementNotFoundError,
    EngagementStaleError,
    FileStorageUnavailableError,
    InvalidEngagementError,
    InvalidTransitionError,
    NotAuthorisedError,
    ReportTooLargeError,
    UnsupportedReportSubjectError,
)
from ea.domain.ports import ElementFilter
from ea.domain.reports import (
    MAX_REPORT_ELEMENTS,
    DeliverableTarget,
    DocumentsSection,
    PhasesSection,
    ReportRequest,
    ReportSubject,
    ReportTemplate,
    TextSection,
)
from ea.services import reports as reports_module
from ea.services.analysis import AnalysisService
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.change_requests import ChangeRequestService
from ea.services.compliance import ComplianceService
from ea.services.diagrams import DiagramService
from ea.services.engagements import EngagementService
from ea.services.files import FileService
from ea.services.packages import PackageService
from ea.services.reports import ReportService
from tests.conftest import FIXED_NOW, InMemoryObjectStore, InMemoryRepository, a_reader
from tests.unit.test_engagement_reports import ALL_VIEWS

pytestmark = pytest.mark.asyncio


#: A TOGAF template as the lot 5a ships them: an engagement subject and a deliverable kind.
VISION = ReportTemplate(
    id="essai-vision",
    version=1,
    title="Vision d'essai",
    subjects=frozenset({"engagement", "package"}),
    deliverable_kind=DeliverableKind.ARCHITECTURE_VISION,
    sections=(
        TextSection("Vision de **{{subject.name}}**.\n\n{{subject.description}}"),
        PhasesSection("Phases"),
        PhasesSection("Livrables", view="deliverables"),
    ),
)
ASSESSMENT = ReportTemplate(
    id="essai-conformite",
    version=1,
    title="Conformité d'essai",
    subjects=frozenset({"engagement"}),
    deliverable_kind=DeliverableKind.COMPLIANCE_ASSESSMENT,
    sections=ALL_VIEWS,
)
GENERAL = ReportTemplate(
    id="essai-general",
    version=1,
    title="Général",
    subjects=frozenset({"engagement"}),
    sections=(DocumentsSection(),),
)
_TEMPLATES = {t.id: t for t in (VISION, ASSESSMENT, GENERAL)}


@pytest.fixture(autouse=True)
def _the_test_templates(monkeypatch: pytest.MonkeyPatch) -> None:
    original: Callable[[str], ReportTemplate] = reports_module.template_by_id
    monkeypatch.setattr(
        reports_module, "template_by_id", lambda tid: _TEMPLATES.get(tid) or original(tid)
    )


@pytest.fixture
def engagement_reports(
    diagram_service: DiagramService,
    service: ArchitectureService,
    file_service: FileService,
    package_service: PackageService,
    engagement_service: EngagementService,
    compliance_service: ComplianceService,
    change_request_service: ChangeRequestService,
    repository: InMemoryRepository,
) -> ReportService:
    async def scope_ids(package_id: UUID | None, _query_id: UUID | None) -> tuple[UUID, ...]:
        found = await service.list_elements(
            ElementFilter(package_id=package_id, include_subpackages=True, limit=1000)
        )
        return tuple(e.id for e in found)

    return ReportService(
        diagram_service,
        service,
        None,
        file_service,
        packages=package_service,
        engagements=engagement_service,
        compliance=compliance_service,
        change_requests=change_request_service,
        analysis=AnalysisService(service, repository, scope_ids=scope_ids),
        clock=lambda: FIXED_NOW,
        new_id=lambda: "ab12cd34",
    )


async def an_active_engagement(
    package_service: PackageService,
    engagement_service: EngagementService,
    service: ArchitectureService,
    *element_names: str,
    name: str = "Refonte",
) -> Engagement:
    package = await package_service.create(name=f"Facturation {uuid4().hex[:6]}")
    ids = [
        (await service.create_element(element_type=ElementType.APPLICATION_COMPONENT, name=name)).id
        for name in element_names
    ]
    for start in range(0, len(ids), 100):  # the most one move takes
        await package_service.move_elements(ids[start : start + 100], package.package.id)
    view = await engagement_service.create(
        name=name, scope_package_id=package.package.id, description="Le pourquoi."
    )
    view = await engagement_service.transition(
        view.state.engagement.id, EngagementAction.ACTIVATE, expected_revision=1
    )
    return view.state.engagement


def on(engagement: Engagement, template: str = "essai-vision") -> ReportRequest:
    return ReportRequest(template, ReportSubject("engagement", engagement.id), "html")


class TestAnEngagementAsSubject:
    async def test_an_engagement_scope_is_its_package_under_the_same_ceilings(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
    ) -> None:
        engagement = await an_active_engagement(
            package_service,
            engagement_service,
            service,
            *[f"E{i}" for i in range(MAX_REPORT_ELEMENTS + 1)],
        )
        with pytest.raises(ReportTooLargeError, match="sub-package"):
            await engagement_reports.build(on(engagement))

    async def test_the_report_carries_the_engagement_s_name_and_board(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
    ) -> None:
        engagement = await an_active_engagement(
            package_service, engagement_service, service, "Facturation"
        )
        await engagement_service.advance_phase(
            engagement.id, Phase.A, PhaseAction.START, expected_revision=2
        )
        rendered = await engagement_reports.build(on(engagement))
        html = rendered.content.decode()
        assert rendered.subject_name == "Refonte"
        assert "Le pourquoi." in html
        assert "Phase A — Vision d&#x27;architecture" in html or "Phase A" in html
        assert "En cours" in html

    async def test_an_unknown_engagement_is_a_404(self, engagement_reports: ReportService) -> None:
        with pytest.raises(EngagementNotFoundError):
            await engagement_reports.build(
                ReportRequest("essai-vision", ReportSubject("engagement", uuid4()), "html")
            )

    async def test_without_engagements_the_subject_is_unsupported(
        self,
        diagram_service: DiagramService,
        service: ArchitectureService,
        file_service: FileService,
        package_service: PackageService,
    ) -> None:
        reports = ReportService(
            diagram_service, service, None, file_service, packages=package_service
        )
        with pytest.raises(UnsupportedReportSubjectError, match="engagement"):
            await reports.build(
                ReportRequest("essai-vision", ReportSubject("engagement", uuid4()), "html")
            )

    async def test_a_reader_builds_an_engagement_report(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        with acting_as(a_reader()):
            rendered = await engagement_reports.build(on(engagement))
        assert rendered.content


class TestTheGovernanceRead:
    async def test_the_assessment_reads_every_register_of_the_engagement(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        compliance_service: ComplianceService,
        change_request_service: ChangeRequestService,
        service: ArchitectureService,
    ) -> None:
        engagement = await an_active_engagement(
            package_service, engagement_service, service, "Facturation"
        )
        other = await an_active_engagement(
            package_service, engagement_service, service, name="Ailleurs"
        )
        subject = await service.create_element(
            element_type=ElementType.APPLICATION_COMPONENT, name="Sujet"
        )
        await package_service.move_elements([subject.id], engagement.scope_package_id)
        principle = await service.create_element(
            element_type=ElementType.PRINCIPLE, name="Chiffrer au repos"
        )
        await compliance_service.create_review(title="Revue du socle", engagement_id=engagement.id)
        await compliance_service.create_review(title="Revue d'ailleurs", engagement_id=other.id)
        await compliance_service.request_dispensation(
            subject_element_id=subject.id,
            criterion_element_id=principle.id,
            justification="Migration",
            expires_on=date(2026, 12, 31),
            engagement_id=engagement.id,
        )
        await change_request_service.submit(title="Ajouter un canal", engagement_id=engagement.id)

        html = (await engagement_reports.build(on(engagement, "essai-conformite"))).content.decode()

        assert "Revue du socle" in html
        assert "Revue d&#x27;ailleurs" not in html and "Revue d'ailleurs" not in html
        assert "Chiffrer au repos" in html
        assert "Ajouter un canal" in html
        assert "Aucun contrat d&#x27;architecture." in html or "Aucun contrat" in html
        assert "Orphelin" in html

    async def test_a_register_past_its_ceiling_is_refused_not_cut(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        change_request_service: ChangeRequestService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        monkeypatch.setattr(reports_module, "MAX_GOVERNANCE_PAGE", 1)
        for title in ("Un", "Deux"):
            await change_request_service.submit(title=title, engagement_id=engagement.id)
        with pytest.raises(ReportTooLargeError, match="at most 1 change requests"):
            await engagement_reports.build(on(engagement, "essai-conformite"))

    async def test_a_template_reading_governance_without_its_services_is_refused_first(
        self,
        diagram_service: DiagramService,
        service: ArchitectureService,
        file_service: FileService,
        package_service: PackageService,
        engagement_service: EngagementService,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        reports = ReportService(
            diagram_service,
            service,
            None,
            file_service,
            packages=package_service,
            engagements=engagement_service,
        )
        with pytest.raises(UnsupportedReportSubjectError, match="governance"):
            await reports.build(on(engagement, "essai-conformite"))

    async def test_the_governance_read_is_checked_against_the_deadline(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        compliance_service: ComplianceService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        await compliance_service.create_review(title="Revue", engagement_id=engagement.id)
        ticks = iter([0.0, 1.0, 2.0, 100.0])
        monkeypatch.setattr(engagement_reports, "_monotonic", lambda: next(ticks, 100.0))
        with pytest.raises(ReportTooLargeError, match="seconds"):
            await engagement_reports.build(on(engagement, "essai-conformite"))


async def an_evidence(service: ArchitectureService, name: str = "Vision 2027") -> UUID:
    return (await service.create_element(element_type=ElementType.DELIVERABLE, name=name)).id


class TestDepositingAsADeliverable:
    async def test_the_file_is_stored_then_the_element_is_linked(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
        files_store: InMemoryObjectStore,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)

        stored = await engagement_reports.deposit(
            on(engagement), deliverable=DeliverableTarget(evidence, expected_revision=2)
        )

        assert stored.key in files_store.objects
        assert stored.metadata is not None
        assert "livrable" in stored.metadata.details.tags
        assert f"élément {evidence}" in stored.metadata.details.description
        view = await engagement_service.get(engagement.id)
        [linked] = view.state.deliverables
        assert (linked.kind, linked.element_id) == (DeliverableKind.ARCHITECTURE_VISION, evidence)
        assert view.state.engagement.revision == 3

    async def test_depositing_again_for_the_same_element_keeps_one_link(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
        files_store: InMemoryObjectStore,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)
        await engagement_reports.deposit(
            on(engagement), deliverable=DeliverableTarget(evidence, expected_revision=2)
        )
        engagement_reports._new_id = lambda: "ffffffff"  # type: ignore[method-assign]
        await engagement_reports.deposit(
            on(engagement), deliverable=DeliverableTarget(evidence, expected_revision=3)
        )
        assert len(files_store.objects) == 2
        view = await engagement_service.get(engagement.id)
        assert len(view.state.deliverables) == 1
        assert view.state.engagement.revision == 3

    @pytest.mark.parametrize(
        ("revision", "error"), [(1, EngagementStaleError), (2, None)], ids=["stale", "fresh"]
    )
    async def test_the_right_to_attach_is_checked_before_the_build(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
        files_store: InMemoryObjectStore,
        revision: int,
        error: type[Exception] | None,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)
        built: list[str] = []
        real = engagement_reports._produce

        async def spy(*args: object) -> object:
            built.append("built")
            return await real(*args)  # type: ignore[arg-type]

        engagement_reports._produce = spy  # type: ignore[method-assign,assignment]
        target = DeliverableTarget(evidence, expected_revision=revision)
        if error is None:
            await engagement_reports.deposit(on(engagement), deliverable=target)
            assert built == ["built"]
        else:
            with pytest.raises(error):
                await engagement_reports.deposit(on(engagement), deliverable=target)
            assert built == []
            assert files_store.objects == {}

    async def test_an_element_that_cannot_evidence_it_is_refused_before_the_build(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
        files_store: InMemoryObjectStore,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        wrong = await service.create_element(element_type=ElementType.GOAL, name="But")
        with pytest.raises(InvalidEngagementError):
            await engagement_reports.deposit(
                on(engagement), deliverable=DeliverableTarget(wrong.id, expected_revision=2)
            )
        assert files_store.objects == {}

    async def test_a_register_kind_cannot_be_linked_from_a_report(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
        files_store: InMemoryObjectStore,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)
        with pytest.raises(InvalidEngagementError, match="register"):
            await engagement_reports.deposit(
                on(engagement, "essai-conformite"),
                deliverable=DeliverableTarget(evidence, expected_revision=2),
            )
        assert files_store.objects == {}

    async def test_a_template_of_no_kind_cannot_fill_a_deliverable(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)
        with pytest.raises(InvalidEngagementError, match="no TOGAF deliverable"):
            await engagement_reports.deposit(
                on(engagement, "essai-general"),
                deliverable=DeliverableTarget(evidence, expected_revision=2),
            )

    async def test_only_an_engagement_subject_fills_a_deliverable(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        service: ArchitectureService,
    ) -> None:
        package = await package_service.create(name="Paquet")
        evidence = await an_evidence(service)
        with pytest.raises(UnsupportedReportSubjectError, match="subject is the engagement"):
            await engagement_reports.deposit(
                ReportRequest("essai-vision", ReportSubject("package", package.package.id), "html"),
                deliverable=DeliverableTarget(evidence, expected_revision=1),
            )

    async def test_a_cancelled_engagement_takes_no_deliverable(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
        files_store: InMemoryObjectStore,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)
        draft = await engagement_service.create(
            name="Brouillon", scope_package_id=engagement.scope_package_id
        )
        dropped = await engagement_service.transition(
            draft.state.engagement.id, EngagementAction.CANCEL, expected_revision=1
        )
        with pytest.raises(InvalidTransitionError):
            await engagement_reports.deposit(
                on(dropped.state.engagement),
                deliverable=DeliverableTarget(evidence, expected_revision=2),
            )
        assert files_store.objects == {}

    async def test_a_reader_cannot_deposit_a_deliverable(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)
        with acting_as(a_reader()), pytest.raises(NotAuthorisedError):
            await engagement_reports.deposit(
                on(engagement), deliverable=DeliverableTarget(evidence, expected_revision=2)
            )

    async def test_without_a_bucket_nothing_is_judged_or_built(
        self,
        diagram_service: DiagramService,
        service: ArchitectureService,
        package_service: PackageService,
        engagement_service: EngagementService,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        reports = ReportService(
            diagram_service,
            service,
            None,
            FileService(None, metadata=None),
            packages=package_service,
            engagements=engagement_service,
        )
        with pytest.raises(FileStorageUnavailableError):
            await reports.deposit(
                on(engagement), deliverable=DeliverableTarget(uuid4(), expected_revision=2)
            )

    @pytest.mark.parametrize("failure", ["stale", "crash"])
    async def test_an_attachment_that_fails_names_the_stored_key(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
        files_store: InMemoryObjectStore,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        failure: str,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        evidence = await an_evidence(service)

        async def refused(*_: object, **__: object) -> None:
            if failure == "stale":
                raise EngagementStaleError("the engagement is at revision 3, not 2: read it again")
            raise RuntimeError("the database went away")

        monkeypatch.setattr(engagement_service, "link_deliverable", refused)

        with pytest.raises(DeliverableLinkFailedError) as raised:
            await engagement_reports.deposit(
                on(engagement), deliverable=DeliverableTarget(evidence, expected_revision=2)
            )

        [key] = files_store.objects
        assert repr(key) in str(raised.value)
        assert "link the element by hand" in str(raised.value)
        assert ("revision 3" in str(raised.value)) is (failure == "stale")
        assert "database" not in str(raised.value)
        [line] = [
            r for r in caplog.records if getattr(r, "action", "") == "report_deliverable_orphaned"
        ]
        assert line.engagement_id == str(engagement.id)  # type: ignore[attr-defined]

    async def test_a_deposit_without_a_deliverable_behaves_as_before(
        self,
        engagement_reports: ReportService,
        package_service: PackageService,
        engagement_service: EngagementService,
        service: ArchitectureService,
    ) -> None:
        engagement = await an_active_engagement(package_service, engagement_service, service)
        stored = await engagement_reports.deposit(on(engagement))
        assert stored.metadata is not None
        assert stored.metadata.details.tags == ("rapport", "essai-vision")
        assert (await engagement_service.get(engagement.id)).state.deliverables == ()
