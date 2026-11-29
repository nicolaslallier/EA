"""The TOGAF Architecture Repository skeleton and the TOGAF profile: pure reference data."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from ea.domain.analytics import ANALYTIC_PROPERTIES
from ea.domain.archimate import ElementType
from ea.domain.packages import Package, name_key, validate_package_name
from ea.domain.profiles import RESERVED_KEYS, PropertyKind, profile_from_document
from ea.domain.togaf import (
    DEFAULT_ROOT_NAME,
    LANDSCAPE_LEVELS,
    PRINCIPLE_STEREOTYPE,
    REPOSITORY_COMPONENTS,
    REPOSITORY_TREE,
    STAKEHOLDER_STEREOTYPE,
    TOGAF_PROFILE_NAME,
    TOGAF_STEREOTYPES,
    PlannedPackage,
    missing_stereotypes,
    plan_repository,
    repository_names,
    togaf_profile_document,
)

NOW = datetime(2026, 11, 29, tzinfo=UTC)


def keys_for(*names: str) -> dict[str, str]:
    return {name: name_key(name) for name in names}


def a_package(name: str, parent: UUID | None = None) -> Package:
    return Package.create(name=name, parent_id=parent, now=NOW)


def tree_of(*packages: Package) -> dict[UUID, Package]:
    return {package.id: package for package in packages}


def plan_on(
    packages: dict[UUID, Package], root: str = DEFAULT_ROOT_NAME
) -> tuple[PlannedPackage, ...]:
    names = [p.name for p in packages.values()]
    return plan_repository(packages, keys_for(*names, *repository_names(root)), root)


class TestTheTree:
    def test_the_tree_holds_the_eight_components_and_the_three_landscape_levels(self) -> None:
        assert [node.name for node in REPOSITORY_TREE] == list(REPOSITORY_COMPONENTS)
        assert REPOSITORY_COMPONENTS == (
            "Architecture Metamodel",
            "Architecture Capability",
            "Architecture Landscape",
            "Standards Library",
            "Reference Library",
            "Governance Repository",
            "Architecture Requirements Repository",
            "Solutions Landscape",
        )
        landscape = next(n for n in REPOSITORY_TREE if n.name == "Architecture Landscape")
        assert [child.name for child in landscape.children] == list(LANDSCAPE_LEVELS)
        assert LANDSCAPE_LEVELS == (
            "Strategic Architectures",
            "Segment Architectures",
            "Capability Architectures",
        )
        assert all(not n.children for n in REPOSITORY_TREE if n is not landscape)

    def test_every_name_is_a_valid_package_name_and_every_package_is_described(self) -> None:
        for name in repository_names(DEFAULT_ROOT_NAME):
            assert validate_package_name(name) == name
        nodes = [*REPOSITORY_TREE, *(c for n in REPOSITORY_TREE for c in n.children)]
        assert all(node.description.strip() for node in nodes)


class TestPlanning:
    def test_planning_on_an_empty_tree_creates_twelve_packages_parents_first(self) -> None:
        plan = plan_on({})

        assert len(plan) == 12
        assert all(step.existing_id is None for step in plan)
        assert plan[0].path == (DEFAULT_ROOT_NAME,)
        seen: set[tuple[str, ...]] = set()
        for step in plan:
            assert step.path[:-1] == () or step.path[:-1] in seen
            seen.add(step.path)
        assert len({len(step.path) for step in plan}) == 3

    def test_planning_twice_creates_nothing(self) -> None:
        packages: dict[UUID, Package] = {}
        for step in plan_on({}):
            parent = next(
                (p.id for p in packages.values() if path(p, packages) == step.path[:-1]), None
            )
            created = a_package(step.name, parent)
            packages[created.id] = created

        again = plan_on(packages)

        assert len(again) == 12
        assert all(step.existing_id is not None for step in again)

    def test_a_missing_child_is_the_only_thing_planned(self) -> None:
        root = a_package(DEFAULT_ROOT_NAME)
        children = [a_package(name, root.id) for name in REPOSITORY_COMPONENTS]
        landscape = next(c for c in children if c.name == "Architecture Landscape")
        levels = [a_package(name, landscape.id) for name in LANDSCAPE_LEVELS[:2]]

        plan = plan_on(tree_of(root, *children, *levels))

        missing = [step.path for step in plan if step.existing_id is None]
        assert missing == [
            (DEFAULT_ROOT_NAME, "Architecture Landscape", "Capability Architectures")
        ]

    def test_an_existing_package_is_matched_by_its_name_key_under_the_same_parent(self) -> None:
        root = a_package("architecture REPOSITORY")
        metamodel = a_package("ARCHITECTURE METAMODEL", root.id)

        plan = plan_on(tree_of(root, metamodel))

        assert plan[0].existing_id == root.id
        matched = next(s for s in plan if s.name == "Architecture Metamodel")
        assert matched.existing_id == metamodel.id

    def test_a_homonym_elsewhere_in_the_tree_is_not_the_root(self) -> None:
        elsewhere = a_package("Archives")
        homonym = a_package(DEFAULT_ROOT_NAME, elsewhere.id)

        plan = plan_on(tree_of(elsewhere, homonym))

        assert plan[0].existing_id is None
        assert all(step.existing_id is None for step in plan)

    def test_the_root_takes_the_name_asked(self) -> None:
        plan = plan_on({}, "  Référentiel  ")

        assert plan[0].path == ("Référentiel",)
        assert plan[1].path[0] == "Référentiel"

    def test_a_root_name_that_is_not_a_package_name_is_refused(self) -> None:
        with pytest.raises(ValueError, match="'/'"):
            plan_on({}, "A/B")


class TestTheProfile:
    def test_the_profile_document_builds_a_valid_profile(self) -> None:
        profile = profile_from_document(togaf_profile_document(), now=NOW)

        assert profile.name == TOGAF_PROFILE_NAME
        assert [(s.name, s.base_type) for s in profile.stereotypes] == [
            ("Principe TOGAF", ElementType.PRINCIPLE),
            ("Partie prenante TOGAF", ElementType.STAKEHOLDER),
            ("Capacité évaluée", ElementType.CAPABILITY),
            ("Application du portefeuille", ElementType.APPLICATION_COMPONENT),
            ("Standard technologique (logiciel système)", ElementType.SYSTEM_SOFTWARE),
            ("Standard technologique (service technologique)", ElementType.TECHNOLOGY_SERVICE),
            ("Standard technologique (artefact)", ElementType.ARTIFACT),
            ("Standard technologique (interface technologique)", ElementType.TECHNOLOGY_INTERFACE),
        ]

    def test_the_principle_stereotype_requires_statement_rationale_and_implications(
        self,
    ) -> None:
        props = {p.key: p for p in PRINCIPLE_STEREOTYPE.properties}

        assert list(props) == ["statement", "rationale", "implications"]
        assert all(p.required and p.kind is PropertyKind.FREE for p in props.values())
        assert "500" in props["implications"].help

    def test_the_stakeholder_stereotype_reads_power_and_interest_as_enumerations(self) -> None:
        props = {p.key: p for p in STAKEHOLDER_STEREOTYPE.properties}

        assert list(props) == ["concerns", "power", "interest"]
        assert props["concerns"].required
        assert props["concerns"].kind is PropertyKind.FREE
        for key in ("power", "interest"):
            assert props[key].kind is PropertyKind.ENUM
            assert props[key].allowed_values == ("low", "medium", "high")
            assert not props[key].required

    def test_no_declared_key_is_reserved(self) -> None:
        keys = {p.key for s in TOGAF_STEREOTYPES for p in s.properties}

        assert not keys & RESERVED_KEYS

    def test_the_togaf_profile_declares_the_vocabularies_the_analyses_read(self) -> None:
        """Every enumeration the profile ships on a key an analysis reads is that reading's."""
        checked = set()
        for spec in TOGAF_STEREOTYPES:
            for prop in spec.properties:
                reading = ANALYTIC_PROPERTIES.get(prop.key)
                if reading is None:
                    continue
                assert prop.kind is PropertyKind.ENUM, prop.key
                assert prop.allowed_values == reading.order, prop.key
                checked.add(prop.key)

        assert checked == {
            "standard_status",
            "maturity_current",
            "maturity_target",
            "business_fit",
            "technical_fit",
            "time_decision",
        }

    def test_a_standard_stereotype_per_base_type(self) -> None:
        bases = [
            s.base_type for s in TOGAF_STEREOTYPES if s.name.startswith("Standard technologique")
        ]

        assert bases == [
            ElementType.SYSTEM_SOFTWARE,
            ElementType.TECHNOLOGY_SERVICE,
            ElementType.ARTIFACT,
            ElementType.TECHNOLOGY_INTERFACE,
        ]

    def test_missing_stereotypes_names_only_those_absent_by_name(self) -> None:
        full = profile_from_document(togaf_profile_document(), now=NOW)
        principle_only = replace(
            full, stereotypes=tuple(s for s in full.stereotypes if s.name == "Principe TOGAF")
        )
        edited = replace(
            full,
            stereotypes=tuple(replace(s, properties=()) for s in full.stereotypes),
        )
        empty = replace(full, id=uuid4(), stereotypes=())

        assert missing_stereotypes(full) == ()
        assert [s.name for s in missing_stereotypes(principle_only)] == [
            s.name for s in TOGAF_STEREOTYPES[1:]
        ]
        assert missing_stereotypes(edited) == ()
        assert [s.name for s in missing_stereotypes(empty)] == [s.name for s in TOGAF_STEREOTYPES]


def path(package: Package, packages: dict[UUID, Package]) -> tuple[str, ...]:
    names = [package.name]
    current = package
    while current.parent_id is not None:
        current = packages[current.parent_id]
        names.append(current.name)
    return tuple(reversed(names))
