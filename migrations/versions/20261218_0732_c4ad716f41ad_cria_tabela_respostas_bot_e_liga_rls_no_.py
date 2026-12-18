"""cria tabela respostas_bot e liga RLS no Postgres

Revision ID: c4ad716f41ad
Revises: 62b437bff832
Create Date: 2026-12-18 07:32:56.281486

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4ad716f41ad'
down_revision: Union[str, Sequence[str], None] = '62b437bff832'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# alembic_version também fica no schema "public" e apareceria na API REST.
TABELAS = ("vagas", "envios", "respostas_bot", "alembic_version")


def upgrade() -> None:
    """Upgrade schema."""
    # Revisado à mão: server_default voltou a ser sa.func.now() (o autogenerate de novo
    # congelou a tradução do SQLite).
    op.create_table('respostas_bot',
    sa.Column('comando', sa.String(length=50), nullable=False),
    sa.Column('texto', sa.Text(), nullable=False),
    sa.Column('atualizada_em', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.PrimaryKeyConstraint('comando')
    )

    # Só no Postgres (Supabase): o Supabase publica as tabelas do schema "public" numa API
    # REST acessível com a chave pública (anon). Com RLS ligado e nenhuma política, essa
    # API não lê nem grava nada; o app (conexão direta) e a função do bot (service role)
    # continuam com acesso.
    if op.get_bind().dialect.name == "postgresql":
        for tabela in TABELAS:
            op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Downgrade schema."""
    if op.get_bind().dialect.name == "postgresql":
        for tabela in ("vagas", "envios", "alembic_version"):
            op.execute(f"ALTER TABLE {tabela} DISABLE ROW LEVEL SECURITY")
    op.drop_table('respostas_bot')
