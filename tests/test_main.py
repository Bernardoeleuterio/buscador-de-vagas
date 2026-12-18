import logging
import re

import pytest
import yaml

from buscador import main as modulo_main
from buscador.banco import Base, criar_engine
from buscador.coletores.base import ColetaFalhou, Coletor
from buscador.coletores.github import ColetorGitHub
from buscador.coletores.gupy import ColetorGupy
from buscador.coletores.remotar import ColetorRemotar
from buscador.main import coletar, main, montar_coletores, resumo, termos_de_busca
from buscador.modelos import Vaga
from buscador.perfil import Perfil


def _vaga(n: int, fonte: str, titulo: str = "Desenvolvedor Python") -> Vaga:
    return Vaga(titulo=f"{titulo} {n}", empresa="X", link=f"https://x.com/{fonte}/{n}", fonte=fonte)


class ColetorFalso(Coletor):
    def __init__(self, nome: str, quantas: int = 0, erro: Exception | None = None, titulo: str = "Desenvolvedor Python"):
        self.nome = nome
        self.quantas = quantas
        self.erro = erro
        self.titulo = titulo
        self.chamado = False

    def buscar(self) -> list[Vaga]:
        self.chamado = True
        if self.erro:
            raise self.erro
        return [_vaga(n, self.nome, self.titulo) for n in range(self.quantas)]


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
    gupy, remotar, github, *novas = montar_coletores(PERFIL)
    assert [c.nome for c in novas] == ["solides", "inhire", "greenhouse", "lever", "trabalhabrasil"]
    assert isinstance(gupy, ColetorGupy) and isinstance(github, ColetorGitHub)
    assert isinstance(remotar, ColetorRemotar)
    assert remotar.categorias == (13, 4)  # "Desenvolvedor..." -> Programação; "Analista de dados" -> Dados
    assert gupy.termos == tuple(termos_de_busca(PERFIL))
    assert gupy.estados == ("Santa Catarina",)


def test_remotar_so_com_as_categorias_dos_cargos_do_perfil():
    so_dados = PERFIL.model_copy(update={"cargos": ["Analista de dados"]})
    assert [c.nome for c in montar_coletores(so_dados)][:3] == ["gupy", "remotar", "github"]
    assert montar_coletores(so_dados)[1].categorias == (4,)
    outro = PERFIL.model_copy(update={"cargos": ["Designer de produto"]})
    assert [c.nome for c in montar_coletores(outro)][:2] == ["gupy", "github"]  # sem categoria na Remotar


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
def banco(tmp_path, monkeypatch):
    """Banco SQLite temporário com as tabelas criadas, apontado pelo DATABASE_URL."""
    url = f"sqlite:///{(tmp_path / 'vagas.db').as_posix()}"
    engine = criar_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    monkeypatch.setenv("DATABASE_URL", url)
    return url


class _Terca(modulo_main.datetime):
    """Relógio parado numa terça (22/12/2026, 8h em Brasília)."""

    @classmethod
    def now(cls, tz=None):
        return modulo_main.datetime(2026, 12, 22, 11, 0, tzinfo=modulo_main.UTC).astimezone(tz)


@pytest.fixture(autouse=True)
def dia_util_fixo(monkeypatch):
    """Sem isto, numa segunda-feira de verdade o resumo semanal entraria como mensagem extra
    e os testes que contam as mensagens enviadas falhariam só naquele dia."""
    monkeypatch.setattr(modulo_main, "datetime", _Terca)


@pytest.fixture
def perfil_de_teste(tmp_path, monkeypatch):
    """Perfil fixo para os testes do main não dependerem do perfil.yaml de verdade."""
    caminho = tmp_path / "perfil.yaml"
    dados = PERFIL.model_dump()
    dados["palavras_proibidas"] = ["sênior"]
    caminho.write_text(yaml.safe_dump(dados, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(modulo_main, "CAMINHO_PADRAO", caminho)
    return caminho


@pytest.fixture
def fontes_falsas(monkeypatch, banco, perfil_de_teste):
    def usar(*coletores):
        monkeypatch.setattr(modulo_main, "montar_coletores", lambda perfil, *extras: list(coletores))

    return usar


def test_main_mostra_o_resumo_e_sai_com_zero(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", 2), ColetorFalso("github", erro=RuntimeError("fora do ar")))
    assert main([]) == 0  # uma fonte fora do ar sozinha não é falha da execução
    saida = capsys.readouterr().out
    assert "Total: 2 vaga(s)" in saida
    assert "Novas: 2 · já vistas antes: 0" in saida
    assert "Fila de envio: 2 vaga(s) → 2 passam no filtro" in saida
    assert "Top 2 por nota:" in saida
    assert "https://x.com/gupy/0" not in saida  # sem --listar, links e detalhes ficam de fora


def test_main_rodando_duas_vezes_nao_traz_nada_novo(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", 3))
    main([])
    capsys.readouterr()
    main([])
    saida = capsys.readouterr().out
    assert "Novas: 0 · já vistas antes: 3" in saida
    assert "Fila de envio: 3 vaga(s)" in saida  # nada foi enviado ainda: continuam na fila


def test_main_sem_tabelas_avisa_para_rodar_o_alembic(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'vazio.db').as_posix()}")
    coletor = ColetorFalso("gupy", 1)
    monkeypatch.setattr(modulo_main, "montar_coletores", lambda perfil, *extras: [coletor])
    assert main([]) == 2
    assert "alembic upgrade head" in capsys.readouterr().err
    assert not coletor.chamado  # o banco é conferido antes de gastar tempo coletando


def test_main_com_listar_mostra_as_vagas_que_passaram(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", 2), ColetorFalso("github", 1, titulo="Desenvolvedor Sênior"))
    main(["--listar"])
    saida = capsys.readouterr().out
    assert re.search(r"- \[\d+\] Desenvolvedor Python 0 — X \[⚠️ modalidade não informada\] \(gupy\)", saida)
    assert "https://x.com/gupy/1" in saida
    assert "nível não informado" in saida  # a nota vem explicada
    assert "Desenvolvedor Sênior" not in saida


def test_main_mostra_quantas_sairam_em_cada_regra(fontes_falsas, capsys):
    fontes_falsas(
        ColetorFalso("gupy", 2),
        ColetorFalso("outra", 3, titulo="Estágio em Música"),
        ColetorFalso("mais", 1, titulo="Desenvolvedor Sênior"),
    )
    main([])
    saida = capsys.readouterr().out
    assert "Fila de envio: 6 vaga(s) → 2 passam no filtro" in saida
    assert "Eliminadas: cargo fora do perfil: 3 · palavra proibida: 1" in saida


class ColetorComLocal(ColetorFalso):
    """Uma vaga de cada tipo de local."""

    def buscar(self) -> list[Vaga]:
        self.chamado = True
        base = {"empresa": "X", "fonte": self.nome}
        return [
            Vaga(titulo="Desenvolvedor Remoto", link="https://x.com/1", modalidade="remoto", **base),
            Vaga(titulo="Desenvolvedor Itajaí", link="https://x.com/2", modalidade="presencial", cidade="Itajaí", **base),
            Vaga(titulo="Desenvolvedor Blumenau", link="https://x.com/3", modalidade="presencial", cidade="Blumenau", **base),
        ]


@pytest.mark.parametrize(
    "filtro, passam",
    [
        ([], 2),  # perfil do teste: remoto + presencial em Itajaí
        (["--filtro", "remoto"], 1),
        (["--filtro", "itajai"], 1),
        (["--filtro", "REMOTO+ITAJAI"], 2),
        (["--filtro", "todas"], 3),
    ],
)
def test_main_com_filtro_de_local(fontes_falsas, capsys, filtro, passam):
    fontes_falsas(ColetorComLocal("gupy"))
    assert main(filtro) == 0
    saida = capsys.readouterr().out
    assert f"→ {passam} passam no filtro" in saida


def test_main_com_filtro_desconhecido_lista_as_opcoes(fontes_falsas, capsys):
    fontes_falsas(ColetorComLocal("gupy"))
    assert main(["--filtro", "floripa"]) == 2
    erro = capsys.readouterr().err
    assert "Filtro desconhecido: 'floripa'" in erro
    assert "remoto+itajai" in erro


def test_main_mostra_o_top_ordenado_pela_nota(fontes_falsas, capsys):
    class Variadas(ColetorFalso):
        def buscar(self):
            base = {"empresa": "X", "fonte": "gupy", "modalidade": "remoto"}
            return [
                Vaga(titulo="Desenvolvedor Java", link="https://x.com/1", **base),
                Vaga(titulo="Desenvolvedor Python Júnior", link="https://x.com/2", **base),
            ]

    fontes_falsas(Variadas("gupy"))
    main([])
    saida = capsys.readouterr().out
    top = saida[saida.index("Top 2 por nota:"):]
    assert top.index("Desenvolvedor Python Júnior") < top.index("Desenvolvedor Java")


def test_main_sem_vagas_aprovadas_avisa(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", 2, titulo="Estágio em Música"))
    main([])
    assert "Nenhuma vaga passou no filtro." in capsys.readouterr().out


class TelegramFalso:
    def __init__(self, falhar: bool = False):
        self.mensagens: list[str] = []
        self.teclados: list = []
        self.falhar = falhar

    def enviar(self, texto: str, teclado=None) -> None:
        if self.falhar:
            raise modulo_main.ErroTelegram("o Telegram respondeu 400: chat not found")
        self.mensagens.append(texto)
        self.teclados.append(teclado)


@pytest.fixture
def telegram_falso(monkeypatch):
    def usar(falhar: bool = False) -> TelegramFalso:
        falso = TelegramFalso(falhar)
        monkeypatch.setenv("TELEGRAM_TOKEN", "123:abc")
        monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
        monkeypatch.setattr(modulo_main, "Telegram", lambda token, chat_id: falso)
        return falso

    return usar


def test_enviar_manda_o_top_e_tira_da_fila(fontes_falsas, telegram_falso, capsys):
    falso = telegram_falso()
    fontes_falsas(ColetorFalso("gupy", 3))
    assert main(["--enviar"]) == 0
    assert len(falso.mensagens) == 1 and falso.mensagens[0].count("Desenvolvedor Python") == 3
    assert len(falso.teclados[0]) == 3  # uma linha de botões por vaga
    assert "📨 Enviado no Telegram: 3 vaga(s)" in capsys.readouterr().out
    # No dia seguinte, as mesmas vagas não voltam: só o aviso de que não há nada novo.
    assert main(["--enviar"]) == 0
    assert "Nenhuma vaga nova hoje." in falso.mensagens[1]


def test_enviar_manda_no_maximo_o_top_10(fontes_falsas, telegram_falso, capsys):
    falso = telegram_falso()
    fontes_falsas(ColetorFalso("gupy", 13))
    main(["--enviar"])
    assert falso.mensagens[0].count("<a href") == 10
    assert "13 vagas passaram no filtro · as 10 melhores" in falso.mensagens[0]
    falso.mensagens.clear()
    main(["--enviar"])  # as 3 que sobraram vão no dia seguinte
    assert falso.mensagens[0].count("<a href") == 3


def test_resumo_da_semana_vai_com_resumo(fontes_falsas, telegram_falso, capsys):
    falso = telegram_falso()
    fontes_falsas(ColetorFalso("gupy", 2))
    assert main(["--enviar", "--resumo"]) == 0
    assert falso.mensagens[-1].startswith("📊 <b>Resumo da semana")
    assert "📊 Resumo da semana enviado" in capsys.readouterr().out


def test_sem_resumo_fora_de_segunda_so_vai_a_mensagem_do_dia(fontes_falsas, telegram_falso, capsys):
    falso = telegram_falso()
    fontes_falsas(ColetorFalso("gupy", 2))
    main(["--enviar"])
    assert len(falso.mensagens) == 1


def test_falha_no_telegram_nao_marca_nada_como_enviado(fontes_falsas, telegram_falso, capsys):
    telegram_falso(falhar=True)
    fontes_falsas(ColetorFalso("gupy", 2))
    assert main(["--enviar"]) == 1  # o Actions marca a execução como falha
    assert "chat not found" in capsys.readouterr().err
    falso = telegram_falso()
    main(["--enviar"])
    assert falso.mensagens[0].count("<a href") == 2  # continuaram na fila


def test_enviar_sem_telegram_configurado_para_antes_de_coletar(fontes_falsas, capsys):
    coletor = ColetorFalso("gupy", 1)
    fontes_falsas(coletor)
    assert main(["--enviar"]) == 2
    assert "TELEGRAM_TOKEN e TELEGRAM_CHAT_ID" in capsys.readouterr().err
    assert not coletor.chamado


def test_main_guarda_as_respostas_dos_comandos(fontes_falsas, banco, capsys):
    from sqlalchemy import select

    from buscador.banco import fabrica_de_sessoes
    from buscador.tabelas import RespostaBot

    fontes_falsas(ColetorFalso("gupy", 2))
    main([])
    engine = criar_engine(banco)
    with fabrica_de_sessoes(engine)() as sessao:
        respostas = {r.comando: r.texto for r in sessao.scalars(select(RespostaBot))}
    engine.dispose()
    assert "/remoto" in respostas and "/ajuda" in respostas
    assert respostas["/todas"].count("<a href") == 2


def test_obsidian_grava_so_as_vagas_novas_que_passaram(fontes_falsas, tmp_path, capsys):
    cofre = tmp_path / "cofre"
    cofre.mkdir()
    fontes_falsas(ColetorFalso("gupy", 2), ColetorFalso("outra", 1, titulo="Estágio em Música"))
    assert main(["--obsidian", str(cofre)]) == 0
    [nota] = (cofre / "Vagas").iterdir()
    texto = nota.read_text(encoding="utf-8")
    assert texto.count("- [ ] **") == 2 and "Música" not in texto
    assert "📝 Obsidian: 2 vaga(s)" in capsys.readouterr().out
    # Segunda execução: nada novo, nota intacta.
    main(["--obsidian", str(cofre)])
    assert "📝 Obsidian: 0 vaga(s)" in capsys.readouterr().out
    assert nota.read_text(encoding="utf-8") == texto


def test_obsidian_com_pasta_inexistente_para_antes_de_coletar(fontes_falsas, tmp_path, capsys):
    coletor = ColetorFalso("gupy", 1)
    fontes_falsas(coletor)
    assert main(["--obsidian", str(tmp_path / "nao-existe")]) == 2
    assert "Pasta do cofre não encontrada" in capsys.readouterr().err
    assert not coletor.chamado


def test_sem_enviar_nada_vai_para_o_telegram(fontes_falsas, telegram_falso, capsys):
    falso = telegram_falso()
    fontes_falsas(ColetorFalso("gupy", 2))
    main([])
    assert falso.mensagens == []


def test_main_com_eliminadas_mostra_o_motivo(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", 1, titulo="Desenvolvedor Sênior"))
    main(["--eliminadas"])
    saida = capsys.readouterr().out
    assert "- Desenvolvedor Sênior 0 — X" in saida
    assert "✗ palavra proibida: sênior" in saida


def test_main_sai_com_um_quando_todas_as_fontes_falham(fontes_falsas, capsys):
    fontes_falsas(ColetorFalso("gupy", erro=RuntimeError()), ColetorFalso("github", erro=RuntimeError()))
    assert main([]) == 1


def test_main_com_perfil_invalido_sai_com_dois(tmp_path, fontes_falsas, capsys):
    ruim = tmp_path / "perfil.yaml"
    ruim.write_text("cargos: []\n", encoding="utf-8")
    fontes_falsas(ColetorFalso("gupy", 1))
    assert main(["--perfil", str(ruim)]) == 2
    assert "Erro no perfil" in capsys.readouterr().err
