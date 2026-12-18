import pytest

from buscador import tabelas  # noqa: F401 — create_all só cria o que foi importado
from buscador.banco import Base, criar_engine, fabrica_de_sessoes


@pytest.fixture(autouse=True)
def isolar_do_ambiente_real(tmp_path, monkeypatch):
    """Nenhum teste lê o .env de verdade nem usa o token/banco reais.

    A configuração lê o `.env` da pasta atual e ignora variáveis vazias; sem isto, um
    teste que chama o main() com --enviar mandaria mensagem no Telegram de verdade.
    """
    monkeypatch.chdir(tmp_path)
    for nome in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "TELEGRAM_WEBHOOK_SECRET", "DATABASE_URL", "GITHUB_TOKEN"):
        monkeypatch.delenv(nome, raising=False)


@pytest.fixture
def engine():
    # Banco novo em memória a cada teste, criado pelo mesmo criar_engine() do app:
    # sem ele os testes rodariam sem o PRAGMA das chaves estrangeiras.
    engine = criar_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def sessao(engine):
    with fabrica_de_sessoes(engine)() as sessao:
        yield sessao
