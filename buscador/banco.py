"""Conexão com o banco: SQLite no desenvolvimento, Postgres (Supabase) em produção.

Trocar de um para o outro é só mudar o DATABASE_URL.
"""

from datetime import UTC, datetime

from sqlalchemy import DateTime, Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class DataUTC(TypeDecorator):
    """Data e hora sempre com fuso, sempre em UTC — nos dois bancos.

    O SQLite não tem tipo com fuso: grava o texto e devolve a data "ingênua" (sem fuso),
    enquanto o Postgres devolve com fuso. Sem este tipo, o mesmo código compararia
    datas com e sem fuso dependendo do banco, e quebraria só em produção.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, valor: datetime | None, dialect) -> datetime | None:
        if valor is None:
            return None
        if valor.tzinfo is None:
            raise ValueError("data sem fuso horário: use datetime com tzinfo (UTC)")
        valor = valor.astimezone(UTC)
        # O SQLite guardaria o "+00:00" no texto; sem ele, a ordenação por texto funciona.
        return valor.replace(tzinfo=None) if dialect.name == "sqlite" else valor

    def process_result_value(self, valor: datetime | None, dialect) -> datetime | None:
        if valor is None:
            return None
        return valor.replace(tzinfo=UTC) if valor.tzinfo is None else valor.astimezone(UTC)


def normalizar_url(url: str) -> str:
    """O Supabase entrega "postgresql://..." ou "postgres://..."; o driver usado é o psycopg 3."""
    for prefixo in ("postgres://", "postgresql://"):
        if url.startswith(prefixo):
            return "postgresql+psycopg://" + url.removeprefix(prefixo)
    return url


def criar_engine(url: str, **opcoes) -> Engine:
    engine = create_engine(normalizar_url(url), **opcoes)
    if engine.dialect.name == "sqlite":
        # O SQLite aceita FOREIGN KEY mas, por padrão, não a faz valer. Sem isto, a
        # integridade passaria no desenvolvimento e quebraria no Postgres.
        @event.listens_for(engine, "connect")
        def _ligar_chaves_estrangeiras(conexao, _):
            cursor = conexao.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def fabrica_de_sessoes(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
