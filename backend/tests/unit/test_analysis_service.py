"""What the analysis service does with a graph: the matrix first, the rest in later lots."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import ClassVar
from uuid import UUID, uuid4

import pytest

from ea.domain.analytics import Dimension, Metric
from ea.domain.archimate import ElementType as E
from ea.domain.archimate import RelationshipType as R
from ea.domain.archimate import ViewpointId
from ea.domain.compliance import DispensationFact, DispensationState
from ea.domain.errors import (
    AnalysisBusyError,
    ElementNotFoundError,
    InvalidAnalysisError,
    MatrixAxisTooLargeError,
    NotAuthenticatedError,
    ScopeTooLargeError,
)
from ea.domain.matrix import MAX_MATRIX_AXIS, AxisSelection
from ea.domain.portfolio import Quadrant
from ea.domain.quality import (
    QualityParams,
    QualityReport,
    RuleCode,
    Severity,
    ViewpointPlacement,
)
from ea.services.analysis import AnalysisService, analysis_admission
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from tests.conftest import FIXED_NOW, InMemoryRepository, a_reader


async def two_linked(service: ArchitectureService):  # type: ignore[no-untyped-def]
    api = await service.create_element(element_type=E.APPLICATION_SERVICE, name="Invoice API")
    process = await service.create_element(element_type=E.BUSINESS_PROCESS, name="Order to cash")
    link = await service.connect(
        relationship_type=R.SERVING, source_id=api.id, target_id=process.id
    )
    return api, process, link


@pytest.mark.asyncio
class TestTheMatrix:
    async def test_named_elements_make_a_grid_with_their_link(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        api, process, link = await two_linked(service)

        matrix = await analysis.matrix(
            AxisSelection(element_ids=(api.id,)), AxisSelection(element_ids=(process.id,))
        )

        assert [c.links for c in matrix.cells] == [(link,)]

    async def test_an_empty_catalogue_gives_an_empty_grid(self, analysis: AnalysisService) -> None:
        matrix = await analysis.matrix(AxisSelection(), AxisSelection())

        assert (matrix.rows.elements, matrix.cols.elements, matrix.cells) == ((), (), ())
        assert not matrix.rows.truncated

    async def test_no_criteria_means_the_whole_catalogue(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await two_linked(service)

        matrix = await analysis.matrix(AxisSelection(), AxisSelection())

        assert len(matrix.rows.elements) == len(matrix.cols.elements) == 2
        assert len(matrix.cells) == 1

    async def test_an_unknown_id_is_named_not_ignored(self, analysis: AnalysisService) -> None:
        missing = uuid4()

        with pytest.raises(ElementNotFoundError, match=str(missing)):
            await analysis.matrix(AxisSelection(element_ids=(missing,)), AxisSelection())

    async def test_named_elements_over_the_ceiling_are_refused(
        self, analysis: AnalysisService
    ) -> None:
        too_many = tuple(uuid4() for _ in range(MAX_MATRIX_AXIS + 1))

        with pytest.raises(MatrixAxisTooLargeError):
            await analysis.matrix(AxisSelection(element_ids=too_many), AxisSelection())

    async def test_a_catalogue_axis_over_the_ceiling_is_cut_and_counted(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        for index in range(MAX_MATRIX_AXIS + 3):
            await service.create_element(element_type=E.NODE, name=f"node-{index:03}")

        matrix = await analysis.matrix(AxisSelection(), AxisSelection())

        assert len(matrix.rows.elements) == MAX_MATRIX_AXIS
        assert matrix.rows.total == MAX_MATRIX_AXIS + 3
        assert matrix.rows.truncated

    async def test_a_reader_may_read_the_grid(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await two_linked(service)

        with acting_as(a_reader()):
            matrix = await analysis.matrix(AxisSelection(), AxisSelection())

        assert len(matrix.cells) == 1

    async def test_nobody_reads_nothing(
        self, analysis: AnalysisService, nobody_calling: None
    ) -> None:
        with pytest.raises(NotAuthenticatedError):
            await analysis.matrix(AxisSelection(), AxisSelection())


@pytest.mark.asyncio
class TestOneCell:
    async def test_it_lists_the_links_and_what_may_still_be_added(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        api, process, link = await two_linked(service)

        cell = await analysis.cell(api.id, process.id)

        assert cell.links == (link,)
        assert R.SERVING in cell.allowed

    async def test_a_pair_without_links_still_says_what_is_permitted(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        data = await service.create_element(element_type=E.DATA_OBJECT, name="Invoice")
        process = await service.create_element(element_type=E.BUSINESS_PROCESS, name="Order")

        cell = await analysis.cell(data.id, process.id)

        assert cell.links == ()
        assert R.SERVING not in cell.allowed
        assert R.ASSOCIATION in cell.allowed

    async def test_the_diagonal_never_offers_a_containment_of_itself(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        component = await service.create_element(element_type=E.APPLICATION_COMPONENT, name="A")

        cell = await analysis.cell(component.id, component.id)

        assert R.COMPOSITION not in cell.allowed
        assert R.ASSOCIATION in cell.allowed

    async def test_an_unknown_end_is_a_not_found(self, analysis: AnalysisService) -> None:
        with pytest.raises(ElementNotFoundError):
            await analysis.cell(uuid4(), uuid4())


@pytest.mark.asyncio
class TestTheQualityRun:
    async def test_a_lone_bare_element_is_an_orphan_without_description(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await service.create_element(element_type=E.NODE, name="Loner")

        page = await analysis.check()

        assert {f.rule for f in page.findings} == {RuleCode.ORPHAN, RuleCode.NO_DESCRIPTION}
        assert {c.rule: c.count for c in page.report.counts}[RuleCode.ORPHAN] == 1

    async def test_an_empty_model_is_clean(self, analysis: AnalysisService) -> None:
        page = await analysis.check()

        assert page.findings == ()
        assert all(count.count == 0 for count in page.report.counts)

    async def test_links_count_against_the_orphan_rule(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await two_linked(service)

        page = await analysis.check(code=RuleCode.ORPHAN)

        assert page.findings == ()

    async def test_filters_and_paging_are_applied(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        for index in range(3):
            await service.create_element(element_type=E.NODE, name=f"n{index}")

        page = await analysis.check(severity=Severity.INFO, limit=2)

        assert len(page.findings) == 2
        assert page.next_cursor == 2

    async def test_a_scope_over_the_ceiling_is_refused_not_truncated(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        small = AnalysisService(service, repository, params=QualityParams(max_elements=2))
        for index in range(3):
            await service.create_element(element_type=E.NODE, name=f"n{index}")

        with pytest.raises(ScopeTooLargeError, match="2"):
            await small.check()

    async def test_a_reader_may_run_it(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await service.create_element(element_type=E.NODE, name="Loner")

        with acting_as(a_reader()):
            page = await analysis.check()

        assert page.findings

    async def test_nobody_runs_nothing(
        self, analysis: AnalysisService, nobody_calling: None
    ) -> None:
        with pytest.raises(NotAuthenticatedError):
            await analysis.check()

    async def test_a_run_leaves_a_trace_with_its_duration(
        self, analysis: AnalysisService, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level("INFO", logger="ea.services.analysis"):
            await analysis.check()

        record = next(r for r in caplog.records if getattr(r, "action", "") == "quality_run")
        assert record.findings == 0  # type: ignore[attr-defined]
        assert record.duration_ms >= 0  # type: ignore[attr-defined]


@pytest.mark.asyncio
class TestTheAdmission:
    """A run reads the whole model, so only so many may be in flight at once."""

    async def test_a_run_beyond_the_ceiling_is_refused_not_queued(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        busy = analysis_admission(limit=1)
        guarded = AnalysisService(service, repository, admission=busy)

        async with busy.lease("somebody else"):
            with pytest.raises(AnalysisBusyError):
                await guarded.check()

    async def test_the_place_is_given_back_when_the_run_ends(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        busy = analysis_admission(limit=1)
        guarded = AnalysisService(service, repository, admission=busy)

        await guarded.check()
        await guarded.check()

        assert busy.in_flight == 0


@pytest.mark.asyncio
class TestTheRunStaysOffTheEventLoop:
    """A rule run is CPU-bound: it runs in a thread, and its place outlives its deadline."""

    async def test_the_rules_run_in_a_worker_thread(
        self,
        analysis: AnalysisService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import threading

        from ea.domain import quality as rules

        seen: list[str] = []
        real = rules.run_checks

        def spy(*args: object, **kwargs: object) -> object:
            seen.append(threading.current_thread().name)
            return real(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr("ea.services.analysis.run_checks", spy)
        await service.create_element(element_type=E.NODE, name="n")

        await analysis.check()

        assert seen and seen[0] != threading.main_thread().name

    async def test_an_expired_lease_whose_run_is_still_going_keeps_its_place(
        self,
        service: ArchitectureService,
        repository: InMemoryRepository,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import asyncio
        import threading

        now = [0.0]
        busy = analysis_admission(limit=1, clock=lambda: now[0])
        guarded = AnalysisService(service, repository, admission=busy)
        started, release = threading.Event(), threading.Event()

        def slow(*args: object, **kwargs: object) -> object:
            started.set()
            release.wait(5)
            return QualityReport(findings=())

        monkeypatch.setattr("ea.services.analysis.run_checks", slow)
        run = asyncio.create_task(guarded.check())
        while not started.is_set():
            await asyncio.sleep(0.01)

        now[0] = 10_000.0  # far past the lease deadline, the thread still computing
        with pytest.raises(AnalysisBusyError):
            await guarded.check()

        release.set()
        await run
        assert busy.in_flight == 0


@pytest.mark.asyncio
class TestTheAggregates:
    async def a_model(self, service: ArchitectureService) -> None:
        await service.create_element(
            element_type=E.APPLICATION_COMPONENT,
            name="Billing",
            properties={"cost": "1 200,50", "lifecycle": "en production"},
        )
        await service.create_element(
            element_type=E.APPLICATION_COMPONENT,
            name="CRM",
            properties={"cost": "300", "lifecycle": "retiré"},
        )
        await service.create_element(
            element_type=E.BUSINESS_PROCESS, name="Order", properties={"cost": "1 200 €"}
        )

    async def test_counting_by_layer(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await self.a_model(service)

        result = await analysis.aggregate(Dimension.parse("layer"), Metric.COUNT)

        assert {b.keys: b.count for b in result.buckets} == {("application",): 2, ("business",): 1}

    async def test_summing_a_property_reports_what_it_could_not_read(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await self.a_model(service)

        result = await analysis.aggregate(Dimension.parse("layer"), Metric.SUM, "cost")

        assert {b.keys: b.value for b in result.buckets} == {
            ("application",): 1500.5,
            ("business",): None,
        }
        assert result.unreadable == 1

    async def test_a_heat_map_crosses_two_dimensions(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await self.a_model(service)

        result = await analysis.heatmap(
            Dimension.parse("layer"), Dimension.parse("property:lifecycle"), Metric.COUNT
        )

        assert {b.keys: b.count for b in result.buckets} == {
            ("application", "en production"): 1,
            ("application", "retiré"): 1,
            ("business", "__unset__"): 1,
        }

    async def test_a_sum_without_a_property_is_a_refused_question(
        self, analysis: AnalysisService
    ) -> None:
        with pytest.raises(InvalidAnalysisError, match="sum"):
            await analysis.aggregate(Dimension.parse("layer"), Metric.SUM)

    async def test_a_reader_may_ask(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await self.a_model(service)

        with acting_as(a_reader()):
            result = await analysis.aggregate(Dimension.parse("layer"), Metric.COUNT)

        assert result.total == 3

    async def test_an_empty_catalogue_is_an_empty_answer(self, analysis: AnalysisService) -> None:
        result = await analysis.aggregate(Dimension.parse("layer"), Metric.COUNT)

        assert (result.buckets, result.total) == ((), 0)

    async def test_nobody_asks_nothing(
        self, analysis: AnalysisService, nobody_calling: None
    ) -> None:
        with pytest.raises(NotAuthenticatedError):
            await analysis.aggregate(Dimension.parse("layer"), Metric.COUNT)


@pytest.mark.asyncio
class TestTheAggregatesAreAdmitted:
    async def test_an_aggregate_beyond_the_ceiling_is_refused(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        busy = analysis_admission(limit=1)
        guarded = AnalysisService(service, repository, admission=busy)

        async with busy.lease("somebody else"):
            with pytest.raises(AnalysisBusyError):
                await guarded.aggregate(Dimension.parse("layer"), Metric.COUNT)
            with pytest.raises(AnalysisBusyError):
                await guarded.heatmap(
                    Dimension.parse("layer"), Dimension.parse("element_type"), Metric.COUNT
                )


@pytest.mark.asyncio
class TestScopedByPackageOrQuery:
    async def test_a_package_axis_is_the_ids_the_resolver_names(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        inside = await service.create_element(element_type=E.NODE, name="inside")
        await service.create_element(element_type=E.NODE, name="outside")
        package = uuid4()

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return (inside.id,) if package_id == package else ()

        scoped = AnalysisService(service, repository, scope_ids=resolver)

        matrix = await scoped.matrix(AxisSelection(package_id=package), AxisSelection())

        assert [e.name for e in matrix.rows.elements] == ["inside"]
        assert len(matrix.cols.elements) == 2

    async def test_a_scope_over_the_ceiling_is_cut_not_refused(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        ids = [
            (await service.create_element(element_type=E.NODE, name=f"n{i:03}")).id
            for i in range(MAX_MATRIX_AXIS + 2)
        ]

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return tuple(ids)

        matrix = await AnalysisService(service, repository, scope_ids=resolver).matrix(
            AxisSelection(query_id=uuid4()), AxisSelection()
        )

        assert matrix.rows.truncated and matrix.rows.total == MAX_MATRIX_AXIS + 2

    async def test_the_quality_run_and_the_aggregate_are_narrowed_to_the_scope(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        inside = await service.create_element(element_type=E.NODE, name="inside")
        await service.create_element(element_type=E.NODE, name="outside")

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return (inside.id,)

        scoped = AnalysisService(service, repository, scope_ids=resolver)

        page = await scoped.check(code=RuleCode.ORPHAN, package_id=uuid4())
        counted = await scoped.aggregate(Dimension.parse("layer"), Metric.COUNT, query_id=uuid4())

        assert [f.element_id for f in page.findings] == [inside.id]
        assert counted.total == 1

    async def test_a_scope_asked_without_a_resolver_is_a_refused_question(
        self, analysis: AnalysisService
    ) -> None:
        with pytest.raises(InvalidAnalysisError):
            await analysis.check(package_id=uuid4())

    async def test_both_a_package_and_a_query_is_a_refused_question(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return ()

        scoped = AnalysisService(service, repository, scope_ids=resolver)

        with pytest.raises(InvalidAnalysisError):
            await scoped.check(package_id=uuid4(), query_id=uuid4())


class CountingRepository(InMemoryRepository):
    """Remembers how much each read was allowed to bring back: the bound must be in the read."""

    def __init__(self) -> None:
        super().__init__()
        self.element_limits: list[int | None] = []
        self.link_limits: list[int | None] = []
        self.placement_limits: list[int | None] = []

    async def elements_by_ids(self, element_ids, *, limit=None):  # type: ignore[no-untyped-def]
        self.element_limits.append(limit)
        return await super().elements_by_ids(element_ids, limit=limit)

    async def links_touching(self, element_ids, *, limit=None):  # type: ignore[no-untyped-def]
        self.link_limits.append(limit)
        return await super().links_touching(element_ids, limit=limit)

    async def boxes_under_viewpoint(self, element_ids, *, limit=None):  # type: ignore[no-untyped-def]
        self.placement_limits.append(limit)
        return await super().boxes_under_viewpoint(element_ids, limit=limit)


@pytest.mark.asyncio
class TestBoundsAreAppliedBeforeTheReadNotAfter:
    async def test_a_scoped_axis_loads_no_more_than_the_grid_shows(self) -> None:
        repository = CountingRepository()
        service = ArchitectureService(repository, clock=lambda: FIXED_NOW)
        ids = tuple(uuid4() for _ in range(MAX_MATRIX_AXIS * 10))

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return ids

        scoped = AnalysisService(service, repository, scope_ids=resolver)

        matrix = await scoped.matrix(AxisSelection(package_id=uuid4()), AxisSelection())

        assert repository.element_limits[0] == MAX_MATRIX_AXIS
        assert matrix.rows.total == len(ids)

    async def test_a_run_over_the_link_ceiling_is_refused_by_a_read_that_stops_one_past_it(
        self,
    ) -> None:
        repository = CountingRepository()
        service = ArchitectureService(repository, clock=lambda: FIXED_NOW)
        small = AnalysisService(service, repository, params=QualityParams(max_links=1))
        one = await service.create_element(element_type=E.NODE, name="a")
        two = await service.create_element(element_type=E.NODE, name="b")
        for kind in (R.ASSOCIATION, R.FLOW):
            await service.connect(relationship_type=kind, source_id=one.id, target_id=two.id)

        with pytest.raises(ScopeTooLargeError):
            await small.check()

        assert repository.link_limits == [2]

    async def test_a_catalogue_over_the_ceiling_is_asked_for_one_row_past_it(self) -> None:
        repository = CountingRepository()
        asked: list[int] = []
        real = repository.list_elements

        async def spy(criteria):  # type: ignore[no-untyped-def]
            asked.append(criteria.limit)
            return await real(criteria)

        repository.list_elements = spy  # type: ignore[method-assign]
        service = ArchitectureService(repository, clock=lambda: FIXED_NOW)
        small = AnalysisService(service, repository, params=QualityParams(max_elements=2))
        for index in range(4):
            await service.create_element(element_type=E.NODE, name=f"n{index}")

        with pytest.raises(ScopeTooLargeError):
            await small.check()

        assert asked == [3]


@pytest.mark.asyncio
class TestAScopePastTheCeilingIsRefusedEverywhere:
    """The resolver hands back one id past the ceiling; no path may treat that as the scope."""

    def over(self, service, repository):  # type: ignore[no-untyped-def]
        ids = tuple(uuid4() for _ in range(3))

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return ids

        return AnalysisService(
            service,
            repository,
            params=QualityParams(max_elements=2),
            scope_ids=resolver,
        )

    async def test_the_aggregate(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        with pytest.raises(ScopeTooLargeError):
            await self.over(service, repository).aggregate(
                Dimension.parse("layer"), Metric.COUNT, package_id=uuid4()
            )

    async def test_the_heat_map(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        with pytest.raises(ScopeTooLargeError):
            await self.over(service, repository).heatmap(
                Dimension.parse("layer"),
                Dimension.parse("element_type"),
                Metric.COUNT,
                query_id=uuid4(),
            )

    async def test_the_matrix(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        with pytest.raises(ScopeTooLargeError):
            await self.over(service, repository).matrix(
                AxisSelection(package_id=uuid4()), AxisSelection()
            )

    async def test_the_quality_run(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        with pytest.raises(ScopeTooLargeError):
            await self.over(service, repository).check(package_id=uuid4())


@pytest.mark.asyncio
class TestViewpointPlacements:
    """Boxes on diagrams declaring a viewpoint, read for the scope and bounded (docs/adr/0081)."""

    def _placed(self, element_id, viewpoint=ViewpointId.ORGANIZATION):  # type: ignore[no-untyped-def]
        return ViewpointPlacement(
            element_id=element_id,
            diagram_id=uuid4(),
            diagram_name="Organisation",
            viewpoint=viewpoint,
        )

    async def test_a_run_reports_a_box_outside_its_viewpoint(
        self,
        service: ArchitectureService,
        repository: InMemoryRepository,
        analysis: AnalysisService,
    ) -> None:
        node = await service.create_element(element_type=E.NODE, name="srv-01")
        repository.placements.append(self._placed(node.id))

        page = await analysis.check(code=RuleCode.OUTSIDE_VIEWPOINT)

        assert [f.element_id for f in page.findings] == [node.id]

    async def test_a_run_reads_the_boxes_of_the_scope_only(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        inside = await service.create_element(element_type=E.NODE, name="inside")
        outside = await service.create_element(element_type=E.NODE, name="outside")
        repository.placements += [self._placed(inside.id), self._placed(outside.id)]

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return (inside.id,)

        scoped = AnalysisService(service, repository, scope_ids=resolver)

        page = await scoped.check(code=RuleCode.OUTSIDE_VIEWPOINT, package_id=uuid4())

        assert [f.element_id for f in page.findings] == [inside.id]

    async def test_more_boxes_than_the_ceiling_is_scope_too_large(self) -> None:
        repository = CountingRepository()
        service = ArchitectureService(repository, clock=lambda: FIXED_NOW)
        small = AnalysisService(service, repository, params=QualityParams(max_placements=1))
        node = await service.create_element(element_type=E.NODE, name="a")
        repository.placements += [self._placed(node.id), self._placed(node.id)]

        with pytest.raises(ScopeTooLargeError):
            await small.check()

        assert repository.placement_limits == [2]


# --- The radar, the capability map, the TIME portfolio (docs/adr/0085) ----------------------


@pytest.mark.asyncio
class TestThePortfolioReadings:
    async def test_the_radar_reads_the_technology_standards(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await service.create_element(
            element_type=E.SYSTEM_SOFTWARE,
            name="PostgreSQL",
            properties={"standard_status": "standard"},
        )
        await service.create_element(element_type=E.NODE, name="srv-01")
        await service.create_element(
            element_type=E.APPLICATION_COMPONENT,
            name="CRM",
            properties={"standard_status": "standard"},
        )

        radar = await analysis.technology_radar()

        assert [b.name for b in radar.blips] == ["PostgreSQL"]
        assert (radar.total, radar.unclassified) == (2, 1)

    async def test_the_capability_map_follows_composition(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        parent = await service.create_element(element_type=E.CAPABILITY, name="Vendre")
        child = await service.create_element(
            element_type=E.CAPABILITY, name="Facturer", properties={"maturity_current": "2"}
        )
        await service.connect(
            relationship_type=R.COMPOSITION, source_id=parent.id, target_id=child.id
        )

        result = await analysis.capability_map()

        assert [(n.name, n.depth, n.current) for n in result.nodes] == [
            ("Vendre", 0, None),
            ("Facturer", 1, 2),
        ]

    async def test_the_portfolio_places_each_application(
        self, analysis: AnalysisService, service: ArchitectureService
    ) -> None:
        await service.create_element(
            element_type=E.APPLICATION_COMPONENT,
            name="CRM",
            properties={"business_fit": "4", "technical_fit": "2"},
        )

        result = await analysis.application_portfolio()

        assert [a.quadrant for a in result.applications] == [Quadrant.MIGRATE]

    async def test_the_radar_reads_one_past_its_ceiling_and_refuses_beyond(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("ea.services.analysis.MAX_RADAR_BLIPS", 2)
        repository = InMemoryRepository()
        asked: list[int] = []
        real = repository.list_elements

        async def spy(criteria):  # type: ignore[no-untyped-def]
            asked.append(criteria.limit)
            return await real(criteria)

        repository.list_elements = spy  # type: ignore[method-assign]
        service = ArchitectureService(repository, clock=lambda: FIXED_NOW)
        for index in range(3):
            await service.create_element(
                element_type=E.SYSTEM_SOFTWARE,
                name=f"s{index}",
                properties={"standard_status": "standard"},
            )

        with pytest.raises(ScopeTooLargeError):
            await AnalysisService(service, repository).technology_radar()

        assert asked == [QualityParams().max_elements + 1]

    async def test_only_a_readable_status_counts_against_the_radar_ceiling(
        self,
        analysis: AnalysisService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("ea.services.analysis.MAX_RADAR_BLIPS", 1)
        await service.create_element(
            element_type=E.SYSTEM_SOFTWARE, name="std", properties={"standard_status": "standard"}
        )
        await service.create_element(
            element_type=E.SYSTEM_SOFTWARE, name="blank", properties={"standard_status": "  "}
        )
        await service.create_element(
            element_type=E.SYSTEM_SOFTWARE, name="odd", properties={"standard_status": "peut-être"}
        )

        radar = await analysis.technology_radar()

        assert [b.name for b in radar.blips] == ["std"]
        assert [u.name for u in radar.unreadable] == ["odd"]

    async def test_the_carriers_read_are_bounded_by_the_analyses_ceiling(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        for name in ("a", "b", "c"):
            await service.create_element(
                element_type=E.SYSTEM_SOFTWARE, name=name, properties={"standard_status": "x"}
            )
        small = AnalysisService(service, repository, params=QualityParams(max_elements=2))

        with pytest.raises(ScopeTooLargeError):
            await small.technology_radar()

    async def test_the_capability_map_is_refused_over_its_ceiling_never_cut(
        self,
        analysis: AnalysisService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("ea.services.analysis.MAX_CAPABILITIES", 1)
        for name in ("a", "b"):
            await service.create_element(element_type=E.CAPABILITY, name=name)

        with pytest.raises(ScopeTooLargeError):
            await analysis.capability_map()

    async def test_the_capability_links_are_refused_over_their_ceiling(
        self,
        analysis: AnalysisService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("ea.services.analysis.MAX_CAPABILITY_LINKS", 1)
        a = await service.create_element(element_type=E.CAPABILITY, name="a")
        b = await service.create_element(element_type=E.CAPABILITY, name="b")
        c = await service.create_element(element_type=E.CAPABILITY, name="c")
        await service.connect(relationship_type=R.COMPOSITION, source_id=a.id, target_id=b.id)
        await service.connect(relationship_type=R.AGGREGATION, source_id=a.id, target_id=c.id)

        with pytest.raises(ScopeTooLargeError):
            await analysis.capability_map()

    async def test_a_link_that_makes_no_child_does_not_count_against_the_ceiling(
        self,
        analysis: AnalysisService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("ea.services.analysis.MAX_CAPABILITY_LINKS", 1)
        a = await service.create_element(element_type=E.CAPABILITY, name="a")
        b = await service.create_element(element_type=E.CAPABILITY, name="b")
        for kind in (R.COMPOSITION, R.ASSOCIATION, R.SERVING):
            await service.connect(relationship_type=kind, source_id=a.id, target_id=b.id)

        result = await analysis.capability_map()

        assert [(n.name, n.depth) for n in result.nodes] == [("a", 0), ("b", 1)]

    async def test_the_links_read_are_bounded_by_the_analyses_ceiling(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        a = await service.create_element(element_type=E.CAPABILITY, name="a")
        b = await service.create_element(element_type=E.CAPABILITY, name="b")
        for kind in (R.ASSOCIATION, R.SERVING):
            await service.connect(relationship_type=kind, source_id=a.id, target_id=b.id)
        small = AnalysisService(service, repository, params=QualityParams(max_links=1))

        with pytest.raises(ScopeTooLargeError):
            await small.capability_map()

    async def test_the_portfolio_is_refused_over_its_ceiling(
        self,
        analysis: AnalysisService,
        service: ArchitectureService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("ea.services.analysis.MAX_PORTFOLIO_APPLICATIONS", 1)
        for name in ("a", "b"):
            await service.create_element(element_type=E.APPLICATION_COMPONENT, name=name)

        with pytest.raises(ScopeTooLargeError):
            await analysis.application_portfolio()

    async def test_a_package_scope_narrows_each_of_the_three(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        inside = [
            await service.create_element(
                element_type=E.SYSTEM_SOFTWARE,
                name="in-std",
                properties={"standard_status": "standard"},
            ),
            await service.create_element(element_type=E.CAPABILITY, name="in-cap"),
            await service.create_element(element_type=E.APPLICATION_COMPONENT, name="in-app"),
        ]
        await service.create_element(
            element_type=E.SYSTEM_SOFTWARE,
            name="out-std",
            properties={"standard_status": "standard"},
        )
        await service.create_element(element_type=E.CAPABILITY, name="out-cap")
        await service.create_element(element_type=E.APPLICATION_COMPONENT, name="out-app")

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return tuple(e.id for e in inside)

        scoped = AnalysisService(service, repository, scope_ids=resolver)
        package = uuid4()

        radar = await scoped.technology_radar(package_id=package)
        capabilities = await scoped.capability_map(package_id=package)
        portfolio = await scoped.application_portfolio(query_id=uuid4())

        assert [b.name for b in radar.blips] == ["in-std"]
        assert radar.total == 1
        assert [n.name for n in capabilities.nodes] == ["in-cap"]
        assert [a.name for a in portfolio.applications] == ["in-app"]

    async def test_a_scoped_radar_over_its_ceiling_is_refused(
        self,
        service: ArchitectureService,
        repository: InMemoryRepository,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("ea.services.analysis.MAX_RADAR_BLIPS", 1)
        ids = [
            (
                await service.create_element(
                    element_type=E.SYSTEM_SOFTWARE,
                    name=f"s{i}",
                    properties={"standard_status": "standard"},
                )
            ).id
            for i in range(2)
        ]

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return tuple(ids)

        with pytest.raises(ScopeTooLargeError):
            await AnalysisService(service, repository, scope_ids=resolver).technology_radar(
                package_id=uuid4()
            )

    async def test_a_package_and_a_query_together_are_refused(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return ()

        scoped = AnalysisService(service, repository, scope_ids=resolver)
        both = {"package_id": uuid4(), "query_id": uuid4()}

        for read in (
            scoped.technology_radar,
            scoped.capability_map,
            scoped.application_portfolio,
        ):
            with pytest.raises(InvalidAnalysisError):
                await read(**both)

    async def test_each_of_the_three_takes_a_place(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        busy = analysis_admission(limit=1)
        guarded = AnalysisService(service, repository, admission=busy)

        async with busy.lease("somebody else"):
            for read in (
                guarded.technology_radar,
                guarded.capability_map,
                guarded.application_portfolio,
            ):
                with pytest.raises(AnalysisBusyError):
                    await read()
        await guarded.technology_radar()
        assert busy.in_flight == 0

    async def test_each_of_the_three_runs_off_the_loop(
        self, analysis: AnalysisService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import threading

        from ea.domain import portfolio

        seen: list[str] = []
        for name in ("build_radar", "build_capability_map", "build_portfolio"):
            real = getattr(portfolio, name)

            def spy(*args: object, _real=real, **kwargs: object) -> object:  # type: ignore[no-untyped-def]
                seen.append(threading.current_thread().name)
                return _real(*args, **kwargs)

            monkeypatch.setattr(f"ea.services.analysis.{name}", spy)

        await analysis.technology_radar()
        await analysis.capability_map()
        await analysis.application_portfolio()

        assert len(seen) == 3
        assert threading.main_thread().name not in seen

    async def test_a_reader_may_read_them(self, analysis: AnalysisService) -> None:
        with acting_as(a_reader()):
            assert (await analysis.technology_radar()).blips == ()
            assert (await analysis.capability_map()).nodes == ()
            assert (await analysis.application_portfolio()).applications == ()

    async def test_nobody_calling_is_refused(
        self, analysis: AnalysisService, nobody_calling: None
    ) -> None:
        for read in (
            analysis.technology_radar,
            analysis.capability_map,
            analysis.application_portfolio,
        ):
            with pytest.raises(NotAuthenticatedError):
                await read()


@pytest.mark.asyncio
class TestTheExpiredDispensations:
    """The register is injected, and so is the day (docs/adr/0086, E13 and E14)."""

    TODAY: ClassVar = FIXED_NOW.date()

    def fact(self, subject: UUID, expires_on: date) -> DispensationFact:
        return DispensationFact(
            id=uuid4(),
            subject_element_id=subject,
            criterion_element_id=uuid4(),
            criterion_name="Principe",
            state=DispensationState.GRANTED,
            expires_on=expires_on,
        )

    async def test_the_day_comes_from_the_injected_clock(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        crm = await service.create_element(element_type=E.NODE, name="CRM")
        facts = [self.fact(crm.id, self.TODAY)]

        async def register(ids: Sequence[UUID], limit: int) -> Sequence[DispensationFact]:
            return [f for f in facts if f.subject_element_id in ids][:limit]

        def run_on(day: date) -> AnalysisService:
            return AnalysisService(service, repository, dispensations=register, today=lambda: day)

        today = await run_on(self.TODAY).check(code=RuleCode.DISPENSATION_EXPIRED)
        tomorrow = await run_on(self.TODAY + timedelta(days=1)).check(
            code=RuleCode.DISPENSATION_EXPIRED
        )

        assert today.findings == ()
        assert [f.element_id for f in tomorrow.findings] == [crm.id]

    async def test_the_run_reads_dispensations_one_past_the_ceiling_and_refuses(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        crm = await service.create_element(element_type=E.NODE, name="CRM")
        asked: list[int] = []

        async def register(ids: Sequence[UUID], limit: int) -> Sequence[DispensationFact]:
            asked.append(limit)
            return [self.fact(crm.id, self.TODAY) for _ in range(limit)]

        small = AnalysisService(
            service,
            repository,
            params=QualityParams(max_dispensations=2),
            dispensations=register,
        )

        with pytest.raises(ScopeTooLargeError, match="dispensations"):
            await small.check()
        assert asked == [3]

    async def test_a_scoped_run_reports_only_subjects_in_scope(
        self, service: ArchitectureService, repository: InMemoryRepository
    ) -> None:
        inside = await service.create_element(element_type=E.NODE, name="inside")
        outside = await service.create_element(element_type=E.NODE, name="outside")
        yesterday = self.TODAY - timedelta(days=1)
        facts = [self.fact(inside.id, yesterday), self.fact(outside.id, yesterday)]
        seen: list[set[UUID]] = []

        async def register(ids: Sequence[UUID], limit: int) -> Sequence[DispensationFact]:
            seen.append(set(ids))
            return [f for f in facts if f.subject_element_id in ids][:limit]

        async def resolver(package_id, query_id):  # type: ignore[no-untyped-def]
            return (inside.id,)

        scoped = AnalysisService(
            service,
            repository,
            scope_ids=resolver,
            dispensations=register,
            today=lambda: self.TODAY,
        )

        page = await scoped.check(code=RuleCode.DISPENSATION_EXPIRED, package_id=uuid4())

        assert [f.element_id for f in page.findings] == [inside.id]
        assert seen == [{inside.id}]
