"""Migration 0025 writes the domain's lists as literals; this keeps the two equal (docs/adr/0086).

A migration never imports the code it freezes, so the CHECK constraints spell the values out —
and a value added to the domain without a revision would be refused at the first INSERT.
"""

from __future__ import annotations

from ea.domain.change_requests import ChangeClass, ChangeRequestState
from ea.domain.compliance import ComplianceLevel, DispensationState, ReviewState
from tests.unit.test_adm_migration_lists import _migration


def test_the_migration_checks_list_the_domain_values() -> None:
    module = _migration("0025")

    assert tuple(s.value for s in ReviewState) == module._REVIEW_STATES
    assert tuple(level.value for level in ComplianceLevel) == module._LEVELS
    assert tuple(s.value for s in DispensationState) == module._DISPENSATION_STATES
    assert tuple(s.value for s in ChangeRequestState) == module._CHANGE_STATES
    assert tuple(c.value for c in ChangeClass) == module._CHANGE_CLASSES


def test_it_follows_the_engagements_revision() -> None:
    module = _migration("0025")

    assert (module.revision, module.down_revision) == ("0025", "0024")
