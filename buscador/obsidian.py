"""Nota diária no Obsidian: `Vagas/AAAA-MM-DD.md` com as vagas novas do dia em checklist.

A nota segue as convenções do cofre (propriedades YAML, links [[...]] para o diário e para
o projeto). Ela só cria arquivos dentro de `Vagas/` — nunca edita o diário nem outras
notas, para não conflitar com o que é escrito à mão. Se a nota do dia já existe (o app
rodou duas vezes), só as vagas que ainda não estão nela são acrescentadas, no fim: as
caixas já marcadas ([x]) ficam como estão.
"""

import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from buscador.nota import VagaComNota

PASTA = "Vagas"
NOTA_DO_PROJETO = "Projetos/Buscador de Vagas/Buscador de Vagas"
MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


def _texto_de_link(texto: str) -> str:
    """Colchetes e "|" quebrariam o link em Markdown; "#palavra" viraria tag no Obsidian."""
    texto = " ".join(re.sub(r"[\[\]|]", " ", texto).split())
    return re.sub(r"(^|\s)#", r"\1\\#", texto)


def _onde(vaga) -> str:
    if vaga.modalidade == "remoto":
        return "🏠 remoto"
    lugar = vaga.local or vaga.cidade or ""
    if vaga.modalidade in ("hibrido", "presencial"):
        return f"📍 {vaga.modalidade}" + (f" · {lugar}" if lugar else "")
    return "⚠️ modalidade não informada" + (f" · {lugar}" if lugar else "")


def linha_da_vaga(item: VagaComNota) -> str:
    v = item.vaga
    linha = (
        f"- [ ] **{item.nota.total}** · [{_texto_de_link(v.titulo)}]({v.link})"
        f" — {_texto_de_link(v.empresa)} · {_onde(v)}"
    )
    if item.nota.detalhes:
        linha += f"\n    - {'; '.join(item.nota.detalhes)}"
    return linha


def montar_nota(dia: date, ordenadas: Sequence[VagaComNota]) -> str:
    titulo = f"{dia.day} de {MESES[dia.month - 1]} de {dia.year}"
    linhas = [
        "---",
        f"data: {dia.isoformat()}",
        "tipo: vagas",
        "tags:",
        "  - vagas",
        "  - buscador-de-vagas",
        "---",
        "",
        f"# Vagas de {titulo}",
        "",
        f"Geradas pelo [[{NOTA_DO_PROJETO}|Buscador de Vagas]] · diário: [[Diario/{dia.isoformat()}]]",
        "",
        "Marque `[x]` nas vagas em que se candidatar.",
        "",
    ]
    if not ordenadas:
        linhas.append("Nenhuma vaga nova passou no filtro hoje.")
    else:
        n = len(ordenadas)
        linhas.append(f"## {n} vaga{'s' if n != 1 else ''} nova{'s' if n != 1 else ''}, da maior nota para a menor")
        linhas.append("")
        linhas += [linha_da_vaga(item) for item in ordenadas]
    return "\n".join(linhas) + "\n"


def caminho_da_nota(cofre: Path, dia: date) -> Path:
    return Path(cofre) / PASTA / f"{dia.isoformat()}.md"


def salvar_nota(cofre: Path | str, dia: date, ordenadas: Sequence[VagaComNota]) -> tuple[Path, int]:
    """Cria ou completa a nota do dia. Devolve o caminho e quantas vagas foram escritas."""
    cofre = Path(cofre)
    if not cofre.is_dir():
        raise FileNotFoundError(f"pasta do cofre não encontrada: {cofre}")
    caminho = caminho_da_nota(cofre, dia)
    caminho.parent.mkdir(exist_ok=True)

    if not caminho.exists():
        caminho.write_text(montar_nota(dia, ordenadas), encoding="utf-8", newline="\n")
        return caminho, len(ordenadas)

    existente = caminho.read_text(encoding="utf-8")
    novas = [item for item in ordenadas if f"]({item.vaga.link})" not in existente]
    if novas:
        acrescimo = "\n## Mais vagas do dia\n\n" + "\n".join(linha_da_vaga(i) for i in novas) + "\n"
        caminho.write_text(existente.rstrip("\n") + "\n" + acrescimo, encoding="utf-8", newline="\n")
    return caminho, len(novas)
