from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from buscador.banco import Base, criar_engine
from buscador.coletores.base import Coletor
from buscador.historico import salvar_novas
from buscador.modelos import Vaga
from buscador.painel_dados import (
    FiltrosDoPainel,
    buscar_agora,
    fontes_guardadas,
    filtrar_e_pontuar,
    mudar_status,
    vagas_guardadas,
)
from buscador.perfil import Perfil
from buscador.tabelas import VagaDB

PERFIL = Perfil.model_validate(
    {
        "cargos": ["Desenvolvedor back-end"],
        "niveis": ["junior"],
        "tecnologias": ["Python", "React"],
        "contratos": ["clt"],
        "palavras_proibidas": ["sênior"],
        "filtros": {"modalidade": ["remoto", "presencial"], "cidades": ["Itajaí"], "estado": "Santa Catarina"},
    }
)
AGORA = datetime.now(UTC)


def _vaga(n, titulo="Desenvolvedor Python", modalidade="remoto", cidade=None, fonte="gupy", descricao=""):
    return Vaga(
        titulo=titulo, empresa=f"Empresa {n}", link=f"https://x.com/{n}", fonte=fonte,
        modalidade=modalidade, cidade=cidade, descricao=descricao, publicada_em=AGORA - timedelta(hours=n),
    )


VAGAS = [
    _vaga(1, "Desenvolvedor Python React"),
    _vaga(2, "Desenvolvedor Java", fonte="remotar"),
    _vaga(3, "Desenvolvedor Python", "presencial", "Itajaí", fonte="github:backend-br/vagas"),
    _vaga(4, "Desenvolvedor Sênior Python"),
    _vaga(5, "Estágio em Música"),
]


def _titulos(linhas):
    return [l.vaga.titulo for l in linhas]


# --- filtrar_e_pontuar ----------------------------------------------------------------


def test_padrao_aplica_o_perfil_e_ordena_pela_nota():
    linhas = filtrar_e_pontuar(VAGAS, PERFIL, FiltrosDoPainel())
    assert _titulos(linhas) == ["Desenvolvedor Python React", "Desenvolvedor Python", "Desenvolvedor Java"]
    assert linhas[0].nota >= linhas[1].nota >= linhas[2].nota


def test_sem_o_filtro_do_perfil_mostra_tudo_com_o_motivo():
    linhas = filtrar_e_pontuar(VAGAS, PERFIL, FiltrosDoPainel(regras_do_perfil=False))
    assert len(linhas) == 5
    motivos = {l.vaga.titulo: l.motivo for l in linhas}
    assert motivos["Desenvolvedor Sênior Python"] == "palavra proibida: sênior"
    assert motivos["Estágio em Música"] == "cargo fora do perfil"
    assert motivos["Desenvolvedor Python React"] is None


@pytest.mark.parametrize(
    "filtros, esperado",
    [
        (FiltrosDoPainel(texto="react"), ["Desenvolvedor Python React"]),
        (FiltrosDoPainel(texto="JAVA"), ["Desenvolvedor Java"]),
        (FiltrosDoPainel(modalidades={"presencial"}), ["Desenvolvedor Python"]),
        (FiltrosDoPainel(filtro_local="itajai"), ["Desenvolvedor Python"]),
        (FiltrosDoPainel(filtro_local="remoto"), ["Desenvolvedor Python React", "Desenvolvedor Java"]),
        (FiltrosDoPainel(fontes={"github"}), ["Desenvolvedor Python"]),  # "github:backend-br/vagas" -> github
    ],
)
def test_cada_filtro_da_tela(filtros, esperado):
    assert _titulos(filtrar_e_pontuar(VAGAS, PERFIL, filtros)) == esperado


def test_nota_minima():
    todas = filtrar_e_pontuar(VAGAS, PERFIL, FiltrosDoPainel())
    corte = todas[1].nota + 1
    assert _titulos(filtrar_e_pontuar(VAGAS, PERFIL, FiltrosDoPainel(nota_minima=corte))) == [todas[0].vaga.titulo]


def test_texto_procura_na_descricao_sem_acento():
    vagas = [_vaga(1, "Desenvolvedor", descricao="Experiência com Programação funcional")]
    assert len(filtrar_e_pontuar(vagas, PERFIL, FiltrosDoPainel(texto="programacao"))) == 1


def test_linha_mostra_local_e_fonte_curta():
    [linha] = filtrar_e_pontuar([VAGAS[2]], PERFIL, FiltrosDoPainel())
    assert linha.onde == "📍 presencial · itajai"
    assert linha.fonte == "github"


# --- vagas guardadas e status -----------------------------------------------------------


def test_vagas_guardadas_respeita_dias_e_status(sessao):
    novas = salvar_novas(sessao, VAGAS[:3]).novas
    novas[0].publicada_em = AGORA - timedelta(days=20)
    novas[1].status = "descartada"
    sessao.commit()
    linhas = vagas_guardadas(sessao, PERFIL, FiltrosDoPainel(dias=7), agora=AGORA)
    assert _titulos(linhas) == ["Desenvolvedor Python"]
    assert linhas[0].ja_guardada and linhas[0].id is not None
    com_descartadas = FiltrosDoPainel(dias=30, status={"nova", "descartada"})
    assert len(vagas_guardadas(sessao, PERFIL, com_descartadas, agora=AGORA)) == 3


def test_dias_contam_pela_publicacao_e_sem_ela_pela_coleta(sessao):
    # Caso real: tudo coletado no mesmo dia, publicado em dias diferentes. Antes, mudar os dias
    # do painel não mudava nada, porque o filtro olhava a data da coleta.
    novas = salvar_novas(sessao, VAGAS[:3]).novas
    novas[0].publicada_em = AGORA - timedelta(days=2)
    novas[1].publicada_em = AGORA - timedelta(days=6)
    novas[2].publicada_em = None
    for v in novas:
        v.coletada_em = AGORA - timedelta(hours=1)
    sessao.commit()
    contar = lambda d: len(vagas_guardadas(sessao, PERFIL, FiltrosDoPainel(dias=d, regras_do_perfil=False), agora=AGORA))
    assert contar(1) == 1  # só a sem data de publicação (achada há 1 hora)
    assert contar(4) == 2
    assert contar(7) == 3


def test_fontes_guardadas(sessao):
    salvar_novas(sessao, VAGAS[:3])
    assert fontes_guardadas(sessao) == ["github", "gupy", "remotar"]


def test_mudar_status_como_no_telegram(sessao):
    [vaga] = salvar_novas(sessao, VAGAS[:1]).novas
    mudar_status(sessao, vaga.id, "candidatada")
    sessao.expire_all()
    guardada = sessao.get(VagaDB, vaga.id)
    assert guardada.status == "candidatada" and guardada.status_em is not None
    with pytest.raises(ValueError, match="status desconhecido"):
        mudar_status(sessao, vaga.id, "contratado")
    with pytest.raises(ValueError, match="não existe"):
        mudar_status(sessao, 999, "vista")


# --- buscar agora -----------------------------------------------------------------------


class Falso(Coletor):
    def __init__(self, nome, vagas):
        self.nome, self._vagas = nome, vagas

    def buscar(self):
        return self._vagas


def test_buscar_agora_filtra_pelo_termo_marca_as_guardadas_e_nao_grava(sessao):
    salvar_novas(sessao, VAGAS[:1])  # a de Python React já está no banco
    pedidos = []

    def montar(perfil, termos, fontes, horas):
        pedidos.append((list(termos), set(fontes), horas))
        return [Falso("gupy", VAGAS[:2]), Falso("remotar", [VAGAS[2], _vaga(9, "Desenvolvedor Ruby")])]

    linhas, resultado = buscar_agora(PERFIL, ["python"], {"gupy", "remotar"}, 48, FiltrosDoPainel(), sessao, montar)
    assert pedidos == [(["python"], {"gupy", "remotar"}, 48)]
    assert _titulos(linhas) == ["Desenvolvedor Python React", "Desenvolvedor Python"]  # Java e Ruby sem "python"
    assert [l.ja_guardada for l in linhas] == [True, False]
    assert linhas[0].id is not None  # virou a vaga do banco: dá para mudar o status
    assert len(resultado.fontes) == 2
    assert sessao.query(VagaDB).count() == 1  # nada foi gravado


def test_buscar_agora_junta_a_mesma_vaga_de_duas_fontes(sessao):
    def montar(*_):
        return [Falso("gupy", VAGAS[:1]), Falso("remotar", [VAGAS[0].model_copy(update={"fonte": "remotar"})])]

    linhas, _ = buscar_agora(PERFIL, [], {"gupy", "remotar"}, 24, FiltrosDoPainel(), sessao, montar)
    assert len(linhas) == 1 and linhas[0].fonte == "gupy"


# --- a tela abre sem erro ---------------------------------------------------------------


def test_tela_abre_e_mostra_as_vagas(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest

    url = f"sqlite:///{(tmp_path / 'vagas.db').as_posix()}"
    engine = criar_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    monkeypatch.setenv("DATABASE_URL", url)

    app = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "painel" / "app.py"), default_timeout=30)
    app.run()
    assert not app.exception
    assert app.title[0].value == "🔎 Buscador de Vagas"
    assert [t.label for t in app.tabs] == ["📚 Vagas guardadas", "✅ Minhas candidaturas (0)", "🔎 Buscar agora"]
    assert app.metric[0].value == "0"


# --- marcar candidatura no painel -------------------------------------------------------

from buscador.painel_dados import Linha, marcar, minhas_candidaturas  # noqa: E402


def test_marcar_vaga_guardada_e_listar_candidaturas(sessao):
    novas = salvar_novas(sessao, VAGAS[:3]).novas
    linhas = vagas_guardadas(sessao, PERFIL, FiltrosDoPainel(dias=3650, regras_do_perfil=False))
    alvo = next(l for l in linhas if l.id == novas[1].id)
    marcar(sessao, alvo, "candidatada")
    [candidatura] = minhas_candidaturas(sessao, PERFIL)
    assert candidatura.id == novas[1].id and candidatura.status_em is not None
    marcar(sessao, candidatura, "nova")  # desmarcar a caixa
    assert minhas_candidaturas(sessao, PERFIL) == []


def test_marcar_vaga_do_buscar_agora_guarda_antes(sessao):
    linha = Linha(vaga=VAGAS[0], nota=50, detalhes="")
    assert linha.id is None
    marcar(sessao, linha, "candidatada")
    assert linha.ja_guardada and linha.id is not None
    sessao.expire_all()
    assert sessao.get(VagaDB, linha.id).status == "candidatada"
    assert [l.vaga.titulo for l in minhas_candidaturas(sessao, PERFIL)] == [VAGAS[0].titulo]


def test_marcar_status_inventado_falha(sessao):
    with pytest.raises(ValueError, match="status desconhecido"):
        marcar(sessao, Linha(vaga=VAGAS[0], nota=0, detalhes=""), "contratado")
