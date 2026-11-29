"""The governance stores' own translations, without a database (docs/adr/0086, 0087).

A row read back is the domain object that was written; a constraint the server names becomes
the refusal a caller can act on, and only a constraint the tables really declare is listed.
The SQL itself is proved in `tests/integration/test_compliance_store.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex, CreateTable

from ea.db.base import Base
from ea.db.models.governance import ChangeRequestRecord, ComplianceReviewRecord, DispensationRecord
from ea.domain.change_requests import ChangeClass, ChangeRequest, ChangeRequestState
from ea.domain.compliance import ComplianceReview, Dispensation, DispensationState, ReviewState
from ea.domain.errors import DomainError, GovernanceStaleError
from ea.repositories import change_request_store, compliance_store

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
TABLES = (
    "compliance_reviews",
    "compliance_assessments",
    "dispensations",
    "change_requests",
    "change_request_elements",
)


def refused_by(constraint: str) -> IntegrityError:
    driver = Exception("refused")
    driver.constraint_name = constraint  # type: ignore[attr-defined]
    adapter = Exception("refused")
    adapter.__cause__ = driver
    return IntegrityError("INSERT", {}, adapter)


def declared() -> str:
    """Every constraint and index the five tables declare, as PostgreSQL would be told."""
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    parts: list[str] = []
    for name in TABLES:
        table = Base.metadata.tables[name]
        parts.append(str(CreateTable(table).compile(dialect=dialect)))
        parts.extend(str(CreateIndex(index).compile(dialect=dialect)) for index in table.indexes)
    return "\n".join(parts)


REFUSALS: dict[str, Callable[[], DomainError]] = {
    **compliance_store._REFUSALS,
    **change_request_store._REFUSALS,
}


@pytest.mark.parametrize("constraint", sorted(REFUSALS))
def test_every_translated_constraint_is_one_the_tables_declare(constraint: str) -> None:
    assert constraint in declared()


class FlushingSession:
    def __init__(self, failure: Exception | None) -> None:
        self.failure = failure

    async def flush(self) -> None:
        if self.failure is not None:
            raise self.failure


STORES = [
    pytest.param(compliance_store._flushed, compliance_store._REFUSALS, id="compliance"),
    pytest.param(change_request_store._flushed, change_request_store._REFUSALS, id="change"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("flushed", "refusals"), STORES)
class TestTheFlush:
    async def test_a_known_constraint_becomes_its_refusal(
        self, flushed: Any, refusals: dict[str, Callable[[], DomainError]]
    ) -> None:
        for name, make in refusals.items():
            with pytest.raises(type(make())):
                await flushed(FlushingSession(refused_by(name)))

    async def test_an_unknown_constraint_is_left_alone(
        self, flushed: Any, refusals: object
    ) -> None:
        with pytest.raises(IntegrityError):
            await flushed(FlushingSession(refused_by("ck_somewhere_else")))

    async def test_a_clean_flush_says_nothing(self, flushed: Any, refusals: object) -> None:
        await flushed(FlushingSession(None))


def test_two_grants_racing_on_the_index_read_as_a_stale_register() -> None:
    refusal = compliance_store._refused(refused_by("uq_dispensations_in_force"))
    assert isinstance(refusal, GovernanceStaleError)


def test_a_review_row_reads_back_the_review_written() -> None:
    review = ComplianceReview.create(
        title="Revue CRM",
        created_by_sub="editor-1",
        now=NOW,
        summary="Périmètre",
        subject_element_id=uuid4(),
        subject_name="CRM",
    )
    row = ComplianceReviewRecord(id=review.id, created_by_sub="editor-1", created_at=NOW)

    compliance_store._store_review(row, review)

    assert compliance_store._review(row) == review
    assert row.state == ReviewState.DRAFT.value


def test_a_dispensation_row_reads_back_the_dispensation_written() -> None:
    dispensation = Dispensation.request(
        subject_element_id=uuid4(),
        subject_name="CRM",
        criterion_element_id=uuid4(),
        criterion_name="Principe",
        justification="Fournisseur en retard",
        expires_on=date(2027, 1, 31),
        requested_by_sub="editor-1",
        now=NOW,
        today=NOW.date(),
    )
    row = DispensationRecord(
        id=dispensation.id,
        subject_element_id=dispensation.subject_element_id,
        subject_name=dispensation.subject_name,
        criterion_element_id=dispensation.criterion_element_id,
        criterion_name=dispensation.criterion_name,
        engagement_id=None,
        review_id=None,
        justification=dispensation.justification,
        conditions="",
        expires_on=dispensation.expires_on,
        state=DispensationState.REQUESTED.value,
        revision=1,
        requested_by_sub="editor-1",
        decided_by_sub=None,
        decided_at=None,
        decision_note="",
        created_at=NOW,
    )

    assert compliance_store._dispensation(row) == dispensation
    assert compliance_store._fact(row).state is DispensationState.REQUESTED


def test_a_change_request_row_reads_back_the_request_written() -> None:
    request = ChangeRequest.submit(title="Remplacer", requested_by_sub="editor-1", now=NOW)
    assessed = replace(
        request, state=ChangeRequestState.ASSESSED, classification=ChangeClass.INCREMENTAL
    )
    row = ChangeRequestRecord(id=request.id, requested_by_sub="editor-1", created_at=NOW)

    change_request_store._store(row, assessed)

    assert change_request_store._request(row, ()) == assessed
    change_request_store._store(row, request)
    assert row.classification is None
    assert change_request_store._request(row, ()) == request
