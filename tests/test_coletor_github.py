"""Coletor do GitHub testado sem internet: a API é simulada com issues reais salvas.

A fixture `github_issues.json` tem issues reais de backend-br/vagas e frontendbr/vagas
(dezembro/2026), só com os campos usados, descrições cortadas e e-mails/telefones removidos.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from buscador.coletores.base import ColetaFalhou, Coletor
from buscador.coletores.github import ColetorGitHub, issue_para_vaga, separar_titulo
from buscador.modelos import EMPRESA_NAO_INFORMADA

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "github_issues.json").read_text(encoding="utf-8")
)
REPOS = tuple(FIXTURE)
AGORA = datetime(2026, 12, 16, 0, 0, tzinfo=UTC)
TUDO = 24 * 365 * 10  # janela de 10 anos: pega todas as issues da fixture


def _api_simulada(requisicoes: list[httpx.Request] | None = None):
    def responder(request: httpx.Request) -> httpx.Response:
        if requisicoes is not None:
            requisicoes.append(request)
        repo = request.url.path.removeprefix("/repos/").removesuffix("/issues")
        if repo not in FIXTURE:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json=FIXTURE[repo])

    return httpx.Client(transport=httpx.MockTransport(responder))


def _coletor(horas=TUDO, **kwargs) -> ColetorGitHub:
    kwargs.setdefault("cliente", _api_simulada())
    return ColetorGitHub(repositorios=REPOS, horas=horas, agora=AGORA, token="", **kwargs)


def _issue(titulo: str) -> dict:
    return next(i for issues in FIXTURE.values() for i in issues if i["title"].startswith(titulo))


# --- separar_titulo ---------------------------------------------------------------


@pytest.mark.parametrize(
    "titulo, esperado",
    [
        (
            "[Remoto] Estágio em Engenharia de IA · Python na hsnlabs",
            ("Remoto", "Estágio em Engenharia de IA · Python", "hsnlabs"),
        ),
        ("[Híbrido] Sr Software Engineer - Stealth", ("Híbrido", "Sr Software Engineer", "Stealth")),
        (
            "[Remoto] Desenvolvedor Fullstack Pleno - Java & Angular - DB1",
            ("Remoto", "Desenvolvedor Fullstack Pleno - Java & Angular", "DB1"),
        ),
        (
            "[Remoto] Senior Full-stack Engineer - React.js, Nest.js, Kafka(Strider))",
            ("Remoto", "Senior Full-stack Engineer - React.js, Nest.js, Kafka", "Strider"),
        ),
        (
            "[Híbrido em SP] Fullstack developer Python/React & IA na Evertec 🧡",
            ("Híbrido em SP", "Fullstack developer Python/React & IA", "Evertec"),
        ),
        ("CTO / Head de Tecnologia (Equity) na Belluarah", ("", "CTO / Head de Tecnologia (Equity)", "Belluarah")),
        # Fim do título que parece empresa mas não é
        (
            "[Joinville/SC] Back-end ou Full Stack Developer (Node.js + React)",
            ("Joinville/SC", "Back-end ou Full Stack Developer (Node.js + React)", None),
        ),
        ("[Remoto] Back-end Engineer. Net (USD)", ("Remoto", "Back-end Engineer. Net (USD)", None)),
        ("Dev Python Júnior - Remoto", ("", "Dev Python Júnior - Remoto", None)),
    ],
)
def test_separar_titulo(titulo, esperado):
    assert separar_titulo(titulo) == esperado


# --- issue_para_vaga --------------------------------------------------------------


@pytest.mark.parametrize(
    "titulo, empresa, modalidade, cidade, uf",
    [
        ("[Remoto] Estágio em Engenharia de IA", "hsnlabs", "remoto", None, None),
        ("[São Paulo - Híbrido] Forward Deployed", "hsnlabs", "hibrido", "sao paulo", "SP"),
        ("[Recife - Híbrido] AI Engineer Jr.", "hsnlabs", "hibrido", "recife", None),
        ("[Valinhos/SP] Desenvolvedor(a) Full-stack", "Hause Tech", "presencial", "valinhos", "SP"),
        # Título sem modalidade: decide a etiqueta "Híbrido"
        ("[Joinville/SC] Back-end ou Full Stack", EMPRESA_NAO_INFORMADA, "hibrido", "joinville", "SC"),
        # Etiqueta "Alocado" = presencial
        ("[Nova Lima, Brasil] Full Cycle Developer", "Coodesh", "presencial", "nova lima", None),
        # Título diz [Remoto], etiquetas dizem Remoto e Híbrido: vale o título
        ("[Remoto] Desenvolvedor(a) Full Stack – IA", "Coodesh", "remoto", None, None),
        # Nem título nem etiquetas dizem a modalidade
        ("[Belo Horizonte ou São Paulo, Brasil] Early Career", "Google", "nao_informado", "belo horizonte", None),
        ("[Home Office - Tempo Determinado/5 meses]", "BHS", "remoto", None, None),
    ],
)
def test_issue_real_vira_vaga(titulo, empresa, modalidade, cidade, uf):
    vaga = issue_para_vaga(_issue(titulo), "backend-br/vagas")
    assert (vaga.empresa, vaga.modalidade, vaga.cidade, vaga.uf) == (empresa, modalidade, cidade, uf)


def test_vaga_guarda_link_fonte_data_e_etiquetas():
    issue = _issue("[Remoto] Estágio em Engenharia de IA")
    vaga = issue_para_vaga(issue, "backend-br/vagas")
    assert vaga.link == issue["html_url"]
    assert vaga.fonte == "github:backend-br/vagas"
    assert vaga.publicada_em == datetime(2026, 12, 9, 18, 59, 28, tzinfo=UTC)
    assert vaga.local == "Remoto"
    assert "Estagiário" in vaga.tags and "Python" in vaga.tags
    assert "verificada" not in vaga.tags  # etiqueta interna do repositório


def test_issue_de_regras_fixada_nao_e_vaga():
    assert issue_para_vaga(_issue("ATENÇÃO: Leia nossas regras"), "frontendbr/vagas") is None


def test_pull_request_nao_e_vaga():
    pr = {**_issue("[Remoto] Estágio em Engenharia de IA"), "pull_request": {"url": "..."}}
    assert issue_para_vaga(pr, "backend-br/vagas") is None


# --- ColetorGitHub ----------------------------------------------------------------


def test_coletor_segue_a_interface():
    assert isinstance(_coletor(), Coletor)
    assert ColetorGitHub.nome == "github"


def test_busca_traz_vagas_de_todos_os_repositorios():
    vagas = _coletor().buscar()
    assert {v.fonte for v in vagas} == {f"github:{r}" for r in REPOS}
    assert len(vagas) == sum(len(i) for i in FIXTURE.values()) - 1  # menos a issue de regras


def test_busca_fica_so_com_vagas_criadas_no_periodo():
    """Janela de 48h antes de 16/12 00h: só as criadas a partir de 14/12 00h."""
    vagas = _coletor(horas=48).buscar()
    assert sorted(v.empresa for v in vagas) == ["Coodesh", "Stealth"]


def test_requisicao_pede_issues_abertas_desde_a_janela():
    requisicoes: list[httpx.Request] = []
    _coletor(horas=48, cliente=_api_simulada(requisicoes)).buscar()
    params = requisicoes[0].url.params
    assert params["state"] == "open"
    assert params["since"] == "2026-12-14T00:00:00Z"
    assert requisicoes[0].headers["User-Agent"].startswith("buscador-de-vagas")
    assert "Authorization" not in requisicoes[0].headers


def test_token_vai_no_cabecalho():
    requisicoes: list[httpx.Request] = []
    ColetorGitHub(
        repositorios=REPOS[:1], agora=AGORA, token="abc", cliente=_api_simulada(requisicoes)
    ).buscar()
    assert requisicoes[0].headers["Authorization"] == "Bearer abc"


def test_um_repositorio_fora_do_ar_nao_derruba_os_outros():
    vagas = ColetorGitHub(
        repositorios=("nao/existe", *REPOS), horas=TUDO, agora=AGORA, token="", cliente=_api_simulada()
    ).buscar()
    assert len(vagas) > 0


def test_todos_os_repositorios_fora_do_ar_e_falha_da_coleta():
    coletor = ColetorGitHub(repositorios=("nao/existe",), agora=AGORA, token="", cliente=_api_simulada())
    with pytest.raises(ColetaFalhou, match="nenhum repositório respondeu"):
        coletor.buscar()


def test_limite_da_api_atingido_tem_mensagem_clara():
    def sem_limite(request):
        return httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={})

    coletor = ColetorGitHub(
        repositorios=REPOS[:1], agora=AGORA, token="", cliente=httpx.Client(transport=httpx.MockTransport(sem_limite))
    )
    with pytest.raises(ColetaFalhou, match="GITHUB_TOKEN"):
        coletor.buscar()


def test_segue_paginacao_ate_as_issues_ficarem_antigas():
    paginas = {
        1: [{**_issue("[Remoto] Co-founder"), "created_at": "2026-12-15T10:00:00Z"}],
        2: [{**_issue("[Remoto] Estágio em Engenharia"), "created_at": "2026-12-14T10:00:00Z"}],
        3: [{**_issue("[Valinhos/SP]"), "created_at": "2026-12-01T10:00:00Z"}],
        4: [{**_issue("[Híbrido] Sr Software"), "created_at": "2026-11-01T10:00:00Z"}],
    }
    pedidas = []

    def responder(request):
        n = int(request.url.params.get("page", 1))
        pedidas.append(n)
        link = f'<https://api.github.com/repos/a/b/issues?page={n + 1}>; rel="next"'
        return httpx.Response(200, json=paginas[n], headers={"Link": link})

    coletor = ColetorGitHub(
        repositorios=("a/b",), horas=48, agora=AGORA, token="",
        cliente=httpx.Client(transport=httpx.MockTransport(responder)),
    )
    vagas = coletor.buscar()
    assert pedidas == [1, 2, 3]  # a página 3 já termina em vaga antiga: para ali
    assert len(vagas) == 2
