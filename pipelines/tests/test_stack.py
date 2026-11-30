"""Guards on the Docker stack (compose, Dockerfile, LiteLLM) of docs/adr/0028.

Mirrors `backend/tests/unit/test_postgres_stack.py` and
`test_deploy_stack.py`: every invariant here is one whose breakage is silent —
the stack builds, starts, and is wrong.

* an unpinned image turns a rebuild into an unplanned upgrade nobody decided;
* a port published beyond loopback puts a secretless local stack on the LAN;
* a `prefect-server` tag that drifts from the client `prefect` version talks
  to a server the client was never tested against;
* a real model id in `pipelines/src/` is a second place a model name could be
  changed, and the one the alias (`Literal["smart", "fast"]`) exists to avoid.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import yaml

from pipelines.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINES = REPO_ROOT / "pipelines"
COMPOSE = PIPELINES / "docker-compose.yml"
DOCKERFILE = PIPELINES / "Dockerfile"
LITELLM_CONFIG = PIPELINES / "litellm.yaml"
UV_LOCK = PIPELINES / "uv.lock"
ENV_EXAMPLE = PIPELINES / ".env.example"
SRC = PIPELINES / "src"

PINNED_IMAGE = re.compile(r"^\S+:\S+@sha256:[0-9a-f]{64}$")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _compose() -> dict[str, object]:
    return yaml.safe_load(_text(COMPOSE))


def _services() -> dict[str, dict[str, object]]:
    services = _compose()["services"]
    assert isinstance(services, dict)
    return services


def _locked_prefect_version() -> str:
    lock = tomllib.loads(_text(UV_LOCK))
    for package in lock["package"]:
        if package["name"] == "prefect":
            version = package["version"]
            assert isinstance(version, str)
            return version
    raise AssertionError("prefect is not in pipelines/uv.lock")


def _environment(service: str) -> dict[str, object]:
    environment = _services()[service].get("environment", {})
    assert isinstance(environment, dict), f"{service}: environment must be a mapping"
    return environment


def _published_ports(service: dict[str, object]) -> list[str]:
    ports = service.get("ports", [])
    assert isinstance(ports, list)
    return [str(port) for port in ports]


# --- Files exist -------------------------------------------------------


def test_the_stack_files_are_committed() -> None:
    for path in (COMPOSE, DOCKERFILE, LITELLM_CONFIG, ENV_EXAMPLE, PIPELINES / ".dockerignore"):
        assert path.is_file(), f"missing {path.relative_to(REPO_ROOT)}"


def test_the_compose_project_is_named() -> None:
    assert _compose()["name"] == "ea-pipelines"


# --- Every image is pinned by tag and digest ----------------------------


def test_every_compose_image_is_pinned_by_tag_and_digest_except_the_local_build() -> None:
    services = _services()
    for name, service in services.items():
        if "image" not in service:
            assert "build" in service, f"{name} declares neither image nor build"
            continue
        image = service["image"]
        assert isinstance(image, str)
        assert PINNED_IMAGE.match(image), (name, image)


def test_the_worker_is_built_locally_rather_than_pulled() -> None:
    worker = _services()["worker"]
    assert worker.get("build") == "." or worker.get("build") == {"context": "."}
    assert "image" not in worker


def test_the_dockerfile_base_images_are_pinned_by_tag_and_digest() -> None:
    froms = re.findall(r"^FROM\s+(\S+)", _text(DOCKERFILE), re.M)
    assert froms, "the Dockerfile declares no FROM"
    for image in froms:
        assert PINNED_IMAGE.match(image), image


# --- Ports never leave loopback ------------------------------------------


def test_every_published_port_is_loopback_only() -> None:
    services = _services()
    any_port = False
    for name, service in services.items():
        for port in _published_ports(service):
            any_port = True
            assert port.startswith("127.0.0.1:"), (name, port)
    assert any_port, "no service publishes a port"


def test_the_worker_publishes_no_port() -> None:
    assert _published_ports(_services()["worker"]) == []


# --- The server tag follows the locked client version --------------------


def test_the_prefect_server_tag_matches_the_locked_client_version() -> None:
    image = _services()["prefect-server"]["image"]
    assert isinstance(image, str)
    match = re.match(r"^prefecthq/prefect:([0-9.]+)-python3\.12@sha256:[0-9a-f]{64}$", image)
    assert match, image
    assert match.group(1) == _locked_prefect_version()


# --- Secrets have no default, so a missing one refuses rather than invents ---


def test_the_required_secrets_have_no_default() -> None:
    compose = _text(COMPOSE)
    for variable in (
        "PREFECT_DATABASE_URL",
        "PREFECT_AUTH_STRING",
        "LITELLM_DATABASE_URL",
        "LITELLM_MASTER_KEY",
        "PIPELINES_LITELLM_API_KEY",
        "PIPELINES_S3_ACCESS_KEY",
        "PIPELINES_S3_SECRET_KEY",
        "PIPELINES_EA_CLIENT_SECRET",
        "INFRA_CA_CERT",
    ):
        assert f"${{{variable}:?" in compose, variable
        assert f"${{{variable}:-" not in compose, variable


# --- The worker gets what `Settings` reads, and no one else's secrets -------

INFRA_CA_IN_CONTAINER = "/etc/ssl/certs/infra-ca.pem"


def test_the_worker_reads_no_env_file() -> None:
    """`env_file: .env` would hand it every secret of the stack, not only its own."""
    assert "env_file" not in _services()["worker"]


def test_the_worker_receives_no_secret_of_the_other_services() -> None:
    environment = _environment("worker")
    for variable in (
        "ANTHROPIC_API_KEY",
        "LITELLM_MASTER_KEY",
        "LITELLM_DATABASE_URL",
        "PREFECT_DATABASE_URL",
    ):
        assert variable not in environment, variable
        for name, value in environment.items():
            assert variable not in str(value), (name, variable)


def test_the_worker_receives_every_setting() -> None:
    expected = {f"PIPELINES_{name.upper()}" for name in Settings.model_fields}
    assert expected <= set(_environment("worker"))


def test_the_infra_ca_is_mandatory_and_mounted_where_settings_reads_it() -> None:
    """An empty CA file (`/dev/null` mounted in its place) fails every HTTPS call to MinIO."""
    assert "/dev/null" not in _text(COMPOSE)
    volumes = _services()["worker"]["volumes"]
    assert isinstance(volumes, list)
    (mount,) = [str(volume) for volume in volumes if INFRA_CA_IN_CONTAINER in str(volume)]
    assert mount.startswith("${INFRA_CA_CERT:?"), mount
    assert mount.endswith(f":{INFRA_CA_IN_CONTAINER}:ro"), mount
    assert _environment("worker")["PIPELINES_CA_CERT"] == INFRA_CA_IN_CONTAINER
    assert not re.search(r"^PIPELINES_(S3_)?CA_CERT=", _text(ENV_EXAMPLE), re.M)


def test_the_prefect_ui_calls_the_api_on_loopback() -> None:
    """With `--host 0.0.0.0` the UI would otherwise call `http://0.0.0.0:4200/api`."""
    assert _environment("prefect-server")["PREFECT_UI_API_URL"] == "http://127.0.0.1:4200/api"


# --- LiteLLM exposes exactly the two aliases the pipeline is allowed to use --


def test_the_litellm_aliases_are_exactly_smart_and_fast() -> None:
    config = yaml.safe_load(_text(LITELLM_CONFIG))
    names = {entry["model_name"] for entry in config["model_list"]}
    assert names == {"smart", "fast"}


def test_litellm_settings_retry_and_timeout_and_master_key() -> None:
    config = yaml.safe_load(_text(LITELLM_CONFIG))
    assert config["litellm_settings"]["num_retries"] == 2
    assert config["litellm_settings"]["request_timeout"] == 300
    # A `response_format` LiteLLM silently dropped for a model it does not know
    # would hand the pipeline free text instead of the strict schema it asked for.
    assert config["litellm_settings"]["drop_params"] is False
    assert config["general_settings"]["master_key"] == "os.environ/LITELLM_MASTER_KEY"


# --- No real model id ever appears where the code lives -------------------


def test_no_real_model_id_appears_under_src() -> None:
    forbidden = ("claude-", "gpt-", "anthropic/", "openai/")
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in text, (path, needle)


# --- The deployed stack: `prefect` and `worker` in `deploy/ea.stack.yml` (docs/adr/0090) ----

DEPLOYED = REPO_ROOT / "deploy" / "ea.stack.yml"
#: What the worker may receive beside its own `PIPELINES_*`: the address of its
#: Prefect server and the string that opens it.
PREFECT_CLIENT = {"PREFECT_API_URL", "PREFECT_API_AUTH_STRING"}
#: The API's secrets. The worker reaches EA through the API, never past it.
THE_API_SECRETS = (
    "EA_POSTGRES_PASSWORD",
    "EA_S3_SECRET_KEY",
    "EA_S3_ACCESS_KEY",
    "EA_EXTERNAL_TOKENS",
)


def _deployed() -> dict[str, object]:
    return yaml.safe_load(_text(DEPLOYED))


def _deployed_service(name: str) -> dict[str, object]:
    services = _deployed()["services"]
    assert isinstance(services, dict)
    service = services[name]
    assert isinstance(service, dict)
    return service


def _deployed_environment(name: str) -> dict[str, str]:
    environment = _deployed_service(name).get("environment", {})
    assert isinstance(environment, dict)
    return {key: str(value) for key, value in environment.items()}


def _settings_variables() -> set[str]:
    """Every variable `Settings` reads: `PIPELINES_<FIELD>`, and each alias it declares."""
    variables = {f"PIPELINES_{name.upper()}" for name in Settings.model_fields}
    for info in Settings.model_fields.values():
        choices = getattr(info.validation_alias, "choices", [])
        variables |= {str(c).upper() for c in choices if str(c).upper().startswith("PIPELINES_")}
    return variables


def test_the_deployed_prefect_is_the_server_the_local_stack_pins() -> None:
    """Same tag (the locked client version) and the same digest: one server, tested once."""
    assert _deployed_service("prefect")["image"] == _services()["prefect-server"]["image"]


def test_neither_prefect_nor_the_worker_publishes_a_port() -> None:
    """No vhost, no port: the runs are read in the artifacts, a run is started by `docker exec`."""
    for name in ("prefect", "worker"):
        assert "ports" not in _deployed_service(name), name


def test_the_deployed_prefect_keeps_its_state_in_sqlite_on_its_own_volume() -> None:
    """Not the Infra's Prefect (its token is root on the laptop), not its `prefect` database."""
    prefect = _deployed_service("prefect")
    environment = _deployed_environment("prefect")

    assert "PREFECT_API_DATABASE_CONNECTION_URL" not in environment
    assert "PREFECT_SERVER_DATABASE_CONNECTION_URL" not in environment
    assert environment["PREFECT_HOME"] == "/var/lib/prefect"
    assert prefect["volumes"] == ["ea-prefect-data:/var/lib/prefect"]
    volumes = _deployed()["volumes"]
    assert isinstance(volumes, dict) and "ea-prefect-data" in volumes


def test_the_deployed_prefect_and_its_worker_share_one_required_auth_string() -> None:
    server = _deployed_environment("prefect")["PREFECT_SERVER_API_AUTH_STRING"]
    client = _deployed_environment("worker")["PREFECT_API_AUTH_STRING"]

    assert server.startswith("${EA_PREFECT_AUTH_STRING:?"), server
    assert client.startswith("${EA_PREFECT_AUTH_STRING:?"), client


def test_the_deployed_prefect_is_off_the_shared_network() -> None:
    """Only the worker talks to it, never another container of the mini's infra-net."""
    assert _deployed_service("prefect")["networks"] == {"default": {"aliases": ["ea-prefect"]}}
    assert _deployed_environment("worker")["PREFECT_API_URL"] == "http://ea-prefect:4200/api"


def test_only_prefect_and_the_worker_share_the_stack_network() -> None:
    """The API and the SPA stay on infra-net alone: nothing else reaches Prefect."""
    services = _deployed()["services"]
    assert isinstance(services, dict)
    on_default = {name for name, service in services.items() if "default" in service["networks"]}

    assert on_default == {"prefect", "worker"}


def test_the_deployed_worker_receives_only_its_own_settings_and_its_prefect() -> None:
    environment = _deployed_environment("worker")
    settings = _settings_variables()

    for name in environment:
        assert name in PREFECT_CLIENT or name in settings, name
    assert "env_file" not in _deployed_service("worker")


def test_the_deployed_worker_never_receives_a_secret_of_the_api() -> None:
    for name, value in _deployed_environment("worker").items():
        for secret in THE_API_SECRETS:
            assert secret not in name and secret not in value, (name, secret)


def test_the_deployed_worker_requires_its_client_secret() -> None:
    secret = _deployed_environment("worker")["PIPELINES_EA_CLIENT_SECRET"]

    assert secret.startswith("${PIPELINES_EA_CLIENT_SECRET:?"), secret


def test_the_deployed_worker_serves_by_default_only_what_it_has_settings_for() -> None:
    """The default list must start with the variables the stack hands over: none missing."""
    from pipelines.registry import REGISTRY

    flows = _deployed_environment("worker")["PIPELINES_FLOWS"]
    match = re.fullmatch(r"\$\{PIPELINES_FLOWS:-([a-z,-]+)\}", flows)
    assert match, flows
    assert match.group(1) == "rafraichir-references"
    passed = set(_deployed_environment("worker"))
    for name in match.group(1).split(","):
        for setting in REGISTRY[name].requires:
            assert f"PIPELINES_{setting.upper()}" in passed, (name, setting)


def test_the_deployed_worker_reaches_the_api_by_its_alias_and_keycloak_on_the_laptop() -> None:
    worker = _deployed_service("worker")
    environment = _deployed_environment("worker")

    assert environment["PIPELINES_EA_BASE_URL"] == "http://ea-api:8000"
    assert "ea-api" in str(_deployed_service("api")["networks"])
    assert set(worker["networks"]) == {"default", "infra-net"}  # type: ignore[arg-type]
    assert worker["extra_hosts"] == [
        "keycloak.famillelallier.net:192.168.2.10",
        "inventaire.infra.famillelallier.net:192.168.2.10",
    ]


def test_the_deployed_worker_reads_the_inventory_on_the_vhost_its_ca_signs() -> None:
    """docs/adr/0092: the Infra's facade, by the name its certificate carries, pinned to NGINX."""
    environment = _deployed_environment("worker")

    assert environment["PIPELINES_INVENTORY_URL"] == "https://inventaire.infra.famillelallier.net"
    assert Settings.model_fields["inventory_url"].default == environment["PIPELINES_INVENTORY_URL"]


def test_the_inventory_token_is_optional_in_the_stack_and_never_has_a_value_there() -> None:
    """Without it the stack still deploys; the registry refuses the flow if it is served."""
    assert (
        _deployed_environment("worker")["PIPELINES_INVENTORY_TOKEN"]
        == "${PIPELINES_INVENTORY_TOKEN:-}"
    )


def test_the_scheduled_discovery_is_a_dry_run_unless_the_stack_says_otherwise() -> None:
    """Read the artifact of a dry run in production first, then switch without a commit."""
    environment = _deployed_environment("worker")

    assert environment["PIPELINES_DISCOVERY_DRY_RUN"] == "${PIPELINES_DISCOVERY_DRY_RUN:-true}"
    assert Settings.model_fields["discovery_dry_run"].default is True
    assert environment["PIPELINES_DRIFT_GRACE_DAYS"] == "${PIPELINES_DRIFT_GRACE_DAYS:-2}"
    assert environment["PIPELINES_DRIFT_MAX_RATIO"] == "${PIPELINES_DRIFT_MAX_RATIO:-0.3}"
    assert Settings.model_fields["drift_grace_days"].default == 2
    assert Settings.model_fields["drift_max_ratio"].default == 0.3


def test_the_deployed_discovery_ignores_nothing_unless_the_stack_says_otherwise() -> None:
    """docs/adr/0092, « Exclusions »: the list is OpenBao's to state, empty by default."""
    environment = _deployed_environment("worker")

    assert environment["PIPELINES_DISCOVERY_IGNORE"] == "${PIPELINES_DISCOVERY_IGNORE:-}"
    assert Settings.model_fields["discovery_ignore"].default == ()


def test_the_deployed_worker_trusts_the_infra_ca_from_git() -> None:
    worker = _deployed_service("worker")

    assert _deployed_environment("worker")["PIPELINES_CA_CERT"] == INFRA_CA_IN_CONTAINER
    assert worker["configs"] == [{"source": "infra-ca", "target": INFRA_CA_IN_CONTAINER}]


def test_the_deployed_worker_waits_for_a_healthy_prefect() -> None:
    assert _deployed_service("worker")["depends_on"] == {
        "prefect": {"condition": "service_healthy"}
    }
    assert "healthcheck" in _deployed_service("prefect")


def test_the_dockerfile_runs_the_registry() -> None:
    assert 'CMD ["python", "-m", "pipelines"]' in _text(DOCKERFILE)


def test_the_worker_runs_the_python_its_prefect_server_runs() -> None:
    """The lock's wheels are known to exist for the server's Python, not for any newer one.

    A Dependabot bump to `python:3.15-slim` built nothing: `asyncpg`, which
    `prefect` pulls in, had no wheel for 3.15 and the slim image has no compiler.
    """
    server = _services()["prefect-server"]["image"]
    assert isinstance(server, str)
    server_python = re.search(r"-python(\d+\.\d+)@", server)
    (base,) = re.findall(r"^FROM\s+python:(\d+\.\d+)", _text(DOCKERFILE), re.M)
    assert server_python and base == server_python.group(1), (base, server)
