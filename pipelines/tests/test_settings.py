"""`Settings` reads `PIPELINES_*` and never prints a secret."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from pipelines.settings import MissingSettingError, Settings

#: The four secrets of `Settings` — every test that builds one supplies them,
#: exactly as a deployment's `pipelines/.env` would. Only the EA one is required
#: by `Settings` itself; the other three belong to `alimenter-catalogue`.
REQUIRED_SECRETS = {
    "litellm_api_key": "litellm-key",
    "s3_access_key": "s3-access",
    "s3_secret_key": "s3-secret",
    "ea_client_secret": "ea-secret",
}


def _settings(**overrides: object) -> Settings:
    return Settings(**{**REQUIRED_SECRETS, **overrides})  # type: ignore[arg-type]


def test_defaults() -> None:
    settings = _settings()
    assert settings.ea_base_url == "http://host.docker.internal:8000"
    assert settings.litellm_base_url == "http://litellm:4000"
    assert settings.llm_timeout_seconds == 300
    assert settings.ea_timeout_seconds == 30
    assert settings.s3_endpoint == "minio.famillelallier.net"
    assert settings.s3_secure is True
    assert settings.s3_bucket == "ea-catalogue"
    assert settings.ca_cert is None
    assert settings.flows == ("rafraichir-references",)
    assert settings.max_source_chars == 60000
    assert settings.auth_issuer == "https://keycloak.famillelallier.net/realms/ea"
    assert settings.ea_client_id == "ea-pipelines"


def test_required_secrets_are_required() -> None:
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]


def test_ea_client_secret_is_required() -> None:
    overrides = {k: v for k, v in REQUIRED_SECRETS.items() if k != "ea_client_secret"}
    with pytest.raises(ValidationError):
        Settings(**overrides)  # type: ignore[arg-type]


def test_env_prefix_is_pipelines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIPELINES_EA_BASE_URL", "http://example.test:8000")
    monkeypatch.setenv("PIPELINES_LITELLM_API_KEY", "from-env")
    monkeypatch.setenv("PIPELINES_S3_ACCESS_KEY", "from-env")
    monkeypatch.setenv("PIPELINES_S3_SECRET_KEY", "from-env")
    monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "from-env")
    settings = Settings()  # type: ignore[call-arg]
    assert settings.ea_base_url == "http://example.test:8000"
    assert settings.litellm_api_key.get_secret_value() == "from-env"


def test_a_plain_prefix_without_pipelines_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EA_BASE_URL", "http://should-not-be-read:8000")
    settings = _settings()
    assert settings.ea_base_url == "http://host.docker.internal:8000"


def test_secrets_are_never_shown_in_repr() -> None:
    settings = _settings()
    rendered = repr(settings)
    for value in REQUIRED_SECRETS.values():
        assert value not in rendered


def test_a_dotenv_in_the_working_directory_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`pipelines/.env` feeds docker compose, and holds keys `Settings` has no field for.

    Reading it would refuse to build (`extra="forbid"` on `LITELLM_DATABASE_URL`)
    and would let a developer's file leak into every test run from that directory.
    """
    (tmp_path / ".env").write_text(
        "LITELLM_DATABASE_URL=postgresql://litellm:x@db.invalid:5432/litellm\n"
        "PIPELINES_EA_BASE_URL=http://from-dotenv.invalid:8000\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    settings = _settings()

    assert settings.ea_base_url == "http://host.docker.internal:8000"


# --- The secrets of one flow are that flow's business (docs/adr/0090) ---------


def test_a_worker_that_serves_no_llm_flow_builds_without_the_llm_and_s3_keys() -> None:
    """`rafraichir-references` reaches EA only: no LiteLLM key, no MinIO key in production."""
    settings = Settings(ea_client_secret="ea-secret")  # type: ignore[arg-type]

    assert settings.litellm_api_key is None
    assert settings.s3_access_key is None
    assert settings.s3_secret_key is None


def test_an_empty_variable_is_an_absent_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stack passes `${VAR:-}` for a flow it does not serve: "" must not be a key."""
    monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
    monkeypatch.setenv("PIPELINES_LITELLM_API_KEY", "")

    assert Settings().litellm_api_key is None  # type: ignore[call-arg]


def test_require_returns_a_secret_that_is_there() -> None:
    assert _settings().require("litellm_api_key").get_secret_value() == "litellm-key"


def test_require_names_the_variable_that_is_missing() -> None:
    settings = Settings(ea_client_secret="ea-secret")  # type: ignore[arg-type]

    with pytest.raises(MissingSettingError, match="PIPELINES_LITELLM_API_KEY"):
        settings.require("litellm_api_key")


def test_require_refuses_a_name_that_is_not_a_setting() -> None:
    with pytest.raises(AttributeError):
        _settings().require("no_such_setting")


def test_the_flows_are_a_comma_separated_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
    monkeypatch.setenv("PIPELINES_FLOWS", " rafraichir-references , alimenter-catalogue,")

    assert Settings().flows == (  # type: ignore[call-arg]
        "rafraichir-references",
        "alimenter-catalogue",
    )


def test_an_empty_list_of_flows_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A worker serving nothing is a mistake, and Prefect's `serve()` would wait forever."""
    monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
    monkeypatch.setenv("PIPELINES_FLOWS", " , ")

    with pytest.raises(ValidationError, match="PIPELINES_FLOWS"):
        Settings()  # type: ignore[call-arg]


@pytest.mark.parametrize("variable", ["PIPELINES_CA_CERT", "PIPELINES_S3_CA_CERT"])
def test_the_ca_is_read_under_its_name_and_its_former_one(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    """The CA verifies Keycloak and the EA API too, not only MinIO: it lost its `S3_`."""
    monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
    monkeypatch.setenv(variable, "/etc/ssl/certs/infra-ca.pem")

    assert Settings().ca_cert == "/etc/ssl/certs/infra-ca.pem"  # type: ignore[call-arg]


def test_the_ca_is_given_by_its_field_name() -> None:
    assert _settings(ca_cert="/certs/ca.pem").ca_cert == "/certs/ca.pem"


def test_require_is_for_secrets_only() -> None:
    with pytest.raises(TypeError):
        _settings().require("ea_base_url")


def test_nothing_is_ignored_by_default() -> None:
    """docs/adr/0092: the discovery leaves out only what the deployment names."""
    assert _settings().discovery_ignore == ()


def test_the_ignore_list_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
    monkeypatch.setenv(
        "PIPELINES_DISCOVERY_IGNORE", "network:portail-svc-tache-*, image:ghcr.io/x/y"
    )

    assert Settings().discovery_ignore == (  # type: ignore[call-arg]
        "network:portail-svc-tache-*",
        "image:ghcr.io/x/y",
    )


@pytest.mark.parametrize("value", ["container:x", "network:", "network:a,,volume:b", "volume:a b"])
def test_an_ignore_list_that_does_not_read_stops_the_worker_naming_it(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """At start, not at four in the morning: the worker does not serve a list it cannot read."""
    monkeypatch.setenv("PIPELINES_EA_CLIENT_SECRET", "ea-secret")
    monkeypatch.setenv("PIPELINES_DISCOVERY_IGNORE", value)

    with pytest.raises(ValidationError, match="PIPELINES_DISCOVERY_IGNORE"):
        Settings()  # type: ignore[call-arg]
