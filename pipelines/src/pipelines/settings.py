"""Configuration for the pipelines process, read from the environment.

Every field is `PIPELINES_<NAME>` (case-insensitive), from the environment
only — never from a literal in code, the same rule
`backend/src/ea/core/config.py` follows.

One secret is required by every flow — the EA client's, since every flow
reaches the catalogue — and building a `Settings` without it fails at
start-up. The others belong to one flow each (`alimenter-catalogue` needs
LiteLLM and MinIO): they are optional here, and the registry
(`pipelines.registry`) refuses to serve a flow whose own settings are missing,
naming the variable — so a worker that serves only `rafraichir-references`
starts without a LiteLLM key it would never use (docs/adr/0090). An empty
variable is an absent one: the deployed stack writes `${VAR:-}` for the flows
it does not serve.

No `env_file`: `pipelines/.env` feeds `docker compose`, which hands the worker
only its own `PIPELINES_*` variables. That file also holds keys this class has
no field for (`LITELLM_DATABASE_URL`, ...), which `extra="forbid"` would refuse,
and reading it would let a developer's file leak into every test run.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from pipelines.discovery_ignore import parse_ignore

ENV_PREFIX = "PIPELINES_"


class MissingSettingError(ValueError):
    """A setting a served flow needs is absent; the message names its variable."""


class Settings(BaseSettings):
    """Everything a flow needs to reach the EA API, LiteLLM and MinIO."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_ignore_empty=True, populate_by_name=True
    )

    #: The flows this worker serves, by their `@flow(name=...)`, comma-separated
    #: (`PIPELINES_FLOWS=rafraichir-references,alimenter-catalogue`). The
    #: registry refuses a name it does not know. The default is the one flow
    #: that needs nothing but EA; the deployed stack states its own list.
    flows: Annotated[tuple[str, ...], NoDecode] = ("rafraichir-references",)

    #: The EA API, reached over HTTP only — never `/mcp`, never a repository
    #: (docs/adr/0028). `host.docker.internal` is the default because the
    #: pipeline runs in Docker while `make run-be` binds the Mac's own ports.
    ea_base_url: str = "http://host.docker.internal:8000"

    #: LiteLLM, behind the `smart` and `fast` aliases — the code never names a
    #: real model (see `pipelines/litellm.yaml`). `alimenter-catalogue` only.
    litellm_base_url: str = "http://litellm:4000"
    litellm_api_key: SecretStr | None = None

    llm_timeout_seconds: float = 300
    ea_timeout_seconds: float = 30

    #: MinIO of the `~/OpenCode/Infra` stack, read-only from this project.
    #: `alimenter-catalogue` only.
    s3_endpoint: str = "minio.famillelallier.net"
    s3_secure: bool = True
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None
    s3_bucket: str = "ea-catalogue"

    #: The Infra CA, trusted for Keycloak, the EA API and MinIO alike — which is
    #: why it lost the `S3_` it was first named with; that name is still read.
    ca_cert: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ca_cert", f"{ENV_PREFIX}CA_CERT", f"{ENV_PREFIX}S3_CA_CERT"),
    )

    #: A source longer than this many characters is refused, never truncated,
    #: before it reaches the LLM — the budget of a prompt, not of the document.
    max_source_chars: int = 60000

    #: The realm `ea` of the Infra Keycloak. The worker logs in as the
    #: confidential client `ea-pipelines`, whose service account holds
    #: `ea-editor` (EA docs/adr/0032). The token endpoint derives from this.
    auth_issuer: str = "https://keycloak.famillelallier.net/realms/ea"
    ea_client_id: str = "ea-pipelines"
    ea_client_secret: SecretStr

    #: The Infra's homelab inventory (`decouvrir-homelab`, docs/adr/0092): a read-only,
    #: sanitised view of Portainer, behind a bearer token that reads nothing else. The
    #: Portainer key itself never reaches this worker.
    inventory_url: str = "https://inventaire.infra.famillelallier.net"
    inventory_token: SecretStr | None = None

    #: What the scheduled `decouvrir-homelab` run does: `true` plans and writes nothing but
    #: its artifact, `false` writes. A manual run says so itself (`dry_run`, true by default).
    discovery_dry_run: bool = True
    #: Drift in two steps: an object absent from a reachable environment is marked missing,
    #: and retired (`valid_until`) only once it has stayed missing this many days.
    drift_grace_days: int = Field(default=2, ge=1)
    #: Above this share of an environment's known objects missing at once, nothing is
    #: marked: a stopped Docker looks like everything vanished, and it is not.
    drift_max_ratio: float = Field(default=0.3, gt=0, le=1)
    #: What the discovery leaves out, `<target>:<glob>` comma-separated
    #: (`network:portail-svc-tache-*, image:ghcr.io/x/y`, `pipelines.discovery_ignore`).
    #: Empty: nothing. Validated here, so a list that does not read stops the worker at start.
    discovery_ignore: Annotated[tuple[str, ...], NoDecode] = ()

    @field_validator("flows", mode="before")
    @classmethod
    def _split_flows(cls, value: object) -> object:
        if isinstance(value, str):
            value = [name.strip() for name in value.split(",")]
        if isinstance(value, list | tuple):
            names = tuple(name for name in value if name)
            if not names:
                msg = f"{ENV_PREFIX}FLOWS names no flow"
                raise ValueError(msg)
            return names
        return value

    @field_validator("discovery_ignore", mode="before")
    @classmethod
    def _read_ignore(cls, value: object) -> object:
        if isinstance(value, str | list | tuple):
            return tuple(str(rule) for rule in parse_ignore(value))
        return value

    def require(self, name: str) -> SecretStr:
        """The secret `name`, or `MissingSettingError` naming the variable to set."""
        value = getattr(self, name)
        if value is None:
            msg = f"{ENV_PREFIX}{name.upper()} is not set"
            raise MissingSettingError(msg)
        if not isinstance(value, SecretStr):
            msg = f"{name} is not a secret"
            raise TypeError(msg)
        return value
