"""Coletor dos repositórios de vagas no GitHub (cada vaga é uma issue aberta).

Os repositórios da comunidade (backend-br, frontendbr, react-brasil) usam o título
no formato "[Local] Cargo na Empresa" e etiquetas com nível, contrato e tecnologias.
"""

import logging
import os
import re
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import ValidationError

from buscador.coletores.base import USER_AGENT, ColetaFalhou, Coletor
from buscador.modelos import Vaga
from buscador.normalizar import detectar_modalidade, normalizar_texto

log = logging.getLogger(__name__)

API = "https://api.github.com"
REPOSITORIOS_PADRAO = ("backend-br/vagas", "frontendbr/vagas", "react-brasil/vagas")
MAX_PAGINAS = 5  # 5 x 100 issues por repositório: muito mais que uma semana de vagas
# Janela de 7 dias, não 48h: esses repositórios têm poucas vagas por semana e,
# se o app falhar um dia, a vaga não se perde. A repetição é barrada na Etapa 8.
HORAS_PADRAO = 24 * 7
EMPRESA_NAO_INFORMADA = "Não informada"

# Etiquetas que só organizam o repositório, sem dizer nada da vaga.
_ETIQUETAS_INTERNAS = {"verificada", "formato-sugerido"}
_ETIQUETAS_MODALIDADE = {
    "remoto": "remoto", "remote": "remoto",
    "hibrido": "hibrido",
    "presencial": "presencial", "alocado": "presencial",
}
# Pedaços do fim do título que parecem empresa mas não são.
_NAO_E_EMPRESA = {
    "remoto", "remote", "hibrido", "presencial", "junior", "jr", "pleno", "senior", "sr",
    "estagio", "trainee", "pj", "clt", "usd",
}


def _limpar_empresa(texto: str) -> str | None:
    # Tira emoji e símbolos ("Evertec 🧡" -> "Evertec"), mantendo letras com acento.
    empresa = re.sub(r"[^\w\s.&/+'-]", "", texto).strip(" .-/")
    if not empresa or normalizar_texto(empresa) in _NAO_E_EMPRESA:
        return None
    return empresa


def separar_titulo(titulo: str) -> tuple[str, str, str | None]:
    """ "[Itajaí/SC] Dev Python Jr na Empresa X" -> ("Itajaí/SC", "Dev Python Jr", "Empresa X")."""
    titulo = titulo.strip()
    local = ""
    m = re.match(r"\[([^\]]*)\]\s*(.*)", titulo)
    if m:
        local, titulo = m.group(1).strip(), m.group(2).strip()

    # 1. "... na Empresa" / "... no Banco X" (a última ocorrência).
    partes = re.split(r"\s+n[ao]\s+", titulo)
    if len(partes) > 1:
        empresa = _limpar_empresa(partes[-1])
        if empresa:
            return local, " na ".join(partes[:-1]).strip(), empresa

    # 2. "... - Empresa", desde que o fim seja curto e não seja lista de tecnologias.
    if " - " in titulo:
        cargo, fim = titulo.rsplit(" - ", 1)
        if len(fim.split()) <= 4 and not re.search(r"[,(]", fim):
            empresa = _limpar_empresa(fim)
            if empresa:
                return local, cargo.strip(), empresa

    # 3. "... (Empresa)" no fim, curto e sem "+" ou "," ("(Node.js + React)" não é empresa).
    m = re.search(r"\s*\(([^()]+)\)+\s*$", titulo)
    if m and len(m.group(1).split()) <= 3 and not re.search(r"[+,]", m.group(1)):
        empresa = _limpar_empresa(m.group(1))
        if empresa:
            return local, titulo[: m.start()].strip(), empresa

    return local, titulo, None


def _modalidade_das_etiquetas(etiquetas: list[str]) -> str | None:
    encontradas = {
        _ETIQUETAS_MODALIDADE[n]
        for n in map(normalizar_texto, etiquetas)
        if n in _ETIQUETAS_MODALIDADE
    }
    # Etiquetas contraditórias (Remoto + Híbrido na mesma vaga) não decidem nada.
    return encontradas.pop() if len(encontradas) == 1 else None


def _data(texto: str) -> datetime:
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def issue_para_vaga(issue: dict, repositorio: str) -> Vaga | None:
    """Converte uma issue em `Vaga`; devolve None para o que não é vaga."""
    if "pull_request" in issue:
        return None
    etiquetas = [e["name"] for e in issue.get("labels", [])]
    if any("aviso" in normalizar_texto(e) for e in etiquetas):
        return None  # issue fixada com as regras do repositório

    local, cargo, empresa = separar_titulo(issue["title"])
    descricao = issue.get("body") or ""
    # Ordem de confiança: o [local] do título, o resto do título, as etiquetas, o texto.
    modalidade = detectar_modalidade(local, cargo, _modalidade_das_etiquetas(etiquetas), descricao)

    try:
        return Vaga.de_anuncio(
            titulo=cargo or issue["title"],
            empresa=empresa or EMPRESA_NAO_INFORMADA,
            link=issue["html_url"],
            fonte=f"github:{repositorio}",
            local=local,
            descricao=descricao,
            publicada_em=_data(issue["created_at"]),
            modalidade=modalidade,
            tags=[e for e in etiquetas if normalizar_texto(e) not in _ETIQUETAS_INTERNAS],
        )
    except ValidationError as erro:
        log.warning("issue ignorada (%s): %s", issue.get("html_url"), erro)
        return None


class ColetorGitHub(Coletor):
    nome = "github"

    def __init__(
        self,
        repositorios: tuple[str, ...] = REPOSITORIOS_PADRAO,
        horas: int = HORAS_PADRAO,
        cliente: httpx.Client | None = None,
        token: str | None = None,
        agora: datetime | None = None,
    ):
        self.repositorios = repositorios
        self.horas = horas
        self._cliente = cliente or httpx.Client(timeout=20)
        # Sem token: 60 requisições/hora. No GitHub Actions o GITHUB_TOKEN vem de graça (5.000/h).
        self._token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        self._agora = agora

    def _cabecalhos(self) -> dict[str, str]:
        cabecalhos = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            cabecalhos["Authorization"] = f"Bearer {self._token}"
        return cabecalhos

    def _get(self, url: str, params: dict | None = None) -> httpx.Response:
        resposta = self._cliente.get(url, params=params, headers=self._cabecalhos())
        if resposta.status_code in (403, 429) and resposta.headers.get("x-ratelimit-remaining") == "0":
            raise ColetaFalhou(
                "limite de requisições da API do GitHub atingido; defina GITHUB_TOKEN para ter 5.000/hora"
            )
        resposta.raise_for_status()
        return resposta

    def _issues(self, repositorio: str, desde: datetime) -> list[dict]:
        url: str | None = f"{API}/repos/{repositorio}/issues"
        params: dict | None = {
            "state": "open",
            "since": desde.strftime("%Y-%m-%dT%H:%M:%SZ"),  # filtra por atualização...
            "sort": "created",
            "direction": "desc",
            "per_page": 100,
        }
        issues: list[dict] = []
        for _ in range(MAX_PAGINAS):
            resposta = self._get(url, params)
            pagina = resposta.json()
            issues.extend(pagina)
            proxima = resposta.links.get("next", {}).get("url")
            # Ordenado por criação: se a última da página já é antiga, as próximas também são.
            if not proxima or not pagina or _data(pagina[-1]["created_at"]) < desde:
                break
            url, params = proxima, None  # a URL "next" já traz os parâmetros
        return issues

    def buscar(self) -> list[Vaga]:
        desde = (self._agora or datetime.now(UTC)) - timedelta(hours=self.horas)
        vagas: list[Vaga] = []
        falhas: list[str] = []
        for repositorio in self.repositorios:
            try:
                issues = self._issues(repositorio, desde)
            except (httpx.HTTPError, ColetaFalhou) as erro:
                log.warning("falha ao buscar %s: %s", repositorio, erro)
                falhas.append(f"{repositorio}: {erro}")
                continue
            for issue in issues:
                # ...e aqui fica só o que foi *criado* no período (o since do GitHub
                # também traz vaga antiga que só recebeu um comentário).
                if _data(issue["created_at"]) < desde:
                    continue
                vaga = issue_para_vaga(issue, repositorio)
                if vaga:
                    vagas.append(vaga)
        if falhas and len(falhas) == len(self.repositorios):
            raise ColetaFalhou("nenhum repositório respondeu: " + "; ".join(falhas))
        return vagas


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(errors="replace")  # títulos com emoji em terminais antigos
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    vagas = ColetorGitHub().buscar()
    for v in vagas:
        onde = v.modalidade if not v.cidade else f"{v.modalidade} · {v.cidade}/{v.uf or '?'}"
        print(f"- {v.titulo} — {v.empresa} [{onde}]\n  {v.link}")
    print(f"\n{len(vagas)} vaga(s) dos últimos {HORAS_PADRAO // 24} dias em {len(REPOSITORIOS_PADRAO)} repositórios.")
