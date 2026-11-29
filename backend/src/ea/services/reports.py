"""Use cases over reports: read them (any caller) or deposit them (an editor).

A report is a photograph: `build` reads the catalogue once, builds the neutral
`ReportModel` with a pure function, and serialises it. Nothing is cached, so
nothing can leak between two callers' rights; and a report holds nothing a direct
read by the same caller would not have shown, because every read goes through the
same services. See docs/adr/0062.

**Every ceiling is checked before the read it bounds** — counts from the package
summaries, `node_count` from the diagram header, a `LIMIT` one past the cap on the
links — and a scope that passes one is a typed 422, never a truncation. The heavy
part (assembling the model, drawing, serialising) runs off the event loop under a
place in a global `Admission` (one report per caller): a thread cannot be killed, so
the place is kept until the thread has really ended (`Lease.hold`), exactly as an
analysis does (docs/adr/0057).
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from ea.domain.adm import DeliverableKind
from ea.domain.archimate import ElementType
from ea.domain.compliance import MAX_GOVERNANCE_PAGE, DispensationCover
from ea.domain.errors import (
    DeliverableLinkFailedError,
    DocumentNotFoundError,
    DomainError,
    ElementNotFoundError,
    FileStorageUnavailableError,
    InvalidAnalysisError,
    InvalidEngagementError,
    PackageNotFoundError,
    ReportBusyError,
    ReportFormatUnavailableError,
    ReportTooLargeError,
    ReviewNotFoundError,
    ScopeTooLargeError,
    UnsupportedReportSubjectError,
)
from ea.domain.files import FileDetails
from ea.domain.packages import descendants_of
from ea.domain.ports import ElementFilter
from ea.domain.report_html import to_html
from ea.domain.report_templates import BUILT_IN_TEMPLATES, template_by_id
from ea.domain.reports import (
    CONTENT_TYPES,
    DELIVERABLE_LABELS,
    MAX_REPORT_BOXES,
    MAX_REPORT_DIAGRAMS,
    MAX_REPORT_DOCUMENT_BYTES,
    MAX_REPORT_ELEMENTS,
    MAX_REPORT_NODES,
    MAX_REPORT_PLATEAUS,
    MAX_REPORT_RELATIONSHIPS,
    MAX_REPORT_TEXT_BYTES,
    REPORT_FORMATS,
    REPORT_TIMEOUT_SECONDS,
    DeliverableTarget,
    RenderedReport,
    Renderer,
    ReportFormat,
    ReportModel,
    ReportRequest,
    ReportScope,
    ReportSubject,
    ReportTemplate,
    ScopedDocument,
    ScopedGovernance,
    ScopedReview,
    ScopedTimeline,
    build_model,
    chronological,
    coverage_within,
    model_nodes,
    model_text_bytes,
    report_filename,
    report_key,
    scope_text_bytes,
)
from ea.services.analysis import off_the_loop
from ea.services.caller import require_caller, require_editor
from ea.services.exchange_admission import Admission, Lease

if TYPE_CHECKING:
    from ea.domain.adm import Board
    from ea.domain.diagrams import DiagramDetail
    from ea.domain.files import CatalogedFile
    from ea.services.analysis import AnalysisService
    from ea.services.architecture import ArchitectureService
    from ea.services.change_requests import ChangeRequestService
    from ea.services.compliance import ComplianceService
    from ea.services.diagrams import DiagramService
    from ea.services.documents import DocumentService
    from ea.services.engagements import EngagementService
    from ea.services.files import FileService
    from ea.services.packages import PackageService
    from ea.services.requirements import RequirementService
    from ea.services.timeline import TimelineService

Clock = Callable[[], datetime]
Monotonic = Callable[[], float]

logger = logging.getLogger(__name__)

#: How many reports may be built at once in this process, and how many one caller may hold.
MAX_REPORTS_IN_FLIGHT = 3
MAX_REPORTS_PER_CALLER = 1


def report_admission(
    *, limit: int = MAX_REPORTS_IN_FLIGHT, clock: Callable[[], float] = time.monotonic
) -> Admission:
    """The places for the reports being built (docs/adr/0062)."""
    return Admission(
        limit,
        per_caller=min(MAX_REPORTS_PER_CALLER, limit),
        lease_seconds=REPORT_TIMEOUT_SECONDS * 2,
        refusal=lambda: ReportBusyError("other reports are being built: try again in a moment"),
        kind="report",
        clock=clock,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return uuid4().hex[:8]


def _html_bytes(model: ReportModel) -> bytes:
    return to_html(model).encode()


def _assemble(
    renderer: Renderer,
    template: ReportTemplate,
    scope: ReportScope,
    documents: Sequence[ScopedDocument],
    now: datetime,
) -> bytes:
    """The CPU-bound part, in one function so one thread does all of it.

    The built model is weighed before the serialiser runs: the engine's cost follows what the
    model holds, so it is refused here and never started.
    """
    model = build_model(template, scope, documents, now=now)
    if model_text_bytes(model) > MAX_REPORT_TEXT_BYTES:
        raise _too_much_text()
    if model_nodes(model) > MAX_REPORT_NODES:
        msg = (
            f"a report holds at most {MAX_REPORT_NODES} blocks, table cells and markdown "
            "blocks; report on a sub-package or a smaller scope, or shorten the attached "
            "documents"
        )
        raise ReportTooLargeError(msg)
    return renderer(model)


def _too_much_text() -> ReportTooLargeError:
    msg = (
        f"a report carries at most {MAX_REPORT_TEXT_BYTES // (1024 * 1024)} MiB of text "
        "(about as many bytes of text as the scope holds); report on a smaller scope"
    )
    return ReportTooLargeError(msg)


class ReportService:
    """The single entry point `api/` and `mcp/` use to produce reports.

    `documents` is `None` only on the test seam without a relational store; the
    documents section then reports none. `requirements` and `timeline` serve the TOGAF
    deliverables (docs/adr/0088): a template that needs one this deployment lacks is refused
    before anything is read. `extra_renderers` holds the formats
    that need native libraries (PDF, DOCX): a format absent from it is a typed
    501, never a crash.
    """

    def __init__(
        self,
        diagrams: DiagramService,
        architecture: ArchitectureService,
        documents: DocumentService | None,
        files: FileService,
        *,
        packages: PackageService | None = None,
        requirements: RequirementService | None = None,
        timeline: TimelineService | None = None,
        engagements: EngagementService | None = None,
        compliance: ComplianceService | None = None,
        change_requests: ChangeRequestService | None = None,
        analysis: AnalysisService | None = None,
        admission: Admission | None = None,
        extra_renderers: Mapping[ReportFormat, Renderer] | None = None,
        clock: Clock = _utc_now,
        monotonic: Monotonic = time.monotonic,
        new_id: Callable[[], str] = _new_id,
        timeout_seconds: float = REPORT_TIMEOUT_SECONDS,
        max_relationships: int = MAX_REPORT_RELATIONSHIPS,
        app_version: str = "0.1.0",
    ) -> None:
        self._diagrams = diagrams
        self._architecture = architecture
        self._documents = documents
        self._files = files
        self._packages = packages
        self._requirements = requirements
        self._timeline = timeline
        self._engagements = engagements
        self._compliance = compliance
        self._change_requests = change_requests
        self._analysis = analysis
        self._admission = admission
        self._renderers: dict[ReportFormat, Renderer] = {"html": _html_bytes}
        self._renderers.update(extra_renderers or {})
        self._now = clock
        self._monotonic = monotonic
        self._new_id = new_id
        self._timeout = timeout_seconds
        self._max_relationships = max_relationships
        self._version = app_version

    @property
    def formats(self) -> tuple[ReportFormat, ...]:
        return tuple(fmt for fmt in REPORT_FORMATS if fmt in self._renderers)

    async def list_templates(self) -> tuple[ReportTemplate, ...]:
        require_caller()
        return tuple(BUILT_IN_TEMPLATES.values())

    async def build(self, request: ReportRequest) -> RenderedReport:
        """The report, as bytes. Reads only: nothing is written to the bucket."""
        caller = require_caller()
        rendered = await self._produce(request, caller.subject)
        self._log(request, rendered, deposited=False)
        return rendered

    async def deposit(
        self, request: ReportRequest, *, deliverable: DeliverableTarget | None = None
    ) -> CatalogedFile:
        """Build the report, then store it under `reports/` with its catalogue record.

        One more file each time, never a replacement: the key holds the day and eight
        random hex digits, so regenerating a report keeps the true date of the first.
        The write goes through `FileService.upload` and nothing else (docs/adr/0036).

        With a `deliverable`, the report is also the template's TOGAF deliverable on the
        engagement reported on (docs/adr/0089): the right to attach it is judged before the
        build, the file is stored first, then the element is linked by the engagement's own
        write — so a failure in between leaves a file and names it, never a link to nothing.
        """
        caller = require_editor()
        if not self._files.available:
            # Before the build: a report nobody can store is not worth its minutes.
            msg = "file storage is not configured on this deployment (EA_S3_ENABLED is off)"
            raise FileStorageUnavailableError(msg)
        template = template_by_id(request.template_id)
        attach = None
        if deliverable is not None:
            attach = await self._may_attach(request, template, deliverable)
        rendered = await self._produce(request, caller.subject)
        now = self._now()
        name = report_filename(
            now=now,
            subject_name=rendered.subject_name,
            template_id=template.id,
            fmt=request.format,
            unique=self._new_id(),
        )
        title = f"Rapport {template.title} — {rendered.subject_name}"[:200]
        description = (
            f"{request.subject.kind}:{request.subject.id}; "
            f"modèle {template.id} v{template.version}; application {self._version}"
        )
        if deliverable is not None and attach is not None:
            description += f"; livrable {attach[1].value} : élément {deliverable.element_id}"
        stored = await self._files.upload(
            report_key(name, now),
            rendered.content,
            content_type=rendered.content_type,
            details=FileDetails(
                title=title,
                description=description,
                tags=("rapport", template.id, *(("livrable",) if attach is not None else ())),
            ),
        )
        self._log(request, rendered, deposited=True)
        if deliverable is not None and attach is not None and not attach[2]:
            await self._attach(attach[0], attach[1], request.subject.id, deliverable, stored.key)
        return stored

    async def _may_attach(
        self, request: ReportRequest, template: ReportTemplate, deliverable: DeliverableTarget
    ) -> tuple[EngagementService, DeliverableKind, bool]:
        """The engagement's own judgement of the link, made before anything is built, and
        whether the element already evidences the kind — the new file is then its new version,
        and nothing is left to link."""
        engagements = self._engagements
        if request.subject.kind != "engagement" or engagements is None:
            msg = "a report fills a deliverable only when its subject is the engagement"
            raise UnsupportedReportSubjectError(msg)
        kind = template.deliverable_kind
        if kind is None:
            msg = f"the template {template.id!r} produces no TOGAF deliverable"
            raise InvalidEngagementError(msg)
        linked = await engagements.ready_to_link(
            request.subject.id,
            kind,
            deliverable.element_id,
            expected_revision=deliverable.expected_revision,
        )
        return engagements, kind, linked

    @staticmethod
    async def _attach(
        engagements: EngagementService,
        kind: DeliverableKind,
        engagement_id: UUID,
        deliverable: DeliverableTarget,
        key: str,
    ) -> None:
        """Link the element after the file is stored; a refusal now names the file."""
        try:
            await engagements.link_deliverable(
                engagement_id,
                kind,
                deliverable.element_id,
                expected_revision=deliverable.expected_revision,
            )
        except Exception as failure:
            logger.error(
                "a report was stored and could not be attached",
                extra={
                    "action": "report_deliverable_orphaned",
                    "engagement_id": str(engagement_id),
                    "deliverable": kind.value,
                    "reason": type(failure).__name__,
                },
            )
            why = f" ({failure})" if isinstance(failure, DomainError) else ""
            msg = (
                f"the report was stored as {key!r} but could not be attached to the "
                f"{DELIVERABLE_LABELS[kind]}{why}: link the element by hand, the file is there"
            )
            raise DeliverableLinkFailedError(msg) from None

    # --- internals ----------------------------------------------------------

    def _place(self, key: str) -> AbstractAsyncContextManager[Lease | None]:
        return self._admission.lease(key) if self._admission is not None else nullcontext(None)

    async def _produce(self, request: ReportRequest, subject_sub: str) -> RenderedReport:
        template = template_by_id(request.template_id)
        if request.subject.kind not in template.subjects:
            msg = (
                f"the template {template.id!r} takes {sorted(template.subjects)}, "
                f"not {request.subject.kind!r}"
            )
            raise UnsupportedReportSubjectError(msg)
        renderer = self._renderers.get(request.format)
        if renderer is None:
            msg = f"the {request.format} format is not available on this deployment; html is"
            raise ReportFormatUnavailableError(msg)
        self._can_read_what(template)
        # Refused before anything is read, like `_can_read_what`.
        governors = self._governors() if template.needs_governance else None
        started = self._monotonic()
        async with self._place(subject_sub) as lease:
            scope = await self._scope(request.subject, diagrams=template.needs_diagrams)
            if scope_text_bytes(scope) > MAX_REPORT_TEXT_BYTES:
                raise _too_much_text()
            self._within_time(started)
            scope = await self._extras_of(template, scope, started)
            if governors is not None and scope.engagement is not None:
                scope = await self._governance_of(scope, scope.engagement, governors, started)
            documents = await self._documents_of(scope) if template.needs_documents else ()
            self._within_time(started)
            now = self._now()
            content = await self._render(lease, started, renderer, template, scope, documents, now)
        return RenderedReport(
            content=content,
            content_type=CONTENT_TYPES[request.format],
            filename=report_filename(
                now=now, subject_name=scope.name, template_id=template.id, fmt=request.format
            ),
            duration_ms=int((self._monotonic() - started) * 1000),
            subject_name=scope.name,
        )

    def _can_read_what(self, template: ReportTemplate) -> None:
        """Refuse a template whose extra reads this deployment cannot make, before any read."""
        missing = [
            what
            for what, needed, service in (
                ("the requirements coverage", template.needs_coverage, self._requirements),
                ("the plateaus", template.needs_plateaus, self._timeline),
            )
            if needed and service is None
        ]
        if missing:
            msg = (
                f"the template {template.id!r} reads {' and '.join(missing)}, "
                "which this deployment does not serve"
            )
            raise UnsupportedReportSubjectError(msg)

    async def _extras_of(
        self, template: ReportTemplate, scope: ReportScope, started: float
    ) -> ReportScope:
        """The coverage and the plateaus a TOGAF deliverable prints (docs/adr/0088).

        The coverage is the whole model's, narrowed to the scope: computed on the scope alone, a
        requirement realized from another package would read as a gap. It takes a place of the
        analyses' admission besides this report's own. The plateaus are counted on the scope
        already read, before the first comparison; each read is checked against the deadline.
        """
        if template.needs_coverage and self._requirements is not None:
            try:
                coverage = await self._requirements.coverage()
            except ScopeTooLargeError as refused:
                msg = (
                    "this template prints the requirements coverage, read on the whole model, "
                    f"and the model is too large for one ({refused}); a smaller package would not "
                    "help - choose a template without a coverage"
                )
                raise ReportTooLargeError(msg) from None
            self._within_time(started)
            scope = replace(
                scope, coverage=coverage_within(coverage, {e.id for e in scope.elements})
            )
        if template.needs_plateaus and self._timeline is not None:
            plateaus = chronological(
                e for e in scope.elements if e.element_type is ElementType.PLATEAU
            )
            if len(plateaus) > MAX_REPORT_PLATEAUS:
                msg = (
                    f"a report compares at most {MAX_REPORT_PLATEAUS} plateaus and this scope "
                    f"has {len(plateaus)}; report on a sub-package"
                )
                raise ReportTooLargeError(msg)
            comparisons = []
            for a, b in itertools.pairwise(plateaus):
                # A plateau deleted while the report was being built: that pair is not compared.
                with contextlib.suppress(ElementNotFoundError):
                    comparisons.append(await self._timeline.plateau_gap(a.id, b.id))
                self._within_time(started)
            scope = replace(scope, timeline=ScopedTimeline(plateaus, tuple(comparisons)))
        return scope

    async def _scope(self, subject: ReportSubject, *, diagrams: bool = True) -> ReportScope:
        if subject.kind == "diagram":
            return await self._diagram_scope(subject.id)
        if subject.kind == "package":
            return await self._package_scope(subject.id, diagrams=diagrams)
        if subject.kind == "engagement":
            return await self._engagement_scope(subject.id, diagrams=diagrams)
        msg = f"reports on a {subject.kind!r} are not available on this deployment"
        raise UnsupportedReportSubjectError(msg)

    def _too_many_links(self) -> ReportTooLargeError:
        msg = (
            f"a report covers at most {self._max_relationships} relationships; "
            "report on a smaller scope"
        )
        return ReportTooLargeError(msg)

    async def _diagram_scope(self, diagram_id: UUID) -> ReportScope:
        header = await self._diagrams.get(diagram_id)  # 404 before anything else is read
        if header.node_count > MAX_REPORT_ELEMENTS:
            msg = (
                f"a report covers at most {MAX_REPORT_ELEMENTS} elements and this diagram "
                f"has {header.node_count}; split the diagram or report on a smaller one"
            )
            raise ReportTooLargeError(msg)
        # One read of the diagram and its graph: the report cannot mix two states.
        detail = await self._diagrams.open(diagram_id, link_limit=self._max_relationships + 1)
        if len(detail.graph.relationships) > self._max_relationships:
            raise self._too_many_links()
        return ReportScope(
            kind="diagram",
            name=detail.diagram.name,
            description=detail.diagram.description,
            diagrams=(detail,),
            elements=detail.graph.elements,
            relationships=detail.graph.relationships,
        )

    async def _package_scope(self, package_id: UUID, *, diagrams: bool = True) -> ReportScope:
        """The package, its sub-packages, and - only for a template that draws them - its
        diagrams: a template without a `DiagramSection` neither counts nor opens one."""
        if self._packages is None:
            msg = "reports on a package are not available on this deployment"
            raise UnsupportedReportSubjectError(msg)
        summaries = {s.package.id: s for s in await self._packages.list_packages()}
        if package_id not in summaries:
            msg = f"no package with id {package_id}"
            raise PackageNotFoundError(msg)
        tree = {pid: s.package for pid, s in summaries.items()}
        wanted = {package_id} | descendants_of(package_id, tree)
        element_count = sum(summaries[pid].counts.elements for pid in wanted)
        diagram_count = sum(summaries[pid].counts.diagrams for pid in wanted)
        if element_count > MAX_REPORT_ELEMENTS:
            msg = (
                f"a report covers at most {MAX_REPORT_ELEMENTS} elements and this package "
                f"has {element_count}; report on a sub-package"
            )
            raise ReportTooLargeError(msg)
        if diagrams and diagram_count > MAX_REPORT_DIAGRAMS:
            msg = (
                f"a report draws at most {MAX_REPORT_DIAGRAMS} diagrams and this package "
                f"has {diagram_count}; report on a sub-package"
            )
            raise ReportTooLargeError(msg)
        headers = await self._diagrams.list_diagrams(package_id=package_id) if diagrams else ()
        if sum(h.node_count for h in headers) > MAX_REPORT_BOXES:
            msg = (
                f"the diagrams of this package hold more than {MAX_REPORT_BOXES} boxes in all; "
                "report on a sub-package"
            )
            raise ReportTooLargeError(msg)
        elements = await self._architecture.list_elements(
            ElementFilter(
                package_id=package_id,
                include_subpackages=True,
                limit=MAX_REPORT_ELEMENTS + 1,
            )
        )
        if len(elements) > MAX_REPORT_ELEMENTS:  # the package grew between the count and the read
            msg = f"a report covers at most {MAX_REPORT_ELEMENTS} elements; report on a sub-package"
            raise ReportTooLargeError(msg)
        graph = await self._architecture.view_of(
            [e.id for e in elements], link_limit=self._max_relationships + 1
        )
        if len(graph.relationships) > self._max_relationships:
            raise self._too_many_links()
        details: list[DiagramDetail] = []
        for header in headers:
            details.append(
                await self._diagrams.open(header.id, link_limit=self._max_relationships + 1)
            )
        return ReportScope(
            kind="package",
            name=summaries[package_id].package.name,
            description=summaries[package_id].package.description,
            diagrams=tuple(details),
            elements=graph.elements,
            relationships=graph.relationships,
        )

    async def _engagement_scope(self, engagement_id: UUID, *, diagrams: bool) -> ReportScope:
        """The engagement's scope package, under the package's very ceilings, with the
        engagement's name, description and board (docs/adr/0089): one path, one set of bounds."""
        if self._engagements is None:
            msg = "reports on an engagement are not available on this deployment"
            raise UnsupportedReportSubjectError(msg)
        view = await self._engagements.get(engagement_id)  # 404 before anything else is read
        engagement = view.state.engagement
        scope = await self._package_scope(engagement.scope_package_id, diagrams=diagrams)
        return replace(
            scope,
            kind="engagement",
            name=engagement.name,
            description=engagement.description,
            engagement=view.board,
        )

    def _governors(self) -> tuple[ComplianceService, ChangeRequestService, AnalysisService]:
        if self._compliance is None or self._change_requests is None or self._analysis is None:
            msg = "the governance of an engagement is not served by this deployment"
            raise UnsupportedReportSubjectError(msg)
        return self._compliance, self._change_requests, self._analysis

    async def _governance_of(
        self,
        scope: ReportScope,
        board: Board,
        governors: tuple[ComplianceService, ChangeRequestService, AnalysisService],
        started: float,
    ) -> ReportScope:
        """The engagement's registers and the quality of its scope, through their services.

        Each register is read whole, up to `MAX_GOVERNANCE_PAGE`: past it the report is
        refused, never cut — an assessment that leaves out reviews reads as a clean one.
        """
        compliance, change_requests, analysis = governors
        engagement = board.state.engagement
        page = MAX_GOVERNANCE_PAGE

        def whole(total: int, what: str) -> None:
            self._within_time(started)
            if total > page:
                msg = (
                    f"a report lists at most {page} {what} and this engagement has {total}; "
                    "read them in the governance section"
                )
                raise ReportTooLargeError(msg)

        summaries, total = await compliance.list_reviews(engagement_id=engagement.id, limit=page)
        whole(total, "compliance reviews")
        reviews = []
        for summary in summaries:
            # A review deleted while the report was being built is left out, like a plateau.
            with contextlib.suppress(ReviewNotFoundError):
                view = await compliance.get_review(summary.id)
                reviews.append(ScopedReview(view.review, view.result))
            self._within_time(started)
        # Every dispensation the printed outcomes count, not only those asked in the engagement:
        # one naming a review carries no engagement, and an element review counts all of its
        # subject's (`DispensationCover`).
        cover = DispensationCover(
            engagement.id,
            review_ids=frozenset(r.review.id for r in reviews),
            subject_ids=frozenset(
                r.review.subject_element_id
                for r in reviews
                if r.review.subject_element_id is not None
            ),
        )
        dispensations, total = await compliance.list_dispensations(cover=cover, limit=page)
        whole(total, "dispensations")
        contracts, total = await compliance.list_contracts(engagement_id=engagement.id, limit=page)
        whole(total, "contracts")
        requests, total = await change_requests.list_requests(
            engagement_id=engagement.id, limit=page
        )
        whole(total, "change requests")
        try:
            quality = await analysis.check(package_id=engagement.scope_package_id, limit=1)
        except (ScopeTooLargeError, InvalidAnalysisError) as refused:
            msg = (
                "this template prints the quality findings of the engagement's package, and the "
                f"analyses refused to check it ({refused}); choose a template without them"
            )
            raise ReportTooLargeError(msg) from None
        self._within_time(started)
        return replace(
            scope,
            governance=ScopedGovernance(
                today=self._now().date(),
                reviews=tuple(reviews),
                dispensations=tuple(d.dispensation for d in dispensations),
                contracts=contracts,
                change_requests=tuple(r.request for r in requests),
                quality=quality.report.counts,
                quality_partial=quality.report.partial,
            ),
        )

    async def _documents_of(self, scope: ReportScope) -> tuple[ScopedDocument, ...]:
        if self._documents is None:
            return ()
        # ponytail: one listing per element (at most MAX_REPORT_ELEMENTS); a
        # batched query is the upgrade if a measured report ever needs it.
        found: list[tuple[str, UUID]] = []
        total = 0
        for element in scope.elements:
            try:
                summaries = await self._documents.list_for_element(element.id)
            except ElementNotFoundError:
                continue  # deleted while the report was being built
            for summary in summaries:
                total += summary.byte_size
                if total > MAX_REPORT_DOCUMENT_BYTES:
                    msg = (
                        "the attached documents total more than 2 MiB, the most a report "
                        "carries; report on fewer elements"
                    )
                    raise ReportTooLargeError(msg)
                found.append((element.name, summary.id))
        documents = []
        for element_name, document_id in found:
            try:
                document = await self._documents.get(document_id)
            except DocumentNotFoundError:
                continue  # deleted while the report was being built
            documents.append(ScopedDocument(element_name, document.filename, document.content))
        return tuple(documents)

    def _within_time(self, started: float) -> None:
        if self._monotonic() - started > self._timeout:
            raise self._too_slow()

    def _too_slow(self) -> ReportTooLargeError:
        msg = (
            f"a report is built in at most {self._timeout:g} seconds; narrow the scope "
            "or ask for the html format"
        )
        return ReportTooLargeError(msg)

    async def _render(
        self,
        lease: Lease | None,
        started: float,
        renderer: Renderer,
        template: ReportTemplate,
        scope: ReportScope,
        documents: Sequence[ScopedDocument],
        now: datetime,
    ) -> bytes:
        remaining = self._timeout - (self._monotonic() - started)
        if remaining <= 0:
            raise self._too_slow()
        # `wait_for` stops *waiting*; the thread already inside the serialiser runs on until it
        # returns, and `off_the_loop` keeps this caller's place until then (Lease.hold), so a
        # client that retries cannot pile up threads past the ceilings.
        try:
            return await asyncio.wait_for(
                off_the_loop(lease, _assemble, renderer, template, scope, documents, now),
                remaining,
            )
        except TimeoutError:
            raise self._too_slow() from None

    @staticmethod
    def _log(request: ReportRequest, rendered: RenderedReport, *, deposited: bool) -> None:
        # Ids and counts only: the name of the subject is a person's text, not a log field.
        logger.info(
            "report generated",
            extra={
                "action": "report_generated",
                "template": request.template_id,
                "subject": f"{request.subject.kind}:{request.subject.id}",
                "report_format": request.format,
                "bytes": len(rendered.content),
                "duration_ms": rendered.duration_ms,
                "deposited": deposited,
            },
        )
