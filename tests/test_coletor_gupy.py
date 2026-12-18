"""Coletor da Gupy testado sem internet.

A fixture `gupy_paginas.json` tem páginas reais da busca do portal (dezembro/2026):
"desenvolvedor" remoto (páginas 1 e 2) e "desenvolvedor" em Santa Catarina. Só os
campos usados, descrição cortada e e-mails/telefones removidos. Aqui ela é embrulhada
de volta num HTML com o bloco __NEXT_DATA__, como o portal entrega.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from buscador.coletores.base import ColetaFalhou, Coletor
from buscador.coletores.gupy import ColetorGupy, ler_pagina, url_de_busca, vaga_da_gupy

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "gupy_paginas.json").read_text(encoding="utf-8")
)
AGORA = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
VAZIA = {"data": [], "pagination": {"total": 100, "limit": 12, "offset": 24}}


def _html(pagina: dict) -> str:
    dados = {"props": {"pageProps": {"initialJobList": pagina}}, "page": "/job-search/[pid]"}
    return (
        "<html><body><div id='__next'></div>"
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(dados)}</script>'
        "</body></html>"
    )


def _pagina_para(url: httpx.URL) -> dict:
    caminho = url.path
    numero = int(caminho.split("page=")[1]) if "page=" in caminho else 1
    if "state=" in caminho:
        return FIXTURE["sc_p1"] if numero == 1 else VAZIA
    return {1: FIXTURE["remoto_p1"], 2: FIXTURE["remoto_p2"]}.get(numero, VAZIA)


def _portal_simulado(pedidos: list[str] | None = None, falhar_em: str | None = None):
    def responder(request: httpx.Request) -> httpx.Response:
        if pedidos is not None:
            pedidos.append(request.url.path)
        if falhar_em and falhar_em in request.url.path:
            return httpx.Response(500, text="erro")
        return httpx.Response(200, text=_html(_pagina_para(request.url)))

    return httpx.Client(transport=httpx.MockTransport(responder))


def _coletor(horas=24 * 7, termos=("desenvolvedor",), **kwargs) -> ColetorGupy:
    kwargs.setdefault("cliente", _portal_simulado())
    kwargs.setdefault("dormir", lambda s: None)
    kwargs.setdefault("usar_servidor", False)  # estes testes são da página de busca (a reserva)
    return ColetorGupy(termos=termos, estados=("Santa Catarina",), horas=horas, agora=AGORA, **kwargs)


def _item(id_: str) -> dict:
    return next(j for p in FIXTURE.values() for j in p["data"] if str(j["id"]) == id_)


# --- URL e leitura da página ------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs, esperado",
    [
        ({"termo": "desenvolvedor"}, "term=desenvolvedor"),
        ({"termo": "desenvolvedor", "remoto": True}, "term=desenvolvedor&workplaceTypes[]=remote"),
        ({"termo": "analista de dados", "estado": "Santa Catarina"}, "term=analista%20de%20dados&state=Santa%20Catarina"),
        ({"termo": "desenvolvedor", "remoto": True, "pagina": 2}, "term=desenvolvedor&workplaceTypes[]=remote&page=2"),
        ({"termo": "estágio", "pagina": 1}, "term=est%C3%A1gio"),
    ],
)
def test_url_de_busca(kwargs, esperado):
    assert url_de_busca(**kwargs) == "https://portal.gupy.io/job-search/" + esperado


def test_ler_pagina_devolve_vagas_e_paginacao():
    vagas, paginacao = ler_pagina(_html(FIXTURE["sc_p1"]))
    assert len(vagas) == 8
    assert paginacao == {"total": 8, "limit": 12, "offset": 0}


@pytest.mark.parametrize(
    "html",
    [
        "<html><body>Manutenção</body></html>",
        '<script id="__NEXT_DATA__">{"props": {"pageProps": {}}}</script>',
        '<script id="__NEXT_DATA__">{não é json</script>',
    ],
)
def test_pagina_que_mudou_de_formato_e_falha_clara(html):
    with pytest.raises(ColetaFalhou, match="mudou de formato"):
        ler_pagina(html)


# --- vaga_da_gupy -----------------------------------------------------------------


def test_vaga_presencial_em_itajai():
    vaga = vaga_da_gupy(_item("12952993"))
    assert (vaga.modalidade, vaga.cidade, vaga.uf) == ("presencial", "itajai", "SC")
    assert vaga.empresa == "WEG"
    assert vaga.local == "Itajaí, Santa Catarina"
    assert vaga.tags == ("CLT",)
    assert vaga.fonte == "gupy"
    assert vaga.link.startswith("https://weg.gupy.io/job/")
    assert vaga.publicada_em == datetime(2026, 11, 30, 13, 18, 20, 977000, tzinfo=UTC)


def test_vaga_remota_sem_cidade():
    vaga = vaga_da_gupy(FIXTURE["remoto_p1"]["data"][0])
    assert (vaga.modalidade, vaga.cidade, vaga.uf, vaga.local) == ("remoto", None, None, "")


@pytest.mark.parametrize(
    "id_, tag",
    [("12872373", "Autônomo"), ("5151015", "PJ"), ("4083098", "Banco de talentos")],
)
def test_tipo_de_contrato_vira_etiqueta(id_, tag):
    assert vaga_da_gupy(_item(id_)).tags == (tag,)


def test_modalidade_que_a_gupy_nao_informa_e_deduzida_do_texto():
    item = {**_item("1270686")}
    assert "workplaceType" not in item
    assert vaga_da_gupy(item).modalidade == "nao_informado"
    assert vaga_da_gupy({**item, "name": "Dev Full Stack (Remoto)"}).modalidade == "remoto"


def test_modalidade_estruturada_vence_o_titulo():
    """'(Presencial)' no título e workplaceType on-site concordam; o campo é o que vale."""
    assert vaga_da_gupy({**_item("5151015"), "workplaceType": "remote"}).modalidade == "remoto"


def test_entidades_html_da_descricao_sao_decodificadas():
    item = {**_item("12952993"), "description": "Desenvolvedor front-end&nbsp;S&ecirc;nior &amp; React"}
    assert vaga_da_gupy(item).descricao == "Desenvolvedor front-end\xa0Sênior & React"


def test_item_sem_campo_obrigatorio_e_ignorado():
    item = {**_item("12952993")}
    del item["jobUrl"]
    assert vaga_da_gupy(item) is None


# --- ColetorGupy ------------------------------------------------------------------


def test_coletor_segue_a_interface():
    assert isinstance(_coletor(), Coletor)
    assert ColetorGupy.nome == "gupy"


def test_precisa_de_pelo_menos_um_termo():
    with pytest.raises(ValueError, match="termo"):
        ColetorGupy(termos=[])


def test_busca_de_7_dias_le_ate_as_vagas_ficarem_antigas():
    pedidos: list[str] = []
    vagas = _coletor(cliente=_portal_simulado(pedidos)).buscar()
    # Remoto: páginas 1 e 2 (24 vagas, todas a partir de 11/12) e a 3 vem vazia.
    # Santa Catarina: 1 página com 8 vagas, nenhuma dos últimos 7 dias.
    assert len(vagas) == 24
    assert all(v.modalidade == "remoto" for v in vagas)
    assert len(pedidos) == 4


def test_para_de_paginar_quando_a_pagina_termina_em_vaga_antiga():
    pedidos: list[str] = []
    vagas = _coletor(horas=48, cliente=_portal_simulado(pedidos)).buscar()
    remotas = [p for p in pedidos if "remote" in p]
    assert len(remotas) == 1  # a página 1 já chega em 15/12, antes da janela de 48h
    assert len(vagas) == 7  # só as de 16 e 17/12


def test_busca_por_estado_traz_presencial_de_santa_catarina():
    vagas = _coletor(horas=24 * 60).buscar()
    locais = sorted(v.cidade for v in vagas if v.cidade)
    assert locais == ["florianopolis", "itajai", "itajai"]
    assert len(vagas) == 27


def test_mesma_vaga_em_buscas_diferentes_aparece_uma_vez():
    """Dois termos que devolvem as mesmas vagas: nada repetido."""
    vagas = _coletor(termos=("desenvolvedor", "programador")).buscar()
    assert len(vagas) == 24
    assert len({v.link for v in vagas}) == 24


def test_termos_repetidos_nao_geram_busca_repetida():
    assert _coletor(termos=("Desenvolvedor", "Desenvolvedor ", " ")).termos == ("Desenvolvedor",)


def test_pausa_entre_requisicoes():
    pausas: list[float] = []
    _coletor(pausa=1.5, dormir=pausas.append).buscar()
    assert pausas == [1.5, 1.5, 1.5]  # 4 requisições, 3 intervalos


def test_uma_busca_com_erro_nao_derruba_as_outras():
    vagas = _coletor(cliente=_portal_simulado(falhar_em="state=")).buscar()
    assert len(vagas) == 24


def test_todas_as_buscas_com_erro_e_falha_da_coleta():
    with pytest.raises(ColetaFalhou, match="nenhuma busca"):
        _coletor(cliente=_portal_simulado(falhar_em="term=")).buscar()


def test_pagina_mudou_de_formato_interrompe_a_coleta():
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html></html>")))
    with pytest.raises(ColetaFalhou, match="mudou de formato"):
        _coletor(cliente=cliente).buscar()


# --- servidor MCP oficial da Gupy (Etapa 22) --------------------------------------------

from buscador.coletores.gupy import SERVIDOR, ServidorGupy, _data  # noqa: E402


def _sse(mensagem: dict) -> httpx.Response:
    return httpx.Response(200, text=f"event: message\ndata: {json.dumps(mensagem)}\n\n", headers={"content-type": "text/event-stream"})


def _servidor_simulado(chamadas: list | None = None, falhar: str | None = None, texto_da_ferramenta: str | None = None):
    """Responde como o servidor oficial; tools/call devolve as vagas da fixture (remotas ou de SC)."""

    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.host == "portal.gupy.io":  # reserva: a página de busca
            return httpx.Response(200, text=_html(_pagina_para(request.url)))
        corpo = json.loads(request.content)
        if chamadas is not None:
            chamadas.append(corpo)
        if falhar == "http":
            return httpx.Response(503, text="fora do ar")
        if "id" not in corpo:
            return httpx.Response(202)
        if corpo["method"] == "initialize":
            return _sse({"jsonrpc": "2.0", "id": corpo["id"], "result": {"serverInfo": {"name": "gupy-portal-mcp"}}})
        argumentos = corpo["params"]["arguments"]
        if texto_da_ferramenta is not None:
            conteudo = texto_da_ferramenta
        else:
            if argumentos.get("isRemote"):
                vagas = FIXTURE["remoto_p1"]["data"] + FIXTURE["remoto_p2"]["data"]
            else:
                vagas = FIXTURE["sc_p1"]["data"]
            vagas = vagas[argumentos.get("offset", 0):][: argumentos["limit"]]
            conteudo = json.dumps({"data": {"data": vagas, "pagination": {"total": 100}}})
        return _sse({"jsonrpc": "2.0", "id": corpo["id"], "result": {"content": [{"type": "text", "text": conteudo}]}})

    return httpx.Client(transport=httpx.MockTransport(responder))


def _coletor_servidor(horas=24 * 7, **kwargs) -> ColetorGupy:
    kwargs.setdefault("dormir", lambda s: None)
    return ColetorGupy(termos=("desenvolvedor",), estados=("Santa Catarina",), horas=horas, agora=AGORA, **kwargs)


def test_servidor_oficial_e_o_caminho_padrao():
    chamadas: list = []
    coletor = _coletor_servidor(cliente=_servidor_simulado(chamadas))
    vagas = coletor.buscar()
    assert coletor.canal == "servidor"
    assert len(vagas) == 24  # o mesmo que a página de busca devolve para a mesma janela
    assert [c["method"] for c in chamadas] == ["initialize", "notifications/initialized", "tools/call", "tools/call"]


def test_argumentos_da_busca_no_servidor():
    chamadas: list = []
    _coletor_servidor(cliente=_servidor_simulado(chamadas)).buscar()
    remota, estado = [c["params"]["arguments"] for c in chamadas if c["method"] == "tools/call"]
    assert remota == {"term": "desenvolvedor", "sortBy": "publishedDate", "sortOrder": "desc", "limit": 100, "isRemote": True, "offset": 0}
    assert estado["state"] == "Santa Catarina" and "isRemote" not in estado
    assert all(c["params"]["name"] == "search_jobs" for c in chamadas if c["method"] == "tools/call")


def test_servidor_fora_do_ar_volta_para_a_pagina():
    coletor = _coletor_servidor(cliente=_servidor_simulado(falhar="http"))
    vagas = coletor.buscar()
    assert coletor.canal == "pagina"
    assert len(vagas) == 24


def test_erro_da_ferramenta_em_texto_volta_para_a_pagina():
    coletor = _coletor_servidor(cliente=_servidor_simulado(texto_da_ferramenta="limit must be a number"))
    assert len(coletor.buscar()) == 24 and coletor.canal == "pagina"


def test_servidor_entende_resposta_json_e_sse():
    def responder(request):
        corpo = json.loads(request.content)
        if "id" not in corpo:
            return httpx.Response(202)
        mensagem = {"jsonrpc": "2.0", "id": corpo["id"], "result": {"content": [{"text": json.dumps({"data": {"data": [{"id": 1}]}})}]}}
        return httpx.Response(200, json=mensagem)  # JSON puro, sem SSE

    servidor = ServidorGupy(httpx.Client(transport=httpx.MockTransport(responder)))
    assert servidor.buscar_vagas(term="x", limit=1) == [{"id": 1}]


def test_servidor_com_erro_jsonrpc_vira_coleta_falhou():
    def responder(request):
        corpo = json.loads(request.content)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": corpo.get("id"), "error": {"code": -32602, "message": "Invalid params"}})

    with pytest.raises(ColetaFalhou, match="recusou initialize"):
        ServidorGupy(httpx.Client(transport=httpx.MockTransport(responder))).buscar_vagas(term="x")


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("2026-12-07", datetime(2026, 12, 7, tzinfo=UTC)),  # caso real do servidor oficial: só o dia
        ("2026-12-17T21:09:00.000Z", datetime(2026, 12, 17, 21, 9, tzinfo=UTC)),
    ],
)
def test_datas_do_servidor_e_da_pagina(texto, esperado):
    assert _data(texto) == esperado


def test_endereco_do_servidor_oficial():
    assert SERVIDOR == "https://candidates.mcp.api.gupy.io/mcp"
