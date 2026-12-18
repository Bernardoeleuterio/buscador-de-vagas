"""Coletor da Trabalha Brasil (sem internet). HTML mínimo no formato das páginas reais de 18/12/2026."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from buscador.coletores.base import ColetaFalhou
from buscador.modelos import EMPRESA_NAO_INFORMADA
from buscador.coletores.trabalhabrasil import (
    ColetorTrabalhaBrasil,
    ler_lista,
    ler_vaga,
    slug_da_cidade,
    titulo_da_descricao,
    url_da_lista,
)

AGORA = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
SEM_PAUSA = {"dormir": lambda s: None, "agora": AGORA}


def _cartao(id_, cidade="itajai-sc", modalidade="Presencial") -> str:
    return (
        f'<article class="job-card" data-job-id="{id_}">'
        f'<a href="/vagas-de-emprego-em-{cidade}/desenvolvedor/{id_}" class="job-link">'
        f'<h2 class="job-title"> Vaga de Desenvolvedor </h2><svg><path d="M1 2"/></svg>'
        f'<p class="job-company">Sensum Sistemas</p><span>Itajaí/SC</span><span>{modalidade}</span>'
        f"<span>Efetivo/CLT</span></a></article>"
    )


def _lista(*cartoes) -> str:
    return f'<html><section class="jobs-list">{"".join(cartoes)}</section></html>'


def _detalhe(titulo="Desenvolvedor", data="2026-12-06", empresa="Sensum Sistemas", tipo="FULL_TIME",
             descricao="Descrição Geral:Desenvolvedor back-End itajai - Se você ama tecnologia\nvenha!", **extra) -> str:
    dados = {
        "@context": "http://schema.org", "@type": "JobPosting", "title": titulo, "description": descricao,
        "datePosted": data, "employmentType": tipo, "hiringOrganization": {"@type": "Organization", "name": empresa},
        "jobLocation": {"@type": "Place", "address": {"addressLocality": "Itajaí", "addressRegion": "SC", "addressCountry": "BR"}},
        **extra,
    }
    # json.dumps com a quebra de linha crua, como a página real (por isso o strict=False).
    bloco = json.dumps(dados, ensure_ascii=False).replace("\\n", "\n")
    return f'<html><script type="application/ld+json">{{"@type":"Organization"}}</script><script type="application/ld+json">{bloco}</script></html>'


def test_slug_e_url_da_lista():
    assert slug_da_cidade("Balneário Camboriú", "SC") == "balneario-camboriu-sc"
    assert url_da_lista("Itajaí", "SC", "desenvolvedor") == "https://www.trabalhabrasil.com.br/vagas-de-emprego-em-itajai-sc/desenvolvedor"


def test_ler_lista_pega_id_link_e_modalidade():
    cartoes = ler_lista(_lista(_cartao("13624440"), _cartao("13593696", modalidade="Home Office")))
    assert cartoes == [
        {"id": "13624440", "link": "https://www.trabalhabrasil.com.br/vagas-de-emprego-em-itajai-sc/desenvolvedor/13624440", "modalidade": "presencial"},
        {"id": "13593696", "link": "https://www.trabalhabrasil.com.br/vagas-de-emprego-em-itajai-sc/desenvolvedor/13593696", "modalidade": "remoto"},
    ]


def test_ler_vaga_acha_o_jobposting_mesmo_com_quebra_de_linha():
    dados = ler_vaga(_detalhe())
    assert dados["@type"] == "JobPosting" and "\n" in dados["description"]
    assert ler_vaga("<html>sem dados</html>") is None


@pytest.mark.parametrize(
    "titulo, descricao, esperado",
    [
        ("Desenvolvedor", "Descrição Geral:Desenvolvedor back-End itajai - Se você ama", "Desenvolvedor back-End"),
        ("Desenvolvedor", "Descrição Geral:Desenvolvedor(a) jr agentes de ia praia brava itajai - A vaga", "Desenvolvedor(a) jr agentes de ia praia brava"),
        ("Analista de Sistemas", "Descrição Geral:Analista de sistemas itajaí - Analista de sistemas", "Analista de sistemas"),
        # Sem " - " perto do começo, ou começo que não é o cargo: fica o título do anúncio.
        ("Programador", "Descrição Geral:Estamos buscando um(a) programador de transporte internacional para atuar", "Programador de transporte internacional"),
        ("Desenvolvedor", "Descrição Geral:Sobre a vaga\nBuscamos um(a) desenvolvedor(a) full stack para atuar no", "Desenvolvedor(a) full stack"),
        ("Desenvolvedor", "Descrição Geral:Buscamos uma pessoa animada para o time", "Desenvolvedor"),
        ("Desenvolvedor", "Descrição Geral:Somos uma empresa - venha", "Desenvolvedor"),
    ],
)
def test_titulo_da_descricao(titulo, descricao, esperado):
    assert titulo_da_descricao(titulo, descricao, "Itajaí") == esperado


def _site(paginas: dict[str, str | int], pedidos: list):
    def responder(request: httpx.Request) -> httpx.Response:
        pedidos.append(request.url.path)
        corpo = paginas.get(request.url.path, _lista())
        if isinstance(corpo, int):
            return httpx.Response(corpo, headers={"Retry-After": "60"})
        return httpx.Response(200, text=corpo)

    return httpx.Client(transport=httpx.MockTransport(responder))


LISTA = "/vagas-de-emprego-em-itajai-sc/desenvolvedor"


def test_coletor_monta_a_vaga_e_corta_as_antigas():
    pedidos: list = []
    paginas = {
        LISTA: _lista(_cartao("2"), _cartao("1")),
        f"{LISTA}/2": _detalhe(),
        f"{LISTA}/1": _detalhe(data="2026-09-01"),  # mais de 45 dias
    }
    coletor = ColetorTrabalhaBrasil(cidades=["Itajaí"], termos=["desenvolvedor"], cliente=_site(paginas, pedidos), **SEM_PAUSA)
    vagas = coletor.buscar()
    assert len(vagas) == 1
    vaga = vagas[0]
    assert (vaga.titulo, vaga.empresa, vaga.fonte) == ("Desenvolvedor back-End", "Sensum Sistemas", "trabalhabrasil")
    assert (vaga.modalidade, vaga.cidade, vaga.uf, vaga.tags) == ("presencial", "itajai", "SC", ("CLT",))
    assert vaga.descricao.startswith("Desenvolvedor back-End itajai")
    assert vaga.publicada_em == datetime(2026, 12, 6, tzinfo=UTC)


def test_nao_abre_o_detalhe_de_vaga_ja_guardada_e_junta_cidades_repetidas():
    pedidos: list = []
    paginas = {LISTA: _lista(_cartao("2"), _cartao("1")), "/vagas-de-emprego-em-navegantes-sc/desenvolvedor": _lista(_cartao("2")), f"{LISTA}/2": _detalhe()}
    ja = {"https://www.trabalhabrasil.com.br/vagas-de-emprego-em-itajai-sc/desenvolvedor/1"}
    ColetorTrabalhaBrasil(cidades=["Itajaí", "Navegantes"], termos=["desenvolvedor"], ja_vistos=ja,
                          cliente=_site(paginas, pedidos), **SEM_PAUSA).buscar()
    assert pedidos == [LISTA, "/vagas-de-emprego-em-navegantes-sc/desenvolvedor", f"{LISTA}/2"]


def test_empresa_confidencial_vira_nao_informada_e_contrato_em_lista():
    pedidos: list = []
    paginas = {LISTA: _lista(_cartao("2")), f"{LISTA}/2": _detalhe(empresa="Confidencial", tipo=["CONTRACTOR", "OTHER"])}
    vaga = ColetorTrabalhaBrasil(cidades=["Itajaí"], termos=["desenvolvedor"], cliente=_site(paginas, pedidos), **SEM_PAUSA).buscar()[0]
    assert vaga.empresa == EMPRESA_NAO_INFORMADA and vaga.tags == ("PJ",)


def test_429_na_lista_para_tudo_sem_insistir():
    pedidos: list = []
    coletor = ColetorTrabalhaBrasil(cidades=["Itajaí", "Navegantes"], termos=["desenvolvedor", "analista-de-sistemas"],
                                    cliente=_site({LISTA: 429}, pedidos), **SEM_PAUSA)
    with pytest.raises(ColetaFalhou, match="pediu para esperar"):
        coletor.buscar()
    assert pedidos == [LISTA]  # uma requisição só


def test_429_no_detalhe_guarda_o_que_ja_tinha():
    pedidos: list = []
    paginas = {LISTA: _lista(_cartao("3"), _cartao("2"), _cartao("1")), f"{LISTA}/3": _detalhe(), f"{LISTA}/2": 429}
    vagas = ColetorTrabalhaBrasil(cidades=["Itajaí"], termos=["desenvolvedor"], cliente=_site(paginas, pedidos), **SEM_PAUSA).buscar()
    assert len(vagas) == 1
    assert pedidos == [LISTA, f"{LISTA}/3", f"{LISTA}/2"]  # não tentou a /1 depois do 429


def test_pausa_de_quatro_segundos_entre_paginas():
    pausas: list = []
    ColetorTrabalhaBrasil(cidades=["Itajaí"], termos=["desenvolvedor", "analista-de-sistemas"],
                          cliente=_site({}, []), dormir=pausas.append, agora=AGORA).buscar()
    assert pausas == [4.0]
