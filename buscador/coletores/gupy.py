"""Coletor do portal de vagas da Gupy (portal.gupy.io), a fonte principal.

Desde a Etapa 22, o caminho principal é o **servidor MCP oficial da Gupy para
candidatos** (`candidates.mcp.api.gupy.io/mcp`), publicado pela própria Gupy no
repositório `gupy-io/gupy-skills-candidato`: público, sem login, só dados públicos.
A ferramenta `search_jobs` devolve 100 vagas por chamada, ordenadas por data, com os
mesmos campos que a página de busca.

Reserva: se o servidor não responder, o coletor volta para a **página pública de busca**
(`portal.gupy.io/job-search/...`, bloco `__NEXT_DATA__`), como fazia antes. O endpoint
JSON antigo saiu do ar e o endereço `private-api` do site não é usado.
"""

import html
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from buscador.coletores.base import HORAS_PADRAO, USER_AGENT, ColetaFalhou, Coletor
from buscador.modelos import EMPRESA_NAO_INFORMADA, Vaga
from buscador.normalizar import ESTADOS, normalizar_texto

log = logging.getLogger(__name__)

PORTAL = "https://portal.gupy.io/job-search/"
SERVIDOR = "https://candidates.mcp.api.gupy.io/mcp"
POR_CHAMADA = 100  # vagas por chamada ao servidor oficial
MAX_CHAMADAS = 3  # por busca: 300 vagas, bem mais que uma semana
MAX_PAGINAS = 5  # 12 vagas por página; a própria Gupy corta a busca em 100 resultados
PAUSA_SEGUNDOS = 1.0  # entre requisições, para não sobrecarregar o portal

_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

_MODALIDADES = {"remote": "remoto", "hybrid": "hibrido", "on-site": "presencial"}
_CONTRATOS = {
    "vacancy_type_effective": "CLT",
    "vacancy_legal_entity": "PJ",
    "vacancy_type_internship": "Estágio",
    "vacancy_type_trainee": "Trainee",
    "vacancy_type_apprentice": "Jovem Aprendiz",
    "vacancy_type_temporary": "Temporário",
    "vacancy_type_autonomous": "Autônomo",
    "vacancy_type_freelancer": "Freelance",
    "vacancy_type_associate": "Associado",
    "vacancy_type_talent_pool": "Banco de talentos",
}


def url_de_busca(termo: str, *, remoto: bool = False, estado: str | None = None, pagina: int = 1) -> str:
    """O portal recebe os filtros no caminho: /job-search/term=x&workplaceTypes[]=remote&page=2."""
    partes = [f"term={quote(termo)}"]
    if remoto:
        partes.append("workplaceTypes[]=remote")
    if estado:
        partes.append(f"state={quote(estado)}")
    if pagina > 1:
        partes.append(f"page={pagina}")
    return PORTAL + "&".join(partes)


def ler_pagina(html: str) -> tuple[list[dict], dict]:
    """Vagas e paginação do bloco __NEXT_DATA__ da página de busca."""
    m = _NEXT_DATA.search(html)
    try:
        lista = json.loads(m.group(1))["props"]["pageProps"]["initialJobList"]
        return lista["data"], lista["pagination"]
    except (AttributeError, json.JSONDecodeError, KeyError, TypeError):
        raise ColetaFalhou(
            "a página de busca da Gupy mudou de formato (bloco __NEXT_DATA__ não encontrado)"
        ) from None


class ServidorGupy:
    """Cliente mínimo do servidor MCP oficial (JSON-RPC sobre HTTP, resposta em SSE)."""

    def __init__(self, cliente: httpx.Client):
        self._cliente = cliente
        self._iniciado = False
        self._sessao: str | None = None
        self._id = 0

    def _cabecalhos(self) -> dict[str, str]:
        cabecalhos = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self._sessao:
            cabecalhos["mcp-session-id"] = self._sessao
        return cabecalhos

    def _enviar(self, metodo: str, params: dict | None = None, notificacao: bool = False) -> dict | None:
        corpo: dict = {"jsonrpc": "2.0", "method": metodo}
        if params is not None:
            corpo["params"] = params
        if not notificacao:
            self._id += 1
            corpo["id"] = self._id
        resposta = self._cliente.post(SERVIDOR, json=corpo, headers=self._cabecalhos())
        resposta.raise_for_status()
        self._sessao = resposta.headers.get("mcp-session-id", self._sessao)
        if notificacao:
            return None
        texto = resposta.text
        if "text/event-stream" in resposta.headers.get("content-type", ""):
            linhas = [l[5:].strip() for l in texto.splitlines() if l.startswith("data:")]
            texto = linhas[-1] if linhas else ""
        try:
            mensagem = json.loads(texto)
        except json.JSONDecodeError:
            raise ColetaFalhou("o servidor da Gupy respondeu algo que não é JSON") from None
        if "error" in mensagem:
            raise ColetaFalhou(f"o servidor da Gupy recusou {metodo}: {mensagem['error']}")
        return mensagem.get("result") or {}

    def _iniciar(self) -> None:
        self._enviar(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "buscador-de-vagas", "version": "1.0"},
            },
        )
        self._enviar("notifications/initialized", notificacao=True)
        self._iniciado = True

    def buscar_vagas(self, **argumentos) -> list[dict]:
        if not self._iniciado:
            self._iniciar()
        resultado = self._enviar("tools/call", {"name": "search_jobs", "arguments": argumentos})
        conteudo = (resultado.get("content") or [{}])[0].get("text", "")
        try:
            dados = json.loads(conteudo)
        except json.JSONDecodeError:
            # Erro de ferramenta vem como texto ("limit must be a number...").
            raise ColetaFalhou(f"search_jobs falhou: {conteudo[:200]}") from None
        if resultado.get("isError"):
            raise ColetaFalhou(f"search_jobs falhou: {str(dados)[:200]}")
        try:
            return dados["data"]["data"]
        except (KeyError, TypeError):
            raise ColetaFalhou("o servidor da Gupy mudou o formato da resposta") from None


def _uf(estado: str | None) -> str | None:
    return ESTADOS.get(normalizar_texto(estado)) if estado else None


def _data(texto: str) -> datetime:
    data = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    # O servidor oficial às vezes manda só o dia ("2026-12-07"), sem hora nem fuso.
    return data if data.tzinfo else data.replace(tzinfo=UTC)


def vaga_da_gupy(dados: dict) -> Vaga | None:
    """Converte um item da busca da Gupy em `Vaga`."""
    cidade = (dados.get("city") or "").strip()
    estado = (dados.get("state") or "").strip()
    contrato = _CONTRATOS.get(dados.get("type") or "")
    try:
        return Vaga.de_anuncio(
            titulo=dados["name"],
            empresa=dados.get("careerPageName") or EMPRESA_NAO_INFORMADA,
            link=dados["jobUrl"],
            fonte="gupy",
            local=", ".join(p for p in (cidade, estado) if p),
            # A Gupy manda entidades HTML no texto ("front-end&nbsp;Sênior").
            descricao=html.unescape(dados.get("description") or ""),
            publicada_em=_data(dados["publishedDate"]),
            # Aqui a Gupy informa tudo estruturado: vale mais que deduzir do texto.
            modalidade=_MODALIDADES.get(dados.get("workplaceType") or ""),
            cidade=cidade or None,
            uf=_uf(estado),
            tags=[contrato] if contrato else [],
        )
    except (KeyError, ValueError, ValidationError) as erro:
        log.warning("vaga da Gupy ignorada (%s): %s", dados.get("jobUrl"), erro)
        return None


class ColetorGupy(Coletor):
    """Busca cada termo duas vezes: vagas remotas (Brasil todo) e vagas no estado escolhido.

    Isso cobre o filtro "remoto + Itajaí e região" com poucas requisições: a busca
    por estado traz presencial e híbrido de SC; a remota traz o resto do país.
    """

    nome = "gupy"

    def __init__(
        self,
        termos: tuple[str, ...] | list[str],
        estados: tuple[str, ...] | list[str] = (),
        horas: int = HORAS_PADRAO,
        max_paginas: int = MAX_PAGINAS,
        pausa: float = PAUSA_SEGUNDOS,
        cliente: httpx.Client | None = None,
        agora: datetime | None = None,
        dormir: Callable[[float], None] = time.sleep,
        usar_servidor: bool = True,
    ):
        if not termos:
            raise ValueError("informe pelo menos um termo de busca")
        self.usar_servidor = usar_servidor
        self.canal = "servidor" if usar_servidor else "pagina"  # o que foi usado de fato
        self.termos = tuple(dict.fromkeys(t.strip() for t in termos if t.strip()))
        self.estados = tuple(estados)
        self.horas = horas
        self.max_paginas = max_paginas
        self.pausa = pausa
        self._cliente = cliente or httpx.Client(timeout=20, follow_redirects=True)
        self._agora = agora
        self._dormir = dormir
        self._requisicoes = 0

    def _buscas(self) -> list[dict]:
        buscas = []
        for termo in self.termos:
            buscas.append({"termo": termo, "remoto": True})
            buscas.extend({"termo": termo, "estado": estado} for estado in self.estados)
        return buscas

    def _pagina(self, url: str) -> tuple[list[dict], dict]:
        if self._requisicoes:
            self._dormir(self.pausa)
        self._requisicoes += 1
        resposta = self._cliente.get(url, headers={"User-Agent": USER_AGENT})
        resposta.raise_for_status()
        return ler_pagina(resposta.text)

    def _uma_busca_no_servidor(self, servidor: ServidorGupy, busca: dict, desde: datetime) -> list[dict]:
        argumentos: dict = {"term": busca["termo"], "sortBy": "publishedDate", "sortOrder": "desc", "limit": POR_CHAMADA}
        if busca.get("remoto"):
            argumentos["isRemote"] = True
        if busca.get("estado"):
            argumentos["state"] = busca["estado"]
        itens: list[dict] = []
        for chamada in range(MAX_CHAMADAS):
            if self._requisicoes:
                self._dormir(self.pausa)
            self._requisicoes += 1
            vagas = servidor.buscar_vagas(**argumentos, offset=chamada * POR_CHAMADA)
            itens.extend(vagas)
            # Mais novas primeiro: chamada incompleta ou que já termina em vaga antiga encerra.
            if len(vagas) < POR_CHAMADA or _data(vagas[-1]["publishedDate"]) < desde:
                break
        return itens

    def _uma_busca(self, busca: dict, desde: datetime) -> list[dict]:
        itens: list[dict] = []
        for numero in range(1, self.max_paginas + 1):
            vagas, paginacao = self._pagina(url_de_busca(**busca, pagina=numero))
            itens.extend(vagas)
            fim = paginacao.get("offset", 0) + paginacao.get("limit", 12)
            # A Gupy devolve as mais novas primeiro: página que já termina em vaga
            # antiga encerra a busca.
            if (
                not vagas
                or fim >= paginacao.get("total", 0)
                or _data(vagas[-1]["publishedDate"]) < desde
            ):
                break
        return itens

    def _buscar_no_servidor(self, buscas: list[dict], desde: datetime) -> list[list[dict]]:
        servidor = ServidorGupy(self._cliente)
        return [self._uma_busca_no_servidor(servidor, busca, desde) for busca in buscas]

    def buscar(self) -> list[Vaga]:
        desde = (self._agora or datetime.now(UTC)) - timedelta(hours=self.horas)
        self._requisicoes = 0
        por_id: dict[str, Vaga] = {}
        buscas = self._buscas()
        falhas: list[str] = []

        resultados: list[list[dict]] | None = None
        self.canal = "pagina"
        if self.usar_servidor:
            try:
                resultados = self._buscar_no_servidor(buscas, desde)
                self.canal = "servidor"
            except (ColetaFalhou, httpx.HTTPError) as erro:
                # Reserva: a página pública de busca, como antes da Etapa 22.
                log.warning("servidor oficial da Gupy falhou (%s); usando a página de busca", erro)
                self._requisicoes = 0
        if resultados is not None:
            for itens in resultados:
                self._guardar(itens, desde, por_id)
            return list(por_id.values())

        for busca in buscas:
            try:
                itens = self._uma_busca(busca, desde)
            except ColetaFalhou:
                raise  # a página mudou: todas as buscas vão falhar igual
            except httpx.HTTPError as erro:
                log.warning("falha na busca %s: %s", busca, erro)
                falhas.append(f"{busca}: {erro}")
                continue
            self._guardar(itens, desde, por_id)
        if falhas and len(falhas) == len(buscas):
            raise ColetaFalhou("nenhuma busca na Gupy respondeu: " + "; ".join(falhas))
        return list(por_id.values())

    @staticmethod
    def _guardar(itens: list[dict], desde: datetime, por_id: dict[str, Vaga]) -> None:
        for item in itens:
            # A mesma vaga aparece em buscas diferentes (remota de SC, termos parecidos).
            if str(item.get("id")) in por_id or _data(item["publishedDate"]) < desde:
                continue
            vaga = vaga_da_gupy(item)
            if vaga:
                por_id[str(item.get("id"))] = vaga


if __name__ == "__main__":
    import sys

    from buscador.perfil import carregar_perfil

    sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    perfil = carregar_perfil()
    # Termos: os cargos do perfil + "desenvolvedor" (a busca da Gupy é bem literal).
    # Estado: Santa Catarina, onde ficam Itajaí e a região. A Etapa 6 vai tirar isso do perfil.
    coletor = ColetorGupy(termos=[*perfil.cargos, "desenvolvedor"], estados=["Santa Catarina"])
    vagas = coletor.buscar()
    for v in vagas:
        onde = v.modalidade if not v.cidade else f"{v.modalidade} · {v.cidade}/{v.uf or '?'}"
        print(f"- {v.titulo} — {v.empresa} [{onde}]\n  {v.link}")
    print(
        f"\n{len(vagas)} vaga(s) dos últimos {HORAS_PADRAO // 24} dias na Gupy "
        f"({coletor._requisicoes} chamadas, via {coletor.canal})."
    )
