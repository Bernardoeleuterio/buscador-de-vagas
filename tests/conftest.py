import pytest

from buscador import tabelas  # noqa: F401 — create_all só cria o que foi importado
from buscador.banco import Base, criar_engine, fabrica_de_sessoes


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
