"""Coletor da Trabalha Brasil: vagas presenciais de empresas de Itajaí e região.

As fontes nacionais trazem pouca vaga local. A Trabalha Brasil tem as vagas de empresas
pequenas da cidade (sistemas, logística, indústria) que não anunciam na Gupy. Escolhida
depois de comparar os sites regionais em 18/12/2026:

- **InfoJobs** proíbe robôs nos termos de uso ("Robot/Crawler ... expressamente proibidas"); não usado.
- **BNE** responde com "verificação adicional" (bloqueio de robô); bloqueio respeitado.
- **Vagas.com.br** tinha só 8 vagas em Itajaí, nenhuma de TI.
- **Trabalha Brasil**: robots.txt libera as páginas de vagas e os termos não proíbem leitura
  automática. Cada vaga tem os dados estruturados `JobPosting` (schema.org) que a própria página
  publica para buscadores como o Google. É o que este coletor lê, com pausa entre as páginas.

Para cada cidade do perfil e cada termo, lê a 1ª página da lista (mais novas primeiro) e abre
o detalhe das vagas que ainda não estão no banco.
"""

import html
import json
import logging
import re
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import ValidationError

from buscador.coletores.base import USER_AGENT, ColetaFalhou, Coletor
from buscador.coletores.remotar import texto_de_html
from buscador.modelos import EMPRESA_NAO_INFORMADA, Vaga
from buscador.normalizar import ESTADOS, normalizar_texto

log = logging.getLogger(__name__)

SITE = "https://www.trabalhabrasil.com.br"
# "desenvolvedor" já traz os anúncios de "programador" (o site agrupa os dois).
TERMOS = ("desenvolvedor", "analista-de-sistemas")
# Vaga local é rara (1 a 3 por mês em Itajaí): janela maior que a das outras fontes.
# Anúncio com mais de 30 dias ainda perde pontos na nota (sinal de vaga-fantasma).
HORAS = 24 * 45
MAX_DETALHES = 25
PAUSA_SEGUNDOS = 4.0  # o site responde 429 com pausas curtas: ir devagar

_CONTRATOS = {"FULL_TIME": "CLT", "CONTRACTOR": "PJ"}
_MODALIDADES = {"presencial": "presencial", "hibrido": "hibrido", "home office": "remoto", "remoto": "remoto"}
_CARTAO = re.compile(r'<article class="job-card"[^>]*data-job-id="(\d+)".*?</article>', re.S)


def slug_da_cidade(cidade: str, uf: str) -> str:
    """("Balneário Camboriú", "SC") -> "balneario-camboriu-sc"."""
    return "-".join([*re.sub(r"[^a-z0-9]+", " ", normalizar_texto(cidade)).split(), uf.lower()])


def url_da_lista(cidade: str, uf: str, termo: str) -> str:
    # O endereço canônico (o outro, "vagas-empregos-em-", redireciona: uma requisição a mais).
    return f"{SITE}/vagas-de-emprego-em-{slug_da_cidade(cidade, uf)}/{termo}"


def _data(texto: str) -> datetime:
    data = datetime.fromisoformat(texto)
    return data if data.tzinfo else data.replace(tzinfo=UTC)  # "2026-12-06": só o dia


def ler_lista(pagina: str) -> list[dict]:
    """Cartões da lista: id, link do detalhe e a modalidade escrita no cartão."""
    cartoes = []
    for bloco in _CARTAO.finditer(pagina):
        link = re.search(r'href="(/vagas-de-emprego-em-[^"]+/\d+)"', bloco.group(0))
        if not link:
            continue
        texto = normalizar_texto(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<svg.*?</svg>", "", bloco.group(0), flags=re.S))))
        modalidade = next((m for chave, m in _MODALIDADES.items() if re.search(rf"\b{chave}\b", texto)), None)
        cartoes.append({"id": bloco.group(1), "link": SITE + link.group(1), "modalidade": modalidade})
    return cartoes


def ler_vaga(pagina: str) -> dict | None:
    """O bloco JSON-LD `JobPosting` da página da vaga (o mesmo que o Google lê)."""
    for bloco in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', pagina, re.S):
        try:
            dados = json.loads(bloco, strict=False)  # descrições trazem quebras de linha cruas
        except json.JSONDecodeError:
            continue
        if isinstance(dados, dict) and dados.get("@type") == "JobPosting":
            return dados
    return None


def titulo_da_descricao(titulo: str, descricao: str, cidade: str) -> str:
    """O título do JSON-LD é genérico ("Desenvolvedor"); o de verdade abre a descrição:
    "Descrição Geral:Desenvolvedor back-End itajai - Se você ama..." -> "Desenvolvedor back-End"."""
    inicio = re.sub(r"^\s*descri[cç][aã]o geral:\s*", "", descricao, flags=re.I)
    corte = inicio.find(" - ")
    if 0 < corte <= 90:
        candidato = inicio[:corte].strip()
        # Tira a cidade do fim ("... praia brava itajai", "... itajaí").
        palavras = candidato.split()
        while palavras and normalizar_texto(palavras[-1]) in {normalizar_texto(p) for p in cidade.split()} | {"itajai", "sc"}:
            palavras.pop()
        if palavras and normalizar_texto(titulo).split()[0] in normalizar_texto(" ".join(palavras)):
            texto = " ".join(palavras)
            return texto[0].upper() + texto[1:]
    # "Sobre a vaga Buscamos um(a) desenvolvedor(a) full stack para atuar..." -> "Desenvolvedor(a) full stack"
    procura = _PROCURA.search(inicio[:300])
    if procura and normalizar_texto(titulo).split()[0][:6] in normalizar_texto(procura.group(1)):
        texto = procura.group(1).strip()
        return texto[0].upper() + texto[1:]
    return titulo


_PROCURA = re.compile(
    r"\b(?:buscamos|procuramos|contratamos|estamos (?:buscando|procurando|contratando|em busca de))\s+"
    r"(?:um\(a\)|uma?\s*\(a\)|uma?)?\s*(.{4,60}?)\s+(?:para|com|que|em|pj|clt)\b",
    re.I,
)


def vaga_da_trabalhabrasil(dados: dict, cartao: dict) -> Vaga | None:
    endereco = ((dados.get("jobLocation") or {}).get("address")) or {}
    cidade = endereco.get("addressLocality") or ""
    uf = (endereco.get("addressRegion") or "").upper() or None
    descricao = texto_de_html(dados.get("description"))
    empresa = ((dados.get("hiringOrganization") or {}).get("name") or "").strip()
    titulo = titulo_da_descricao(dados.get("title", ""), descricao, cidade)
    if normalizar_texto(empresa) == normalizar_texto(titulo) or empresa.lower() == "confidencial":
        empresa = ""  # às vezes o campo empresa repete o título
    modalidade = "remoto" if dados.get("jobLocationType") == "TELECOMMUTE" else cartao.get("modalidade")
    tipos = dados.get("employmentType") or []
    tipos = [tipos] if isinstance(tipos, str) else tipos
    contrato = next((_CONTRATOS[t] for t in tipos if t in _CONTRATOS), None)
    try:
        return Vaga.de_anuncio(
            titulo=titulo,
            empresa=empresa or EMPRESA_NAO_INFORMADA,
            link=cartao["link"],
            fonte="trabalhabrasil",
            local=", ".join(p for p in (cidade, uf) if p),
            descricao=re.sub(r"^\s*descri[cç][aã]o geral:\s*", "", descricao, flags=re.I),
            publicada_em=_data(dados["datePosted"]),
            modalidade=modalidade,
            cidade=cidade or None,
            uf=uf if uf in ESTADOS.values() else None,
            tags=[contrato] if contrato else [],
        )
    except (KeyError, ValueError, ValidationError) as erro:
        log.warning("vaga da Trabalha Brasil ignorada (%s): %s", cartao.get("id"), erro)
        return None


class _PediuParaParar(Exception):
    """Resposta 429 (muitas requisições)."""


class ColetorTrabalhaBrasil(Coletor):
    nome = "trabalhabrasil"

    def __init__(
        self,
        cidades: Iterable[str],
        uf: str = "SC",
        termos: Iterable[str] = TERMOS,
        horas: int = HORAS,
        max_detalhes: int = MAX_DETALHES,
        ja_vistos: Iterable[str] = (),
        pausa: float = PAUSA_SEGUNDOS,
        cliente: httpx.Client | None = None,
        agora: datetime | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.cidades = tuple(dict.fromkeys(c.strip() for c in cidades if c and c.strip()))
        if not self.cidades:
            raise ValueError("informe pelo menos uma cidade")
        self.uf = uf
        self.termos = tuple(termos)
        self.horas = horas
        self.max_detalhes = max_detalhes
        self.ja_vistos = set(ja_vistos)  # links já guardados: não abre o detalhe de novo
        self.pausa = pausa
        self._cliente = cliente or httpx.Client(timeout=30, follow_redirects=True)
        self._agora = agora
        self._dormir = dormir
        self._requisicoes = 0

    def _get(self, url: str) -> str:
        if self._requisicoes:
            self._dormir(self.pausa)
        self._requisicoes += 1
        resposta = self._cliente.get(url, headers={"User-Agent": USER_AGENT})
        if resposta.status_code == 429:
            # O site pediu para parar: para nesta execução inteira, sem insistir.
            raise _PediuParaParar(resposta.headers.get("Retry-After", "?"))
        resposta.raise_for_status()
        return resposta.text

    def buscar(self) -> list[Vaga]:
        desde = (self._agora or datetime.now(UTC)) - timedelta(hours=self.horas)
        self._requisicoes = 0
        cartoes: dict[str, dict] = {}
        listas, falhas = 0, []
        try:
            for cidade in self.cidades:
                for termo in self.termos:
                    listas += 1
                    try:
                        for cartao in ler_lista(self._get(url_da_lista(cidade, self.uf, termo))):
                            cartoes.setdefault(cartao["id"], cartao)
                    except httpx.HTTPError as erro:
                        log.warning("trabalhabrasil: falha em %s/%s: %s", cidade, termo, erro)
                        falhas.append(f"{cidade}/{termo}: {erro}")
        except _PediuParaParar as aviso:
            log.warning("trabalhabrasil: o site pediu para esperar (429, Retry-After=%s); parando", aviso)
            if not cartoes:
                raise ColetaFalhou("a Trabalha Brasil pediu para esperar (429); tenta de novo na próxima execução") from None
            self.max_detalhes = 0  # não abre detalhe nenhum depois de um 429
        if falhas and len(falhas) == listas:
            raise ColetaFalhou("nenhuma lista da Trabalha Brasil respondeu: " + "; ".join(falhas[:3]))

        # Mais novas primeiro (id maior = anúncio mais recente), só as que o banco não tem.
        novos = sorted((c for c in cartoes.values() if c["link"] not in self.ja_vistos), key=lambda c: -int(c["id"]))
        vagas = []
        for cartao in novos[: self.max_detalhes]:
            try:
                dados = ler_vaga(self._get(cartao["link"]))
            except _PediuParaParar as aviso:
                log.warning("trabalhabrasil: o site pediu para esperar (429, Retry-After=%s); parando", aviso)
                break
            except httpx.HTTPError as erro:
                log.warning("trabalhabrasil: falha no detalhe %s: %s", cartao["id"], erro)
                continue
            if dados is None:
                log.warning("trabalhabrasil: vaga %s sem JobPosting", cartao["id"])
                continue
            vaga = vaga_da_trabalhabrasil(dados, cartao)
            if vaga and vaga.publicada_em and vaga.publicada_em >= desde:
                vagas.append(vaga)
        return vagas  # lista vazia é normal: cidade pequena passa semanas sem vaga nova


if __name__ == "__main__":
    import sys

    from buscador.perfil import carregar_perfil

    sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    perfil = carregar_perfil()
    coletor = ColetorTrabalhaBrasil(cidades=perfil.filtros.todas_cidades)
    vagas = sorted(coletor.buscar(), key=lambda v: v.publicada_em, reverse=True)
    for v in vagas:
        print(f"- {v.publicada_em:%d/%m} {v.titulo} — {v.empresa} [{v.modalidade} · {v.cidade}] {v.tags}\n  {v.link}")
    print(f"\n{len(vagas)} vaga(s) dos últimos {HORAS // 24} dias ({coletor._requisicoes} páginas lidas).")
