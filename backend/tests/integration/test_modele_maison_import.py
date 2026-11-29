"""The `Maison` starter model imported as Nicolas will import it (docs/adr/0091).

Through *Échanges*: the motivation set into `Maison / Motivation`, then the strategy set
into `Maison / Stratégie`, each simulated first. Against the throwaway PostgreSQL, so the
import meets the real unique indexes and the real package tree.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from ea.domain.exchange import (
    Category,
    ExchangeFormat,
    ImportContent,
    ImportOptions,
    ImportReport,
    Severity,
)
from ea.domain.ports import ElementFilter
from ea.services.exchanges import ExchangeService
from tests.integration.test_exchange_roundtrip import whole  # noqa: F401

pytestmark = [pytest.mark.asyncio, pytest.mark.postgres]

MODEL = Path(__file__).parents[3] / "docs" / "modeles" / "maison"


def the_set(name: str) -> ImportContent:
    folder = MODEL / name
    return ImportContent(
        ExchangeFormat.CSV,
        (folder / "elements.csv").read_bytes(),
        (folder / "relations.csv").read_bytes(),
        (folder / "properties.csv").read_bytes(),
    )


async def import_into(
    exchange: ExchangeService, name: str, package: UUID, *, dry_run: bool
) -> ImportReport:
    return await exchange.import_exchange(
        the_set(name), ImportOptions(dry_run=dry_run, target_package_id=package)
    )


def complaints(report: ImportReport) -> list[str]:
    return [i.code for i in report.issues if i.severity is not Severity.INFO]


async def test_the_motivation_set_simulates_cleanly_into_its_package(
    whole: Any,  # noqa: F811
) -> None:
    architecture, _, packages, exchange, _ = whole
    maison = await packages.create(name="Maison")
    motivation = await packages.create(name="Motivation", parent_id=maison.package.id)

    report = await import_into(exchange, "motivation", motivation.package.id, dry_run=True)

    assert not report.applied
    assert complaints(report) == []
    assert report.counts[Category.ELEMENTS].created == 19
    assert report.counts[Category.RELATIONSHIPS].created == 15
    assert report.counts[Category.ELEMENTS].rejected == 0
    assert await architecture.list_elements(ElementFilter(limit=100)) == ()


async def test_both_sets_land_in_their_packages_and_a_second_import_creates_nothing(
    whole: Any,  # noqa: F811
) -> None:
    architecture, _, packages, exchange, _ = whole
    maison = await packages.create(name="Maison")
    motivation = await packages.create(name="Motivation", parent_id=maison.package.id)
    strategie = await packages.create(name="Stratégie", parent_id=maison.package.id)

    first = await import_into(exchange, "motivation", motivation.package.id, dry_run=False)
    simulated = await import_into(exchange, "strategie", strategie.package.id, dry_run=True)
    second = await import_into(exchange, "strategie", strategie.package.id, dry_run=False)

    assert first.applied and second.applied
    assert complaints(first) == complaints(simulated) == complaints(second) == []
    assert simulated.counts == second.counts
    assert second.counts[Category.ELEMENTS].created == 13
    assert second.counts[Category.RELATIONSHIPS].created == 16  # eight of them reach Motivation

    in_motivation = await architecture.list_elements(
        ElementFilter(package_id=motivation.package.id, limit=100)
    )
    in_strategie = await architecture.list_elements(
        ElementFilter(package_id=strategie.package.id, limit=100)
    )
    assert (len(in_motivation), len(in_strategie)) == (19, 13)

    again = [
        await import_into(exchange, "motivation", motivation.package.id, dry_run=False),
        await import_into(exchange, "strategie", strategie.package.id, dry_run=False),
    ]
    for report in again:
        assert report.counts[Category.ELEMENTS].created == 0
        assert report.counts[Category.RELATIONSHIPS].created == 0
        assert report.counts[Category.ELEMENTS].rejected == 0
    assert len(await architecture.list_elements(ElementFilter(limit=100))) == 32
