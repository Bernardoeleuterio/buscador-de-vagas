"""Histórico de vagas: o que já foi visto nunca volta como novidade."""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from buscador.modelos import EMPRESA_NAO_INFORMADA, Vaga
from buscador.normalizar import normalizar_texto
from buscador.tabelas import Envio, VagaDB


def _limpo(texto: str | None) -> str:
    """Sem acento, minúsculo e só letras/números: pontuação e espaços não diferenciam vagas."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normalizar_texto(texto)).split())


_EMPRESA_DESCONHECIDA = _limpo(EMPRESA_NAO_INFORMADA)


def calcular_id_hash(vaga: Vaga) -> str:
    """Impressão digital da vaga: empresa + título + cidade, normalizados.

    - A mesma vaga anunciada na Gupy e no GitHub vira o mesmo hash
      ("Desenvolvedor(a) Full Stack – IA" == "desenvolvedor a full stack ia").
    - A cidade entra porque a mesma empresa abre o mesmo cargo em cidades diferentes;
      sem ela, a vaga de Itajaí sumiria se a de São Paulo tivesse chegado antes.
    - Sem empresa conhecida, o link entra no lugar dela: senão todo "Back-end Engineer"
      de empresa não informada viraria uma vaga só.
    """
    empresa = _limpo(vaga.empresa)
    if empresa == _EMPRESA_DESCONHECIDA:
        empresa = vaga.link
    chave = "|".join((empresa, _limpo(vaga.titulo), _limpo(vaga.cidade)))
    return hashlib.sha256(chave.encode("utf-8")).hexdigest()


# --- vagas quase iguais (Etapa 24) ---------------------------------------------------------
# O hash só junta títulos idênticos depois de normalizados. Fontes diferentes escrevem o mesmo
# anúncio de jeitos diferentes ("Desenvolvedor(a) Front-end" x "Desenvolvedora Front-End"), e
# empresas republicam com um detalhe trocado. Ideia da comparação por pedaços de texto
# (Jaccard) tirada do montebelle/jobe-skill (MIT); aqui sem MinHash, porque são poucas vagas.

LIMIAR_QUASE_IGUAL = 0.70
JANELA_QUASE_IGUAL = timedelta(days=30)
# Palavras que fazem de dois títulos parecidos vagas DIFERENTES: nível e tecnologia.
# Na dúvida, não junta: uma linha a mais na lista custa menos que perder uma vaga.
_PALAVRAS_QUE_SEPARAM = {
    "estagio", "estagiario", "estagiaria", "trainee", "junior", "jr", "pleno", "pl", "senior", "sr",
    "i", "ii", "iii", "lead", "lider", "especialista", "staff", "principal",
    "python", "java", "javascript", "typescript", "react", "angular", "vue", "node", "nodejs", "nextjs",
    "php", "ruby", "go", "golang", "net", "dotnet", "csharp", "kotlin", "swift", "flutter", "dart", "sql",
    "dados", "data", "mobile", "android", "ios", "front", "frontend", "back", "backend", "full",
    "fullstack", "qa", "devops", "sap", "salesforce", "delphi", "cobol", "native", "ia", "ai",
}


# Palavras que podem sobrar de um lado sem mudar a vaga ("Desenvolvedor(a)", "- Remoto").
_PALAVRAS_VAZIAS = {
    "a", "o", "as", "os", "e", "de", "da", "do", "das", "dos", "em", "para", "com",
    "vaga", "remoto", "remota", "home", "office", "hibrido", "hibrida", "presencial",
}


def _so_flexao(sobra: set[str], outro_titulo: set[str]) -> bool:
    """Toda palavra que sobrou é vazia ou é a mesma palavra com outra terminação no outro título
    (desenvolvedor/desenvolvedora, engenheiro/engenheira)."""
    return all(
        p in _PALAVRAS_VAZIAS or any(len(p) >= 6 and len(o) >= 6 and p[:6] == o[:6] for o in outro_titulo)
        for p in sobra
    )


def _pedacos(texto: str) -> set[str]:
    """Trigramas de letras: "desenvolvedora" e "desenvolvedor a" ficam quase iguais."""
    junto = f" {texto} "
    return {junto[i : i + 3] for i in range(len(junto) - 2)}


@dataclass(frozen=True)
class _Assinatura:
    empresa: str
    titulo: str
    cidade: str
    pedacos: frozenset[str]

    @classmethod
    def de(cls, empresa: str | None, titulo: str | None, cidade: str | None) -> "_Assinatura":
        titulo = _limpo(titulo)
        return cls(_limpo(empresa), titulo, _limpo(cidade), frozenset(_pedacos(titulo)))


def quase_iguais(a: _Assinatura, b: _Assinatura) -> bool:
    if a.empresa != b.empresa or a.empresa in ("", _EMPRESA_DESCONHECIDA):
        return False
    if a.cidade and b.cidade and a.cidade != b.cidade:
        return False  # mesma vaga em cidades diferentes são vagas diferentes (ver calcular_id_hash)
    palavras_a, palavras_b = set(a.titulo.split()), set(b.titulo.split())
    diferenca = palavras_a ^ palavras_b
    if diferenca & _PALAVRAS_QUE_SEPARAM or any(p.isdigit() for p in diferenca):
        return False
    # Só a forma muda, nunca o conteúdo: "Security Engineer" e "Cloud Security Engineer" são
    # vagas diferentes, mesmo com quase todas as letras iguais.
    if not (_so_flexao(palavras_a - palavras_b, palavras_b) and _so_flexao(palavras_b - palavras_a, palavras_a)):
        return False
    uniao = len(a.pedacos | b.pedacos)
    return bool(uniao) and len(a.pedacos & b.pedacos) / uniao >= LIMIAR_QUASE_IGUAL


def _assinaturas_recentes(sessao: Session, empresas: set[str], agora: datetime) -> list[_Assinatura]:
    if not empresas:
        return []
    consulta = select(VagaDB.empresa, VagaDB.titulo, VagaDB.cidade).where(
        VagaDB.coletada_em >= agora - JANELA_QUASE_IGUAL,
        func.lower(VagaDB.empresa).in_(empresas),
    )
    return [_Assinatura.de(*linha) for linha in sessao.execute(consulta)]


def _para_banco(vaga: Vaga, id_hash: str) -> VagaDB:
    return VagaDB(
        id_hash=id_hash,
        titulo=vaga.titulo,
        empresa=vaga.empresa,
        link=vaga.link,
        fonte=vaga.fonte,
        modalidade=vaga.modalidade,
        cidade=vaga.cidade,
        uf=vaga.uf,
        local=vaga.local,
        descricao=vaga.descricao,
        publicada_em=vaga.publicada_em,
        tags=list(vaga.tags),
    )


@dataclass
class ResultadoGravacao:
    novas: list[VagaDB]
    ja_vistas: int  # já estavam no banco
    repetidas: int  # vieram mais de uma vez nesta mesma coleta (fontes diferentes)
    quase_iguais: int = 0  # título quase igual a outra vaga da mesma empresa (desta coleta ou recente)


def salvar_novas(sessao: Session, vagas: list[Vaga], agora: datetime | None = None) -> ResultadoGravacao:
    """Grava só as vagas que o banco ainda não tem e devolve quais eram novas."""
    por_hash: dict[str, Vaga] = {}
    for vaga in vagas:
        # Na mesma coleta, a primeira fonte a trazer a vaga ganha (a Gupy roda antes
        # e tem cidade e modalidade estruturadas).
        por_hash.setdefault(calcular_id_hash(vaga), vaga)
    repetidas = len(vagas) - len(por_hash)

    ja_no_banco = set(
        sessao.scalars(select(VagaDB.id_hash).where(VagaDB.id_hash.in_(por_hash)))
    ) if por_hash else set()

    candidatas = [(h, v) for h, v in por_hash.items() if h not in ja_no_banco]
    empresas = {v.empresa.strip().lower() for _, v in candidatas}
    conhecidas = _assinaturas_recentes(sessao, empresas, agora or datetime.now(UTC))
    novas: list[VagaDB] = []
    quase = 0
    for h, vaga in candidatas:
        assinatura = _Assinatura.de(vaga.empresa, vaga.titulo, vaga.cidade)
        if any(quase_iguais(assinatura, outra) for outra in conhecidas):
            quase += 1
            continue
        conhecidas.append(assinatura)
        novas.append(_para_banco(vaga, h))
    sessao.add_all(novas)
    sessao.commit()
    return ResultadoGravacao(novas=novas, ja_vistas=len(ja_no_banco), repetidas=repetidas, quase_iguais=quase)


def vagas_nao_enviadas(
    sessao: Session, canal: str = "telegram", coletadas_desde: datetime | None = None
) -> list[VagaDB]:
    """Vagas que ainda não foram mandadas por este canal, as mais recentes primeiro.

    `coletadas_desde` limita a fila: as eliminadas pelo filtro nunca são enviadas, e sem
    esse limite a fila (e o trabalho de filtrar) cresceria para sempre.
    """
    enviada = exists().where(Envio.vaga_id == VagaDB.id, Envio.canal == canal)
    consulta = select(VagaDB).where(~enviada)
    if coletadas_desde is not None:
        consulta = consulta.where(VagaDB.coletada_em >= coletadas_desde)
    consulta = consulta.order_by(VagaDB.publicada_em.desc().nulls_last(), VagaDB.id.desc())
    return list(sessao.scalars(consulta))


def registrar_envio(sessao: Session, vagas: Sequence[VagaDB], canal: str = "telegram") -> None:
    """Marca as vagas como enviadas por este canal: elas saem da fila."""
    sessao.add_all(Envio(vaga_id=v.id, canal=canal) for v in vagas)
    sessao.commit()
