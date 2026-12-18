"""Coletores da Etapa 23: Sólides, InHire, Greenhouse e Lever (sem internet: MockTransport).

Os dados imitam as respostas reais vistas em 18/12/2026, só com os campos usados.
"""

from datetime import UTC, datetime

import httpx
import pytest

from buscador.coletores.base import ColetaFalhou
from buscador.coletores.empresas import (
    ColetorGreenhouse,
    ColetorInhire,
    ColetorLever,
    _titulo_do_lever,
    empresas_inhire_dos_links,
    parece_de_ti,
)
from buscador.coletores.solides import ColetorSolides, vaga_da_solides

AGORA = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
SEM_PAUSA = {"dormir": lambda s: None, "agora": AGORA}


def _cliente(responder) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(responder))


# --- Sólides --------------------------------------------------------------------------------


def _vaga_solides(id_, criada, titulo="Desenvolvedor Python", **extra):
    return {
        "id": id_,
        "title": titulo,
        "currentState": "em_andamento",
        "companyName": "Empresa X",
        "state": {"id": 24, "name": "Santa Catarina", "code": "SC"},
        "city": {"id": 1, "name": "Itajaí", "stateId": 24},
        "redirectLink": f"https://vagas.solides.com.br/vaga/{id_}?origem=portal",
        "jobType": "hibrido",
        "homeOffice": False,
        "description": "<p>Python &amp; Django</p>",
        "seniority": [{"id": 4, "name": "Junior"}],
        "recruitmentContractType": [{"id": 10, "name": "CLT"}],
        "hardSkills": [{"id": 1, "name": "Python"}, {"id": 2, "name": "Uma frase enorme que alguém escreveu como se fosse habilidade"}],
        "createdAt": criada,
        "isDisabled": False,
        **extra,
    }


def test_vaga_da_solides_usa_os_campos_estruturados():
    vaga = vaga_da_solides(_vaga_solides(1, "2026-12-18"))
    assert vaga.fonte == "solides"
    assert (vaga.modalidade, vaga.cidade, vaga.uf) == ("hibrido", "itajai", "SC")
    assert vaga.descricao == "Python & Django"
    assert vaga.tags == ("Junior", "CLT", "Python")  # a frase longa não vira etiqueta
    assert vaga.publicada_em == datetime(2026, 12, 18, tzinfo=UTC)


def test_vaga_da_solides_sem_estado_nao_quebra():
    vaga = vaga_da_solides(_vaga_solides(2, "2026-12-18", state={"code": ""}, city=None, jobType="remoto"))
    assert vaga is not None and vaga.uf is None and vaga.modalidade == "remoto"


def test_vaga_da_solides_encerrada_e_ignorada():
    assert vaga_da_solides(_vaga_solides(3, "2026-12-18", currentState="encerrada")) is None


def test_coletor_solides_para_na_primeira_vaga_antiga():
    pedidos = []

    def responder(request):
        pedidos.append(dict(request.url.params))
        pagina = int(request.url.params["page"])
        datas = ["2026-12-18"] * 20 if pagina == 1 else ["2026-12-15"] * 5 + ["2026-12-01"] * 15
        dados = [_vaga_solides(f"{pagina}-{i}", d) for i, d in enumerate(datas)]
        return httpx.Response(200, json={"totalPages": 9, "currentPage": pagina, "data": dados})

    vagas = ColetorSolides(termos=["desenvolvedor"], cliente=_cliente(responder), **SEM_PAUSA).buscar()
    assert len(vagas) == 25
    assert [p["page"] for p in pedidos] == ["1", "2"]
    assert pedidos[0] == {"title": "desenvolvedor", "take": "20", "page": "1"}


def test_coletor_solides_formato_novo_vira_coleta_falhou():
    resposta = _cliente(lambda r: httpx.Response(200, json={"items": []}))
    with pytest.raises(ColetaFalhou, match="mudou de formato"):
        ColetorSolides(termos=["x"], cliente=resposta, **SEM_PAUSA).buscar()


# --- InHire --------------------------------------------------------------------------------


def _inhire(request: httpx.Request, pedidos: list) -> httpx.Response:
    empresa = request.headers["X-Tenant"]
    pedidos.append((empresa, request.url.path))
    if empresa == "sumiu":
        return httpx.Response(404, json={"message": "not found"})
    if request.url.path.endswith("/pages"):
        return httpx.Response(200, json={
            "tenantName": "Jump",
            "jobsPage": [
                {"jobId": "a1", "displayName": "Desenvolvedor(a) Backend .NET", "status": "published", "workplaceType": "Remote", "location": "BR"},
                {"jobId": "a2", "displayName": "Engenheiro(a) de Dados", "status": "published", "workplaceType": "Hybrid", "location": "Itajaí, SC"},
                {"jobId": "a3", "displayName": "Vendedor Externo", "status": "published", "workplaceType": "On-site", "location": "BR"},
            ],
        })
    publicada = {"a1": "2026-12-17T10:00:00.000Z", "a2": "2026-10-01T10:00:00.000Z"}[request.url.path.rsplit("/", 1)[1]]
    return httpx.Response(200, json={"description": "<p>Vaga boa</p>", "lastPublishedAt": publicada, "contractType": ["CLT"]})


def test_inhire_abre_so_os_detalhes_de_ti_e_corta_as_antigas():
    pedidos: list = []
    vagas = ColetorInhire(empresas=["jump"], cliente=_cliente(lambda r: _inhire(r, pedidos)), **SEM_PAUSA).buscar()
    assert [p[1].rsplit("/", 1)[1] for p in pedidos] == ["pages", "a1", "a2"]  # o vendedor nem é aberto
    assert len(vagas) == 1
    vaga = vagas[0]
    assert (vaga.titulo, vaga.empresa, vaga.modalidade, vaga.fonte) == ("Desenvolvedor(a) Backend .NET", "Jump", "remoto", "inhire")
    assert vaga.link == "https://jump.inhire.app/vagas/a1"
    assert vaga.tags == ("CLT",)


def test_inhire_empresa_que_sumiu_nao_derruba_as_outras():
    pedidos: list = []
    coletor = ColetorInhire(empresas=["sumiu", "jump"], cliente=_cliente(lambda r: _inhire(r, pedidos)), **SEM_PAUSA)
    assert len(coletor.buscar()) == 1


def test_inhire_todas_as_empresas_falhando_vira_coleta_falhou():
    pedidos: list = []
    with pytest.raises(ColetaFalhou, match="nenhuma empresa da inhire"):
        ColetorInhire(empresas=["sumiu"], cliente=_cliente(lambda r: _inhire(r, pedidos)), **SEM_PAUSA).buscar()


def test_empresas_inhire_dos_links():
    links = [
        "https://jump.inhire.app/vagas/abc/dev",
        "https://Peers.inhire.app/vagas/x",
        "https://www.inhire.app/",
        "https://portal.gupy.io/x",
        None,
    ]
    assert empresas_inhire_dos_links(links) == ["jump", "peers"]


@pytest.mark.parametrize(
    "titulo, esperado",
    [("Desenvolvedor(a) Backend", True), ("Engenheiro(a) de Dados Sênior", True), ("Software Engineer", True),
     ("QA Analyst", True), ("Vendedor Externo", False), ("Advogado(a) Contencioso", False)],
)
def test_parece_de_ti(titulo, esperado):
    assert parece_de_ti(titulo) is esperado


# --- Greenhouse ----------------------------------------------------------------------------


def test_greenhouse_le_html_escapado_e_corta_pela_data():
    def responder(request):
        assert request.url.params["content"] == "true"
        assert request.url.path == "/v1/boards/ifoodcarreiras/jobs"
        return httpx.Response(200, json={"jobs": [
            {"id": 1, "title": "Software Engineer", "company_name": "iFood", "absolute_url": "https://job-boards.greenhouse.io/ifoodcarreiras/jobs/1",
             "location": {"name": "Remoto"}, "content": "&lt;p&gt;Python &amp;amp; Go&lt;/p&gt;",
             "first_published": "2026-12-17T09:45:10-05:00", "updated_at": "2026-12-17T09:45:10-05:00",
             "metadata": [{"name": "Tipo de contrato", "value": "CLT"}]},
            {"id": 2, "title": "Antiga", "absolute_url": "https://job-boards.greenhouse.io/ifoodcarreiras/jobs/2",
             "location": {"name": "Remoto"}, "first_published": "2026-11-01T09:00:00-05:00", "updated_at": "2026-12-17T09:00:00-05:00"},
        ]})

    vagas = ColetorGreenhouse(empresas=["ifoodcarreiras"], cliente=_cliente(responder), **SEM_PAUSA).buscar()
    assert len(vagas) == 1  # a antiga foi publicada em novembro, mesmo atualizada ontem
    vaga = vagas[0]
    assert (vaga.titulo, vaga.empresa, vaga.fonte, vaga.tags) == ("Software Engineer", "iFood", "greenhouse", ("CLT",))
    assert vaga.descricao == "Python & Go"


# --- Lever ---------------------------------------------------------------------------------


def _lever(id_, texto, pais="BR", criada=AGORA, **extra):
    return {"id": id_, "text": texto, "country": pais, "hostedUrl": f"https://jobs.lever.co/ciandt/{id_}",
            "createdAt": int(criada.timestamp() * 1000), "workplaceType": "remote",
            "categories": {"location": "Brazil", "commitment": "CLT"}, "descriptionPlain": "Java e Spring", **extra}


def test_lever_tira_vagas_de_fora_e_limpa_o_titulo():
    corpo = [
        _lever("a", "[Job - 33039] Developer .NET Master, Brazil"),
        _lever("b", "[29753] - Tableau Specialist - Contract UK", pais="GB"),
        _lever("c", "Velha", criada=datetime(2026, 11, 1, tzinfo=UTC)),
    ]
    vagas = ColetorLever(empresas=["ciandt"], cliente=_cliente(lambda r: httpx.Response(200, json=corpo)), **SEM_PAUSA).buscar()
    assert len(vagas) == 1
    vaga = vagas[0]
    assert (vaga.titulo, vaga.empresa, vaga.modalidade, vaga.fonte) == ("Developer .NET Master", "CI&T", "remoto", "lever")


@pytest.mark.parametrize(
    "texto, esperado",
    [("[Job -  33054] Senior Data Architect, Brazil", "Senior Data Architect"),
     ("[29753] - Senior AI Engineer", "Senior AI Engineer"),
     ("Desenvolvedor Java", "Desenvolvedor Java")],
)
def test_titulo_do_lever(texto, esperado):
    assert _titulo_do_lever(texto) == esperado


def test_lever_resposta_que_nao_e_lista_falha_so_aquela_empresa():
    def responder(request):
        if "ruim" in request.url.path:
            return httpx.Response(200, json={"ok": False})
        return httpx.Response(200, json=[_lever("a", "Dev Java")])

    vagas = ColetorLever(empresas=["ruim", "ciandt"], cliente=_cliente(responder), **SEM_PAUSA).buscar()
    assert len(vagas) == 1


def test_pausa_entre_requisicoes():
    pausas = []
    coletor = ColetorLever(
        empresas=["a", "b", "c"], cliente=_cliente(lambda r: httpx.Response(200, json=[])),
        dormir=pausas.append, agora=AGORA,
    )
    coletor.buscar()
    assert pausas == [1.0, 1.0]
