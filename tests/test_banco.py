from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config as ConfigAlembic
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.schema import CreateTable

from buscador.banco import Base, criar_engine, normalizar_url
from buscador.config import carregar_config
from buscador.tabelas import Envio, VagaDB

RAIZ = Path(__file__).resolve().parent.parent
BRASILIA = timezone(timedelta(hours=-3))


def _vaga(**campos) -> VagaDB:
    dados = {
        "id_hash": "abc123",
        "titulo": "Desenvolvedor Python Júnior",
        "empresa": "WEG",
        "link": "https://weg.gupy.io/job/1",
        "fonte": "gupy",
        "modalidade": "presencial",
    }
    return VagaDB(**{**dados, **campos})


# --- conexão ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "url, esperado",
    [
        ("postgresql://u:s@db.supabase.co:5432/postgres", "postgresql+psycopg://u:s@db.supabase.co:5432/postgres"),
        ("postgres://u:s@host/db", "postgresql+psycopg://u:s@host/db"),
        ("postgresql+psycopg://u:s@host/db", "postgresql+psycopg://u:s@host/db"),
        ("sqlite:///vagas.db", "sqlite:///vagas.db"),
    ],
)
def test_normalizar_url(url, esperado):
    assert normalizar_url(url) == esperado


def test_chave_estrangeira_vale_no_sqlite(sessao):
    """Sem o PRAGMA foreign_keys=ON, este envio de vaga inexistente seria aceito."""
    sessao.add(Envio(vaga_id=999, canal="telegram"))
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        sessao.commit()


def test_config_do_telegram(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for nome in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(nome, raising=False)
    assert not carregar_config().telegram_configurado
    # Vazio (como no .env recém-copiado do exemplo) conta como não definido.
    (tmp_path / ".env").write_text("TELEGRAM_TOKEN=\nTELEGRAM_CHAT_ID=\n", encoding="utf-8")
    assert not carregar_config().telegram_configurado
    monkeypatch.setenv("TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    config = carregar_config()
    assert config.telegram_configurado
    assert "123:abc" not in repr(config)  # SecretStr: o token não vaza em log/print


def test_config_le_o_database_url_do_ambiente(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # longe de qualquer .env de verdade
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert carregar_config().database_url == "sqlite:///vagas.db"
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:s@host/db")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")  # variável estranha do Actions: ignorada
    assert carregar_config().database_url == "postgresql://u:s@host/db"


# --- datas ------------------------------------------------------------------------


def test_data_volta_com_fuso_e_em_utc(sessao):
    sessao.add(_vaga(publicada_em=datetime(2026, 12, 18, 8, 0, tzinfo=BRASILIA)))
    sessao.commit()
    sessao.expunge_all()  # força ler do banco, não do objeto em memória
    vaga = sessao.scalars(select(VagaDB)).one()
    assert vaga.publicada_em == datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    assert vaga.publicada_em.tzinfo is UTC


def test_data_sem_fuso_e_recusada(sessao):
    sessao.add(_vaga(publicada_em=datetime(2026, 12, 18, 8, 0)))
    with pytest.raises(StatementError, match="sem fuso"):
        sessao.commit()


def test_coletada_em_e_preenchida_pelo_banco_em_utc(sessao):
    antes = datetime.now(UTC) - timedelta(seconds=5)
    sessao.add(_vaga())
    sessao.commit()
    sessao.expunge_all()
    vaga = sessao.scalars(select(VagaDB)).one()
    assert vaga.coletada_em.tzinfo is UTC
    assert antes <= vaga.coletada_em <= datetime.now(UTC) + timedelta(seconds=5)


# --- tabela vagas -----------------------------------------------------------------


def test_vaga_gravada_e_lida(sessao):
    sessao.add(_vaga(cidade="itajai", uf="SC", tags=["CLT", "Python"]))
    sessao.commit()
    sessao.expunge_all()
    vaga = sessao.scalars(select(VagaDB)).one()
    assert (vaga.empresa, vaga.cidade, vaga.uf) == ("WEG", "itajai", "SC")
    assert vaga.tags == ["CLT", "Python"]
    assert (vaga.local, vaga.descricao) == ("", "")


def test_id_hash_repetido_e_recusado(sessao):
    """É o que sustenta a deduplicação da Etapa 8."""
    sessao.add_all([_vaga(), _vaga(link="https://outro.link")])
    with pytest.raises(IntegrityError, match="UNIQUE"):
        sessao.commit()


def test_status_comeca_como_nova_e_so_aceita_os_da_lista(sessao):
    sessao.add(_vaga())
    sessao.commit()
    sessao.expunge_all()
    vaga = sessao.scalars(select(VagaDB)).one()
    assert vaga.status == "nova" and vaga.status_em is None
    vaga.status = "contratado"
    with pytest.raises(IntegrityError, match="ck_vagas_status"):
        sessao.commit()


def test_modalidade_fora_da_lista_e_recusada_pelo_banco(sessao):
    sessao.add(_vaga(modalidade="semi-remoto"))
    with pytest.raises(IntegrityError, match="ck_vagas_modalidade"):
        sessao.commit()


# --- tabela envios ----------------------------------------------------------------


def test_mesma_vaga_nao_e_enviada_duas_vezes_pelo_mesmo_canal(sessao):
    vaga = _vaga()
    sessao.add(vaga)
    sessao.flush()
    sessao.add_all([Envio(vaga_id=vaga.id, canal="telegram"), Envio(vaga_id=vaga.id, canal="telegram")])
    with pytest.raises(IntegrityError, match="UNIQUE"):
        sessao.commit()


def test_mesma_vaga_pode_ir_por_canais_diferentes(sessao):
    vaga = _vaga(envios=[Envio(canal="telegram"), Envio(canal="obsidian")])
    sessao.add(vaga)
    sessao.commit()
    assert sorted(e.canal for e in vaga.envios) == ["obsidian", "telegram"]
    assert vaga.envios[0].enviada_em.tzinfo is UTC


def test_apagar_vaga_apaga_os_envios(sessao):
    sessao.add(_vaga(envios=[Envio(canal="telegram")]))
    sessao.commit()
    sessao.delete(sessao.scalars(select(VagaDB)).one())
    sessao.commit()
    assert sessao.scalars(select(Envio)).all() == []


# --- Postgres e migrações ---------------------------------------------------------


def test_ddl_do_postgres_tem_fuso_e_now():
    """Produção é Postgres: conferir o SQL que ele receberia, sem precisar de um."""
    ddl = str(CreateTable(VagaDB.__table__).compile(dialect=postgresql.dialect()))
    assert "publicada_em TIMESTAMP WITH TIME ZONE" in ddl
    assert "coletada_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert "CHECK (modalidade IN" in ddl


def _alembic(url: str) -> ConfigAlembic:
    config = ConfigAlembic(str(RAIZ / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configurar_log"] = False  # não mexer no log do pytest
    return config


def test_migracoes_criam_exatamente_as_tabelas_do_codigo(tmp_path):
    """Se alguém mudar tabelas.py e esquecer a migração, este teste falha."""
    url = f"sqlite:///{(tmp_path / 'teste.db').as_posix()}"
    command.upgrade(_alembic(url), "head")
    engine = criar_engine(url)
    with engine.connect() as conexao:
        diferencas = compare_metadata(MigrationContext.configure(conexao), Base.metadata)
    assert diferencas == []
    assert {"vagas", "envios", "alembic_version"} <= set(inspect(engine).get_table_names())
    engine.dispose()


def test_migracoes_sao_reversiveis(tmp_path):
    url = f"sqlite:///{(tmp_path / 'teste.db').as_posix()}"
    config = _alembic(url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = criar_engine(url)
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    engine.dispose()
    command.upgrade(config, "head")  # e sobe de novo sem erro
