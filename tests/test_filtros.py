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


# --- filtro de local ---------------------------------------------------------------

from buscador.filtros import FiltroDeLocal, filtros_de_local, juntar  # noqa: E402

PERFIL_LOCAL = PERFIL.model_copy(
    update={
        "filtros": PERFIL.filtros.model_validate(
            {
                "modalidade": ["remoto", "hibrido", "presencial"],
                "cidades": ["Itajaí"],
                "incluir_regiao": True,
                "regiao": ["Balneário Camboriú", "Navegantes", "Camboriú", "Brusque"],
                "estado": "Santa Catarina",
            }
        )
    }
)
FILTROS = filtros_de_local(PERFIL_LOCAL)


def _vaga_local(modalidade: str, cidade: str | None = None) -> Vaga:
    return Vaga(
        titulo="Desenvolvedor Python", empresa="X", link="https://x.com/1", fonte="teste",
        modalidade=modalidade, cidade=cidade,
    )


# Uma vaga de cada combinação, como na nota do projeto.
CASOS = {
    "remota": _vaga_local("remoto"),
    "remota com cidade": _vaga_local("remoto", "Florianópolis"),
    "híbrida em Itajaí": _vaga_local("hibrido", "Itajaí"),
    "presencial em Itajaí": _vaga_local("presencial", "ITAJAÍ"),
    "presencial em Balneário": _vaga_local("presencial", "Balneário Camboriú"),
    "presencial em Blumenau": _vaga_local("presencial", "Blumenau"),
    "híbrida em São Paulo": _vaga_local("hibrido", "São Paulo"),
    "sem modalidade e sem cidade": _vaga_local("nao_informado"),
    "sem modalidade em Navegantes": _vaga_local("nao_informado", "Navegantes"),
    "sem modalidade em Belo Horizonte": _vaga_local("nao_informado", "Belo Horizonte"),
}


@pytest.mark.parametrize(
    "nome, passam",
    [
        ("remoto", {"remota", "remota com cidade", "sem modalidade e sem cidade"}),
        ("itajai", {"híbrida em Itajaí", "presencial em Itajaí"}),
        ("itajai-regiao", {
            "híbrida em Itajaí", "presencial em Itajaí", "presencial em Balneário",
            "sem modalidade em Navegantes",
        }),
        ("remoto+itajai", {
            "remota", "remota com cidade", "híbrida em Itajaí", "presencial em Itajaí",
            "sem modalidade e sem cidade",
        }),
        ("remoto+itajai-regiao", {
            "remota", "remota com cidade", "híbrida em Itajaí", "presencial em Itajaí",
            "presencial em Balneário", "sem modalidade e sem cidade", "sem modalidade em Navegantes",
        }),
        ("todas", set(CASOS)),
    ],
)
def test_cada_filtro_deixa_passar_as_vagas_certas(nome, passam):
    resultado = FILTROS[nome].aplicar(list(CASOS.values()))
    aprovadas = {k for k, v in CASOS.items() if v in resultado.aprovadas}
    assert aprovadas == passam


def test_nomes_dos_filtros_seguem_a_primeira_cidade_do_perfil():
    assert set(FILTROS) == {
        "perfil", "remoto", "todas", "itajai", "itajai-regiao", "remoto+itajai", "remoto+itajai-regiao",
    }


def test_filtro_perfil_e_o_do_yaml():
    """Perfil com região ligada = remoto + Itajaí e região."""
    assert FILTROS["perfil"].aplicar(list(CASOS.values())).aprovadas == (
        FILTROS["remoto+itajai-regiao"].aplicar(list(CASOS.values())).aprovadas
    )


def test_filtro_perfil_respeita_modalidades_escolhidas():
    so_presencial = PERFIL_LOCAL.model_copy(
        update={"filtros": PERFIL_LOCAL.filtros.model_copy(update={"modalidade": ["presencial"], "incluir_regiao": False})}
    )
    filtro = filtros_de_local(so_presencial)["perfil"]
    assert filtro.motivo(_vaga_local("presencial", "Itajaí")) is None
    assert filtro.motivo(_vaga_local("hibrido", "Itajaí")) is not None
    assert filtro.motivo(_vaga_local("remoto")) is not None


def test_perfil_so_remoto_nao_tem_filtros_de_cidade():
    so_remoto = PERFIL_LOCAL.model_copy(
        update={"filtros": PERFIL_LOCAL.filtros.model_validate({"modalidade": ["remoto"]})}
    )
    assert set(filtros_de_local(so_remoto)) == {"perfil", "remoto", "todas"}


def test_cidade_com_espaco_vira_nome_com_hifen():
    perfil = PERFIL_LOCAL.model_copy(
        update={"filtros": PERFIL_LOCAL.filtros.model_copy(update={"cidades": ["Balneário Camboriú"], "regiao": []})}
    )
    assert "remoto+balneario-camboriu" in filtros_de_local(perfil)


@pytest.mark.parametrize(
    "caso, trecho",
    [
        # Sem o texto original do anúncio, o motivo mostra a cidade padronizada
        ("presencial em Blumenau", "presencial em blumenau, fora do filtro 'remoto+itajai'"),
        ("sem modalidade em Belo Horizonte", "modalidade não informada em belo horizonte"),
    ],
)
def test_motivo_de_local_diz_onde_e_qual_filtro(caso, trecho):
    eliminada = FILTROS["remoto+itajai"].motivo(CASOS[caso])
    assert eliminada.regra == "local"
    assert trecho in eliminada.motivo


def test_motivo_usa_o_texto_original_do_anuncio():
    vaga = _vaga_local("presencial", "Criciúma").model_copy(update={"local": "Criciúma, Santa Catarina"})
    assert "presencial em Criciúma, Santa Catarina" in FILTROS["perfil"].motivo(vaga).motivo


def test_filtro_itajai_diz_que_nao_aceita_remoto():
    assert "não aceita remoto" in FILTROS["itajai"].motivo(CASOS["remota"]).motivo


def test_funciona_com_vaga_do_banco_que_guarda_cidade_normalizada(sessao):
    from buscador.historico import salvar_novas

    salva = salvar_novas(sessao, [_vaga_local("presencial", "Balneário Camboriú")]).novas[0]
    assert salva.cidade == "balneario camboriu"
    assert FILTROS["itajai-regiao"].motivo(salva) is None


def test_juntar_soma_as_eliminadas_e_fica_com_as_aprovadas_do_ultimo():
    regras = FILTRO.aplicar([_vaga("Desenvolvedor Sênior"), _vaga_local("presencial", "Blumenau"), _vaga_local("remoto")])
    local = FILTROS["remoto"].aplicar(regras.aprovadas)
    total = juntar(regras, local)
    assert len(total.aprovadas) == 1
    assert total.por_regra() == {"palavra": 1, "local": 1}


def test_filtro_de_local_e_imutavel():
    with pytest.raises(AttributeError):
        FiltroDeLocal("x").remoto = True
