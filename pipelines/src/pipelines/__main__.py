"""`python -m pipelines`: what the worker container runs — serve `PIPELINES_FLOWS`.

Everything that can be wrong is decided by `pipelines.registry.deployments`,
before `serve` opens anything (docs/adr/0090); this module only wires it.
"""

from prefect import serve

from pipelines.registry import deployments
from pipelines.settings import Settings

if __name__ == "__main__":
    serve(*deployments(Settings()))  # type: ignore[call-arg]  # the secrets come from the environment
