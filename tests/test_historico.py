from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from buscador.historico import calcular_id_hash, registrar_envio, salvar_novas, vagas_nao_enviadas
from buscador.modelos import EMPRESA_NAO_INFORMADA, Vaga
from buscador.tabelas import Envio, VagaDB


def _vaga(**campos) -> Vaga:
    dados = {
        "titulo": "Desenvolvedor(a) Full Stack – IA (Python / LangGraph)",
        "empresa": "Coodesh",
        "link": "https://github.com/frontendbr/vagas/issues/8581",
        "fonte": "github:frontendbr/vagas",
        "modalidade": "remoto",
    }
    return Vaga(**{**dados, **campos})


# --- calcular_id_hash -------------------------------------------------------------


def test_hash_e_estavel_e_tem_64_caracteres():
    assert calcular_id_hash(_vaga()) == calcular_id_hash(_vaga())
    assert len(calcular_id_hash(_vaga())) == 64


@pytest.mark.parametrize(
    "outra",
    [
        # Mesma vaga em outra fonte, com link e modalidade diferentes
        {"link": "https://coodesh.gupy.io/job/123", "fonte": "gupy", "modalidade": "nao_informado"},
        # Pontuação, acento e maiúsculas não diferenciam
        {"titulo": "DESENVOLVEDOR(A) FULL STACK - IA (PYTHON/LANGGRAPH)"},
        {"titulo": "Desenvolvedor a  Full Stack IA Python LangGraph", "empresa": "  coodesh "},
        {"empresa": "COODESH"},
    ],
)
def test_mesma_vaga_escrita_de_outro_jeito_tem_o_mesmo_hash(outra):
    assert calcular_id_hash(_vaga(**outra)) == calcular_id_hash(_vaga())


@pytest.mark.parametrize(
    "outra",
    [
        {"titulo": "Desenvolvedor(a) Full Stack Sênior"},
        {"empresa": "Outra Empresa"},
        # Mesmo cargo, mesma empresa, outra cidade: são vagas diferentes
        {"cidade": "itajai"},
    ],
)
def test_vaga_diferente_tem_hash_diferente(outra):
    assert calcular_id_hash(_vaga(**outra)) != calcular_id_hash(_vaga())


def test_empresa_nao_informada_usa_o_link():
    """Sem empresa, dois 'Back-end Engineer' de anúncios diferentes não podem virar um só."""
    a = _vaga(titulo="Back-end Engineer", empresa=EMPRESA_NAO_INFORMADA, link="https://x.com/1")
    b = _vaga(titulo="Back-end Engineer", empresa=EMPRESA_NAO_INFORMADA, link="https://x.com/2")
    assert calcular_id_hash(a) != calcular_id_hash(b)
    assert calcular_id_hash(a) == calcular_id_hash(a.model_copy())


# --- salvar_novas -----------------------------------------------------------------


def _total(sessao) -> int:
    return sessao.scalar(select(func.count()).select_from(VagaDB))


def test_salva_vagas_novas_com_todos_os_campos(sessao):
    vaga = _vaga(
        cidade="itajai", uf="SC", local="Itajaí - SC", descricao="Python e SQL",
        publicada_em=datetime(2026, 12, 14, 13, 49, tzinfo=UTC), tags=("CLT", "Remoto"),
    )
    resultado = salvar_novas(sessao, [vaga])
    assert len(resultado.novas) == 1 and resultado.ja_vistas == 0 and resultado.repetidas == 0
    sessao.expunge_all()
    salva = sessao.scalars(select(VagaDB)).one()
    assert salva.id_hash == calcular_id_hash(vaga)
    assert (salva.titulo, salva.empresa, salva.cidade, salva.uf, salva.local) == (
        vaga.titulo, "Coodesh", "itajai", "SC", "Itajaí - SC",
    )
    assert salva.publicada_em == vaga.publicada_em
    assert salva.tags == ["CLT", "Remoto"]


def test_mesma_vaga_em_duas_fontes_vira_um_registro(sessao):
    """A primeira fonte a trazer ganha (a Gupy roda antes no app)."""
    gupy = _vaga(link="https://coodesh.gupy.io/job/123", fonte="gupy")
    github = _vaga()
    resultado = salvar_novas(sessao, [gupy, github])
    assert len(resultado.novas) == 1 and resultado.repetidas == 1
    assert sessao.scalars(select(VagaDB.fonte)).one() == "gupy"


def test_rodar_duas_vezes_nao_traz_nada_novo_na_segunda(sessao):
    vagas = [_vaga(), _vaga(titulo="Dev Python Júnior", empresa="WEG", cidade="itajai")]
    primeira = salvar_novas(sessao, vagas)
    segunda = salvar_novas(sessao, vagas)
    assert len(primeira.novas) == 2
    assert segunda.novas == [] and segunda.ja_vistas == 2
    assert _total(sessao) == 2


def test_so_as_novas_entram_numa_coleta_misturada(sessao):
    salvar_novas(sessao, [_vaga()])
    resultado = salvar_novas(sessao, [_vaga(), _vaga(empresa="WEG")])
    assert [v.empresa for v in resultado.novas] == ["WEG"]
    assert resultado.ja_vistas == 1
    assert _total(sessao) == 2


def test_coleta_vazia_nao_faz_nada(sessao):
    resultado = salvar_novas(sessao, [])
    assert resultado.novas == [] and resultado.ja_vistas == 0
    assert _total(sessao) == 0


# --- vagas_nao_enviadas -----------------------------------------------------------


def _salvar(sessao, *datas) -> list[VagaDB]:
    vagas = [
        _vaga(empresa=f"Empresa {n}", publicada_em=data) for n, data in enumerate(datas)
    ]
    return salvar_novas(sessao, vagas).novas


def test_nao_enviadas_vem_das_mais_recentes_para_as_mais_antigas(sessao):
    _salvar(
        sessao,
        datetime(2026, 12, 10, tzinfo=UTC),
        None,  # vaga sem data vai para o fim
        datetime(2026, 12, 15, tzinfo=UTC),
    )
    assert [v.empresa for v in vagas_nao_enviadas(sessao)] == ["Empresa 2", "Empresa 0", "Empresa 1"]


def test_vaga_enviada_sai_da_lista_so_daquele_canal(sessao):
    a, b = _salvar(sessao, datetime(2026, 12, 15, tzinfo=UTC), datetime(2026, 12, 14, tzinfo=UTC))
    sessao.add(Envio(vaga_id=a.id, canal="telegram"))
    sessao.commit()
    assert [v.id for v in vagas_nao_enviadas(sessao, "telegram")] == [b.id]
    assert [v.id for v in vagas_nao_enviadas(sessao, "obsidian")] == [a.id, b.id]


def test_registrar_envio_tira_as_vagas_da_fila(sessao):
    a, b, c = _salvar(sessao, *[datetime(2026, 12, d, tzinfo=UTC) for d in (15, 14, 13)])
    registrar_envio(sessao, [a, c])
    assert [v.id for v in vagas_nao_enviadas(sessao)] == [b.id]
    assert {e.canal for e in sessao.scalars(select(Envio))} == {"telegram"}


def test_fila_pode_ser_limitada_as_vagas_coletadas_recentemente(sessao):
    antiga, nova = _salvar(sessao, None, None)
    antiga.coletada_em = datetime.now(UTC) - timedelta(days=10)
    sessao.commit()
    desde = datetime.now(UTC) - timedelta(days=7)
    assert [v.id for v in vagas_nao_enviadas(sessao, coletadas_desde=desde)] == [nova.id]
    assert len(vagas_nao_enviadas(sessao)) == 2  # sem limite, as duas


def test_vaga_ja_vista_que_nao_foi_enviada_continua_aguardando(sessao):
    """Se o envio falhar num dia, a vaga não se perde: ela continua na fila no dia seguinte."""
    salvar_novas(sessao, [_vaga()])
    salvar_novas(sessao, [_vaga()])  # coleta do dia seguinte: já vista, nada novo
    assert len(vagas_nao_enviadas(sessao)) == 1
