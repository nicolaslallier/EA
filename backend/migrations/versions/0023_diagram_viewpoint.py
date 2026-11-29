"""un diagramme peut déclarer un point de vue ArchiMate (docs/adr/0081)

Revision ID: 0023
Revises: 0022
Date: 2026-11-29

`diagrams.viewpoint`, nullable, `VARCHAR(64)` : l'identifiant d'un point de vue de l'annexe C
(`organization`, `application_cooperation`…). Aucune contrainte `CHECK` ne liste les
identifiants : la bibliothèque est du code (`domain/archimate/viewpoints.py`), un enum SQL la
figerait dans le schéma. Aucune ligne existante n'est lue ni réécrite : un diagramme déjà là
sort de la migration sans point de vue, la révision ne peut donc pas échouer sur des données
présentes. Aucun trigger : `diagrams_frozen` (0020) porte déjà sur toute la ligne, donc changer
le point de vue d'un diagramme sous un package publié est refusé comme le reste.
`lock_timeout` borne l'attente du verrou.

`downgrade` retire la colonne : les points de vue déclarés sont perdus.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LOCK_TIMEOUT = "10s"


def upgrade() -> None:
    op.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    op.add_column("diagrams", sa.Column("viewpoint", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    op.drop_column("diagrams", "viewpoint")
