"""Os mesmos comportamentos do banco, num Postgres de verdade (o de produção é Postgres).

Só roda quando TEST_POSTGRES_URL está definida: no GitHub Actions, que sobe um Postgres
para os testes. No PC, sem Postgres instalado, estes testes são pulados.
"""

import os
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config as ConfigAlembic
from alembic.migration import MigrationContext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from buscador.banco import Base, criar_engine, fabrica_de_sessoes
from buscador.historico import registrar_envio, salvar_novas, vagas_nao_enviadas
from buscador.modelos import Vaga
from buscador.tabelas import Envio, VagaDB

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem TEST_POSTGRES_URL (Postgres só no GitHub Actions)")

RAIZ = Path(__file__).resolve().parent.parent
BRASILIA = timezone(timedelta(hours=-3))


def _alembic() -> ConfigAlembic:
    config = ConfigAlembic(str(RAIZ / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", URL or "")
    config.attributes["configurar_log"] = False
    return config


@pytest.fixture
def pg():
    """Banco Postgres criado pelas migrações (não pelo create_all) e apagado no fim."""
    command.upgrade(_alembic(), "head")
    engine = criar_engine(URL)
    yield engine
    engine.dispose()
    command.downgrade(_alembic(), "base")


@pytest.fixture
def sessao_pg(pg):
    with fabrica_de_sessoes(pg)() as sessao:
        yield sessao


def _vaga(**campos) -> Vaga:
    dados = {"titulo": "Desenvolvedor Python", "empresa": "WEG", "link": "https://x.com/1", "fonte": "gupy"}
    return Vaga(**{**dados, **campos})


def test_conecta_com_o_psycopg(pg):
    assert pg.dialect.driver == "psycopg"
    with pg.connect() as conexao:
        assert conexao.execute(text("select 1")).scalar() == 1


def test_migracoes_batem_com_as_tabelas_do_codigo_no_postgres(pg):
    with pg.connect() as conexao:
        assert compare_metadata(MigrationContext.configure(conexao), Base.metadata) == []


def test_datas_com_fuso_e_em_utc_no_postgres(sessao_pg):
    salvar_novas(sessao_pg, [_vaga(publicada_em=datetime(2026, 12, 18, 8, 0, tzinfo=BRASILIA))])
    sessao_pg.expunge_all()
    vaga = sessao_pg.scalars(select(VagaDB)).one()
    assert vaga.publicada_em == datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    assert vaga.publicada_em.tzinfo is UTC
    assert vaga.coletada_em.tzinfo is UTC  # DEFAULT now() do Postgres
    assert abs(datetime.now(UTC) - vaga.coletada_em) < timedelta(minutes=1)


def test_check_de_modalidade_no_postgres(sessao_pg):
    sessao_pg.add(VagaDB(id_hash="x", titulo="t", empresa="e", link="l", fonte="f", modalidade="semi-remoto"))
    with pytest.raises(IntegrityError, match="ck_vagas_modalidade"):
        sessao_pg.commit()


def test_deduplicacao_e_fila_no_postgres(sessao_pg):
    primeira = salvar_novas(sessao_pg, [_vaga(), _vaga(empresa="Outra", publicada_em=datetime(2026, 12, 18, tzinfo=UTC))])
    segunda = salvar_novas(sessao_pg, [_vaga()])
    assert len(primeira.novas) == 2 and segunda.novas == []
    # Mais recente primeiro, vaga sem data no fim (NULLS LAST também no Postgres).
    assert [v.empresa for v in vagas_nao_enviadas(sessao_pg)] == ["Outra", "WEG"]
    registrar_envio(sessao_pg, primeira.novas[:1])
    assert len(vagas_nao_enviadas(sessao_pg)) == 1
    desde = datetime.now(UTC) - timedelta(days=7)
    assert len(vagas_nao_enviadas(sessao_pg, coletadas_desde=desde)) == 1


def test_rls_ligado_em_todas_as_tabelas(pg):
    """Sem RLS, a API REST do Supabase (chave pública) leria vagas e histórico de envios."""
    with pg.connect() as conexao:
        linhas = conexao.execute(
            text(
                "select relname, relrowsecurity from pg_class "
                "where relname in ('vagas', 'envios', 'respostas_bot', 'alembic_version')"
            )
        ).all()
    assert dict(linhas) == {"vagas": True, "envios": True, "respostas_bot": True, "alembic_version": True}


def test_respostas_do_bot_no_postgres(sessao_pg):
    from buscador.bot import salvar_respostas
    from buscador.tabelas import RespostaBot

    salvar_respostas(sessao_pg, {"/remoto": "texto"})
    salvar_respostas(sessao_pg, {"/remoto": "novo", "/ajuda": "ajuda"})
    resposta = sessao_pg.get(RespostaBot, "/remoto")
    assert resposta.texto == "novo"
    assert resposta.atualizada_em.tzinfo is UTC


def test_status_de_candidatura_no_postgres(sessao_pg):
    [vaga] = salvar_novas(sessao_pg, [_vaga()]).novas
    sessao_pg.expire_all()
    assert sessao_pg.get(VagaDB, vaga.id).status == "nova"  # server_default
    vaga.status = "contratado"
    with pytest.raises(IntegrityError, match="ck_vagas_status"):
        sessao_pg.commit()


def test_apagar_vaga_apaga_envios_no_postgres(sessao_pg):
    [vaga] = salvar_novas(sessao_pg, [_vaga()]).novas
    registrar_envio(sessao_pg, [vaga])
    sessao_pg.delete(vaga)
    sessao_pg.commit()
    assert sessao_pg.scalars(select(Envio)).all() == []
