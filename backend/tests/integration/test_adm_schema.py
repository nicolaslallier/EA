"""Migration 0024 against a real PostgreSQL: the tables of the ADM engagements (docs/adr/0083).

What the database itself holds: one run of a phase in progress at a time, a deliverable that is
an element or a waiver and never both, a package that cannot go while it is a scope, and a chain
that goes up over data already there and comes back down.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.integration.test_package_freeze_triggers import a_package, an_element, insert

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio]

AT = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


async def an_engagement(connection: AsyncConnection, scope: UUID, **values: Any) -> UUID:
    engagement_id = uuid4()
    await insert(
        connection,
        "adm_engagements",
        **{
            "id": engagement_id,
            "name": f"Engagement {engagement_id}",
            "status": "active",
            "scope_package_id": scope,
            "created_at": AT,
            "updated_at": AT,
            "created_by_sub": "editor-1",
            **values,
        },
    )
    return engagement_id


async def a_run(
    connection: AsyncConnection, engagement: UUID, iteration: int, **values: Any
) -> None:
    await insert(
        connection,
        "adm_phase_runs",
        **{
            "id": uuid4(),
            "engagement_id": engagement,
            "phase": "b",
            "iteration": iteration,
            "state": "in_progress",
            "started_at": AT,
            "by_sub": "editor-1",
            **values,
        },
    )


async def test_the_chain_goes_up_over_existing_data_and_back_down(
    postgres_engine: AsyncEngine, alembic_config: Config
) -> None:
    await asyncio.to_thread(command.upgrade, alembic_config, "0023")
    try:
        async with postgres_engine.begin() as connection:
            package = await a_package(connection, "Existant", None)
            await an_element(connection, "db-01", package)

        await asyncio.to_thread(command.upgrade, alembic_config, "0024")
        async with postgres_engine.begin() as connection:
            engagement = await an_engagement(connection, package)
            await a_run(connection, engagement, 1)

        await asyncio.to_thread(command.downgrade, alembic_config, "0023")
        async with postgres_engine.connect() as connection:
            left = (
                await connection.execute(
                    text(
                        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename LIKE 'adm_%'"
                    )
                )
            ).scalar_one()
            kept = (await connection.execute(text("SELECT count(*) FROM elements"))).scalar_one()
        assert (left, kept) == (0, 1)
    finally:
        await asyncio.to_thread(command.downgrade, alembic_config, "base")


async def test_only_one_run_of_a_phase_is_in_progress(engine_at_head: AsyncEngine) -> None:
    async with engine_at_head.begin() as connection:
        engagement = await an_engagement(connection, await a_package(connection, "P", None))
        await a_run(connection, engagement, 1)

    with pytest.raises(IntegrityError, match="uq_adm_phase_runs_one_in_progress"):
        async with engine_at_head.begin() as connection:
            await a_run(connection, engagement, 2)

    async with engine_at_head.begin() as connection:  # a finished one beside it is fine
        await a_run(connection, engagement, 2, state="completed", ended_at=AT)


async def test_a_deliverable_is_an_element_or_a_waiver_never_both(
    engine_at_head: AsyncEngine,
) -> None:
    async with engine_at_head.begin() as connection:
        package = await a_package(connection, "P", None)
        engagement = await an_engagement(connection, package)
        element = await an_element(connection, "Vision", package)

    def deliverable(**values: Any) -> dict[str, Any]:
        return {
            "id": uuid4(),
            "engagement_id": engagement,
            "kind": "architecture_vision",
            "created_at": AT,
            "by_sub": "editor-1",
            **values,
        }

    for wrong in ({}, {"element_id": element, "waived_reason": "les deux"}):
        with pytest.raises(IntegrityError, match="ck_adm_deliverables_one_of"):
            async with engine_at_head.begin() as connection:
                await insert(connection, "adm_deliverables", **deliverable(**wrong))
    async with engine_at_head.begin() as connection:
        await insert(connection, "adm_deliverables", **deliverable(element_id=element))
        await insert(connection, "adm_deliverables", **deliverable(waived_reason="hors périmètre"))
    with pytest.raises(IntegrityError, match="uq_adm_deliverables_one_waiver"):
        async with engine_at_head.begin() as connection:
            await insert(connection, "adm_deliverables", **deliverable(waived_reason="encore"))


async def test_a_package_in_scope_is_not_deleted(engine_at_head: AsyncEngine) -> None:
    async with engine_at_head.begin() as connection:
        package = await a_package(connection, "Périmètre", None)
        await an_engagement(connection, package)

    with pytest.raises(IntegrityError, match="fk_adm_engagements_scope_package_id_packages"):
        async with engine_at_head.begin() as connection:
            await connection.execute(text("DELETE FROM packages WHERE id = :id"), {"id": package})


async def test_deleting_an_element_takes_its_attachments_and_clears_the_work_package(
    engine_at_head: AsyncEngine,
) -> None:
    async with engine_at_head.begin() as connection:
        package = await a_package(connection, "P", None)
        element = await an_element(connection, "Contrat", package)
        engagement = await an_engagement(connection, package, work_package_id=element)
        await insert(
            connection,
            "adm_deliverables",
            id=uuid4(),
            engagement_id=engagement,
            kind="architecture_contract",
            element_id=element,
            created_at=AT,
            by_sub="e",
        )
        await insert(
            connection,
            "adm_engagement_elements",
            engagement_id=engagement,
            element_id=element,
            role="stakeholder",
        )

    async with engine_at_head.begin() as connection:
        await connection.execute(text("DELETE FROM elements WHERE id = :id"), {"id": element})

    async with engine_at_head.connect() as connection:
        counts = [
            (await connection.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # nosec B608
            for table in ("adm_deliverables", "adm_engagement_elements")
        ]
        work_package = (
            await connection.execute(
                text("SELECT work_package_id FROM adm_engagements WHERE id = :id"),
                {"id": engagement},
            )
        ).scalar_one()
    assert (counts, work_package) == ([0, 0], None)


async def test_a_status_the_code_does_not_know_is_refused(engine_at_head: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="ck_adm_engagements_status_known"):
        async with engine_at_head.begin() as connection:
            await an_engagement(connection, await a_package(connection, "P", None), status="paused")
