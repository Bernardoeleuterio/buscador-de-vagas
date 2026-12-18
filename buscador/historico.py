"""Histórico de vagas: o que já foi visto nunca volta como novidade."""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import exists, select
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


def salvar_novas(sessao: Session, vagas: list[Vaga]) -> ResultadoGravacao:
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

    novas = [_para_banco(v, h) for h, v in por_hash.items() if h not in ja_no_banco]
    sessao.add_all(novas)
    sessao.commit()
    return ResultadoGravacao(novas=novas, ja_vistas=len(ja_no_banco), repetidas=repetidas)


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
