"""The named targets third-party calls go to — declared in configuration, never by a caller.

What these tests protect: a target's host and scope are fixed by whoever deploys; a secret
is read from the environment, masked, and never echoed by an error; a typo does not
silently widen anything (docs/adr/0073).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from ea.core.config import Settings
from ea.domain.external import ExternalKind

TOKEN = "ghp_this_must_never_be_printed"


def github(**over: Any) -> dict[str, Any]:
    return {
        "kind": "github_issue",
        "api_url": "https://api.github.test",
        "web_url": "https://github.test",
        "allow": ["Acme/Billing"],
        **over,
    }


def settings(
    targets: dict[str, Any] | None = None, tokens: dict[str, str] | None = None, **over: Any
) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        debug=True,
        external_targets=targets if targets is not None else {"main": github()},
        external_tokens=tokens if tokens is not None else {"main": TOKEN},
        **over,
    )


class TestActiveTargets:
    def test_a_target_is_active_with_a_token_and_somewhere_it_may_read(self) -> None:
        active = settings().external_active_targets()

        assert list(active) == ["main"]
        assert active["main"].kind is ExternalKind.GITHUB_ISSUE
        assert active["main"].allow == ["acme/billing"]

    def test_no_token_or_no_allow_list_is_a_declared_but_inactive_target(self) -> None:
        assert settings(tokens={}).external_active_targets() == {}
        assert settings({"main": github(allow=[])}).external_active_targets() == {}

    def test_jira_and_servicenow_also_need_the_account_they_authenticate_as(self) -> None:
        jira = {
            "kind": "jira_issue",
            "api_url": "https://acme.atlassian.test",
            "web_url": "https://acme.atlassian.test",
            "allow": ["proj"],
        }
        snow = {
            "kind": "servicenow_ticket",
            "api_url": "https://acme.service-now.test",
            "web_url": "https://acme.service-now.test",
            "allow": ["INC"],
        }
        bare = settings({"jira": jira, "snow": snow}, {"jira": "t", "snow": "t"})
        named = settings(
            {"jira": {**jira, "user": "bot@acme.test"}, "snow": {**snow, "user": "svc"}},
            {"jira": "t", "snow": "t"},
        )

        assert bare.external_active_targets() == {}
        assert sorted(named.external_active_targets()) == ["jira", "snow"]
        assert named.external_active_targets()["jira"].allow == ["PROJ"]

    def test_nothing_declared_is_the_default_and_the_api_boots_without_any(self) -> None:
        assert Settings(_env_file=None, debug=True).external_active_targets() == {}  # type: ignore[call-arg]


class TestWhatCannotBeDeclared:
    @pytest.mark.parametrize("name", ["Main", "a b", "-x", "x" * 40, "a/b", ""])
    def test_a_target_name_is_a_short_lowercase_slug(self, name: str) -> None:
        with pytest.raises(ValueError, match="target name"):
            settings({name: github()}, {})

    @pytest.mark.parametrize(
        "url",
        [
            "http://api.github.test",
            "ftp://api.github.test",
            "https://user:pw@api.github.test",
            "https://api.github.test/?x=1",
            "https://api.github.test/#f",
            "https:///nohost",
            "api.github.test",
        ],
    )
    def test_the_hosts_are_https_without_credentials_query_or_fragment(self, url: str) -> None:
        with pytest.raises(ValueError, match="api_url"):
            settings({"main": github(api_url=url)})
        with pytest.raises(ValueError, match="web_url"):
            settings({"main": github(web_url=url)})

    def test_plain_http_is_refused_even_on_loopback_and_even_in_debug(self) -> None:
        """Loopback is unreachable by policy anyway: http would only be a way to send a
        token in clear. Tests double the transport instead of serving on a local port."""
        local = {
            "main": github(api_url="http://127.0.0.1:9", web_url="http://127.0.0.1:9", ports=[9])
        }
        with pytest.raises(ValueError, match="api_url"):
            settings(local)

    def test_the_port_of_a_host_is_a_declared_port(self) -> None:
        settings({"main": github(api_url="https://api.github.test:8443", ports=[443, 8443])})
        with pytest.raises(ValueError, match="port"):
            settings({"main": github(api_url="https://api.github.test:8443")})

    @pytest.mark.parametrize(
        "allow",
        [["*"], ["acme"], ["acme/.."], ["acme/billing/x"], [" "]],
    )
    def test_an_allow_list_names_things_in_the_shape_of_the_kind_never_a_wildcard(
        self, allow: list[str]
    ) -> None:
        with pytest.raises(ValueError, match="allow"):
            settings({"main": github(allow=allow)})

    def test_only_a_kind_that_can_open_tickets_may_be_declared_writable(self) -> None:
        settings({"main": github(writable=True)})
        jira = {
            "kind": "jira_issue",
            "api_url": "https://acme.atlassian.test",
            "web_url": "https://acme.atlassian.test",
            "allow": ["PROJ"],
            "user": "bot@acme.test",
            "writable": True,
        }
        with pytest.raises(ValueError, match="writable"):
            settings({"jira": jira}, {"jira": "t"})

    @pytest.mark.parametrize(
        "value", ["false", "False", "", "yes", "1", "true", 0, 1, None, "oui", [], {}]
    )
    def test_anything_but_a_real_true_leaves_the_target_read_only(self, value: object) -> None:
        config = settings({"main": github(writable=value)})

        assert config.external_targets["main"].writable is False

    def test_a_missing_flag_is_read_only_and_a_real_true_is_writable(self) -> None:
        assert settings().external_targets["main"].writable is False
        assert settings({"main": github(writable=True)}).external_targets["main"].writable is True

    def test_a_url_target_does_not_exist_a_link_has_no_connector(self) -> None:
        with pytest.raises(ValueError):
            settings({"main": github(kind="url")})

    def test_a_private_network_can_be_declared_but_not_loopback_or_everything(self) -> None:
        settings({"main": github(allow_networks=["10.1.0.0/16"])})
        for bad in ("127.0.0.0/8", "0.0.0.0/0", "169.254.0.0/16"):
            with pytest.raises(ValueError, match="network"):
                settings({"main": github(allow_networks=[bad])})

    def test_a_token_for_a_target_nobody_declared_is_a_typo_not_a_silent_ignore(self) -> None:
        with pytest.raises(ValueError, match="external_tokens"):
            settings(tokens={"mian": TOKEN})

    @pytest.mark.parametrize("token", ["a\nb", "a\rb", "a\x00b", "", "x" * 5000, "tokén", "日本"])
    def test_a_token_that_could_split_a_header_is_refused(self, token: str) -> None:
        with pytest.raises(ValueError, match="external_tokens"):
            settings(tokens={"main": token})


class TestSecrets:
    def test_the_token_does_not_show_in_the_settings(self) -> None:
        config = settings()

        assert TOKEN not in repr(config)
        assert TOKEN not in str(config.model_dump())
        assert TOKEN not in config.model_dump_json()

    def test_a_malformed_environment_value_never_echoes_what_it_held(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EA_EXTERNAL_TOKENS", '{"main": "' + TOKEN + '", oops')

        with pytest.raises(ValueError) as raised:
            Settings(_env_file=None, debug=True)  # type: ignore[call-arg]

        assert TOKEN not in str(raised.value)
        assert TOKEN not in repr(raised.value)

    def test_a_token_of_the_wrong_type_never_echoes_it_either(self) -> None:
        with pytest.raises(ValidationError) as raised:
            settings(tokens={"main": {"secret": TOKEN}})  # type: ignore[dict-item]

        assert TOKEN not in str(raised.value)

    def test_the_environment_carries_both_as_json_and_empty_means_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EA_EXTERNAL_TARGETS", json.dumps({"main": github()}))
        monkeypatch.setenv("EA_EXTERNAL_TOKENS", json.dumps({"main": TOKEN}))
        assert list(Settings(_env_file=None, debug=True).external_active_targets()) == ["main"]  # type: ignore[call-arg]

        monkeypatch.setenv("EA_EXTERNAL_TARGETS", "")
        monkeypatch.setenv("EA_EXTERNAL_TOKENS", " ")
        assert Settings(_env_file=None, debug=True).external_active_targets() == {}  # type: ignore[call-arg]


class TestLimits:
    def test_the_defaults_are_bounded(self) -> None:
        config = settings()

        assert config.external_timeout_seconds <= config.external_total_timeout_seconds
        assert 0 < config.external_max_response_bytes <= 5_000_000
        assert config.external_per_caller <= config.external_max_in_flight

    def test_a_caller_never_has_more_places_than_exist(self) -> None:
        with pytest.raises(ValueError, match="external_per_caller"):
            settings(external_per_caller=9, external_max_in_flight=2)


def repositories(**over: Any) -> dict[str, Any]:
    return {
        "kind": "github_repository",
        "api_url": "https://api.github.com",
        "web_url": "https://github.com",
        "allow": ["NicolasLallier/"],
        **over,
    }


class TestRepositoryTargets:
    """docs/adr/0093: `owner/` names every repository of an owner; nothing looser exists."""

    def test_an_owner_entry_and_an_exact_repository_are_declarable_and_lowercased(self) -> None:
        config = settings(
            {"github": repositories(allow=["NicolasLallier/", "Acme/Billing"])}, {"github": TOKEN}
        )

        assert config.external_targets["github"].allow == ["nicolaslallier/", "acme/billing"]
        assert "github" in config.external_active_targets()

    @pytest.mark.parametrize(
        "allow", [["*"], ["*/"], ["nicolas*/"], ["/"], ["acme//"], ["acme/*"], ["-acme/"], ["acme"]]
    )
    def test_anything_looser_than_an_exact_owner_is_refused(self, allow: list[str]) -> None:
        with pytest.raises(ValueError, match="allow"):
            settings({"github": repositories(allow=allow)}, {"github": TOKEN})

    def test_an_owner_entry_is_refused_on_an_issue_target(self) -> None:
        with pytest.raises(ValueError, match="allow"):
            settings({"main": github(allow=["acme/"])})

    def test_a_repository_target_can_never_be_writable(self) -> None:
        with pytest.raises(ValueError, match="writable"):
            settings({"github": repositories(writable=True)}, {"github": TOKEN})
