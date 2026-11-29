"""`TogafService.bootstrap`: the Architecture Repository skeleton and the TOGAF profile, once.

Over the in-memory doubles, which do not undo a package or a profile when the shared
transaction rolls back: the all-or-nothing is proved against PostgreSQL in
`tests/integration/test_togaf_bootstrap.py`. What is proved here is what is written, what is
left alone, and who may ask.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest

from ea.domain.archimate import ElementType
from ea.domain.errors import NotAuthenticatedError, NotAuthorisedError, TooManyPackagesError
from ea.domain.packages import MAX_PACKAGES, Package, name_key
from ea.domain.profiles import IconKey, StereotypeProperty
from ea.domain.togaf import (
    DEFAULT_ROOT_NAME,
    LANDSCAPE_LEVELS,
    TOGAF_PROFILE_NAME,
    TOGAF_STEREOTYPES,
)
from ea.services.architecture import ArchitectureService
from ea.services.caller import acting_as
from ea.services.packages import PackageService
from ea.services.profiles import ProfileService
from ea.services.togaf import TogafService
from tests.conftest import FIXED_NOW, InMemoryAuditLog, InMemoryPackages, a_reader

pytestmark = pytest.mark.asyncio


@pytest.fixture
def togaf(
    package_service: PackageService, profile_service: ProfileService, service: ArchitectureService
) -> TogafService:
    return TogafService(package_service, profile_service, service)


async def test_bootstrap_creates_the_tree_and_the_profile(
    togaf: TogafService, package_service: PackageService, profile_service: ProfileService
) -> None:
    outcome = await togaf.bootstrap()

    paths = [p.path for p in await package_service.list_packages()]
    assert len(outcome.packages) == 12
    assert all(p.created for p in outcome.packages)
    assert outcome.packages[0].path == DEFAULT_ROOT_NAME
    assert outcome.packages[0].id == outcome.root_id
    assert set(paths) == {p.path for p in outcome.packages}
    assert "Architecture Repository / Architecture Landscape / Segment Architectures" in paths
    profiles = await profile_service.list_profiles()
    assert [p.name for p in profiles] == [TOGAF_PROFILE_NAME]
    assert outcome.profile.id == profiles[0].id
    assert outcome.profile.created
    assert outcome.profile.stereotypes_added == tuple(s.name for s in TOGAF_STEREOTYPES)


async def test_a_second_bootstrap_creates_nothing_and_reports_what_exists(
    togaf: TogafService, audit_log: InMemoryAuditLog
) -> None:
    first = await togaf.bootstrap()
    events = len(audit_log.events)

    second = await togaf.bootstrap()

    assert [(p.id, p.path) for p in second.packages] == [(p.id, p.path) for p in first.packages]
    assert not any(p.created for p in second.packages)
    assert second.profile.id == first.profile.id
    assert not second.profile.created
    assert second.profile.stereotypes_added == ()
    assert len(audit_log.events) == events


async def test_a_deleted_branch_is_recreated_and_the_rest_left_alone(
    togaf: TogafService, package_service: PackageService
) -> None:
    first = await togaf.bootstrap()
    capability = next(p for p in first.packages if p.path.endswith("Capability Architectures"))
    await package_service.delete(capability.id)

    second = await togaf.bootstrap()

    created = [p.path for p in second.packages if p.created]
    assert created == [
        "Architecture Repository / Architecture Landscape / Capability Architectures"
    ]
    kept = {p.id for p in second.packages if not p.created}
    assert kept == {p.id for p in first.packages if p.id != capability.id}


async def test_a_package_a_person_described_is_not_described_again(
    togaf: TogafService, package_service: PackageService
) -> None:
    first = await togaf.bootstrap()
    await package_service.update(first.root_id, description="Notre référentiel")

    await togaf.bootstrap()

    assert (await package_service.get(first.root_id)).package.description == "Notre référentiel"


async def test_an_existing_togaf_profile_gains_only_the_missing_stereotypes(
    togaf: TogafService, profile_service: ProfileService
) -> None:
    profile = await profile_service.create_profile(name=TOGAF_PROFILE_NAME)
    await profile_service.add_stereotype(
        profile.id,
        name="Principe TOGAF",
        base_type=ElementType.PRINCIPLE,
        colour="#123456",
        icon_key=IconKey.NONE,
        properties=(StereotypeProperty(key="statement", label="Ce qu'on dit"),),
    )

    outcome = await togaf.bootstrap()

    assert outcome.profile.id == profile.id
    assert not outcome.profile.created
    assert outcome.profile.stereotypes_added == tuple(s.name for s in TOGAF_STEREOTYPES[1:])
    stored = await profile_service.get_profile(profile.id)
    principle = next(s for s in stored.stereotypes if s.name == "Principe TOGAF")
    assert principle.colour == "#123456"
    assert [p.label for p in principle.properties] == ["Ce qu'on dit"]


async def test_the_root_takes_the_name_asked(togaf: TogafService) -> None:
    outcome = await togaf.bootstrap(root_name="  Référentiel  ")

    assert outcome.packages[0].path == "Référentiel"
    assert outcome.packages[-1].path.startswith("Référentiel / ")


async def test_a_root_with_the_same_name_in_another_case_is_the_root(
    togaf: TogafService, package_service: PackageService
) -> None:
    existing = await package_service.create(name="ARCHITECTURE repository")

    outcome = await togaf.bootstrap()

    assert outcome.root_id == existing.package.id
    assert not outcome.packages[0].created
    assert outcome.packages[0].path == "ARCHITECTURE repository"


async def test_a_root_name_holding_a_nul_is_refused_before_the_database_is_asked(
    togaf: TogafService, packages: InMemoryPackages, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Sequence[str]] = []

    async def fold_names(names: Sequence[str]) -> list[str]:
        asked.append(names)  # PostgreSQL would fail on the NUL, as a driver error
        return [name_key(name) for name in names]

    monkeypatch.setattr(packages, "fold_names", fold_names)

    with pytest.raises(ValueError, match="NUL"):
        await togaf.bootstrap(root_name="a\x00b")

    assert asked == []
    assert packages.packages == {}


async def test_a_reader_is_refused(togaf: TogafService, packages: InMemoryPackages) -> None:
    with acting_as(a_reader()), pytest.raises(NotAuthorisedError):
        await togaf.bootstrap()

    assert packages.packages == {}


@pytest.mark.usefixtures("nobody_calling")
async def test_nobody_calling_is_refused(togaf: TogafService) -> None:
    with pytest.raises(NotAuthenticatedError):
        await togaf.bootstrap()


async def test_too_many_packages_writes_nothing(
    togaf: TogafService, packages: InMemoryPackages, audit_log: InMemoryAuditLog
) -> None:
    for index in range(MAX_PACKAGES - 5):
        filler = Package.create(name=f"p{index}", now=FIXED_NOW)
        packages.packages[filler.id] = filler
    events = len(audit_log.events)

    with pytest.raises(TooManyPackagesError, match="12"):
        await togaf.bootstrap()

    assert len(packages.packages) == MAX_PACKAGES - 5
    assert len(audit_log.events) == events


async def test_every_package_created_leaves_an_audit_event(
    togaf: TogafService, audit_log: InMemoryAuditLog
) -> None:
    await togaf.bootstrap()

    actions = [event.action.value for event in audit_log.events]
    assert actions.count("package.created") == 12
    assert actions.count("profile.created") == 1


async def test_the_landscape_levels_sit_below_the_landscape(
    togaf: TogafService, package_service: PackageService
) -> None:
    outcome = await togaf.bootstrap()

    tree = {s.package.id: s for s in await package_service.list_packages()}
    landscape = next(s for s in tree.values() if s.package.name == "Architecture Landscape")
    below = sorted(
        s.package.name for s in tree.values() if s.package.parent_id == landscape.package.id
    )
    assert below == sorted(LANDSCAPE_LEVELS)
    assert landscape.package.parent_id == outcome.root_id


async def test_an_unrelated_profile_is_left_alone(
    togaf: TogafService, profile_service: ProfileService
) -> None:
    other = await profile_service.create_profile(name="Maison")
    await togaf.bootstrap()

    kept = await profile_service.get_profile(other.id)
    assert replace(kept, updated_at=other.updated_at) == other


async def test_a_profile_of_wave_one_gains_the_portfolio_stereotypes(
    togaf: TogafService, profile_service: ProfileService
) -> None:
    """A profile laid out before docs/adr/0085 holds two stereotypes: a run adds the others."""
    first = await togaf.bootstrap()
    stored = await profile_service.get_profile(first.profile.id)
    for stereotype in stored.stereotypes[2:]:
        await profile_service.delete_stereotype(stereotype.id)

    second = await togaf.bootstrap()

    assert second.profile.stereotypes_added == tuple(s.name for s in TOGAF_STEREOTYPES[2:])


async def test_a_value_outside_the_vocabulary_is_refused_on_a_stereotyped_element(
    togaf: TogafService, profile_service: ProfileService, service: ArchitectureService
) -> None:
    outcome = await togaf.bootstrap()
    stored = await profile_service.get_profile(outcome.profile.id)
    assessed = next(s for s in stored.stereotypes if s.name == "Capacité évaluée")
    element = await service.create_element(element_type=ElementType.CAPABILITY, name="Facturer")
    await profile_service.apply_stereotype(element.id, assessed.id)

    with pytest.raises(ValueError, match="maturity_current"):
        await service.update_element(element.id, properties={"maturity_current": "6"})
    kept = await service.update_element(
        element.id, properties={"maturity_current": "2", "maturity_target": "4"}
    )

    assert kept.properties["maturity_current"] == "2"
