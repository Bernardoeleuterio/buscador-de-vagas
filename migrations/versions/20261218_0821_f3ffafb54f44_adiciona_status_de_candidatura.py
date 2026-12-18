"""adiciona status de candidatura

Revision ID: f3ffafb54f44
Revises: c4ad716f41ad
Create Date: 2026-12-18 08:21:05.276090

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3ffafb54f44'
down_revision: Union[str, Sequence[str], None] = 'c4ad716f41ad'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Revisado à mão: o autogenerate não detecta CHECK constraints, então a lista de
    # status valendo também no banco (como a de modalidade) foi acrescentada aqui.
    # As vagas que já existem ficam com status "nova" (server_default).
    with op.batch_alter_table('vagas', schema=None) as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(length=20), server_default='nova', nullable=False))
        batch_op.add_column(sa.Column('status_em', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(
            "ck_vagas_status", "status IN ('nova', 'vista', 'candidatada', 'descartada')"
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('vagas', schema=None) as batch_op:
        batch_op.drop_constraint("ck_vagas_status", type_="check")
        batch_op.drop_column('status_em')
        batch_op.drop_column('status')

