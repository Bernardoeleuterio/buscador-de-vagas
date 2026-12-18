"""Coletor da Remotar testado sem internet.

A fixture `remotar_paginas.json` tem as páginas 1 e 2 reais da categoria "Programação"
(dezembro/2026), só com os campos usados, descrição cortada e e-mails/telefones removidos
(inclusive de um link "mailto:" real).
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from buscador.coletores.base import ColetaFalhou, Coletor
from buscador.coletores.remotar import ColetorRemotar, _etiqueta, _uf, eh_da_gupy, texto_de_html, vaga_da_remotar

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "remotar_paginas.json").read_text(encoding="utf-8"))
AGORA = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
TODOS = [j for p in FIXTURE.values() for j in p["data"]]
VAZIA = {"meta": {"total": 100, "per_page": 50, "current_page": 3, "last_page": 38}, "data": []}


def _api(pedidos: list | None = None, falhar_categoria: int | None = None, resposta=None):
    def responder(request: httpx.Request) -> httpx.Response:
        if pedidos is not None:
            pedidos.append(dict(request.url.params))
        if resposta is not None:
            return resposta
        if falhar_categoria is not None and request.url.params["categoryId"] == str(falhar_categoria):
            return httpx.Response(500, text="erro")
        pagina = {"1": FIXTURE["p1"], "2": FIXTURE["p2"]}.get(request.url.params["page"], VAZIA)
        return httpx.Response(200, json=pagina)

    return httpx.Client(transport=httpx.MockTransport(responder))


def _coletor(horas=24 * 7, categorias=(13,), **kwargs) -> ColetorRemotar:
    kwargs.setdefault("cliente", _api())
    kwargs.setdefault("dormir", lambda s: None)
    return ColetorRemotar(categorias=categorias, horas=horas, agora=AGORA, **kwargs)


def _esperadas(horas: int, paginas=("p1", "p2")) -> set[str]:
    """Contagem independente: não é da Gupy e foi criada dentro da janela."""
    desde = AGORA - timedelta(hours=horas)
    return {
        str(j["id"])
        for p in paginas
        for j in FIXTURE[p]["data"]
        if j["integrationSource"] != "gupy"
        and "gupy.io" not in (j["externalLink"] or "")
        and datetime.fromisoformat(j["createdAt"]) >= desde
    }


def _item(pred) -> dict:
    return next(j for j in TODOS if pred(j))


# --- funções de apoio ---------------------------------------------------------------


@pytest.mark.parametrize(
    "entrada, esperado",
    [
        ("<p>Python &amp; <b>SQL</b></p>", "Python & SQL"),
        ("<ul><li>React</li><li>Node</li></ul>", "React Node"),
        (None, ""),
    ],
)
def test_texto_de_html(entrada, esperado):
    assert texto_de_html(entrada) == esperado


@pytest.mark.parametrize(
    "nome, esperado",
    [("🧓🏽 Sênior", "Sênior"), ("🤝🏽 PJ", "PJ"), ("🐥 Júnior", "Júnior"), ("💵  Pagamento em moeda estrangeira", "Pagamento em moeda estrangeira")],
)
def test_etiqueta_sem_emoji(nome, esperado):
    assert _etiqueta(nome) == esperado


@pytest.mark.parametrize("estado, uf", [("SP", "SP"), ("sc", "SC"), ("Santa Catarina", "SC"), ("Porto", None), (None, None)])
def test_uf(estado, uf):
    assert _uf(estado) == uf


# --- vaga_da_remotar ----------------------------------------------------------------


def test_vaga_remota_com_link_externo_e_etiquetas_sem_emoji():
    dados = _item(lambda j: "inhire" in (j["externalLink"] or "") and j["type"] == "remote")
    vaga = vaga_da_remotar(dados)
    assert vaga.fonte == "remotar"
    assert vaga.link == dados["externalLink"]
    assert vaga.modalidade == "remoto"
    assert all(not t[0].isspace() and t[0].isalnum() for t in vaga.tags)
    assert vaga.publicada_em.tzinfo is not None


def test_vaga_hibrida_em_portugal_fica_sem_uf():
    vaga = vaga_da_remotar(_item(lambda j: j["state"] == "Porto"))
    assert vaga.modalidade == "hibrido"
    assert (vaga.cidade, vaga.uf) == ("porto", None)
    assert vaga.local == "Porto, Porto"


def test_link_mailto_vira_a_pagina_da_vaga_na_remotar():
    dados = _item(lambda j: (j["externalLink"] or "").startswith("mailto:"))
    assert vaga_da_remotar(dados).link == f"https://remotar.com.br/job/{dados['id']}"


def test_vaga_sem_link_externo_usa_a_pagina_da_remotar():
    dados = {**_item(lambda j: True), "isExternalLink": False, "externalLink": None}
    assert vaga_da_remotar(dados).link == f"https://remotar.com.br/job/{dados['id']}"


def test_descricao_junta_texto_e_requisitos_sem_html():
    dados = {**_item(lambda j: True), "description": "<p>Vaga de <b>Python</b></p>", "jobRequirements": [{"description": "SQL"}]}
    assert vaga_da_remotar(dados).descricao == "Vaga de Python SQL"


def test_nivel_da_etiqueta_chega_ao_filtro():
    from buscador.filtros import NIVEIS_DAS_ETIQUETAS, limpar

    vaga = vaga_da_remotar(_item(lambda j: any("Sênior" in t["tag"]["name"] for t in j["jobTags"])))
    assert "senior" in {NIVEIS_DAS_ETIQUETAS.get(limpar(t)) for t in vaga.tags}


@pytest.mark.parametrize("campo, valor", [("active", False), ("expired", True)])
def test_vaga_inativa_ou_expirada_e_ignorada(campo, valor):
    assert vaga_da_remotar({**_item(lambda j: True), campo: valor}) is None


def test_vagas_da_gupy_sao_reconhecidas():
    da_gupy = [j for j in TODOS if eh_da_gupy(j)]
    assert len(da_gupy) == 15
    assert all("gupy" in (j["integrationSource"] or "") or "gupy.io" in (j["externalLink"] or "") for j in da_gupy)


# --- ColetorRemotar -----------------------------------------------------------------


def test_coletor_segue_a_interface():
    assert isinstance(_coletor(), Coletor) and ColetorRemotar.nome == "remotar"


def test_busca_de_7_dias_le_as_duas_paginas_e_ignora_a_gupy():
    pedidos: list = []
    vagas = _coletor(cliente=_api(pedidos)).buscar()
    assert {v.link.rsplit("/", 1)[-1] for v in vagas if "remotar.com.br" in v.link} <= _esperadas(24 * 7)
    assert len(vagas) == len(_esperadas(24 * 7))
    assert not any("gupy.io" in v.link for v in vagas)
    assert [p["page"] for p in pedidos] == ["1", "2", "3"]  # a 3 vem vazia
    assert all(p["categoryId"] == "13" for p in pedidos)


def test_para_quando_a_ultima_da_pagina_foi_atualizada_antes_da_janela():
    """Janela de 24h: a página 1 já termina numa vaga atualizada em 16/12 -> para ali."""
    pedidos: list = []
    vagas = _coletor(horas=24, cliente=_api(pedidos)).buscar()
    assert [p["page"] for p in pedidos] == ["1"]
    assert len(vagas) == len(_esperadas(24, paginas=("p1",)))


def test_vaga_antiga_atualizada_recentemente_nao_entra():
    """A API ordena por atualização: uma vaga de novembro aparece no meio de dezembro."""
    vagas = _coletor().buscar()
    desde = AGORA - timedelta(days=7)
    assert all(v.publicada_em >= desde for v in vagas)
    assert any(datetime.fromisoformat(j["createdAt"]) < desde for j in FIXTURE["p2"]["data"])


def test_mesma_vaga_em_duas_categorias_aparece_uma_vez():
    vagas = _coletor(categorias=(13, 4)).buscar()
    assert len(vagas) == len(_esperadas(24 * 7))


def test_pausa_entre_paginas():
    pausas: list[float] = []
    _coletor(pausa=1.5, dormir=pausas.append).buscar()
    assert pausas == [1.5, 1.5]  # 3 páginas, 2 intervalos


def test_uma_categoria_com_erro_nao_derruba_a_outra():
    assert len(_coletor(categorias=(4, 13), cliente=_api(falhar_categoria=4)).buscar()) > 0


def test_todas_as_categorias_com_erro_e_falha_da_coleta():
    with pytest.raises(ColetaFalhou, match="nenhuma categoria"):
        _coletor(cliente=_api(falhar_categoria=13)).buscar()


def test_api_que_mudou_de_formato():
    with pytest.raises(ColetaFalhou, match="mudou de formato"):
        _coletor(cliente=_api(resposta=httpx.Response(200, json={"vagas": []}))).buscar()
