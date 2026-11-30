"""`PIPELINES_DISCOVERY_IGNORE`: what `decouvrir-homelab` leaves out, declared (docs/adr/0092).

A comma-separated list of `<target>:<glob>`, each glob matched by `fnmatch.fnmatchcase` — never a
regular expression — against one name the flow builds: a network's, a volume's, a service's
`project/service` (`-` outside a stack), an image's repository. Read strictly: an unknown target,
an empty glob or an empty item is refused, naming the variable.
"""

from __future__ import annotations

import pytest

from pipelines.discovery_ignore import (
    VARIABLE,
    IgnoreRule,
    IgnoreSyntaxError,
    parse_ignore,
)

#: The value Nicolas sets in OpenBao `infra/ea` once this is merged.
PRODUCTION = (
    "network:portail-svc-tache-*, service:-/portail-svc-tache-*, "
    "image:ghcr.io/nicolaslallier/ai-execution"
)


def test_the_variable_is_named_after_the_setting() -> None:
    assert VARIABLE == "PIPELINES_DISCOVERY_IGNORE"


def test_nothing_is_nothing_ignored() -> None:
    assert parse_ignore("") == ()
    assert parse_ignore("   ") == ()
    assert parse_ignore(()) == ()


def test_the_production_value_reads_as_three_rules_in_order() -> None:
    assert parse_ignore(PRODUCTION) == (
        IgnoreRule("network", "portail-svc-tache-*"),
        IgnoreRule("service", "-/portail-svc-tache-*"),
        IgnoreRule("image", "ghcr.io/nicolaslallier/ai-execution"),
    )


def test_a_list_is_read_like_the_string() -> None:
    assert parse_ignore(["volume:tmp-*", " network:x "]) == (
        IgnoreRule("volume", "tmp-*"),
        IgnoreRule("network", "x"),
    )


def test_a_rule_prints_as_it_is_written() -> None:
    assert str(IgnoreRule("image", "registry:5000/x")) == "image:registry:5000/x"
    assert parse_ignore("image:registry:5000/x") == (IgnoreRule("image", "registry:5000/x"),)


class TestMatching:
    def test_a_glob_matches_its_own_target_only(self) -> None:
        rule = IgnoreRule("network", "portail-*")

        assert rule.matches("network", "portail-svc-tache-3-1")
        assert not rule.matches("volume", "portail-svc-tache-3-1")
        assert not rule.matches("network", "infra-net")

    def test_matching_is_case_sensitive(self) -> None:
        assert not IgnoreRule("network", "Portail-*").matches("network", "portail-x")

    def test_a_glob_is_never_a_regular_expression(self) -> None:
        rule = IgnoreRule("service", "-/a.c")

        assert rule.matches("service", "-/a.c")
        assert not rule.matches("service", "-/abc")

    def test_the_glob_covers_the_whole_name(self) -> None:
        assert not IgnoreRule("image", "postgres").matches("image", "postgres-exporter")
        assert IgnoreRule("image", "?ostgres").matches("image", "postgres")
        assert IgnoreRule("image", "[pq]ostgres").matches("image", "postgres")


class TestRefusals:
    @pytest.mark.parametrize(
        "value",
        [
            "container:x",
            "Network:x",
            "x",
            ":x",
            "network:",
            "network:  ",
            "network:a,",
            "network:a,,volume:b",
            ",network:a",
            "network:a b",
            "image:\tpostgres x",
        ],
    )
    def test_what_is_not_a_list_of_rules_is_refused_naming_the_variable(self, value: str) -> None:
        with pytest.raises(IgnoreSyntaxError, match=VARIABLE):
            parse_ignore(value)

    def test_the_refusal_names_the_targets_it_knows(self) -> None:
        with pytest.raises(IgnoreSyntaxError, match="network, volume, service, image"):
            parse_ignore("container:x")

    def test_a_refusal_is_a_value_error(self) -> None:
        """So that pydantic turns it into a `ValidationError` at the worker's start."""
        assert issubclass(IgnoreSyntaxError, ValueError)
