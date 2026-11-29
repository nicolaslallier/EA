"""Migration 0025 against a real PostgreSQL: the tables of compliance governance
(docs/adr/0086, 0087).

What the database itself holds: one dispensation in force per subject and criterion, a review
that judges something, a change request classified once assessed — and a chain that goes up
over data already there and comes back down, leaving the model untouched.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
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


async def a_dispensation(
    connection: AsyncConnection, subject: UUID, criterion: UUID, **values: Any
) -> UUID:
    dispensation_id = uuid4()
    await insert(
        connection,
        "dispensations",
        **{
            "id": dispensation_id,
            "subject_element_id": subject,
            "subject_name": "db-01",
            "criterion_element_id": criterion,
            "criterion_name": "Principe",
            "justification": "j",
            "expires_on": date(2027, 1, 31),
            "state": "granted",
            "requested_by_sub": "editor-1",
            "created_at": AT,
            **values,
        },
    )
    return dispensation_id


async def a_review(connection: AsyncConnection, **values: Any) -> UUID:
    review_id = uuid4()
    await insert(
        connection,
        "compliance_reviews",
        **{
            "id": review_id,
            "title": "Revue",
            "state": "draft",
            "created_by_sub": "editor-1",
            "created_at": AT,
            "updated_at": AT,
            **values,
        },
    )
    return review_id


async def a_change_request(connection: AsyncConnection, **values: Any) -> UUID:
    request_id = uuid4()
    await insert(
        connection,
        "change_requests",
        **{
            "id": request_id,
            "title": "Changer",
            "state": "submitted",
            "requested_by_sub": "editor-1",
            "created_at": AT,
            "updated_at": AT,
            **values,
        },
    )
    return request_id


async def test_the_chain_goes_up_over_existing_data_and_back_down(
    postgres_engine: AsyncEngine, alembic_config: Config
) -> None:
    await asyncio.to_thread(command.upgrade, alembic_config, "0024")
    try:
        async with postgres_engine.begin() as connection:
            package = await a_package(connection, "Existant", None)
            subject = await an_element(connection, "db-01", package)
            criterion = await an_element(connection, "principe", package)

        await asyncio.to_thread(command.upgrade, alembic_config, "0025")
        async with postgres_engine.begin() as connection:
            await a_dispensation(connection, subject, criterion)
            review = await a_review(connection, subject_element_id=subject)
            await insert(
                connection,
                "compliance_assessments",
                id=uuid4(),
                review_id=review,
                criterion_element_id=criterion,
                criterion_name="principe",
                criterion_type="principle",
                level="non_conformant",
                position=0,
            )
            request = await a_change_request(connection)
            await insert(
                connection,
                "change_request_elements",
                change_request_id=request,
                element_id=subject,
            )

        await asyncio.to_thread(command.downgrade, alembic_config, "0024")
        async with postgres_engine.connect() as connection:
            left = (
                await connection.execute(
                    text(
                        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND "
                        "tablename IN ('compliance_reviews', 'compliance_assessments', "
                        "'dispensations', 'change_requests', 'change_request_elements')"
                    )
                )
            ).scalar_one()
            kept = (await connection.execute(text("SELECT count(*) FROM elements"))).scalar_one()
        assert (left, kept) == (0, 2)

        await asyncio.to_thread(command.upgrade, alembic_config, "0025")  # and up again
    finally:
        await asyncio.to_thread(command.downgrade, alembic_config, "base")


async def test_one_dispensation_is_in_force_per_pair(engine_at_head: AsyncEngine) -> None:
    async with engine_at_head.begin() as connection:
        subject = await an_element(connection, "db-01", None)
        criterion = await an_element(connection, "principe", None)
        await a_dispensation(connection, subject, criterion)

    with pytest.raises(IntegrityError, match="uq_dispensations_in_force"):
        async with engine_at_head.begin() as connection:
            await a_dispensation(connection, subject, criterion)

    async with engine_at_head.begin() as connection:  # a request beside it is fine
        await a_dispensation(connection, subject, criterion, state="requested")
        await a_dispensation(connection, subject, criterion, state="superseded")


async def test_a_review_judges_something(engine_at_head: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="has_subject"):
        async with engine_at_head.begin() as connection:
            await a_review(connection)


async def test_an_unknown_state_or_level_is_refused(engine_at_head: AsyncEngine) -> None:
    async with engine_at_head.begin() as connection:
        subject = await an_element(connection, "db-01", None)
    with pytest.raises(IntegrityError, match="state_known"):
        async with engine_at_head.begin() as connection:
            await a_review(connection, subject_element_id=subject, state="published")
    with pytest.raises(IntegrityError, match="level_known"):
        async with engine_at_head.begin() as connection:
            review = await a_review(connection, subject_element_id=subject)
            await insert(
                connection,
                "compliance_assessments",
                id=uuid4(),
                review_id=review,
                criterion_name="x",
                criterion_type="principle",
                level="mostly",
                position=0,
            )


async def test_a_change_request_is_classified_once_assessed(engine_at_head: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="classified_once_assessed"):
        async with engine_at_head.begin() as connection:
            await a_change_request(connection, state="assessed")
    async with engine_at_head.begin() as connection:
        await a_change_request(connection, state="assessed", classification="incremental")


async def test_deleting_an_element_keeps_the_register_and_its_names(
    engine_at_head: AsyncEngine,
) -> None:
    async with engine_at_head.begin() as connection:
        subject = await an_element(connection, "db-01", None)
        criterion = await an_element(connection, "principe", None)
        dispensation = await a_dispensation(connection, subject, criterion)
        request = await a_change_request(connection)
        await insert(
            connection, "change_request_elements", change_request_id=request, element_id=subject
        )

    async with engine_at_head.begin() as connection:
        await connection.execute(text("DELETE FROM elements WHERE id = :e"), {"e": subject})

    async with engine_at_head.connect() as connection:
        row = (
            await connection.execute(
                text("SELECT subject_element_id, subject_name FROM dispensations WHERE id = :d"),
                {"d": dispensation},
            )
        ).one()
        touched = (
            await connection.execute(text("SELECT count(*) FROM change_request_elements"))
        ).scalar_one()
    assert tuple(row) == (None, "db-01")
    assert touched == 0
