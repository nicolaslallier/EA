"""The model analysis endpoints: the relationship matrix, the quality checks, the dashboards.

Everything here reads. `POST /matrix` is a POST only because two axes do not
fit a query string; creating or removing a link from a cell goes through
`POST /relationships` and `DELETE /relationships/{id}`, so no rule of the
metamodel is bypassed by a second write path (docs/adr/0056).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from ea.api.dependencies import Analysis
from ea.api.schemas import (
    AggregateRead,
    CapabilityMapRead,
    Cursor,
    DimensionParam,
    ErrorResponse,
    FindingsLimit,
    HeatmapRead,
    MatrixCellDetailRead,
    MatrixQuery,
    MatrixRead,
    PortfolioRead,
    PropertyKey,
    QualityReportRead,
    RadarRead,
)
from ea.domain.analytics import Dimension, Metric
from ea.domain.exchange import Severity
from ea.domain.quality import RuleCode

router = APIRouter(tags=["analysis"])

NOT_FOUND: dict[int | str, dict[str, type[ErrorResponse]]] = {
    status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}
}
REFUSED: dict[int | str, dict[str, type[ErrorResponse]]] = {
    status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
}


# --- The relationship matrix ----------------------------------------------


@router.post("/matrix", response_model=MatrixRead, responses=REFUSED)
async def read_matrix(payload: MatrixQuery, service: Analysis) -> MatrixRead:
    """The grid of two axes, with the links between them.

    Row = source, column = target: a link lives in exactly one cell. An axis
    given as criteria is cut at the first 50 by name and `truncated` says so;
    an axis given as more than 50 element ids is refused.
    """
    return MatrixRead.of(await service.matrix(payload.rows.selection(), payload.cols.selection()))


@router.get("/matrix/cell", response_model=MatrixCellDetailRead, responses=NOT_FOUND)
async def read_matrix_cell(
    service: Analysis,
    source: Annotated[UUID, Query(description="The element of the row.")],
    target: Annotated[UUID, Query(description="The element of the column.")],
) -> MatrixCellDetailRead:
    """One pair: the links that exist and the relationships still permitted."""
    return MatrixCellDetailRead.of(await service.cell(source, target))


FindingsQuery = Annotated[FindingsLimit, Query()]
CursorQuery = Annotated[Cursor, Query()]


# --- Quality checks -----------------------------------------------------------


@router.get(
    "/quality",
    response_model=QualityReportRead,
    responses={status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse}},
)
async def read_quality(
    service: Analysis,
    severity: Annotated[Severity | None, Query()] = None,
    code: Annotated[RuleCode | None, Query()] = None,
    limit: FindingsQuery = 100,
    cursor: CursorQuery = 0,
    package_id: Annotated[UUID | None, Query()] = None,
    query_id: Annotated[UUID | None, Query()] = None,
) -> QualityReportRead:
    """Run the quality rules over the catalogue and page through the findings.

    Computed on every call — nothing is stored. The counts describe the whole
    run; `severity` and `code` narrow the findings only.
    """
    return QualityReportRead.of(
        await service.check(
            severity=severity,
            code=code,
            limit=limit,
            cursor=cursor,
            package_id=package_id,
            query_id=query_id,
        )
    )


PropertyQuery = Annotated[PropertyKey | None, Query(alias="property")]
INVALID: dict[int | str, dict[str, type[ErrorResponse]]] = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse}
}


# --- Aggregates and heat maps ---------------------------------------------------


@router.get("/analytics/aggregate", response_model=AggregateRead, responses=INVALID)
async def read_aggregate(
    service: Analysis,
    by: Annotated[DimensionParam, Query()],
    metric: Annotated[Metric, Query()] = Metric.COUNT,
    property_key: PropertyQuery = None,
    package_id: Annotated[UUID | None, Query()] = None,
    query_id: Annotated[UUID | None, Query()] = None,
) -> AggregateRead:
    """Elements grouped by one dimension, each bucket with a count, a metric and a level.

    `sum`, `avg`, `min` and `max` read `property` as a number (`.` or `,`
    decimal, spaces as thousands separators); a value that does not read is
    counted in `unreadable`, never silently ignored. `level` (0 to 4) is the
    server's colour decision.
    """
    dimension = Dimension.parse(by)
    return AggregateRead.of(
        await service.aggregate(
            dimension, metric, property_key, package_id=package_id, query_id=query_id
        )
    )


@router.get("/analytics/heatmap", response_model=HeatmapRead, responses=INVALID)
async def read_heatmap(
    service: Analysis,
    rows: Annotated[DimensionParam, Query()],
    cols: Annotated[DimensionParam, Query()],
    metric: Annotated[Metric, Query()] = Metric.COUNT,
    property_key: PropertyQuery = None,
    package_id: Annotated[UUID | None, Query()] = None,
    query_id: Annotated[UUID | None, Query()] = None,
) -> HeatmapRead:
    """The same, grouped by two dimensions: a grid of cells with a level each."""
    result = await service.heatmap(
        Dimension.parse(rows),
        Dimension.parse(cols),
        metric,
        property_key,
        package_id=package_id,
        query_id=query_id,
    )
    return HeatmapRead.of(result)


# --- The radar, the capability map, the TIME portfolio (docs/adr/0085) -----------------------

PackageQuery = Annotated[UUID | None, Query(description="A package, sub-packages included.")]
SavedQueryQuery = Annotated[UUID | None, Query(description="A saved query; never with a package.")]


@router.get("/analytics/technology-radar", response_model=RadarRead, responses=INVALID)
async def read_technology_radar(
    service: Analysis, package_id: PackageQuery = None, query_id: SavedQueryQuery = None
) -> RadarRead:
    """The technology elements carrying `standard_status`, on rings of their status.

    The sector is the element type, or `standard_category` when written. An element with no
    status is counted in `unclassified`, one whose status does not read is named in
    `unreadable`. More than 300 standards is a 422: narrow to a package.
    """
    return RadarRead.of(await service.technology_radar(package_id=package_id, query_id=query_id))


@router.get("/analytics/capability-map", response_model=CapabilityMapRead, responses=INVALID)
async def read_capability_map(
    service: Analysis, package_id: PackageQuery = None, query_id: SavedQueryQuery = None
) -> CapabilityMapRead:
    """The capabilities as a tree (composition, aggregation), with their maturity 0..5.

    `gap` is `maturity_target - maturity_current`; each value carries a `level` 0..4 decided
    by the server. More than 500 capabilities is a 422.
    """
    return CapabilityMapRead.of(
        await service.capability_map(package_id=package_id, query_id=query_id)
    )


@router.get("/analytics/application-portfolio", response_model=PortfolioRead, responses=INVALID)
async def read_application_portfolio(
    service: Analysis, package_id: PackageQuery = None, query_id: SavedQueryQuery = None
) -> PortfolioRead:
    """The application components on the TIME grid of `business_fit` x `technical_fit` (1..5).

    The quadrant is computed (a fit of `threshold` or more is good); `time_decision`, when
    written, is the decision taken, and `diverges` says when it is not the quadrant. More than
    500 applications is a 422.
    """
    return PortfolioRead.of(
        await service.application_portfolio(package_id=package_id, query_id=query_id)
    )
