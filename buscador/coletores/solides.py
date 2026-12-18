"""Coletor da Sólides (vagas.solides.com.br): muitas empresas pequenas e médias do Brasil.

Usa a API JSON pública do portal de vagas (`/api/vacancies`), a mesma que o site usa; o
robots.txt libera. Fonte encontrada no catálogo do Q.U.A.T.I. (obscvraa/quati-buscador-de-vagas-BR, MIT).

Cada vaga já vem com nível ("Junior"), contrato ("CLT"), habilidades ("Banco de Dados SQL"),
modalidade, cidade e estado — tudo vira campo ou etiqueta da `Vaga`.
"""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import ValidationError

from buscador.coletores.base import HORAS_PADRAO, USER_AGENT, ColetaFalhou, Coletor
from buscador.coletores.remotar import texto_de_html
from buscador.modelos import EMPRESA_NAO_INFORMADA, Vaga

log = logging.getLogger(__name__)

API = "https://vagas.solides.com.br/api/vacancies"
POR_PAGINA = 20  # a API devolve vazio com valores maiores
MAX_PAGINAS = 5
PAUSA_SEGUNDOS = 1.0
_MODALIDADES = {"remoto": "remoto", "hibrido": "hibrido", "presencial": "presencial"}


def _data(texto: str) -> datetime:
    data = datetime.fromisoformat(texto)
    return data if data.tzinfo else data.replace(tzinfo=UTC)  # vem só o dia: "2026-12-18"


def _nomes(lista) -> list[str]:
    # Algumas empresas escrevem frases inteiras como "habilidade": só nomes curtos viram etiqueta.
    nomes = (item.get("name") or "" for item in lista or [] if isinstance(item, dict))
    return [n.strip() for n in nomes if n.strip() and len(n.strip()) <= 40]


def vaga_da_solides(dados: dict) -> Vaga | None:
    if dados.get("isDisabled") or dados.get("currentState") not in (None, "em_andamento"):
        return None
    estado = dados.get("state") or {}
    cidade = (dados.get("city") or {}).get("name")
    try:
        return Vaga.de_anuncio(
            titulo=dados["title"],
            empresa=(dados.get("companyName") or "").strip() or EMPRESA_NAO_INFORMADA,
            link=dados.get("redirectLink") or f"https://vagas.solides.com.br/vaga/{dados['id']}",
            fonte="solides",
            local=", ".join(p for p in (cidade, estado.get("code")) if p),
            descricao=texto_de_html(dados.get("description")),
            publicada_em=_data(dados["createdAt"]),
            modalidade=_MODALIDADES.get(dados.get("jobType") or ""),
            cidade=cidade,
            uf=estado.get("code") or None,
            # Nível, contrato e habilidades viram etiquetas: o filtro e a nota leem direto.
            tags=_nomes(dados.get("seniority"))
            + _nomes(dados.get("recruitmentContractType"))
            + _nomes(dados.get("hardSkills")),
        )
    except (KeyError, ValueError, ValidationError) as erro:
        log.warning("vaga da Sólides ignorada (%s): %s", dados.get("id"), erro)
        return None


class ColetorSolides(Coletor):
    nome = "solides"

    def __init__(
        self,
        termos: tuple[str, ...] | list[str],
        horas: int = HORAS_PADRAO,
        max_paginas: int = MAX_PAGINAS,
        pausa: float = PAUSA_SEGUNDOS,
        cliente: httpx.Client | None = None,
        agora: datetime | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.termos = tuple(dict.fromkeys(t.strip() for t in termos if t.strip()))
        if not self.termos:
            raise ValueError("informe pelo menos um termo de busca")
        self.horas = horas
        self.max_paginas = max_paginas
        self.pausa = pausa
        self._cliente = cliente or httpx.Client(timeout=30)
        self._agora = agora
        self._dormir = dormir
        self._requisicoes = 0

    def _pagina(self, termo: str, numero: int) -> dict:
        if self._requisicoes:
            self._dormir(self.pausa)
        self._requisicoes += 1
        resposta = self._cliente.get(
            API, params={"title": termo, "take": POR_PAGINA, "page": numero}, headers={"User-Agent": USER_AGENT}
        )
        resposta.raise_for_status()
        corpo = resposta.json()
        if not isinstance(corpo, dict) or not isinstance(corpo.get("data"), list):
            raise ColetaFalhou("a API da Sólides mudou de formato (sem a lista 'data')")
        return corpo

    def buscar(self) -> list[Vaga]:
        desde = (self._agora or datetime.now(UTC)) - timedelta(hours=self.horas)
        self._requisicoes = 0
        por_id: dict[str, Vaga] = {}
        falhas: list[str] = []
        for termo in self.termos:
            try:
                for numero in range(1, self.max_paginas + 1):
                    corpo = self._pagina(termo, numero)
                    itens = corpo["data"]
                    for item in itens:
                        if str(item.get("id")) in por_id or _data(item["createdAt"]) < desde:
                            continue
                        vaga = vaga_da_solides(item)
                        if vaga:
                            por_id[str(item.get("id"))] = vaga
                    # Mais novas primeiro: página incompleta ou que termina em vaga antiga encerra.
                    if (
                        len(itens) < POR_PAGINA
                        or numero >= (corpo.get("totalPages") or numero)
                        or _data(itens[-1]["createdAt"]) < desde
                    ):
                        break
            except ColetaFalhou:
                raise
            except httpx.HTTPError as erro:
                log.warning("falha na busca '%s' da Sólides: %s", termo, erro)
                falhas.append(f"{termo}: {erro}")
        if falhas and len(falhas) == len(self.termos):
            raise ColetaFalhou("nenhuma busca na Sólides respondeu: " + "; ".join(falhas))
        return list(por_id.values())
