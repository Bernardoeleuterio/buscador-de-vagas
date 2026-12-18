"""Padroniza o texto bagunçado dos anúncios: modalidade e cidade.

Cada site escreve de um jeito ("Home Office", "100% remote", "Itajaí - SC",
"ITAJAÍ, Santa Catarina"). Tudo o que os filtros comparam passa por aqui.
"""

import re
import unicodedata
from typing import Literal

Modalidade = Literal["remoto", "hibrido", "presencial", "nao_informado"]

UFS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA",
    "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}

# Nome do estado (já normalizado) -> sigla.
ESTADOS = {
    "acre": "AC", "alagoas": "AL", "amapa": "AP", "amazonas": "AM", "bahia": "BA",
    "ceara": "CE", "distrito federal": "DF", "espirito santo": "ES", "goias": "GO",
    "maranhao": "MA", "mato grosso": "MT", "mato grosso do sul": "MS",
    "minas gerais": "MG", "para": "PA", "paraiba": "PB", "parana": "PR",
    "pernambuco": "PE", "piaui": "PI", "rio de janeiro": "RJ",
    "rio grande do norte": "RN", "rio grande do sul": "RS", "rondonia": "RO",
    "roraima": "RR", "santa catarina": "SC", "sao paulo": "SP", "sergipe": "SE",
    "tocantins": "TO",
}

# Cidades com o mesmo nome do estado: sozinhas, são a cidade (não só a UF).
_CIDADE_IGUAL_ESTADO = {"sao paulo", "rio de janeiro"}

# Pedaços do campo "local" que não são cidade.
_NAO_E_CIDADE = {"brasil", "brazil", "br", "qualquer lugar", "nao informado", "a combinar"}
# Palavras que denunciam que o pedaço fala do contrato, não do lugar.
_PALAVRAS_DE_CONTRATO = {
    "tempo", "determinado", "indeterminado", "temporario", "temporaria", "contrato",
    "meses", "mes", "semana", "dias", "vaga", "vagas", "periodo", "integral",
}

# Padrões de modalidade, aplicados sobre texto já normalizado (sem acento, minúsculo).
_HIBRIDO = re.compile(r"\b(hibrid[oa]|hybrid)\b")
_REMOTO = re.compile(r"\b(remot[oa]|remote|home ?-?office|teletrabalho|anywhere)\b")
_PRESENCIAL = re.compile(r"\b(presencial|on ?-?site|in-office)\b")
# "não é remoto", "sem home office", "not remote": a palavra aparece mas nega a modalidade.
_REMOTO_NEGADO = re.compile(
    r"\b(nao|sem|not|no)\s+(e\s+|eh\s+|ha\s+)?(trabalho\s+)?"
    r"(remot[oa]|remote|home ?-?office)\b"
)


def normalizar_texto(texto: str | None) -> str:
    """Minúsculo, sem acento e com espaços simples: "  ITAJAÍ " -> "itajai"."""
    if not texto:
        return ""
    decomposto = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


def _modalidade_em(texto: str) -> Modalidade:
    if not texto:
        return "nao_informado"
    if _HIBRIDO.search(texto):
        return "hibrido"
    remoto = bool(_REMOTO.search(_REMOTO_NEGADO.sub(" ", texto)))
    presencial = bool(_PRESENCIAL.search(texto))
    if remoto and presencial:
        # "Presencial em Itajaí, home office às sextas": as duas coisas = híbrido.
        return "hibrido"
    if remoto:
        return "remoto"
    if presencial or _REMOTO_NEGADO.search(texto):
        return "presencial"
    return "nao_informado"


def detectar_modalidade(*textos: str | None) -> Modalidade:
    """Modalidade a partir dos textos, em ordem de confiança (título, local, descrição).

    O primeiro texto que disser algo decide: o título "Dev Python (Remoto)" vale mais
    que uma descrição que menciona "presencial" em outro contexto.
    """
    for texto in textos:
        modalidade = _modalidade_em(normalizar_texto(texto))
        if modalidade != "nao_informado":
            return modalidade
    return "nao_informado"


def _separar_uf_no_fim(pedaco: str) -> list[str]:
    """ "itajai sc" -> ["itajai", "sc"]; sem UF no fim, devolve o pedaço como está."""
    m = re.fullmatch(r"(.*\S)\s+([a-z]{2})", pedaco)
    if m and m.group(2).upper() in UFS:
        return [m.group(1), m.group(2)]
    return [pedaco]


def extrair_cidade(local: str | None) -> tuple[str | None, str | None]:
    """Cidade (normalizada) e UF a partir do campo de local do anúncio.

    "Itajaí - SC" -> ("itajai", "SC"); "Remoto" -> (None, None).
    """
    texto = normalizar_texto(local)
    # Tira as palavras de modalidade antes de separar: "on-site" e "home-office"
    # têm hífen e virariam pedaços soltos ("on", "site") que parecem cidade.
    for padrao in (_HIBRIDO, _REMOTO, _PRESENCIAL):
        texto = padrao.sub(" ", texto)
    texto = " ".join(texto.replace("100%", " ").split())
    if not texto:
        return None, None

    pedacos = []
    # "Belo Horizonte ou São Paulo" -> fica a primeira cidade.
    for pedaco in re.split(r"\s*[-–/,|()]\s*|(?:^|\s+)(?:em|ou)\s+", texto):
        pedaco = pedaco.strip(" .:")
        # Pedaço com número não é cidade: "5 meses", "2x na semana".
        if pedaco and not any(c.isdigit() for c in pedaco):
            pedacos.extend(_separar_uf_no_fim(pedaco))

    uf = None
    candidatos = []
    for pedaco in pedacos:
        if len(pedaco) == 2 and pedaco.upper() in UFS:
            uf = uf or pedaco.upper()
        elif pedaco not in _NAO_E_CIDADE and not _PALAVRAS_DE_CONTRATO & set(pedaco.split()):
            candidatos.append(pedaco)

    if uf is None:
        # "Belo Horizonte ou São Paulo": aqui São Paulo é outra cidade, não o estado.
        # Por isso nome que também é cidade só vira UF quando está sozinho.
        nomes_de_estado = [
            c for c in candidatos
            if c in ESTADOS and (c not in _CIDADE_IGUAL_ESTADO or len(candidatos) == 1)
        ]
        if nomes_de_estado:
            estado = nomes_de_estado[-1]
            uf = ESTADOS[estado]
            # "São Paulo" sozinho é a cidade; "Itajaí, Santa Catarina" -> estado sai da lista.
            if estado not in _CIDADE_IGUAL_ESTADO:
                candidatos.remove(estado)
    else:
        # Com a sigla presente, o nome do estado por extenso é redundante.
        candidatos = [
            c for c in candidatos
            if not (c in ESTADOS and ESTADOS[c] == uf and len(candidatos) > 1)
        ]

    cidade = candidatos[0] if candidatos else None
    return cidade, uf
