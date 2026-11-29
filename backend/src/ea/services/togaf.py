"""The TOGAF Architecture Repository: a skeleton of packages and a profile, made once.

The rule this layer owns: **the skeleton is written through the services that own each part,
never beside them** - packages by `PackageService.create`, the profile by
`ProfileService.import_profile` / `add_stereotype` - so the tree's ceiling, depth and sibling
names, the profile's limits, the audit trail and the freeze of a published subtree all apply.

It is idempotent by planning (`domain.togaf.plan_repository`): what exists under the same
parent with the same name key is kept as it is - never renamed, moved or described again - and
only what is missing is created, so running it again repairs a skeleton someone pruned. It is
written in **one transaction** (`ArchitectureService.transaction`): a refusal half-way leaves no
package, no profile and no audit event behind (docs/adr/0082).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ea.domain.errors import TooManyPackagesError
from ea.domain.packages import MAX_PACKAGES, validate_package_name
from ea.domain.togaf import (
    DEFAULT_ROOT_NAME,
    TOGAF_PROFILE_NAME,
    TOGAF_STEREOTYPES,
    RepositoryPackage,
    TogafProfileOutcome,
    TogafRepository,
    missing_stereotypes,
    plan_repository,
    repository_names,
    togaf_profile_document,
)
from ea.services.caller import require_editor

if TYPE_CHECKING:
    from uuid import UUID

    from ea.services.architecture import ArchitectureService
    from ea.services.packages import PackageService
    from ea.services.profiles import ProfileService

logger = logging.getLogger(__name__)


class TogafService:
    """The single entry point `api/` and `mcp/` use to lay out a TOGAF repository."""

    def __init__(
        self,
        packages: PackageService,
        profiles: ProfileService,
        architecture: ArchitectureService,
    ) -> None:
        self._packages = packages
        self._profiles = profiles
        self._architecture = architecture

    async def bootstrap(self, *, root_name: str = DEFAULT_ROOT_NAME) -> TogafRepository:
        """Create what is missing of the skeleton under `root_name`, and of the TOGAF profile."""
        require_editor()
        # Before `name_keys`: a NUL sent to PostgreSQL is a driver error, not a 422.
        root_name = validate_package_name(root_name)
        async with self._architecture.transaction():
            summaries = await self._packages.list_packages()
            tree = {summary.package.id: summary.package for summary in summaries}
            paths = {summary.package.id: summary.path for summary in summaries}
            names = (*(package.name for package in tree.values()), *repository_names(root_name))
            plan = plan_repository(tree, await self._packages.name_keys(names), root_name)
            missing = sum(1 for step in plan if step.existing_id is None)
            if len(tree) + missing > MAX_PACKAGES:
                # Refused before the first write: the ceiling would stop it half-way otherwise.
                msg = (
                    f"the tree holds at most {MAX_PACKAGES} packages, and the repository needs "
                    f"{missing} more"
                )
                raise TooManyPackagesError(msg)
            ids: dict[tuple[str, ...], UUID] = {}
            packages: list[RepositoryPackage] = []
            for step in plan:
                if step.existing_id is not None:
                    ids[step.path] = step.existing_id
                    packages.append(
                        RepositoryPackage(step.existing_id, paths[step.existing_id], created=False)
                    )
                    continue
                parent = ids[step.path[:-1]] if len(step.path) > 1 else None
                created = await self._packages.create(
                    name=step.name, description=step.description, parent_id=parent
                )
                ids[step.path] = created.package.id
                packages.append(RepositoryPackage(created.package.id, created.path, created=True))
            profile = await self._profile()
        logger.info(
            "togaf repository laid out",
            extra={
                "action": "togaf_bootstrapped",
                "package_id": str(packages[0].id),
                "count": sum(1 for package in packages if package.created),
                "profile_id": str(profile.id),
            },
        )
        return TogafRepository(root_id=packages[0].id, packages=tuple(packages), profile=profile)

    async def _profile(self) -> TogafProfileOutcome:
        current = next(
            (p for p in await self._profiles.list_profiles() if p.name == TOGAF_PROFILE_NAME),
            None,
        )
        if current is None:
            stored = await self._profiles.import_profile(togaf_profile_document())
            return TogafProfileOutcome(
                stored.id, created=True, stereotypes_added=tuple(s.name for s in TOGAF_STEREOTYPES)
            )
        added: list[str] = []
        for spec in missing_stereotypes(current):
            await self._profiles.add_stereotype(
                current.id,
                name=spec.name,
                base_type=spec.base_type,
                colour=spec.colour,
                icon_key=spec.icon_key,
                properties=spec.properties,
            )
            added.append(spec.name)
        return TogafProfileOutcome(current.id, created=False, stereotypes_added=tuple(added))
