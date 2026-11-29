"""The TOGAF Architecture Repository: one idempotent call lays it out (docs/adr/0082).

It answers 200, not 201: the second call creates nothing and says so.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from ea.api.dependencies import Togaf
from ea.api.schemas import ErrorResponse, TogafRepositoryCreate, TogafRepositoryRead

router = APIRouter(tags=["togaf"])

_ERROR = {"model": ErrorResponse}
REJECTED: dict[int | str, dict[str, type[ErrorResponse]]] = {
    status.HTTP_409_CONFLICT: _ERROR,
    status.HTTP_422_UNPROCESSABLE_CONTENT: _ERROR,
}


@router.post("/togaf/repository", response_model=TogafRepositoryRead, responses=REJECTED)
async def create_togaf_repository(body: TogafRepositoryCreate, togaf: Togaf) -> TogafRepositoryRead:
    """Create what is missing of the TOGAF repository's packages and of the profile "TOGAF".

    Idempotent: what exists under the same parent with the same name is kept as it is, never
    renamed or described again, and only what is missing is created, all in one transaction.
    A published root is a 409 `package_frozen`; a tree with no room is a 422.
    """
    return TogafRepositoryRead.of(await togaf.bootstrap(root_name=body.root_name))
