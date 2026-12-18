"""Ambiente do Alembic: de onde vem a URL do banco e o que comparar no autogenerate."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool

from buscador import tabelas  # noqa: F401 — registra as tabelas em Base.metadata
from buscador.banco import Base, DataUTC, criar_engine
from buscador.config import carregar_config

config = context.config

if config.config_file_name is not None and config.attributes.get("configurar_log", True):
    fileConfig(config.config_file_name)

# Sem o import de `tabelas` acima, o metadata estaria vazio e o autogenerate
# concluiria que precisa APAGAR as tabelas do banco.
target_metadata = Base.metadata


def _url() -> str:
    # Os testes passam a URL direto na Config; no uso normal ela vem do DATABASE_URL.
    return config.get_main_option("sqlalchemy.url") or carregar_config().database_url


def _render_item(tipo, objeto, autogen_context):
    # Nas próximas migrações, DataUTC já sai escrito como o tipo do banco.
    if tipo == "type" and isinstance(objeto, DataUTC):
        return "sa.DateTime(timezone=True)"
    return False


def _opcoes(url: str) -> dict:
    return {
        "target_metadata": target_metadata,
        # O SQLite quase não suporta ALTER TABLE (não remove coluna, não muda tipo).
        # O modo batch recria a tabela e copia os dados.
        "render_as_batch": url.startswith("sqlite"),
        "compare_type": True,
        "render_item": _render_item,
    }


def run_migrations_offline() -> None:
    url = _url()
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"}, **_opcoes(url))
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _url()
    engine = criar_engine(url, poolclass=pool.NullPool)  # conexão de uma vez só, sem pool
    with engine.connect() as conexao:
        context.configure(connection=conexao, **_opcoes(url))
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
