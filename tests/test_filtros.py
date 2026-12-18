"""Filtro por regras. Os títulos das tabelas são de vagas reais coletadas em 18/12/2026."""

import pytest

from buscador.filtros import FiltroDeRegras, contem_termo, eh_do_cargo, limpar, padroes_de_cargo
from buscador.modelos import Vaga
from buscador.perfil import Perfil

PERFIL = Perfil.model_validate(
    {
        "cargos": [
            "Desenvolvedor back-end", "Desenvolvedor full stack",
            "Desenvolvedor front-end", "Analista de dados",
        ],
        "niveis": ["estagio", "junior", "trainee"],
        "tecnologias": ["Python"],
        "contratos": ["clt", "estagio", "pj"],
        "palavras_proibidas": [
            "sênior", "senior", "sr", "pleno", "pl", "tech lead", "lead", "líder",
            "especialista", "coordenador", "gerente",
        ],
        "empresas_ignoradas": ["Empresa Chata"],
        "filtros": {"modalidade": ["remoto"]},
    }
)
FILTRO = FiltroDeRegras(PERFIL)


def _vaga(titulo: str, empresa: str = "Empresa X", tags: tuple[str, ...] = ()) -> Vaga:
    return Vaga(titulo=titulo, empresa=empresa, link="https://x.com/1", fonte="teste", tags=tags)


def _regra(titulo: str, **kwargs) -> str | None:
    eliminada = FILTRO.motivo(_vaga(titulo, **kwargs))
    return eliminada.regra if eliminada else None


# --- limpar / contem_termo --------------------------------------------------------


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("PESSOA DESENVOLVEDORA SÊNIOR (BACK-END)", "pessoa desenvolvedora senior back end"),
        ("Analista Desenvolvedor SR. - Java", "analista desenvolvedor sr java"),
        ("Dev PL/SQL Júnior", "dev plsql junior"),
        ("Oracle PL / SQL", "oracle plsql"),
    ],
)
def test_limpar(texto, esperado):
    assert limpar(texto) == esperado


@pytest.mark.parametrize(
    "texto, termo, esperado",
    [
        ("Desenvolvedor Sr.", "sr", True),
        ("Desenvolvedor PL", "pl", True),
        ("Desenvolvedor PL/SQL Júnior", "pl", False),  # PL/SQL não é "pleno"
        ("Analista de Sistemas SRV", "sr", False),  # palavra inteira
        ("Tech Lead na MilkBox", "tech lead", True),
        ("Líder Técnico", "líder", True),
        ("Lider tecnico", "LÍDER", True),
        ("Desenvolvedor Júnior", "", False),
    ],
)
def test_contem_termo(texto, termo, esperado):
    assert contem_termo(limpar(texto), termo) is esperado


# --- palavras proibidas -----------------------------------------------------------


@pytest.mark.parametrize(
    "titulo",
    [
        "PESSOA DESENVOLVEDORA SÊNIOR (BACK-END)",
        "Desenvolvedor Full Stack Java Pleno",
        "Pessoa Desenvolvedora Fullstack Java/React Especialista I - Tech",
        "ANALISTA DESENVOLVEDOR SR (JAVA/ ANGUKAR/ SPRINGBOOT) - RHA486",
        "Desenvolvedor PL",
        "[Remoto] Tech Lead na MilkBox",
        "Senior Backend Engineer (Kotlin)",
        "GERENTE DE PLANTÃO TRAINEE ( CAMPECHE - FLORIANOPOLIS/SC)",
    ],
)
def test_palavra_proibida_elimina(titulo):
    assert _regra(titulo) == "palavra"


def test_motivo_diz_qual_palavra():
    assert FILTRO.motivo(_vaga("Desenvolvedor - Sênior")).motivo == "palavra proibida: sênior"


def test_pl_sql_nao_elimina_vaga_junior():
    assert _regra("Desenvolvedor PL/SQL Júnior") is None


# --- empresa ----------------------------------------------------------------------


def test_empresa_ignorada_elimina_sem_diferenciar_acento_ou_maiusculas():
    assert _regra("Desenvolvedor Python", empresa="EMPRESA CHATA LTDA") == "empresa"
    assert _regra("Desenvolvedor Python", empresa="Empresa Legal") is None


# --- nível e contrato pelas etiquetas ---------------------------------------------


@pytest.mark.parametrize(
    "tags, regra",
    [
        (("Sênior", "Python"), "nivel"),
        (("PJ", "Remoto", "Especialista", "Contrato"), "nivel"),  # Co-founder do backend-br
        (("Pleno", "Sênior"), "nivel"),
        (("Júnior", "Pleno"), None),  # um dos níveis está no perfil: passa
        (("Estagiário", "Python"), None),
        (("Autônomo",), "contrato"),
        (("Banco de talentos",), "contrato"),
        (("CLT", "Autônomo"), None),  # um dos contratos está no perfil: passa
        (("Remoto", "São Paulo", "verificada"), None),  # etiquetas sem nível/contrato
    ],
)
def test_etiquetas_de_nivel_e_contrato(tags, regra):
    assert _regra("Desenvolvedor Backend Python", tags=tags) == regra


# --- cargo ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "titulo",
    [
        "Desenvolvedor Full Stack Java/React",
        "Desenvolvedor(a) Full Stack - PJ",
        "22793-Desenvolvedor Java - Full Stack",
        "DESENVOLVEDOR FRONT-END REACT",
        "Desenvolvedor Salesforce Junior - Vaga afirmativa para pessoas pretas",
        "Pessoa Desenvolvedora Backend Java/Kotlin",
        "Desenvolvedor(a) Full Stack – IA (Python / LangGraph)",
        "Analista de Dados",
        "Estágio em Engenharia de IA · Python",
        "AI Engineer Jr. · Python & AI Agents",
        "Back-end developer Net-",
        "Full Cycle Developer (Júnior)",
        "Dev java junior",
        "Estágio em Desenvolvimento de Software",
        "Programadora Python",
        "Engenheira de Software Júnior",
        "Data Analyst Jr",
    ],
)
def test_titulo_de_cargo_do_perfil_passa(titulo):
    assert _regra(titulo) is None


@pytest.mark.parametrize(
    "titulo",
    [
        "Estágio em Música",
        "Estágio de SEO",
        "Auxiliar de Turma - Bonjinha (Estágio)",
        "Estágio em Ferramentaria",
        "Analista Jurídico Júnior | Operações Jurídicas",
        "Analista Financeiro Junior - Volkswagen Blumenau",
        "Analista de Customer Success Júnior",
        "Programador de Produção Junior",  # vaga de fábrica (PCP), não de software
        "ANALISTA PCM JUNIOR - MARAVILHA/SC",
        "PROGRAMA TRAINEE IHARA | 2027 (Parceria COTRAM)",
        "Desenvolvedor de Negócios Júnior",
        "Analista de Desenvolvimento Humano e Organizacional",
    ],
)
def test_titulo_de_outra_area_e_eliminado_por_cargo(titulo):
    assert _regra(titulo) == "cargo"


def test_cargo_que_nenhuma_familia_conhece_vale_pela_frase():
    padroes = padroes_de_cargo(["Analista de QA"])
    assert eh_do_cargo("Analista de QA Júnior", padroes)
    assert not eh_do_cargo("Analista de Dados", padroes)


def test_so_as_familias_do_perfil_valem():
    so_dados = padroes_de_cargo(["Analista de dados"])
    assert eh_do_cargo("Cientista de Dados Jr", so_dados)
    assert not eh_do_cargo("Desenvolvedor Python", so_dados)


# --- aplicar ----------------------------------------------------------------------


def test_aplicar_separa_aprovadas_e_eliminadas_com_motivo():
    vagas = [
        _vaga("Desenvolvedor Python Júnior"),
        _vaga("Desenvolvedor Sênior"),
        _vaga("Estágio em Música"),
        _vaga("Estágio em Desenvolvimento"),
    ]
    resultado = FILTRO.aplicar(vagas)
    assert [v.titulo for v in resultado.aprovadas] == ["Desenvolvedor Python Júnior", "Estágio em Desenvolvimento"]
    assert [(e.vaga.titulo, e.regra) for e in resultado.eliminadas] == [
        ("Desenvolvedor Sênior", "palavra"),
        ("Estágio em Música", "cargo"),
    ]
    assert resultado.por_regra() == {"palavra": 1, "cargo": 1}


def test_primeira_regra_que_falha_e_a_que_conta():
    """Empresa ignorada vem antes de palavra proibida."""
    eliminada = FILTRO.motivo(_vaga("Desenvolvedor Sênior", empresa="Empresa Chata"))
    assert eliminada.regra == "empresa"


def test_funciona_com_vaga_do_banco(sessao):
    from buscador.historico import salvar_novas

    salvas = salvar_novas(sessao, [_vaga("Desenvolvedor Python", tags=("Pleno",))]).novas
    assert FILTRO.motivo(salvas[0]).regra == "nivel"
