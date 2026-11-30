"""Guards on the deployment files themselves.

The shared database is the `postgres` service of the Infra stack (docs/adr/0029).
What is left to guard here is worth failing a build over, because it is silent
when broken:

* `docker-compose.yml` must hold nothing but the throwaway PostgreSQL the
  integration tests migrate up and down — since docs/adr/0033 there is no
  graph database left anywhere in this repository.
* `backend/Dockerfile` copies a venv from its build stage into its runtime
  stage, and a venv only works under the Python that built it. A runtime image
  one minor version ahead builds cleanly, then dies at start on
  `No module named 'alembic'` — which is what a Dependabot bump of one `FROM`
  did.
* `deploy/ea.stack.yml` must hand the API the Infra CA, or it cannot fetch
  the realm's signing keys and refuses to boot.
* The stack builds nothing: a Portainer *Agent* environment cannot run a
  BuildKit build (docs/adr/0079). GitHub Actions builds both images, the SPA
  for the realm — Vite writes it into the bundle (docs/adr/0032) — and the
  stack pulls them from GHCR, pinned by digest.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from ea.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE = REPO_ROOT / "docker-compose.yml"
BACKEND_DOCKERFILE = REPO_ROOT / "backend" / "Dockerfile"
STACK = REPO_ROOT / "deploy" / "ea.stack.yml"


def _stack_service(name: str) -> str:
    """One service's block of the deployed stack, without its comments.

    From `  name:` to the next key at the same indentation, so a value found
    here belongs to that service and not to its neighbour.
    """
    lines = [
        line
        for line in STACK.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]
    start = lines.index(f"  {name}:")
    end = next(
        (i for i in range(start + 1, len(lines)) if re.match(r"^\S|^  \S", lines[i])),
        len(lines),
    )
    return "\n".join(lines[start:end])


def api_environment() -> dict[str, str]:
    """The `api` service's `environment:` block, one key to its raw value.

    Surrounding quotes are stripped, like the inline `setting()` below; a
    `${VAR:-default}` or `${VAR:?message}` expression has none to strip.
    """
    api = _stack_service("api")
    return {
        key: value.strip("\"'") for key, value in re.findall(r"^\s+(EA_\S+):\s*(.+)$", api, re.M)
    }


def _compose_declarations() -> str:
    """The compose file without its comments, which are expected to explain."""
    return "\n".join(
        line
        for line in COMPOSE.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )


def _published_ports() -> list[str]:
    """Every `- "host:container"` entry, quotes stripped."""
    return [
        match.group(1)
        for match in re.finditer(r'^\s*-\s*"([^"]*:\d+)"\s*$', _compose_declarations(), re.M)
    ]


def test_every_local_container_listens_on_loopback_only() -> None:
    """It carries a disposable password in clear; the LAN must not reach it."""
    ports = _published_ports()

    assert ports, "the compose file publishes nothing"
    assert all(port.startswith("127.0.0.1:") for port in ports), ports


def test_no_graph_database_is_left_in_the_deployment_files() -> None:
    """The graph lives in PostgreSQL since docs/adr/0033; Neo4j must not creep back."""
    for path in (COMPOSE, STACK, REPO_ROOT / ".github" / "workflows" / "ci.yml"):
        declarations = "\n".join(
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        )
        assert "neo4j" not in declarations.lower(), path


def test_the_api_image_runs_the_python_its_venv_was_built_for() -> None:
    """The build stage's `uv:…-python3.12` and the runtime's `python:3.12.x` agree.

    The venv's packages sit under `lib/python3.12/`; a runtime Python of another
    minor version does not look there, and every import fails at start.
    """
    images = re.findall(r"^FROM\s+(\S+)", BACKEND_DOCKERFILE.read_text(encoding="utf-8"), re.M)
    versions = [re.search(r"python:?(\d+\.\d+)", image) for image in images]

    assert len(images) == 2, images
    assert all(versions), f"no Python version in {images}"
    assert len({match.group(1) for match in versions if match}) == 1, images


def test_the_deployed_api_verifies_tokens_with_the_infra_ca_mounted_read_only() -> None:
    api = _stack_service("api")

    assert re.search(r"^\s+EA_AUTH_CA_CERT: /etc/ssl/certs/infra-ca\.pem\s*$", api, re.M), api
    assert re.search(r"^\s+target: /etc/ssl/certs/infra-ca\.pem\s*$", api, re.M), api
    enabled = re.search(r"^\s+EA_AUTH_ENABLED:\s*(\S+)\s*$", api, re.M)
    assert enabled is None or enabled.group(1).strip("\"'") == "true", enabled


def test_the_deployed_api_serves_mcp_under_the_vhost_it_is_reached_by() -> None:
    """LibreChat calls `/api/mcp` through the Infra NGINX (docs/adr/0034).

    Behind the proxy every peer is NGINX, so remote clients are allowed and the
    token is the barrier — auth staying on is the test above. The `Host` NGINX
    forwards and the resource the 401 advertises are both the vhost's name, the
    one `EA_CORS_ORIGINS` already names: a drift between them is a 421, or a
    login that discovers nothing.
    """
    api = _stack_service("api")

    def setting(name: str) -> str:
        found = re.search(rf"^\s+{name}:\s*(\S+)\s*$", api, re.M)
        assert found, f"{name} is not set in {api}"
        return found.group(1).strip("\"'")

    hostname = setting("EA_CORS_ORIGINS").removeprefix("https://")
    assert setting("EA_MCP_ENABLED") == "true"
    assert setting("EA_MCP_ALLOW_REMOTE_CLIENTS") == "true"
    assert setting("EA_MCP_ALLOWED_HOSTS") == hostname
    assert setting("EA_MCP_RESOURCE_URL") == f"https://{hostname}/api/mcp"


IMAGES_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "images.yml"
DEPLOY_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "deploy.yml"
REGISTRY_IMAGE = "ghcr.io/nicolaslallier/ea"


def test_the_spa_image_is_built_for_the_realm() -> None:
    """Vite writes these three into the bundle: the workflow that builds it passes them."""
    workflow = _code(IMAGES_WORKFLOW)

    assert "VITE_API_BASE_URL=/api" in workflow
    assert "VITE_AUTH_AUTHORITY=https://keycloak.famillelallier.net/realms/ea" in workflow
    assert "VITE_AUTH_CLIENT_ID=ea-spa" in workflow


@pytest.mark.parametrize(
    ("service", "image"), [("api", "backend"), ("web", "frontend"), ("worker", "pipelines")]
)
def test_the_stack_pulls_each_image_from_ghcr_pinned_by_digest(service: str, image: str) -> None:
    """The mini is a Portainer Agent environment: compose cannot build there (docs/adr/0079)."""
    block = _stack_service(service)
    variable = f"EA_{image.upper()}_DIGEST"

    assert re.search(
        rf"^    image: {re.escape(REGISTRY_IMAGE)}-{image}:\$\{{EA_IMAGE_TAG:-latest\}}"
        rf"@\$\{{{variable}:\?[^}}]+\}}$",
        block,
        re.M,
    ), block
    assert "build:" not in block
    assert "pull_policy: build" not in block


def test_the_stack_builds_nothing() -> None:
    stack = _code(STACK)

    assert not re.search(r"^\s+build:", stack, re.M)
    assert "pull_policy: build" not in stack


def test_the_images_are_built_on_github_hosted_runners_for_both_arches() -> None:
    """The mini is arm64, the laptop amd64; native runners, no emulation."""
    workflow = _code(IMAGES_WORKFLOW)

    assert "self-hosted" not in workflow
    assert "pull_request" not in workflow
    assert "ubuntu-24.04-arm" in workflow and "ubuntu-latest" in workflow
    assert "component: [backend, frontend, pipelines]" in workflow
    assert f"IMAGE: {REGISTRY_IMAGE}" in workflow
    assert "packages: write" in workflow
    # `latest` and the immutable `sha-<commit>` the deploy resolves.
    assert ":latest" in workflow and ":sha-${GITHUB_SHA}" in workflow


def test_the_images_workflow_pins_third_party_actions_by_commit() -> None:
    """It holds `packages: write`: a moved tag of a third party would publish for us."""
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)(.*)$", _code(IMAGES_WORKFLOW), re.M)

    assert uses
    for action, comment in uses:
        if action.startswith("actions/"):
            continue
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", action), action
        assert re.match(r"\s+# v\d+\.\d+\.\d+$", comment), (action, comment)


def test_the_deploy_follows_the_images_and_never_a_pull_request() -> None:
    workflow = _code(DEPLOY_WORKFLOW)

    assert "workflow_run:" in workflow and "workflows: [Images]" in workflow
    assert "github.event.workflow_run.conclusion == 'success'" in workflow
    assert "github.event.workflow_run.event == 'push'" in workflow
    assert "HEAD_SHA: ${{ github.event.workflow_run.head_sha }}" in workflow
    assert 'EA_IMAGE_TAG="${HEAD_SHA:+sha-$HEAD_SHA}"' in workflow
    assert "pull_request" not in workflow


def test_the_deployed_api_keeps_its_files_in_the_seaweedfs_of_the_laptop() -> None:
    """The object store is the laptop's SeaweedFS, in plain HTTP over the LAN.

    The Mac mini is not on the laptop's `infra-net`, so the service name `s3`
    resolves to nothing there (docs/adr/0078). See also docs/adr/0036 and 0056.
    """
    env = api_environment()

    assert env["EA_S3_ENABLED"] == "true"
    assert env["EA_S3_ENDPOINT"] == "${EA_S3_ENDPOINT:-192.168.2.10:8333}"
    assert env["EA_S3_SECURE"] == "false"
    assert env["EA_S3_BUCKET"] == "${EA_S3_BUCKET:-ea-catalogue}"
    assert env["EA_S3_ACCESS_KEY"].startswith("${EA_S3_ACCESS_KEY:?")
    assert env["EA_S3_SECRET_KEY"].startswith("${EA_S3_SECRET_KEY:?")


def test_the_stack_publishes_the_two_ports_the_laptop_nginx_calls() -> None:
    """Le vhost ea.conf d'Infra appelle ces deux ports sur le mini (docs/adr/0078)."""
    assert '- "${EA_API_PORT:-8301}:8000"' in _stack_service("api")
    assert '- "${EA_WEB_PORT:-8300}:80"' in _stack_service("web")


def test_the_deployed_api_reaches_the_laptop_over_the_lan() -> None:
    api = _stack_service("api")

    assert api_environment()["EA_POSTGRES_HOST"] == "${EA_POSTGRES_HOST:-192.168.2.10}"
    assert '- "keycloak.famillelallier.net:192.168.2.10"' in api


def test_the_deployed_api_embeds_with_the_ollama_of_the_cluster() -> None:
    """The stack's own default is Ollama on 192.168.2.10:11434 (docs/adr/0040).

    A wrong default is what made `deploy/ea.env` — not versioned, one per
    machine — the only place the real address was written, and then the only
    place it could drift. docs/adr/0038 fixed the machine and left the port
    wrong, which cost a second failed deployment: the stack's default was
    finally right about *where*, so `deploy/ea.env` stopped overriding it, and
    every container then probed a closed port.
    """
    env = api_environment()

    assert (
        env["EA_EMBEDDINGS_BASE_URL"] == "${EA_EMBEDDINGS_BASE_URL:-http://192.168.2.10:11434/v1}"
    )


def test_the_deployed_api_receives_the_review_and_quality_settings() -> None:
    """docs/adr/0082: both are read by the API, so the stack must hand them over - with a
    default, never `:?`, so a vault that does not hold them yet still deploys."""
    env = api_environment()

    assert env["EA_QUALITY_REQUIRED"] == "${EA_QUALITY_REQUIRED:-{}}"
    assert env["EA_APPROVAL_SEPARATION"] == "${EA_APPROVAL_SEPARATION:-true}"


@pytest.mark.parametrize(
    ("value", "required"),
    [
        ("{}", {}),
        ('{"principle":["statement","rationale"]}', {"principle": ["statement", "rationale"]}),
    ],
)
def test_the_stack_default_for_quality_required_is_one_the_settings_accept(
    monkeypatch: pytest.MonkeyPatch, value: str, required: dict[str, list[str]]
) -> None:
    """An empty string is refused by `Settings`: the stack's default is `{}`, nothing required."""
    monkeypatch.setenv("EA_QUALITY_REQUIRED", value)

    assert Settings(debug=True, postgres_enabled=False).quality_required == required


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None, reason="bash ou jq absent"
)
def test_the_portainer_script_passes_its_own_selftest() -> None:
    """`scripts/portainer-stack.sh selftest` reads no file of this machine.

    It covers the two pure functions the deployment leans on: the env file it
    turns into stack variables, and the overrides it names before deploying —
    a default corrected in the repo is worth nothing while a line of
    `deploy/ea.env` quietly covers it (docs/adr/0038).
    """
    done = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "portainer-stack.sh"), "selftest"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr or done.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash absent")
def test_the_portainer_script_knows_how_to_restart_the_stack() -> None:
    """`restart` is a command of the script, and its usage says so.

    Nothing re-probes a degraded store (docs/adr/0037): the API reads its
    configuration and probes MinIO and the embedder once, at boot. Bringing a
    fixed store back therefore means restarting the containers — an operation
    the repository named in prose and offered nowhere.
    """
    done = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "portainer-stack.sh"), "commande-inconnue"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode != 0
    assert "up|down|restart|delete|selftest" in done.stderr


def test_the_makefile_offers_that_restart() -> None:
    """`make app-restart` exists, is phony, and drives Portainer.

    Reads go through `docker compose -p ea`, writes through Portainer's API so
    it stays the stack's owner (docs/adr/0027) — restarting is a write.
    """
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")

    assert re.search(r"^app-restart:.*##", makefile, re.MULTILINE)
    assert "app-up app-down app-restart app-delete" in makefile  # la liste .PHONY
    assert re.search(r"^app-restart:.*\n\t\$\(PORTAINER_STACK\) restart$", makefile, re.MULTILINE)


# --- Le runner appelle Portainer par son URL (docs/adr/0045) -----------------

PORTAINER_SCRIPT = REPO_ROOT / "scripts" / "portainer-stack.sh"
THE_KEY = "ptr_SECRET_KEY_0123"
THE_URL = "https://portainer.example.test"
BACKEND_DIGEST = "sha256:" + "a" * 64
FRONTEND_DIGEST = "sha256:" + "b" * 64
PIPELINES_DIGEST = "sha256:" + "e" * 64

needs_tools = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None, reason="bash ou jq absent"
)


def _run_portainer(
    tmp_path: Path,
    *,
    env: dict[str, str],
    docker_ok: bool = False,
    command: str = "delete",
    stacks: str = "[]",
) -> tuple[subprocess.CompletedProcess[str], list[str], bool]:
    """Run `command` with a fake curl and a fake docker first on PATH.

    Returns the process, the arguments of every curl call, and whether docker ran.
    `$CA` in a value is replaced by a real (dummy) file.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(
        '#!/bin/sh\necho "$*" >>"$CALLS"\n'
        'case "$*" in\n'
        # GHCR: an anonymous token, then the digest of a tag, per image.
        '*"https://ghcr.io/token"*) echo \'{"token":"anonymous"}\';;\n'
        '*"https://ghcr.io/v2/"*) [ -n "$FAKE_GHCR_DOWN" ] && exit 22\n'
        '  case "$*" in *ea-backend*) d="$BACKEND_DIGEST";;\n'
        '  *ea-pipelines*) d="$PIPELINES_DIGEST";; *) d="$FRONTEND_DIGEST";; esac\n'
        "  printf 'HTTP/2 200\\r\\nDocker-Content-Digest: %s\\r\\n\\r\\n' \"$d\";;\n"
        "*) { cat; printf '\\n\\036\\n'; } >>\"$BODIES\"\n"
        '  case "$*" in\n*"/api/endpoints"*) echo \'[{"Type":1,"Id":1}]\';;\n'
        '  *"-X GET"*"/api/stacks") printf %s "$FAKE_STACKS";;\n  *) echo "[]";;\n  esac;;\n'
        "esac\n"
    )
    (bin_dir / "docker").write_text(
        '#!/bin/sh\ntouch "$DOCKER_RAN"\n' + ("exit 0\n" if docker_ok else "exit 1\n")
    )
    # `up` names the commit of main it deploys: no test asks GitHub.
    (bin_dir / "git").write_text("#!/bin/sh\nexit 1\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    ca = tmp_path / "ca.crt"
    ca.write_text("x")
    full = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "CALLS": str(tmp_path / "calls"),
        "DOCKER_RAN": str(tmp_path / "docker-ran"),
        "PORTAINER_API_KEY": THE_KEY,
        "FAKE_STACKS": stacks,
        "BODIES": str(tmp_path / "bodies"),
        "BACKEND_DIGEST": BACKEND_DIGEST,
        "FRONTEND_DIGEST": FRONTEND_DIGEST,
        "PIPELINES_DIGEST": PIPELINES_DIGEST,
        **{k: v.replace("$CA", str(ca)) for k, v in env.items()},
    }
    done = subprocess.run(
        ["bash", str(PORTAINER_SCRIPT), command],
        capture_output=True,
        text=True,
        check=False,
        env=full,
    )
    calls_file = tmp_path / "calls"
    calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    return done, calls, (tmp_path / "docker-ran").exists()


@needs_tools
def test_with_a_url_the_script_calls_curl_directly_and_never_docker(tmp_path: Path) -> None:
    done, calls, docker_ran = _run_portainer(
        tmp_path, env={"PORTAINER_URL": THE_URL + "/", "PORTAINER_CA_CERT": "$CA"}
    )

    assert done.returncode == 0, done.stderr
    assert not docker_ran
    assert calls and all(f"{THE_URL}/api/" in c for c in calls)
    assert all("--cacert" in c and " -k " not in f" {c} " for c in calls)
    assert THE_KEY not in "".join(calls) + done.stdout + done.stderr


@needs_tools
def test_without_a_url_the_script_keeps_the_docker_curl(tmp_path: Path) -> None:
    done, calls, docker_ran = _run_portainer(tmp_path, env={}, docker_ok=True)

    assert docker_ran
    assert calls == []
    assert THE_KEY not in done.stdout + done.stderr


@needs_tools
@pytest.mark.parametrize("url", ["http://portainer.example.test", "portainer.example.test"])
def test_a_url_that_is_not_https_is_refused(tmp_path: Path, url: str) -> None:
    done, calls, docker_ran = _run_portainer(
        tmp_path, env={"PORTAINER_URL": url, "PORTAINER_CA_CERT": "$CA"}
    )

    assert done.returncode != 0 and "https://" in done.stderr
    assert calls == [] and not docker_ran


@needs_tools
def test_https_without_a_ca_is_refused_unless_insecure_is_explicit(tmp_path: Path) -> None:
    done, calls, docker_ran = _run_portainer(tmp_path, env={"PORTAINER_URL": THE_URL})
    assert done.returncode != 0 and "PORTAINER_INSECURE=1" in done.stderr
    assert calls == [] and not docker_ran

    loose = tmp_path / "loose"
    loose.mkdir()
    done, calls, _ = _run_portainer(
        loose, env={"PORTAINER_URL": THE_URL, "PORTAINER_INSECURE": "1"}
    )
    assert done.returncode == 0, done.stderr
    assert "AVERTISSEMENT" in done.stderr
    assert calls and all(" -k " in f" {c} " for c in calls)
    assert THE_KEY not in "".join(calls) + done.stdout + done.stderr


@needs_tools
def test_infra_ca_cert_is_enough_to_verify(tmp_path: Path) -> None:
    done, calls, _ = _run_portainer(
        tmp_path, env={"PORTAINER_URL": THE_URL, "INFRA_CA_CERT": "$CA"}
    )

    assert done.returncode == 0, done.stderr
    assert calls and all("--cacert" in c for c in calls)


# --- La stack ne se pilote que sur le Mac mini (docs/adr/0078) ---------------

VERIFIED = {"PORTAINER_URL": THE_URL, "PORTAINER_CA_CERT": "$CA"}
ON_THE_MINI = '[{"Id":50,"Name":"ea","EndpointId":7,"Status":1}]'
ON_THE_LAPTOP = '[{"Id":51,"Name":"ea","EndpointId":3,"Status":1}]'
ON_BOTH = ON_THE_MINI[:-1] + "," + ON_THE_LAPTOP[1:]


@needs_tools
def test_by_default_the_stack_is_driven_on_the_mac_mini(tmp_path: Path) -> None:
    done, calls, _ = _run_portainer(tmp_path, env=VERIFIED, stacks=ON_THE_MINI)

    assert done.returncode == 0, done.stderr
    assert any("/api/stacks/50?endpointId=7" in c for c in calls)
    assert not any("/api/endpoints" in c for c in calls)


@needs_tools
@pytest.mark.parametrize(
    ("command", "stacks"),
    [
        ("down", ON_THE_LAPTOP),
        ("restart", ON_THE_LAPTOP),
        ("delete", ON_THE_LAPTOP),
        ("down", ON_BOTH),
        ("restart", ON_BOTH),
    ],
)
def test_a_stack_declared_elsewhere_stops_the_script(
    tmp_path: Path, command: str, stacks: str
) -> None:
    done, calls, _ = _run_portainer(tmp_path, env=VERIFIED, command=command, stacks=stacks)

    assert done.returncode != 0
    assert "environnement 3" in done.stderr
    assert not any(f"-X {m} " in c for c in calls for m in ("POST", "PUT", "DELETE"))


@needs_tools
def test_a_duplicate_can_be_deleted_as_the_refusal_says(tmp_path: Path) -> None:
    """With `ea` on both, refusing `delete` too would leave no command to get out."""
    done, calls, _ = _run_portainer(
        tmp_path, env={**VERIFIED, "PORTAINER_ENDPOINT_ID": "3"}, stacks=ON_BOTH
    )

    assert done.returncode == 0, done.stderr
    deletes = [c for c in calls if "-X DELETE " in c]
    assert len(deletes) == 1 and "/api/stacks/51?endpointId=3" in deletes[0]


@needs_tools
def test_the_environment_variable_overrides_the_target(tmp_path: Path) -> None:
    done, calls, _ = _run_portainer(
        tmp_path, env={**VERIFIED, "PORTAINER_ENDPOINT_ID": "3"}, stacks=ON_THE_LAPTOP
    )

    assert done.returncode == 0, done.stderr
    assert any("/api/stacks/51?endpointId=3" in c for c in calls)


@needs_tools
def test_a_shared_key_file_cannot_retarget_the_stack(tmp_path: Path) -> None:
    key_file = tmp_path / "portainer.env"
    key_file.write_text(f"PORTAINER_API_KEY={THE_KEY}\nPORTAINER_ENDPOINT_ID=3\n")
    done, calls, _ = _run_portainer(
        tmp_path,
        env={**VERIFIED, "PORTAINER_API_KEY": "", "PORTAINER_ENV_FILE": str(key_file)},
        stacks=ON_THE_MINI,
    )

    assert done.returncode == 0, done.stderr
    assert any("endpointId=7" in c for c in calls)


def test_the_script_is_valid_bash_and_never_traces() -> None:
    text = _code(PORTAINER_SCRIPT)

    assert "set -x" not in text and "set -o xtrace" not in text
    if shutil.which("shellcheck"):
        cmd = ["shellcheck", "-S", "error", str(PORTAINER_SCRIPT)]
    elif shutil.which("bash"):
        cmd = ["bash", "-n", str(PORTAINER_SCRIPT)]
    else:
        pytest.skip("ni shellcheck ni bash")
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def _code(path: Path) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def test_the_runner_no_longer_holds_the_docker_socket_and_the_workflow_agrees() -> None:
    """The socket was there for the curl container only (docs/adr/0045)."""
    compose = _code(REPO_ROOT / "docker-compose.runner.yml")
    workflow = _code(REPO_ROOT / ".github" / "workflows" / "deploy.yml")

    assert "docker.sock" not in compose
    assert "/etc/ea/infra-ca.crt:ro" in compose
    assert "PORTAINER_URL:" in workflow
    assert "PORTAINER_CA_CERT: /etc/ea/infra-ca.crt" in workflow
    assert "docker " not in workflow
    assert "pull_request" not in workflow


def test_the_deployed_api_takes_the_third_party_targets_from_optional_variables() -> None:
    """A token in the stack file would be committed; an empty one must not block `app-up`."""
    environment = api_environment()

    for name in ("EA_EXTERNAL_TARGETS", "EA_EXTERNAL_TOKENS", "EA_EXTERNAL_CA_CERT"):
        assert environment[name] == "${" + name + ":-}", name


def test_no_third_party_secret_or_host_is_written_in_the_stack_or_its_example() -> None:
    text = (REPO_ROOT / "deploy" / "ea.stack.yml").read_text(encoding="utf-8")
    example = (REPO_ROOT / "deploy" / "ea.env.example").read_text(encoding="utf-8")

    assert "api.github.com" not in text
    assert "ghp_" not in text + example
    assert "github_pat_" not in text + example
    assert "EA_EXTERNAL_TOKENS=\n" in example


def test_the_ca_is_inlined_and_matches_the_file_in_git() -> None:
    # `file:` is a bind mount the host daemon resolves: Portainer's clone is not there.
    import yaml

    stack = yaml.safe_load((STACK).read_text())
    config = stack["configs"]["infra-ca"]
    assert "file" not in config
    assert config["content"].strip() == (REPO_ROOT / "deploy" / "infra-ca.crt").read_text().strip()


# --- Les images viennent de GHCR, épinglées par digest (docs/adr/0079) --------

REQUIRED_VARIABLES = (
    "EA_POSTGRES_PASSWORD=pw\nEA_S3_ACCESS_KEY=ea\nEA_S3_SECRET_KEY=s3\n"
    "PIPELINES_EA_CLIENT_SECRET=cs\nEA_PREFECT_AUTH_STRING=admin:pf\n"
)


def _up(
    tmp_path: Path, *, env_file: str = REQUIRED_VARIABLES, env: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], list[str], list[dict[str, object]]]:
    """`up` against the mini's existing stack; returns the process, curl calls and JSON bodies."""
    import json

    stack_env = tmp_path / "ea.env"
    stack_env.write_text(env_file)
    done, calls, _ = _run_portainer(
        tmp_path,
        env={**VERIFIED, "EA_STACK_ENV": str(stack_env), **(env or {})},
        command="up",
        stacks=ON_THE_MINI,
    )
    bodies_file = tmp_path / "bodies"
    chunks = bodies_file.read_text().split("\x1e") if bodies_file.exists() else []
    bodies = [json.loads(chunk) for chunk in chunks if chunk.strip()]
    return done, calls, bodies


def _stack_variables(body: dict[str, object]) -> dict[str, str]:
    env = body["Env"]
    assert isinstance(env, list)
    return {item["name"]: item["value"] for item in env}


@needs_tools
def test_up_pins_the_digests_latest_points_at(tmp_path: Path) -> None:
    done, calls, bodies = _up(tmp_path)

    assert done.returncode == 0, done.stderr
    assert any("ghcr.io/v2/nicolaslallier/ea-backend/manifests/latest" in c for c in calls)
    assert any("ghcr.io/v2/nicolaslallier/ea-frontend/manifests/latest" in c for c in calls)
    assert any("ghcr.io/v2/nicolaslallier/ea-pipelines/manifests/latest" in c for c in calls)
    redeploy = [b for b in bodies if "RepullImageAndRedeploy" in b]
    assert len(redeploy) == 1, bodies
    variables = _stack_variables(redeploy[0])
    assert variables["EA_BACKEND_DIGEST"] == BACKEND_DIGEST
    assert variables["EA_FRONTEND_DIGEST"] == FRONTEND_DIGEST
    assert variables["EA_PIPELINES_DIGEST"] == PIPELINES_DIGEST
    assert variables["EA_IMAGE_TAG"] == "latest"


@needs_tools
def test_up_resolves_the_tag_it_is_given(tmp_path: Path) -> None:
    tag = "sha-" + "c" * 40
    done, calls, bodies = _up(tmp_path, env={"EA_IMAGE_TAG": tag})

    assert done.returncode == 0, done.stderr
    assert any(f"ea-backend/manifests/{tag}" in c for c in calls)
    assert _stack_variables(bodies[-1])["EA_IMAGE_TAG"] == tag


@needs_tools
def test_a_digest_written_in_the_env_file_wins_for_a_rollback(tmp_path: Path) -> None:
    pinned = "sha256:" + "d" * 64
    done, calls, bodies = _up(
        tmp_path, env_file=REQUIRED_VARIABLES + f"EA_BACKEND_DIGEST={pinned}\n"
    )

    assert done.returncode == 0, done.stderr
    assert not any("ea-backend/manifests" in c for c in calls)
    variables = _stack_variables(bodies[-1])
    assert variables["EA_BACKEND_DIGEST"] == pinned
    assert variables["EA_FRONTEND_DIGEST"] == FRONTEND_DIGEST


@needs_tools
def test_up_stops_before_portainer_when_ghcr_has_no_digest(tmp_path: Path) -> None:
    done, calls, _ = _up(tmp_path, env={"FAKE_GHCR_DOWN": "1"})

    assert done.returncode != 0
    assert "ghcr.io/nicolaslallier/ea-backend:latest" in done.stderr
    assert not any(THE_URL in c for c in calls)


@needs_tools
@pytest.mark.parametrize("tag", ["../latest", "la test", "-x"])
def test_up_refuses_a_tag_that_is_not_one(tmp_path: Path, tag: str) -> None:
    done, calls, _ = _up(tmp_path, env={"EA_IMAGE_TAG": tag})

    assert done.returncode != 0 and "EA_IMAGE_TAG" in done.stderr
    assert calls == []


@needs_tools
def test_up_refuses_a_digest_that_is_not_one(tmp_path: Path) -> None:
    done, calls, _ = _up(tmp_path, env_file=REQUIRED_VARIABLES + "EA_BACKEND_DIGEST=latest\n")

    assert done.returncode != 0 and "EA_BACKEND_DIGEST" in done.stderr
    assert not any(THE_URL in c for c in calls)


@needs_tools
def test_up_switches_portainer_polling_off(tmp_path: Path) -> None:
    """Polling would redeploy main with the digests Portainer already holds (docs/adr/0079)."""
    done, _, bodies = _up(tmp_path)

    assert done.returncode == 0, done.stderr
    assert bodies and all("AutoUpdate" not in body for body in bodies)


VAULT_SCRIPT = REPO_ROOT / "scripts" / "vault-render-env.sh"
THE_BAO_TOKEN = "s.BAO_SECRET_0123"


THE_VAULT = {"EA_DB_PASSWORD": "pw", "EA_S3_SECRET_KEY": "s3"}
#: infra/ea (docs/adr/0090): the worker's client secret and its Prefect's auth string, and
#: the inventory token of `decouvrir-homelab` (docs/adr/0092). A key no line of the script
#: names is never rendered.
THE_EA_VAULT = {
    "PIPELINES_EA_CLIENT_SECRET": "cs",
    "EA_PREFECT_AUTH_STRING": "admin:pf",
    "PIPELINES_INVENTORY_TOKEN": "inventory-token",
    "PIPELINES_GITHUB_TOKEN": "github-token",
}


def _render_env(
    tmp_path: Path,
    *,
    renew_ok: bool = True,
    vault: dict[str, object] | None = None,
    ea_vault: dict[str, object] | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str], str]:
    """Run vault-render-env.sh as the Deploy job does: BAO_TOKEN in the environment, a fake curl."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(
        '#!/bin/sh\necho "$*" >>"$CALLS"\ncat >/dev/null\n'
        'case "$*" in\n'
        '*"/v1/auth/token/renew-self"*) [ -n "$RENEW_FAILS" ] && exit 22\n'
        "  echo '{\"auth\":{}}';;\n"
        '*"/v1/infra/data/env"*) cat "$VAULT";;\n'
        '*"/v1/infra/data/ea"*) [ -f "$VAULT_EA" ] || exit 22; cat "$VAULT_EA";;\n'
        "*) exit 22;;\nesac\n"
    )
    (bin_dir / "curl").chmod(0o755)
    ca = tmp_path / "ca.crt"
    ca.write_text("x")
    payload = tmp_path / "vault.json"
    payload.write_text(json.dumps({"data": {"data": THE_VAULT if vault is None else vault}}))
    ea_payload = tmp_path / "vault-ea.json"
    if ea_vault != {"absent": True}:
        ea_data = THE_EA_VAULT if ea_vault is None else ea_vault
        ea_payload.write_text(json.dumps({"data": {"data": ea_data}}))
    out = tmp_path / "ea.env"
    out.write_text("EA_S3_ACCESS_KEY=ea\n")
    done = subprocess.run(
        ["bash", str(VAULT_SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "CALLS": str(tmp_path / "calls"),
            "BAO_TOKEN": THE_BAO_TOKEN,
            # Never this machine's Infra and its .openbao.env.
            "INFRA_DIR": str(tmp_path / "infra"),
            "VAULT_URL": "https://vault.example.test",
            "VAULT_CA_CERT": str(ca),
            "EA_STACK_ENV": str(out),
            "RENEW_FAILS": "" if renew_ok else "1",
            "VAULT": str(payload),
            "VAULT_EA": str(ea_payload),
        },
    )
    calls_file = tmp_path / "calls"
    calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    return done, calls, out.read_text()


@needs_tools
def test_the_deploy_renews_its_periodic_vault_token_before_reading(tmp_path: Path) -> None:
    """A periodic token left 32 days unrenewed expires: EA's did, and Deploy read a 403."""
    done, calls, rendered = _render_env(tmp_path)

    assert done.returncode == 0, done.stderr
    renew = [i for i, c in enumerate(calls) if "/v1/auth/token/renew-self" in c]
    read = [i for i, c in enumerate(calls) if "/v1/infra/data/env" in c]
    assert renew and read and renew[0] < read[0]
    assert "-X POST" in calls[renew[0]]
    assert THE_BAO_TOKEN not in "".join(calls) + done.stdout + done.stderr
    assert "EA_POSTGRES_PASSWORD=pw" in rendered and "EA_S3_ACCESS_KEY=ea" in rendered


@needs_tools
def test_a_token_that_cannot_be_renewed_still_reads_and_says_so(tmp_path: Path) -> None:
    """A root token has no lease to renew; only the read decides whether the deploy goes on."""
    done, _, rendered = _render_env(tmp_path, renew_ok=False)

    assert done.returncode == 0, done.stderr
    assert "renouvel" in done.stderr
    assert "EA_S3_SECRET_KEY=s3" in rendered


@needs_tools
def test_the_optional_settings_are_rendered_from_the_vault_when_it_holds_them(
    tmp_path: Path,
) -> None:
    """docs/adr/0082: Deploy's ea.env is the vault's; a JSON object is written on one line."""
    vault = {
        **THE_VAULT,
        "EA_QUALITY_REQUIRED": {"principle": ["statement", "rationale"]},
        "EA_APPROVAL_SEPARATION": "false",
    }

    done, _, rendered = _render_env(tmp_path, vault=vault)

    assert done.returncode == 0, done.stderr
    lines = rendered.splitlines()
    assert 'EA_QUALITY_REQUIRED={"principle":["statement","rationale"]}' in lines
    assert "EA_APPROVAL_SEPARATION=false" in lines


@needs_tools
def test_a_vault_without_the_optional_settings_still_renders(tmp_path: Path) -> None:
    """Absent, the stack's defaults apply: nothing required, separation on."""
    done, _, rendered = _render_env(tmp_path)

    assert done.returncode == 0, done.stderr
    assert "EA_QUALITY_REQUIRED" not in rendered
    assert "EA_APPROVAL_SEPARATION" not in rendered
    assert "EA_POSTGRES_PASSWORD=pw" in rendered


@needs_tools
def test_the_worker_secrets_are_rendered_from_infra_ea(tmp_path: Path) -> None:
    """docs/adr/0090: the client secret of `ea-pipelines` and the Prefect auth string."""
    done, calls, rendered = _render_env(tmp_path)

    assert done.returncode == 0, done.stderr
    assert any("/v1/infra/data/ea" in c for c in calls)
    lines = rendered.splitlines()
    assert "PIPELINES_EA_CLIENT_SECRET=cs" in lines
    assert "EA_PREFECT_AUTH_STRING=admin:pf" in lines
    assert "EA_POSTGRES_PASSWORD=pw" in lines
    assert "PIPELINES_GITHUB_TOKEN" not in rendered
    assert "github-token" not in rendered + done.stdout + done.stderr


@needs_tools
def test_the_discovery_settings_are_rendered_from_infra_ea_when_it_holds_them(
    tmp_path: Path,
) -> None:
    """docs/adr/0092: the inventory token, and the switch from a dry run to a real one."""
    ea_vault = {
        **THE_EA_VAULT,
        "PIPELINES_DISCOVERY_DRY_RUN": "false",
        "PIPELINES_FLOWS": "rafraichir-references,decouvrir-homelab",
    }

    done, _, rendered = _render_env(tmp_path, ea_vault=ea_vault)

    assert done.returncode == 0, done.stderr
    lines = rendered.splitlines()
    assert "PIPELINES_INVENTORY_TOKEN=inventory-token" in lines
    assert "PIPELINES_DISCOVERY_DRY_RUN=false" in lines
    # The flows served are the vault's to choose; the stack's default stays its own.
    assert "PIPELINES_FLOWS=rafraichir-references,decouvrir-homelab" in lines
    assert "inventory-token" not in done.stdout + done.stderr


@needs_tools
@pytest.mark.parametrize(
    "flows", ["", "decouvrir-homelab,", "decouvrir homelab", "Decouvrir-Homelab", "a,,b", "x;id"]
)
def test_a_list_of_flows_that_is_not_one_stops_the_render(tmp_path: Path, flows: str) -> None:
    """An empty or malformed PIPELINES_FLOWS would stop the worker at start — after Deploy.
    Better stop here, naming it, with nothing written."""
    ea_vault = {**THE_EA_VAULT, "PIPELINES_FLOWS": flows}

    done, _, rendered = _render_env(tmp_path, ea_vault=ea_vault)

    assert done.returncode != 0
    assert "PIPELINES_FLOWS" in done.stderr
    assert "EA_POSTGRES_PASSWORD" not in rendered, "nothing is written on a failed render"


#: The value set in OpenBao `infra/ea` once the exclusions are merged (docs/adr/0092).
PRODUCTION_IGNORE = (
    "network:portail-svc-tache-*, service:-/portail-svc-tache-*, "
    "image:ghcr.io/nicolaslallier/ai-execution"
)


@needs_tools
@pytest.mark.parametrize("value", [PRODUCTION_IGNORE, "volume:tmp-*", "image:registry:5000/x", ""])
def test_the_discovery_ignore_list_is_rendered_from_infra_ea(tmp_path: Path, value: str) -> None:
    """docs/adr/0092, « Exclusions »: optional, rendered as written when the vault holds it."""
    ea_vault = {**THE_EA_VAULT, "PIPELINES_DISCOVERY_IGNORE": value}

    done, _, rendered = _render_env(tmp_path, ea_vault=ea_vault)

    assert done.returncode == 0, done.stderr
    assert f"PIPELINES_DISCOVERY_IGNORE={value}" in rendered.splitlines()


@needs_tools
@pytest.mark.parametrize(
    "value",
    [
        "container:x",
        "network:",
        "network:a,",
        "network:a,,volume:b",
        "network:a b",
        "Network:a",
        "portail-svc-tache-*",
    ],
)
def test_an_ignore_list_that_does_not_read_stops_the_render(tmp_path: Path, value: str) -> None:
    """The worker would refuse it at start — after Deploy. Stopped here, naming it, and
    nothing is written."""
    ea_vault = {**THE_EA_VAULT, "PIPELINES_DISCOVERY_IGNORE": value}

    done, _, rendered = _render_env(tmp_path, ea_vault=ea_vault)

    assert done.returncode != 0
    assert "PIPELINES_DISCOVERY_IGNORE" in done.stderr
    assert "EA_POSTGRES_PASSWORD" not in rendered, "nothing is written on a failed render"


@needs_tools
def test_a_vault_without_the_discovery_settings_still_renders(tmp_path: Path) -> None:
    """Before the token is in OpenBao, the stack deploys and serves what it served."""
    ea_vault = {k: v for k, v in THE_EA_VAULT.items() if k != "PIPELINES_INVENTORY_TOKEN"}

    done, _, rendered = _render_env(tmp_path, ea_vault=ea_vault)

    assert done.returncode == 0, done.stderr
    assert "PIPELINES_INVENTORY_TOKEN" not in rendered
    assert "PIPELINES_DISCOVERY_DRY_RUN" not in rendered
    assert "PIPELINES_FLOWS" not in rendered, "absent from the vault: the stack's default"
    assert "PIPELINES_DISCOVERY_IGNORE" not in rendered


def test_every_secret_of_the_stack_is_required_or_without_a_default() -> None:
    """A secret with a non-empty `:-` default would be printed by `overrides` in the Deploy log
    (and a default secret is a secret in git). Only `:?` or an empty `:-` keeps both out."""
    variables = re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(:[-?])([^}]*)\}", _code(STACK))
    secrets = [v for v in variables if re.search(r"TOKEN|SECRET|PASSWORD|KEY", v[0])]

    assert {"PIPELINES_INVENTORY_TOKEN", "EA_POSTGRES_PASSWORD"} <= {name for name, _, _ in secrets}
    for name, operator, default in secrets:
        assert operator == ":?" or default == "", (name, operator, default)


def test_no_optional_setting_of_the_stack_is_printed_by_the_override_check() -> None:
    """`overrides` names a variable that contradicts a default; an empty `:-` is no default,
    and the value it would print may be a secret (EA_EXTERNAL_TOKENS, the inventory token)."""
    script = _code(REPO_ROOT / "scripts" / "portainer-stack.sh")

    assert ":-[^}]+" in script and ":-[^}]*" not in script
    assert "${PIPELINES_INVENTORY_TOKEN:-}" in _code(STACK)
    assert "${EA_EXTERNAL_TOKENS:-}" in _code(STACK)


@needs_tools
@pytest.mark.parametrize("missing", ["PIPELINES_EA_CLIENT_SECRET", "EA_PREFECT_AUTH_STRING"])
def test_a_key_missing_from_infra_ea_stops_the_render_naming_it(
    tmp_path: Path, missing: str
) -> None:
    """The stack would refuse it anyway, but later, and as a Portainer error."""
    ea_vault = {k: v for k, v in THE_EA_VAULT.items() if k != missing}

    done, _, rendered = _render_env(tmp_path, ea_vault=ea_vault)

    assert done.returncode != 0
    assert missing in done.stderr and "infra/ea" in done.stderr
    assert "EA_POSTGRES_PASSWORD" not in rendered, "nothing is written on a failed render"


@needs_tools
def test_a_vault_without_infra_ea_stops_the_render_naming_the_path(tmp_path: Path) -> None:
    """Before the secrets of the worker are in OpenBao, Deploy stops here, readably."""
    done, _, rendered = _render_env(tmp_path, ea_vault={"absent": True})

    assert done.returncode != 0
    assert "infra/ea" in done.stderr
    assert "EA_POSTGRES_PASSWORD" not in rendered
