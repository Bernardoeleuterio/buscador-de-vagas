"""Lógica do painel de pesquisa (sem tela): filtrar, pontuar, buscar ao vivo e mudar status.

A tela (`painel/app.py`, Streamlit) só chama estas funções; assim tudo o que decide quais
vagas aparecem é testado com pytest, igual ao resto do app.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from buscador.coletores.base import Coletor
from buscador.filtros import FiltroDeRegras, filtros_de_local, limpar
from buscador.historico import calcular_id_hash, salvar_novas
from buscador.main import ResultadoColeta, categorias_da_remotar, coletar
from buscador.modelos import Vaga
from buscador.nota import CalculadoraDeNota
from buscador.perfil import Perfil
from buscador.tabelas import STATUS, VagaDB

MODALIDADES = ("remoto", "hibrido", "presencial", "nao_informado")
NOMES_DAS_MODALIDADES = {
    "remoto": "🏠 remoto",
    "hibrido": "📍 híbrido",
    "presencial": "📍 presencial",
    "nao_informado": "⚠️ não informada",
}
NOMES_DOS_STATUS = {
    "nova": "🆕 nova",
    "vista": "👀 tenho interesse",
    "candidatada": "✅ me candidatei",
    "descartada": "❌ descartei",
}


@dataclass
class FiltrosDoPainel:
    texto: str = ""  # procura no título, na empresa e na descrição
    modalidades: set[str] = field(default_factory=lambda: set(MODALIDADES))
    filtro_local: str = "todas"  # um dos filtros_de_local(perfil): perfil, remoto, itajai...
    nota_minima: int = 0
    fontes: set[str] | None = None  # None = todas
    status: set[str] = field(default_factory=lambda: {"nova", "vista", "candidatada"})
    regras_do_perfil: bool = True  # palavras proibidas, nível, contrato, cargo
    dias: int = 7  # só para as vagas guardadas


@dataclass
class Linha:
    vaga: Vaga | VagaDB
    nota: int
    detalhes: str
    motivo: str | None = None  # por que o filtro do perfil eliminaria (quando ele está desligado)
    ja_guardada: bool = False

    @property
    def id(self) -> int | None:
        return getattr(self.vaga, "id", None)

    @property
    def status(self) -> str:
        return getattr(self.vaga, "status", "nova")

    @property
    def status_em(self) -> datetime | None:
        return getattr(self.vaga, "status_em", None)

    @property
    def fonte(self) -> str:
        return self.vaga.fonte.split(":", 1)[0]  # "github:backend-br/vagas" -> "github"

    @property
    def onde(self) -> str:
        v = self.vaga
        lugar = v.local or v.cidade or ""
        return NOMES_DAS_MODALIDADES.get(v.modalidade, v.modalidade) + (f" · {lugar}" if lugar else "")


def fonte_curta(fonte: str) -> str:
    return fonte.split(":", 1)[0]


def filtrar_e_pontuar(
    vagas: Sequence[Vaga | VagaDB], perfil: Perfil, filtros: FiltrosDoPainel
) -> list[Linha]:
    """Aplica os filtros escolhidos na tela e devolve as linhas da maior nota para a menor."""
    regras = FiltroDeRegras(perfil)
    filtro_local = filtros_de_local(perfil).get(filtros.filtro_local) or filtros_de_local(perfil)["todas"]
    calculadora = CalculadoraDeNota(perfil)
    texto = limpar(filtros.texto)

    linhas: list[Linha] = []
    for vaga in vagas:
        if vaga.modalidade not in filtros.modalidades:
            continue
        if filtros.fontes is not None and fonte_curta(vaga.fonte) not in filtros.fontes:
            continue
        if texto and texto not in limpar(" ".join([vaga.titulo, vaga.empresa, vaga.descricao])):
            continue
        if filtro_local.motivo(vaga):
            continue
        eliminada = regras.motivo(vaga)
        if eliminada and filtros.regras_do_perfil:
            continue
        nota = calculadora.calcular(vaga)
        if nota.total < filtros.nota_minima:
            continue
        linhas.append(
            Linha(vaga, nota.total, "; ".join(nota.detalhes), motivo=eliminada.motivo if eliminada else None)
        )
    linhas.sort(key=lambda l: (l.nota, l.vaga.publicada_em or datetime.min.replace(tzinfo=UTC)), reverse=True)
    return linhas


# --- vagas guardadas ------------------------------------------------------------------


def vagas_guardadas(
    sessao: Session, perfil: Perfil, filtros: FiltrosDoPainel, agora: datetime | None = None
) -> list[Linha]:
    agora = agora or datetime.now(UTC)
    # Pela data de PUBLICAÇÃO (o que a pessoa espera de "vagas dos últimos 4 dias"); sem data
    # publicada, vale a data em que o buscador achou a vaga.
    consulta = select(VagaDB).where(
        func.coalesce(VagaDB.publicada_em, VagaDB.coletada_em) >= agora - timedelta(days=filtros.dias),
        VagaDB.status.in_(sorted(filtros.status)),
    )
    linhas = filtrar_e_pontuar(list(sessao.scalars(consulta)), perfil, filtros)
    for linha in linhas:
        linha.ja_guardada = True
    return linhas


def fontes_guardadas(sessao: Session) -> list[str]:
    return sorted({fonte_curta(f) for f in sessao.scalars(select(VagaDB.fonte).distinct())})


def mudar_status(sessao: Session, vaga_id: int, status: str) -> None:
    """O mesmo que os botões ✅ 👀 ❌ do Telegram fazem, a partir do painel."""
    if status not in STATUS:
        raise ValueError(f"status desconhecido: {status!r}")
    vaga = sessao.get(VagaDB, vaga_id)
    if vaga is None:
        raise ValueError(f"vaga {vaga_id} não existe")
    vaga.status = status
    vaga.status_em = datetime.now(UTC)
    sessao.commit()


def marcar(sessao: Session, linha: "Linha", status: str) -> VagaDB:
    """Muda o status de uma linha do painel. Vaga do "Buscar agora" que ainda não está no banco
    é guardada antes: marcar "me candidatei" nela não pode se perder."""
    if status not in STATUS:
        raise ValueError(f"status desconhecido: {status!r}")
    if linha.id is None:
        id_hash = calcular_id_hash(linha.vaga)
        salvar_novas(sessao, [linha.vaga])
        guardada = sessao.scalar(select(VagaDB).where(VagaDB.id_hash == id_hash))
        if guardada is None:  # parecida demais com outra já guardada: marca aquela
            raise ValueError("essa vaga é quase igual a outra já guardada; marque a outra")
        linha.vaga, linha.ja_guardada = guardada, True
    mudar_status(sessao, linha.id, status)
    return linha.vaga


def minhas_candidaturas(sessao: Session, perfil: Perfil) -> list[Linha]:
    """Todas as vagas marcadas "me candidatei", de qualquer data e local, da mais recente para a mais antiga."""
    filtros = FiltrosDoPainel(status={"candidatada"}, dias=3650, regras_do_perfil=False, filtro_local="todas")
    linhas = vagas_guardadas(sessao, perfil, filtros)
    nunca = datetime.min.replace(tzinfo=UTC)
    return sorted(linhas, key=lambda l: l.status_em or nunca, reverse=True)


# --- buscar agora ---------------------------------------------------------------------


def coletores_ao_vivo(perfil: Perfil, termos: Sequence[str], fontes: set[str], horas: int) -> list[Coletor]:
    """Os coletores do dia a dia, mas com os termos e a janela escolhidos na tela."""
    from buscador.coletores.github import ColetorGitHub
    from buscador.coletores.gupy import ColetorGupy
    from buscador.coletores.empresas import ColetorGreenhouse, ColetorInhire, ColetorLever
    from buscador.coletores.remotar import ColetorRemotar
    from buscador.coletores.solides import ColetorSolides
    from buscador.coletores.trabalhabrasil import ColetorTrabalhaBrasil

    termos = [t.strip() for t in termos if t.strip()]
    coletores: list[Coletor] = []
    if "gupy" in fontes and termos:
        estados = [perfil.filtros.estado] if perfil.filtros.estado else []
        coletores.append(ColetorGupy(termos=termos, estados=estados, horas=horas))
    if "remotar" in fontes:
        categorias = categorias_da_remotar(perfil) or [13]
        coletores.append(ColetorRemotar(categorias=categorias, horas=horas))
    if "github" in fontes:
        coletores.append(ColetorGitHub(horas=horas))
    if "solides" in fontes and termos:
        coletores.append(ColetorSolides(termos=termos, horas=horas))
    if "inhire" in fontes:
        coletores.append(ColetorInhire(horas=horas))
    if "greenhouse" in fontes:
        coletores.append(ColetorGreenhouse(horas=horas))
    if "lever" in fontes:
        coletores.append(ColetorLever(horas=horas))
    if "trabalhabrasil" in fontes and perfil.filtros.todas_cidades:
        # Vaga local é rara: a janela mínima aqui é de 45 dias (o padrão do coletor).
        coletores.append(ColetorTrabalhaBrasil(cidades=perfil.filtros.todas_cidades, horas=max(horas, 24 * 45)))
    return coletores


def buscar_agora(
    perfil: Perfil,
    termos: Sequence[str],
    fontes: set[str],
    horas: int,
    filtros: FiltrosDoPainel,
    sessao: Session | None = None,
    montar: Callable[..., list[Coletor]] = coletores_ao_vivo,
) -> tuple[list[Linha], ResultadoColeta]:
    """Consulta as fontes agora. Nada é gravado no banco: a mensagem diária não muda.

    O termo também filtra o resultado (a Remotar e o GitHub não buscam por termo), e as
    vagas que o banco já tem aparecem marcadas.
    """
    resultado = coletar(montar(perfil, termos, fontes, horas))
    procurados = [limpar(t) for t in termos if limpar(t)]
    # Mesma vaga em duas fontes: fica a primeira, como na gravação (Etapa 8).
    unicas: dict[str, Vaga] = {}
    for vaga in resultado.vagas:
        if procurados and not any(p in limpar(f"{vaga.titulo} {vaga.descricao}") for p in procurados):
            continue  # a Remotar e o GitHub trazem tudo da categoria: o termo filtra aqui
        unicas.setdefault(calcular_id_hash(vaga), vaga)
    linhas = filtrar_e_pontuar(list(unicas.values()), perfil, filtros)
    if sessao is not None and linhas:
        hashes = {calcular_id_hash(l.vaga): l for l in linhas}
        guardadas = sessao.scalars(select(VagaDB).where(VagaDB.id_hash.in_(list(hashes))))
        for vaga_db in guardadas:
            linha = hashes[vaga_db.id_hash]
            linha.ja_guardada = True
            linha.vaga = vaga_db  # assim o status e os botões valem para ela
    return linhas, resultado
