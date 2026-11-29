"""Migration 0024 writes the domain's lists as literals; this keeps the two equal.

A migration never imports the code it freezes (the code moves on, the revision must not), so the
CHECK constraints spell the values out — and a value added to the domain without a revision
would be refused by the database at the first INSERT.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from ea.domain.adm import DeliverableKind, EngagementStatus, MemberRole, Phase, RunState


def _migration(revision: str) -> Any:
    path = next((Path(__file__).parents[2] / "migrations" / "versions").glob(f"{revision}_*.py"))
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_checks_list_the_domain_values() -> None:
    module = _migration("0024")

    assert tuple(s.value for s in EngagementStatus) == module._STATUSES
    assert tuple(p.value for p in Phase) == module._PHASES
    assert tuple(s.value for s in RunState) == module._RUN_STATES
    assert tuple(r.value for r in MemberRole) == module._ROLES
    assert tuple(k.value for k in DeliverableKind) == module._KINDS


def test_it_follows_the_viewpoints_revision() -> None:
    module = _migration("0024")

    assert (module.revision, module.down_revision) == ("0024", "0023")
