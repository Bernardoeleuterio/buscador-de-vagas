"""Comandos do bot (/remoto, /itajai, /regiao, /todas): respostas montadas pelo Python.

A cada execução, o app monta o texto de cada comando com as vagas dos últimos 7 dias
(filtro de regras + filtro de local + nota) e guarda na tabela `respostas_bot`. A função
do Supabase que recebe as mensagens do Telegram só procura o comando e devolve o texto.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from buscador.filtros import FiltroDeRegras, filtros_de_local, slug_de
from buscador.nota import CalculadoraDeNota
from buscador.perfil import Perfil
from buscador.resumo import montar_resumo_semanal
from buscador.tabelas import RespostaBot, VagaDB
from buscador.telegram import montar_resposta

JANELA = timedelta(days=7)
TOP = 10


@dataclass(frozen=True)
class Comando:
    nome: str  # "/itajai"
    filtro: str  # nome do filtro de local: "itajai"
    descricao: str  # aparece no menu do Telegram


def comandos(perfil: Perfil) -> list[Comando]:
    """Os comandos do bot, com nomes que seguem a primeira cidade do perfil."""
    lista = [
        Comando("/vagas", "perfil", "As melhores vagas da semana (filtro do perfil)"),
        Comando("/remoto", "remoto", "Só vagas home office"),
    ]
    if perfil.filtros.cidades:
        cidade = perfil.filtros.cidades[0]
        slug = slug_de(cidade)
        lista.append(Comando(f"/{slug.replace('-', '_')}", slug, f"Só vagas em {cidade}"))
        if perfil.filtros.regiao:
            lista.append(Comando("/regiao", f"{slug}-regiao", f"Vagas em {cidade} e região"))
    lista.append(Comando("/todas", "todas", "Todas as vagas da semana, sem filtro de local"))
    return lista


SEMANA = ("/semana", "Resumo da semana: candidaturas e tecnologias mais pedidas")


def itens_do_menu(perfil: Perfil) -> list[tuple[str, str]]:
    """(comando, descrição) de tudo o que o bot responde, para o menu do Telegram."""
    return [(c.nome, c.descricao) for c in comandos(perfil)] + [SEMANA]


def texto_de_ajuda(itens: Sequence[tuple[str, str]]) -> str:
    linhas = ["🤖 <b>Buscador de Vagas</b>", "Comandos:"]
    linhas += [f"{nome} — {descricao}" for nome, descricao in itens]
    linhas.append("\nNa mensagem diária, use ✅ (me candidatei), 👀 (vi) ou ❌ (descartar) em cada vaga;")
    linhas.append("clicar de novo desfaz. As listas são atualizadas todo dia às 8h.")
    return "\n".join(linhas)


def vagas_recentes(sessao: Session, desde: datetime) -> list[VagaDB]:
    """Vagas coletadas desde a data, enviadas ou não, as mais recentes primeiro.

    As descartadas (❌ no Telegram) ficam de fora: você já disse que não quer.
    """
    consulta = (
        select(VagaDB)
        .where(VagaDB.coletada_em >= desde, VagaDB.status != "descartada")
        .order_by(VagaDB.publicada_em.desc().nulls_last(), VagaDB.id.desc())
    )
    return list(sessao.scalars(consulta))


def montar_respostas(sessao: Session, perfil: Perfil, agora: datetime) -> dict[str, str]:
    """Texto de cada comando (e da ajuda), a partir das vagas dos últimos 7 dias."""
    lista = comandos(perfil)
    filtros = filtros_de_local(perfil)
    calculadora = CalculadoraDeNota(perfil)
    aprovadas = FiltroDeRegras(perfil).aplicar(vagas_recentes(sessao, agora - JANELA)).aprovadas

    respostas: dict[str, str] = {}
    for comando in lista:
        no_local = filtros[comando.filtro].aplicar(aprovadas).aprovadas
        ordenadas = calculadora.ordenar(no_local)
        respostas[comando.nome] = montar_resposta(
            f"{comando.nome} — {comando.descricao}", ordenadas[:TOP], len(ordenadas)
        )
    respostas[SEMANA[0]] = montar_resumo_semanal(sessao, perfil, agora)
    ajuda = texto_de_ajuda(itens_do_menu(perfil))
    respostas["/ajuda"] = ajuda
    respostas["/start"] = ajuda  # primeira mensagem de quem abre o bot
    return respostas


def salvar_respostas(sessao: Session, respostas: dict[str, str]) -> None:
    """Troca todas as respostas guardadas pelas novas, numa transação só."""
    sessao.execute(delete(RespostaBot))
    sessao.add_all(RespostaBot(comando=c, texto=t) for c, t in respostas.items())
    sessao.commit()
