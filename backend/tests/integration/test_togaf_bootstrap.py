"""The TOGAF repository laid out against a real PostgreSQL (docs/adr/0082).

What the in-memory doubles cannot prove: that the skeleton and the profile are one transaction,
that the freeze of a published root refuses it, and that a root is matched by the database's
own comparison of names.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ea.db.postgres import create_session_factory
from ea.domain.errors import PackageFrozenError, ProfileLimitError
from ea.domain.profiles import MAX_PROFILES
from ea.domain.togaf import DEFAULT_ROOT_NAME, TOGAF_STEREOTYPES
from ea.repositories.architecture_store import PostgresArchitectureRepository
from ea.repositories.package_store import PostgresPackageRepository
from ea.repositories.profile_store import PostgresProfileRepository
from ea.services.architecture import ArchitectureService
from ea.services.packages import PackageService
from ea.services.profiles import ProfileService
from ea.services.togaf import TogafService
from tests.integration.test_package_publication import publish_it

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio]


class Stores:
    def __init__(self, engine: AsyncEngine) -> None:
        sessions = create_session_factory(engine)
        self.engine = engine
        self.package_repository = PostgresPackageRepository(sessions)
        self.architecture = ArchitectureService(PostgresArchitectureRepository(sessions))
        self.packages = PackageService(self.package_repository)
        self.profiles = ProfileService(PostgresProfileRepository(sessions), self.architecture)
        self.togaf = TogafService(self.packages, self.profiles, self.architecture)

    async def count(self, sql: str) -> int:
        async with self.engine.connect() as connection:
            return int((await connection.execute(text(sql))).scalar_one())


@pytest.fixture
def stores(engine_at_head: AsyncEngine) -> Stores:
    return Stores(engine_at_head)


async def test_bootstrap_is_one_transaction(stores: Stores) -> None:
    for index in range(MAX_PROFILES):
        await stores.profiles.create_profile(name=f"profil-{index}")
    events = await stores.count("SELECT count(*) FROM audit_events")

    with pytest.raises(ProfileLimitError):
        await stores.togaf.bootstrap()

    # The twelve packages were written before the profile was refused: none is left.
    assert await stores.count("SELECT count(*) FROM packages") == 0
    assert await stores.count("SELECT count(*) FROM audit_events") == events


async def test_bootstrap_under_a_published_root_is_package_frozen(stores: Stores) -> None:
    root = await stores.packages.create(name=DEFAULT_ROOT_NAME)
    await publish_it(stores.package_repository, root.package.id)

    with pytest.raises(PackageFrozenError):
        await stores.togaf.bootstrap()

    assert await stores.count("SELECT count(*) FROM packages") == 1
    assert await stores.count("SELECT count(*) FROM profiles") == 0


async def test_two_roots_differing_by_case_are_the_same_root(stores: Stores) -> None:
    existing = await stores.packages.create(name="ARCHITECTURE REPOSITORY")

    outcome = await stores.togaf.bootstrap()

    assert outcome.root_id == existing.package.id
    assert not outcome.packages[0].created
    assert sum(p.created for p in outcome.packages) == 11


async def test_replaying_against_the_database_creates_nothing(stores: Stores) -> None:
    first = await stores.togaf.bootstrap()
    events = await stores.count("SELECT count(*) FROM audit_events")

    second = await stores.togaf.bootstrap()

    assert [p.id for p in second.packages] == [p.id for p in first.packages]
    assert not any(p.created for p in second.packages)
    assert not second.profile.created
    assert await stores.count("SELECT count(*) FROM packages") == 12
    assert await stores.count("SELECT count(*) FROM profile_stereotypes") == len(TOGAF_STEREOTYPES)
    assert await stores.count("SELECT count(*) FROM audit_events") == events
    assert await stores.count("SELECT count(*) FROM profiles WHERE name = 'TOGAF'") == 1


async def test_a_root_name_holding_a_nul_is_a_value_error_not_a_driver_error(
    stores: Stores,
) -> None:
    with pytest.raises(ValueError, match="NUL"):
        await stores.togaf.bootstrap(root_name="a\x00b")

    assert await stores.count("SELECT count(*) FROM packages") == 0
