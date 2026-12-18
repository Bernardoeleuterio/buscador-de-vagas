"""Coletores das páginas de carreira de empresas: InHire, Greenhouse e Lever.

Essas plataformas não têm busca geral como a Gupy: cada empresa tem a sua página. Por isso
o coletor recebe uma **lista de empresas** e lê a página de cada uma pela API pública que a
própria página usa. Todas devolvem a empresa inteira (inclusive vagas de vendas, jurídico...);
quem separa as de tecnologia é o filtro de regras do perfil, como nas outras fontes.

- **InHire** (`<empresa>.inhire.app`): muitas empresas brasileiras menores. A lista da empresa
  não traz data, então o coletor só abre o detalhe das vagas com cara de tecnologia
  (`parece_de_ti`), para não fazer uma requisição por vaga de vendedor.
- **Greenhouse** (`boards-api.greenhouse.io`) e **Lever** (`api.lever.co`): APIs públicas
  documentadas, feitas para isso. Uma requisição por empresa.

Empresas iniciais tiradas do catálogo do Q.U.A.T.I. (obscvraa/quati-buscador-de-vagas-BR, MIT)
e de links `*.inhire.app` que já chegaram pela Remotar.
"""

import html
import logging
import re
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import ValidationError

from buscador.coletores.base import HORAS_PADRAO, USER_AGENT, ColetaFalhou, Coletor
from buscador.coletores.remotar import texto_de_html
from buscador.modelos import Vaga
from buscador.normalizar import normalizar_texto

log = logging.getLogger(__name__)

PAUSA_SEGUNDOS = 1.0
MAX_DETALHES_INHIRE = 15  # por empresa e por execução

EMPRESAS_INHIRE = ("projectivaholding", "peers", "jump", "globalsystem", "dbservices", "gx2")
EMPRESAS_GREENHOUSE = ("ifoodcarreiras", "quintoandar", "xpinc", "stonepatrocina")
EMPRESAS_LEVER = ("ciandt",)

_MODALIDADES = {"remote": "remoto", "hybrid": "hibrido", "on-site": "presencial", "onsite": "presencial"}
_TI = re.compile(
    r"desenvolv|developer|dev\b|programador|software|engenheir[oa]\(?a?\)? de (dados|software|computacao|ia|ml)"
    r"|engineer|front|back[- ]?end|full[- ]?stack|dados|data|devops|sre\b|cloud|qa\b|teste|quality"
    r"|analista de sistemas|sistemas|ti\b|tecnologia|python|java|react|node|mobile|android|ios\b"
)
_LINK_INHIRE = re.compile(r"https?://([a-z0-9-]+)\.inhire\.app/", re.I)


def parece_de_ti(titulo: str) -> bool:
    """Peneira grossa por título: só para decidir quais detalhes da InHire vale abrir."""
    return bool(_TI.search(normalizar_texto(titulo)))


def empresas_inhire_dos_links(links: Iterable[str]) -> list[str]:
    """`https://jump.inhire.app/vagas/...` -> `jump`: empresas novas achadas em outras fontes."""
    return sorted({m.group(1).lower() for link in links if (m := _LINK_INHIRE.match(link or ""))} - {"www", "api"})


def _data_iso(texto: str) -> datetime:
    data = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    return data if data.tzinfo else data.replace(tzinfo=UTC)


class _ColetorDeEmpresas(Coletor):
    """Base comum: uma lista de empresas, pausa entre requisições e falha isolada por empresa."""

    def __init__(
        self,
        empresas: Iterable[str],
        horas: int = HORAS_PADRAO,
        pausa: float = PAUSA_SEGUNDOS,
        cliente: httpx.Client | None = None,
        agora: datetime | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.empresas = tuple(dict.fromkeys(e.strip().lower() for e in empresas if e and e.strip()))
        self.horas = horas
        self.pausa = pausa
        self._cliente = cliente or httpx.Client(timeout=30, follow_redirects=True)
        self._agora = agora
        self._dormir = dormir
        self._requisicoes = 0

    def _get(self, url: str, **kwargs) -> httpx.Response:
        if self._requisicoes:
            self._dormir(self.pausa)
        self._requisicoes += 1
        cabecalhos = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        resposta = self._cliente.get(url, headers=cabecalhos, **kwargs)
        resposta.raise_for_status()
        return resposta

    def _da_empresa(self, empresa: str, desde: datetime) -> list[Vaga]:
        raise NotImplementedError

    def buscar(self) -> list[Vaga]:
        desde = (self._agora or datetime.now(UTC)) - timedelta(hours=self.horas)
        self._requisicoes = 0
        vagas: list[Vaga] = []
        falhas: list[str] = []
        for empresa in self.empresas:
            try:
                vagas.extend(self._da_empresa(empresa, desde))
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as erro:
                # Empresa que saiu da plataforma ou mudou de endereço não derruba as outras.
                log.warning("%s: falha na empresa %s: %s", self.nome, empresa, erro)
                falhas.append(f"{empresa}: {erro}")
        if self.empresas and len(falhas) == len(self.empresas):
            raise ColetaFalhou(f"nenhuma empresa da {self.nome} respondeu: " + "; ".join(falhas[:3]))
        return vagas


# --- InHire ------------------------------------------------------------------------------

API_INHIRE = "https://api.inhire.app/job-posts/public/pages"


def vaga_da_inhire(empresa: str, nome_da_empresa: str, dados: dict) -> Vaga | None:
    data = dados.get("lastPublishedAt") or dados.get("publishedAt") or dados.get("createdAt")
    local = dados.get("location") or ""
    try:
        return Vaga.de_anuncio(
            titulo=dados["displayName"].strip(),
            empresa=nome_da_empresa.strip() or empresa,
            link=f"https://{empresa}.inhire.app/vagas/{dados['jobId']}",
            fonte="inhire",
            local="" if local in ("BR", "Brasil") else local,
            descricao=texto_de_html(dados.get("description")),
            publicada_em=_data_iso(data) if data else None,
            modalidade=_MODALIDADES.get((dados.get("workplaceType") or "").lower()),
            tags=[t for t in (dados.get("contractType") or []) if isinstance(t, str)],
        )
    except (KeyError, ValueError, ValidationError) as erro:
        log.warning("vaga da InHire ignorada (%s): %s", dados.get("jobId"), erro)
        return None


class ColetorInhire(_ColetorDeEmpresas):
    nome = "inhire"

    def __init__(self, empresas: Iterable[str] = EMPRESAS_INHIRE, max_detalhes: int = MAX_DETALHES_INHIRE, **kwargs):
        super().__init__(empresas, **kwargs)
        self.max_detalhes = max_detalhes

    def _da_empresa(self, empresa: str, desde: datetime) -> list[Vaga]:
        pagina = self._get(API_INHIRE, headers={"X-Tenant": empresa}).json()
        if not isinstance(pagina, dict):
            return []  # empresa que não existe: a API devolve []
        nome = pagina.get("tenantName") or empresa
        candidatas = [
            v for v in pagina.get("jobsPage") or []
            if v.get("status", "published") == "published" and parece_de_ti(v.get("displayName", ""))
        ]
        vagas = []
        for resumo in candidatas[: self.max_detalhes]:
            detalhe = self._get(f"{API_INHIRE}/{resumo['jobId']}", headers={"X-Tenant": empresa}).json()
            vaga = vaga_da_inhire(empresa, nome, {**resumo, **detalhe})
            if vaga and (vaga.publicada_em is None or vaga.publicada_em >= desde):
                vagas.append(vaga)
        return vagas


# --- Greenhouse ---------------------------------------------------------------------------

API_GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/{empresa}/jobs"


def vaga_do_greenhouse(empresa: str, dados: dict) -> Vaga | None:
    metadados = {m.get("name"): m.get("value") for m in dados.get("metadata") or [] if isinstance(m, dict)}
    contrato = metadados.get("Tipo de contrato")
    try:
        return Vaga.de_anuncio(
            titulo=dados["title"].strip(),
            empresa=(dados.get("company_name") or empresa).strip(),
            link=dados["absolute_url"],
            fonte="greenhouse",
            local=(dados.get("location") or {}).get("name") or "",
            # O Greenhouse manda o HTML escapado (&lt;p&gt;): desfaz e tira as tags.
            descricao=texto_de_html(html.unescape(dados.get("content") or "")),
            publicada_em=_data_iso(dados.get("first_published") or dados["updated_at"]),
            tags=[contrato] if isinstance(contrato, str) else [],
        )
    except (KeyError, ValueError, ValidationError) as erro:
        log.warning("vaga do Greenhouse ignorada (%s): %s", dados.get("id"), erro)
        return None


class ColetorGreenhouse(_ColetorDeEmpresas):
    nome = "greenhouse"

    def __init__(self, empresas: Iterable[str] = EMPRESAS_GREENHOUSE, **kwargs):
        super().__init__(empresas, **kwargs)

    def _da_empresa(self, empresa: str, desde: datetime) -> list[Vaga]:
        corpo = self._get(API_GREENHOUSE.format(empresa=empresa), params={"content": "true"}).json()
        vagas = (vaga_do_greenhouse(empresa, dados) for dados in corpo["jobs"])
        return [v for v in vagas if v and v.publicada_em and v.publicada_em >= desde]


# --- Lever --------------------------------------------------------------------------------

API_LEVER = "https://api.lever.co/v0/postings/{empresa}"


def vaga_do_lever(empresa: str, dados: dict) -> Vaga | None:
    if dados.get("country") and dados["country"] != "BR":
        return None  # empresas brasileiras também anunciam vagas para fora (CI&T em Londres)
    categorias = dados.get("categories") or {}
    try:
        return Vaga.de_anuncio(
            titulo=_titulo_do_lever(dados["text"]),
            empresa=empresa,
            link=dados["hostedUrl"],
            fonte="lever",
            local=categorias.get("location") or "",
            descricao=" ".join(
                p for p in (dados.get("descriptionPlain"), dados.get("additionalPlain")) if p
            ),
            publicada_em=datetime.fromtimestamp(int(dados["createdAt"]) / 1000, UTC),
            modalidade=_MODALIDADES.get((dados.get("workplaceType") or "").lower()),
            tags=[categorias["commitment"]] if categorias.get("commitment") else [],
        )
    except (KeyError, ValueError, ValidationError) as erro:
        log.warning("vaga do Lever ignorada (%s): %s", dados.get("id"), erro)
        return None


NOMES_LEVER = {"ciandt": "CI&T"}


def _titulo_do_lever(texto: str) -> str:
    """ "[Job - 33039] Developer .NET Master, Brazil" -> "Developer .NET Master"."""
    texto = re.sub(r"^\s*\[[^\]]*\]\s*-?\s*", "", texto)
    return re.sub(r",\s*(Brazil|Brasil)\s*$", "", texto, flags=re.I).strip()


class ColetorLever(_ColetorDeEmpresas):
    nome = "lever"

    def __init__(self, empresas: Iterable[str] = EMPRESAS_LEVER, **kwargs):
        super().__init__(empresas, **kwargs)

    def _da_empresa(self, empresa: str, desde: datetime) -> list[Vaga]:
        corpo = self._get(API_LEVER.format(empresa=empresa), params={"mode": "json"}).json()
        if not isinstance(corpo, list):
            raise ValueError("resposta do Lever não é uma lista de vagas")
        vagas = (vaga_do_lever(NOMES_LEVER.get(empresa, empresa), dados) for dados in corpo)
        return [v for v in vagas if v and v.publicada_em and v.publicada_em >= desde]


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    for coletor in (ColetorInhire(), ColetorGreenhouse(), ColetorLever()):
        vagas = coletor.buscar()
        print(f"\n== {coletor.nome}: {len(vagas)} vaga(s) dos últimos 7 dias ({coletor._requisicoes} requisições)")
        for v in vagas[:6]:
            print(f"- {v.titulo} — {v.empresa} [{v.modalidade} · {v.cidade or '?'}/{v.uf or '?'}]  {v.link}")
