"""A diagram's viewpoint against a real PostgreSQL: the column, the freeze, the quality read.

Migration 0023 adds `diagrams.viewpoint` (docs/adr/0081). The freeze is the trigger of
0020, which already covers the whole row: nothing was added for it, and this proves it.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from ea.db.postgres import create_session_factory
from ea.domain.archimate import ViewpointId
from ea.domain.diagram_objects import DiagramScene
from ea.domain.diagrams import Diagram, DiagramNode
from ea.domain.errors import PackageFrozenError
from ea.domain.generated_views import Generation, QuerySource
from ea.repositories.architecture_store import PostgresArchitectureRepository
from ea.repositories.diagram_store import PostgresDiagramRepository
from tests.integration.conftest import ensure_elements
from tests.integration.test_package_freeze_triggers import a_package, insert, publish

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio]

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


@pytest.fixture
def diagrams(engine_at_head: AsyncEngine) -> PostgresDiagramRepository:
    return PostgresDiagramRepository(create_session_factory(engine_at_head))


@pytest.fixture
def graph(engine_at_head: AsyncEngine) -> PostgresArchitectureRepository:
    return PostgresArchitectureRepository(create_session_factory(engine_at_head))


async def test_a_viewpoint_survives_a_round_trip(diagrams: PostgresDiagramRepository) -> None:
    stored = await diagrams.add(
        Diagram.create(name="Org", now=NOW, viewpoint=ViewpointId.ORGANIZATION), audit=()
    )
    assert (await diagrams.get(stored.id)).viewpoint is ViewpointId.ORGANIZATION  # type: ignore[union-attr]

    await diagrams.save(stored.revise(now=NOW, viewpoint=ViewpointId.TECHNOLOGY), audit=())
    assert (await diagrams.get(stored.id)).viewpoint is ViewpointId.TECHNOLOGY  # type: ignore[union-attr]

    await diagrams.save(stored.revise(now=NOW, viewpoint=None), audit=())
    assert (await diagrams.get(stored.id)).viewpoint is None  # type: ignore[union-attr]


async def test_existing_diagrams_come_out_of_the_migration_without_viewpoint(
    postgres_engine: AsyncEngine, alembic_config: Config
) -> None:
    diagram_id = uuid4()
    await asyncio.to_thread(command.upgrade, alembic_config, "0022")
    try:
        async with postgres_engine.begin() as connection:
            await insert(
                connection, "diagrams", id=diagram_id, name="Ancien", created_at=NOW, updated_at=NOW
            )

        await asyncio.to_thread(command.upgrade, alembic_config, "0023")
        async with postgres_engine.connect() as connection:
            viewpoint = (
                await connection.execute(
                    text("SELECT viewpoint FROM diagrams WHERE id = :id"), {"id": diagram_id}
                )
            ).scalar_one()
        assert viewpoint is None

        await asyncio.to_thread(command.downgrade, alembic_config, "0022")
        async with postgres_engine.connect() as connection:
            kept = (await connection.execute(text("SELECT count(*) FROM diagrams"))).scalar_one()
            column = (
                await connection.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'diagrams' AND column_name = 'viewpoint'"
                    )
                )
            ).scalar_one()
        assert kept == 1 and column == 0
    finally:
        await asyncio.to_thread(command.downgrade, alembic_config, "base")


async def test_changing_the_viewpoint_under_a_published_package_is_package_frozen(
    diagrams: PostgresDiagramRepository, engine_at_head: AsyncEngine
) -> None:
    async with engine_at_head.begin() as connection:
        package = await a_package(connection, "Publié", None)
    stored = await diagrams.add(Diagram.create(name="Org", now=NOW, package_id=package), audit=())
    async with engine_at_head.begin() as connection:
        await publish(connection, package)

    with pytest.raises(PackageFrozenError):
        await diagrams.save(stored.revise(now=NOW, viewpoint=ViewpointId.ORGANIZATION), audit=())


async def test_the_raw_update_is_refused_by_the_trigger_too(engine_at_head: AsyncEngine) -> None:
    async with engine_at_head.begin() as connection:
        package = await a_package(connection, "Publié", None)
        diagram_id = uuid4()
        await insert(
            connection,
            "diagrams",
            id=diagram_id,
            name="Org",
            package_id=package,
            created_at=NOW,
            updated_at=NOW,
        )
        await publish(connection, package)

    with pytest.raises(DBAPIError, match=r"EA001|frozen|publi"):
        async with engine_at_head.begin() as connection:
            await connection.execute(
                text("UPDATE diagrams SET viewpoint = 'organization' WHERE id = :id"),
                {"id": diagram_id},
            )


async def test_boxes_under_viewpoint_reads_only_declared_non_live_diagrams(
    diagrams: PostgresDiagramRepository,
    graph: PostgresArchitectureRepository,
    engine_at_head: AsyncEngine,
) -> None:
    element, other = uuid4(), uuid4()
    await ensure_elements(engine_at_head, element, other)
    declared = await diagrams.add(
        Diagram.create(name="Org", now=NOW, viewpoint=ViewpointId.ORGANIZATION), audit=()
    )
    free = await diagrams.add(Diagram.create(name="Libre", now=NOW), audit=())
    for diagram in (declared, free):
        await diagrams.replace_layout(
            diagram.id,
            DiagramScene(nodes=(DiagramNode(element, 0, 0), DiagramNode(other, 9, 9))),
            revision=0,
            now=NOW,
            audit=(),
        )
    async with engine_at_head.begin() as connection:
        query_id = uuid4()
        await connection.execute(
            text(
                "INSERT INTO saved_queries (id, name, description, query, created_by,"
                " created_at, updated_at)"
                " VALUES (:id, 'q', '', CAST('{\"version\": 1}' AS jsonb), 't', :now, :now)"
            ),
            {"id": query_id, "now": NOW},
        )
    await diagrams.add(
        Diagram.create(
            name="Vivante",
            now=NOW,
            generation=Generation.LIVE,
            source=QuerySource(query_id),
            viewpoint=ViewpointId.ORGANIZATION,
        ),
        audit=(),
    )

    found = await graph.boxes_under_viewpoint([element])

    assert [(p.element_id, p.diagram_id, p.diagram_name, p.viewpoint) for p in found] == [
        (element, declared.id, "Org", ViewpointId.ORGANIZATION)
    ]


async def test_boxes_under_viewpoint_stops_at_its_limit(
    diagrams: PostgresDiagramRepository,
    graph: PostgresArchitectureRepository,
    engine_at_head: AsyncEngine,
) -> None:
    ids = [uuid4() for _ in range(3)]
    await ensure_elements(engine_at_head, *ids)
    declared = await diagrams.add(
        Diagram.create(name="Org", now=NOW, viewpoint=ViewpointId.ORGANIZATION), audit=()
    )
    await diagrams.replace_layout(
        declared.id,
        DiagramScene(nodes=tuple(DiagramNode(i, 0, 0) for i in ids)),
        revision=0,
        now=NOW,
        audit=(),
    )

    assert len(await graph.boxes_under_viewpoint(ids, limit=2)) == 2
    assert await graph.boxes_under_viewpoint([]) == ()
