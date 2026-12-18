"""Coletor da Remotar (remotar.com.br): vagas 100% remotas (e algumas híbridas) no Brasil.

Usa a mesma API JSON que o site da Remotar usa (`api.remotar.com.br/jobs`), filtrando por
categoria: 13 = Programação, 4 = Data Science / Analytics. O site não tem robots.txt.

A Remotar também republica vagas da Gupy, com o nome da empresa escrito de outro jeito;
elas são ignoradas aqui, porque a Gupy já é uma fonte (senão a mesma vaga chegaria duas
vezes). O ganho da Remotar são as vagas de Lever, InHire, Recrutei, Greenhouse e as
publicadas direto nela.
"""

import html
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from buscador.coletores.base import HORAS_PADRAO, USER_AGENT, ColetaFalhou, Coletor
from buscador.modelos import EMPRESA_NAO_INFORMADA, Vaga
from buscador.normalizar import ESTADOS, UFS, normalizar_texto

log = logging.getLogger(__name__)

API = "https://api.remotar.com.br/jobs"
SITE = "https://remotar.com.br/job/"
MAX_PAGINAS = 8  # 50 vagas por página ("Programação" usa ~5 por semana)
PAUSA_SEGUNDOS = 1.0

# Categoria da Remotar para cada família de cargo do perfil (buscador.filtros.FAMILIAS).
CATEGORIAS_POR_FAMILIA = {"desenvolvimento": 13, "dados": 4}
_MODALIDADES = {"remote": "remoto", "hybrid": "hibrido", "onsite": "presencial", "on-site": "presencial"}


def texto_de_html(trecho: str | None) -> str:
    """ "<p>Python &amp; SQL</p>" -> "Python & SQL"."""
    sem_tags = re.sub(r"<[^>]+>", " ", trecho or "")
    return " ".join(html.unescape(sem_tags).split())


def _etiqueta(nome: str) -> str:
    """ "🧓🏽 Sênior" -> "Sênior": o filtro de nível e contrato lê o texto sem o emoji."""
    return re.sub(r"^\W+", "", nome or "").strip()


def _uf(estado: str | None) -> str | None:
    if not estado:
        return None
    if estado.strip().upper() in UFS:
        return estado.strip().upper()
    return ESTADOS.get(normalizar_texto(estado))  # "Porto" (Portugal) -> None


def eh_da_gupy(dados: dict) -> bool:
    link = dados.get("externalLink") or ""
    host = urlparse(link).hostname or ""
    return dados.get("integrationSource") == "gupy" or host.endswith("gupy.io")


def vaga_da_remotar(dados: dict) -> Vaga | None:
    if not dados.get("active", True) or dados.get("expired"):
        return None
    empresa = dados.get("companyDisplayName") or (dados.get("company") or {}).get("name")
    externo = (dados.get("externalLink") or "").strip()
    # Link externo que não é página (ex.: "mailto:rh@empresa.com"): vale a página da Remotar.
    link = externo if dados.get("isExternalLink") and externo.startswith(("http://", "https://")) else None
    requisitos = " ".join(r.get("description", "") for r in dados.get("jobRequirements") or [])
    cidade = (dados.get("city") or "").strip()
    estado = (dados.get("state") or "").strip()
    try:
        return Vaga.de_anuncio(
            titulo=dados["title"],
            empresa=empresa or EMPRESA_NAO_INFORMADA,
            link=link or f"{SITE}{dados['id']}",
            fonte="remotar",
            local=", ".join(p for p in (cidade, estado) if p),
            descricao=" ".join(p for p in (texto_de_html(dados.get("description")), requisitos) if p),
            publicada_em=datetime.fromisoformat(dados["createdAt"]),
            modalidade=_MODALIDADES.get(dados.get("type") or ""),
            cidade=cidade or None,
            uf=_uf(estado),
            tags=[_etiqueta(t["tag"]["name"]) for t in dados.get("jobTags") or [] if t.get("tag")],
        )
    except (KeyError, ValueError, ValidationError) as erro:
        log.warning("vaga da Remotar ignorada (%s): %s", dados.get("id"), erro)
        return None


class ColetorRemotar(Coletor):
    nome = "remotar"

    def __init__(
        self,
        categorias: tuple[int, ...] | list[int] = (13,),
        horas: int = HORAS_PADRAO,
        max_paginas: int = MAX_PAGINAS,
        pausa: float = PAUSA_SEGUNDOS,
        cliente: httpx.Client | None = None,
        agora: datetime | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.categorias = tuple(dict.fromkeys(categorias))
        self.horas = horas
        self.max_paginas = max_paginas
        self.pausa = pausa
        self._cliente = cliente or httpx.Client(timeout=30)
        self._agora = agora
        self._dormir = dormir
        self._requisicoes = 0

    def _pagina(self, categoria: int, numero: int) -> dict:
        if self._requisicoes:
            self._dormir(self.pausa)
        self._requisicoes += 1
        resposta = self._cliente.get(
            API, params={"categoryId": categoria, "page": numero}, headers={"User-Agent": USER_AGENT}
        )
        resposta.raise_for_status()
        corpo = resposta.json()
        if not isinstance(corpo, dict) or not isinstance(corpo.get("data"), list):
            raise ColetaFalhou("a API da Remotar mudou de formato (sem a lista 'data')")
        return corpo

    def buscar(self) -> list[Vaga]:
        desde = (self._agora or datetime.now(UTC)) - timedelta(hours=self.horas)
        self._requisicoes = 0
        por_id: dict[str, Vaga] = {}
        falhas: list[str] = []
        da_gupy = 0
        for categoria in self.categorias:
            try:
                for numero in range(1, self.max_paginas + 1):
                    corpo = self._pagina(categoria, numero)
                    itens = corpo["data"]
                    for item in itens:
                        if str(item.get("id")) in por_id:
                            continue
                        if eh_da_gupy(item):
                            da_gupy += 1
                            continue
                        vaga = vaga_da_remotar(item)
                        if vaga and vaga.publicada_em and vaga.publicada_em >= desde:
                            por_id[str(item.get("id"))] = vaga
                    meta = corpo.get("meta") or {}
                    # A API ordena pela última ATUALIZAÇÃO (updatedAt), não pela criação: uma
                    # vaga de novembro atualizada hoje vem antes de uma criada ontem. Como
                    # updatedAt >= createdAt, quando a última da página foi atualizada antes da
                    # janela, todas as seguintes também foram criadas antes dela.
                    if (
                        not itens
                        or numero >= (meta.get("last_page") or numero)
                        or datetime.fromisoformat(itens[-1].get("updatedAt") or itens[-1]["createdAt"]) < desde
                    ):
                        break
            except ColetaFalhou:
                raise
            except httpx.HTTPError as erro:
                log.warning("falha na categoria %s da Remotar: %s", categoria, erro)
                falhas.append(f"categoria {categoria}: {erro}")
        if falhas and len(falhas) == len(self.categorias):
            raise ColetaFalhou("nenhuma categoria da Remotar respondeu: " + "; ".join(falhas))
        log.info("remotar: %d vaga(s) da Gupy ignoradas (a Gupy já é uma fonte)", da_gupy)
        return list(por_id.values())


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    coletor = ColetorRemotar(categorias=(13, 4))
    vagas = coletor.buscar()
    for v in vagas:
        print(f"- {v.titulo} — {v.empresa} [{v.modalidade}] {list(v.tags)}\n  {v.link}")
    print(f"\n{len(vagas)} vaga(s) dos últimos {HORAS_PADRAO // 24} dias na Remotar ({coletor._requisicoes} páginas).")
