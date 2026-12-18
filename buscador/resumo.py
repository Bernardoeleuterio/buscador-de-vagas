"""Resumo da semana: o que apareceu, em que você se candidatou e o que o mercado pede."""

import html
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buscador.filtros import FiltroDeRegras, contem_termo, filtros_de_local
from buscador.nota import SINONIMOS, TECNOLOGIAS_CONHECIDAS, texto_tecnico
from buscador.perfil import Perfil
from buscador.tabelas import Envio, VagaDB

JANELA = timedelta(days=7)
BRASILIA = timezone(timedelta(hours=-3))
MAX_CANDIDATURAS_LISTADAS = 10

# Como mostrar as tecnologias que a limpeza de texto reescreve.
_NOMES = {
    "csharp": "C#", "dotnet": ".NET", "cplusplus": "C++", "golang": "Go", "php": "PHP",
    "sap": "SAP", "abap": "ABAP", "cobol": "COBOL", "react native": "React Native",
}
# "go" sozinho casa com texto em inglês ("go live", "go to market"): só conta como "golang".
_FORA_DA_CONTAGEM = {"go"}


def tecnologias_mais_pedidas(
    vagas: Sequence[VagaDB], perfil: Perfil, quantas: int = 8
) -> list[tuple[str, int]]:
    """Quantas vagas citam cada tecnologia (do perfil e as conhecidas de fora dele)."""
    candidatas: dict[str, list[str]] = {}
    for tec in perfil.tecnologias:
        termo = texto_tecnico(tec)
        candidatas[tec] = [termo, *SINONIMOS.get(termo, [])]
    for termo in TECNOLOGIAS_CONHECIDAS:
        if termo not in _FORA_DA_CONTAGEM and not any(termo in t for t in candidatas.values()):
            candidatas[_NOMES.get(termo, termo.title())] = [termo]

    contagem: Counter[str] = Counter()
    for vaga in vagas:
        texto = texto_tecnico(" ".join([vaga.titulo, *vaga.tags, vaga.descricao]))
        for nome, termos in candidatas.items():
            if any(contem_termo(texto, t) for t in termos):
                contagem[nome] += 1
    return contagem.most_common(quantas)


def montar_resumo_semanal(sessao: Session, perfil: Perfil, agora: datetime) -> str:
    desde = agora - JANELA
    coletadas = list(sessao.scalars(select(VagaDB).where(VagaDB.coletada_em >= desde)))
    regras = FiltroDeRegras(perfil).aplicar(coletadas)
    aprovadas = filtros_de_local(perfil)["perfil"].aplicar(regras.aprovadas).aprovadas
    enviadas = sessao.scalar(
        select(func.count()).select_from(Envio).where(Envio.enviada_em >= desde, Envio.canal == "telegram")
    )
    por_status: dict[str, list[VagaDB]] = {"candidatada": [], "vista": [], "descartada": []}
    for vaga in sessao.scalars(
        select(VagaDB)
        .where(VagaDB.status_em >= desde, VagaDB.status.in_(list(por_status)))
        .order_by(VagaDB.status_em.desc())
    ):
        por_status[vaga.status].append(vaga)

    inicio = desde.astimezone(BRASILIA)
    fim = agora.astimezone(BRASILIA)
    linhas = [
        f"📊 <b>Resumo da semana — {inicio:%d/%m} a {fim:%d/%m}</b>",
        f"Vagas encontradas: {len(coletadas)} · passaram no filtro: {len(aprovadas)} · enviadas: {enviadas}",
        "",
    ]
    candidaturas = por_status["candidatada"]
    linhas.append(f"✅ <b>Candidaturas: {len(candidaturas)}</b>")
    for vaga in candidaturas[:MAX_CANDIDATURAS_LISTADAS]:
        link = html.escape(vaga.link, quote=True)
        linhas.append(f'  • <a href="{link}">{html.escape(vaga.titulo)}</a> — {html.escape(vaga.empresa)}')
    if len(candidaturas) > MAX_CANDIDATURAS_LISTADAS:
        linhas.append(f"  … e mais {len(candidaturas) - MAX_CANDIDATURAS_LISTADAS}")
    linhas.append(f"👀 Vistas: {len(por_status['vista'])} · ❌ Descartadas: {len(por_status['descartada'])}")

    tecnologias = tecnologias_mais_pedidas(aprovadas, perfil)
    linhas.append("")
    if tecnologias:
        lista = ", ".join(f"{nome} ({n})" for nome, n in tecnologias)
        linhas.append(f"🧰 <b>Mais pedidas nas vagas que passaram:</b> {html.escape(lista)}")
    else:
        linhas.append("🧰 Nenhuma vaga passou no filtro esta semana.")
    return "\n".join(linhas)
