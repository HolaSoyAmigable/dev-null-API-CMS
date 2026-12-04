"""static_pages_payload_hash

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-28 18:00:00+00:00

Hash del último snapshot enviado al generador de sitios estáticos, para recompilar
una página solo cuando el post cambió.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("static_pages", sa.Column("payload_hash", sa.String(length=64), nullable=True))
    # Las filas anteriores usaban el estado "generated"/"published" sin hash: se reenviarán.
    op.execute("UPDATE static_pages SET status = 'generating'")


def downgrade() -> None:
    op.drop_column("static_pages", "payload_hash")
