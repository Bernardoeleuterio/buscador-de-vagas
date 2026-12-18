import logging

import pytest

from buscador import main as modulo_main
from buscador.coletores.base import ColetaFalhou, Coletor
from buscador.coletores.github import ColetorGitHub
from buscador.coletores.gupy import ColetorGupy
from buscador.main import coletar, main, montar_coletores, resumo, termos_de_busca
from buscador.modelos import Vaga
from buscador.perfil import Perfil


def _vaga(n: int, fonte: str) -> Vaga:
    return Vaga(titulo=f"Vaga {n}", empresa="X", link=f"https://x.com/{fonte}/{n}", fonte=fonte)


class ColetorFalso(Coletor):
    def __init__(self, nome: str, quantas: int = 0, erro: Exception | None = None):
        self.nome = nome
        self.quantas = quantas
        self.erro = erro
        self.chamado = False

    def buscar(self) -> list[Vaga]:
        self.chamado = True
        if self.erro:
            raise self.erro
        return [_vaga(n, self.nome) for n in range(self.quantas)]


def _relogio(*tempos):
    """Relógio falso: devolve os tempos em sequência (início e fim de cada fonte)."""
    valores = iter(tempos)
    return lambda: next(valores)


PERFIL = Perfil.model_validate(
    {
        "cargos": ["Desenvolvedor back-end", "Analista de dados"],
        "niveis": ["estagio", "junior", "pleno"],
        "tecnologias": ["Python"],
        "contratos": ["clt"],
        "filtros": {"modalidade": ["remoto", "presencial"], "cidades": ["Itajaí"], "estado": "Santa Catarina"},
    }
)


# --- termos e coletores a partir do perfil ----------------------------------------


def test_termos_de_busca_juntam_cargos_termos_gerais_e_niveis():
    assert termos_de_busca(PERFIL) == [
        "Desenvolvedor back-end",
        "Analista de dados",
        "desenvolvedor",
        "estágio",
        "júnior",
    ]  # "pleno" não vira termo: amplo demais e fora do foco


def test_termos_de_busca_nao_repetem_ignorando_maiusculas():
    perfil = PERFIL.model_copy(update={"cargos": ["Desenvolvedor", "DESENVOLVEDOR"], "niveis": ["junior"]})
    assert termos_de_busca(perfil) == ["Desenvolvedor", "júnior"]


def test_montar_coletores_usa_termos_e_estado_do_perfil():
    gupy, github = montar_coletores(PERFIL)
    assert isinstance(gupy, ColetorGupy) and isinstance(github, ColetorGitHub)
    assert gupy.termos == tuple(termos_de_busca(PERFIL))
    assert gupy.estados == ("Santa Catarina",)


def test_perfil_so_remoto_nao_busca_por_estado():
    perfil = PERFIL.model_copy(update={"filtros": PERFIL.filtros.model_copy(update={"estado": None})})
    assert montar_coletores(perfil)[0].estados == ()


# --- coletar ----------------------------------------------------------------------


def test_coletar_junta_as_vagas_de_todas_as_fontes():
    resultado = coletar([ColetorFalso("a", 2), ColetorFalso("b", 3)], relogio=_relogio(0, 1.5, 1.5, 4))
    assert len(resultado.vagas) == 5
    assert [(f.nome, len(f.vagas), f.segundos) for f in resultado.fontes] == [("a", 2, 1.5), ("b", 3, 2.5)]
    assert resultado.falhas == [] and not resultado.tudo_falhou


@pytest.mark.parametrize(
    "erro",
    [
        ColetaFalhou("a página mudou"),
        RuntimeError("bug no coletor"),
        KeyError("campo_que_sumiu"),
    ],
)
def test_fonte_que_quebra_nao_derruba_as_outras(erro, caplog):
    quebrada = ColetorFalso("quebrada", erro=erro)
    depois = ColetorFalso("depois", 2)
    with caplog.at_level(logging.ERROR):
        resultado = coletar([quebrada, depois])
    assert depois.chamado
    assert len(resultado.vagas) == 2
    assert [f.nome for f in resultado.falhas] == ["quebrada"]
    assert type(erro).__name__ in resultado.falhas[0].erro
    assert "fonte quebrada falhou" in caplog.text  # o traceback vai para o log


def test_tudo_falhou_so_quando_nenhuma_fonte_funciona():
    assert coletar([ColetorFalso("a", erro=RuntimeError()), ColetorFalso("b", erro=RuntimeError())]).tudo_falhou
    assert not coletar([ColetorFalso("a", erro=RuntimeError()), ColetorFalso("b", 0)]).tudo_falhou
    assert not coletar([]).tudo_falhou


# --- resumo -----------------------------------------------------------------------


def test_resumo_mostra_cada_fonte_e_o_total():
    resultado = coletar(
        [ColetorFalso("gupy", 25), ColetorFalso("github", erro=ColetaFalhou("limite da API"))],
        relogio=_relogio(0, 14.2, 14.2, 14.5),
    )
    texto = resumo(resultado)
    assert "✅ gupy" in texto and "25 vaga(s)" in texto and "14.2 s" in texto
    assert "❌ github" in texto and "ColetaFalhou: limite da API" in texto
    assert "Total: 25 vaga(s) de 2 fonte(s)" in texto
    assert "Fonte(s) com falha: github" in texto


# --- main -------------------------------------------------------------------------


@pytest.fixture
def fontes_falsas(monkeypatch):
    def usar(*coletores):
        monkeypatch.setattr(modulo_main, "montar_coletores", lambda perfil: list(coletores))

    return usar


def test_main_mostra_o_resumo_e_sai_com_zero(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", 2), ColetorFalso("github", erro=RuntimeError("fora do ar")))
    assert main([]) == 0  # uma fonte fora do ar sozinha não é falha da execução
    saida = capsys.readouterr().out
    assert "Total: 2 vaga(s)" in saida
    assert "Vaga 0" not in saida  # sem --listar, só o resumo


def test_main_com_listar_mostra_cada_vaga(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", 2))
    main(["--listar"])
    saida = capsys.readouterr().out
    assert "- Vaga 0 — X [nao_informado] (gupy)" in saida
    assert "https://x.com/gupy/1" in saida


def test_main_sai_com_um_quando_todas_as_fontes_falham(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", erro=RuntimeError()), ColetorFalso("github", erro=RuntimeError()))
    assert main([]) == 1


def test_main_com_perfil_invalido_sai_com_dois(tmp_path, fontes_falsas, capsys):
    ruim = tmp_path / "perfil.yaml"
    ruim.write_text("cargos: []\n", encoding="utf-8")
    fontes_falsas(ColetorFalso("gupy", 1))
    assert main(["--perfil", str(ruim)]) == 2
    assert "Erro no perfil" in capsys.readouterr().err
