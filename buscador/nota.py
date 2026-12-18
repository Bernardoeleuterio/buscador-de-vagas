"""Nota de aderência (0 a 100): o quanto a vaga combina com o perfil, explicada ponto a ponto.

Por regras, sem LLM. Três partes:
- Tecnologias (até 60): as do perfil que a vaga pede. No título ou nas etiquetas valem
  mais que só na descrição. Tecnologia principal fora do perfil (no título ou nas
  etiquetas, ex.: "Desenvolvedor Java") desconta.
- Nível (até 25): estágio/júnior/trainee dito na vaga vale tudo; nível não informado vale
  um pouco; descrição que fala em sênior/pleno sem falar em júnior desconta.
- Local (até 15): vaga na cidade principal do perfil vale mais; região e remoto, um pouco menos.

E sinais de vaga-fantasma (Etapa 24), que descontam: "banco de talentos"/"cadastro reserva"
(não há vaga aberta de verdade) e anúncio publicado há mais de 30 dias.

A nota é calculada na hora, não guardada: mudar o perfil reordena tudo, inclusive vagas antigas.
"""

import html
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, Sequence

from buscador.filtros import NIVEIS_DAS_ETIQUETAS, contem_termo, limpar
from buscador.perfil import Perfil

MAX_TECNOLOGIAS = 60
PONTOS_TEC_TITULO = 20  # no título ou nas etiquetas
PONTOS_TEC_DESCRICAO = 10  # só na descrição
DESCONTO_TEC_FORA = 15
MAX_DESCONTO_TEC_FORA = 30

PONTOS_NIVEL_CERTO = 25
PONTOS_NIVEL_NAO_INFORMADO = 10
DESCONTO_NIVEL_NA_DESCRICAO = 15

PONTOS_CIDADE_PRINCIPAL = 15
PONTOS_REGIAO = 12
PONTOS_REMOTO = 12
PONTOS_LOCAL_NAO_INFORMADO = 5

DESCONTO_BANCO_DE_TALENTOS = 20
DESCONTO_ANUNCIO_ANTIGO = 10
DIAS_ANUNCIO_ANTIGO = 30
_BANCO_DE_TALENTOS = [
    "banco de talentos", "cadastro reserva", "talent pool", "banco de curriculos",
    "oportunidades futuras", "vagas futuras", "talentos para futuras",
]

# Outros nomes pelos quais as tecnologias aparecem nos anúncios.
SINONIMOS = {
    "node js": ["nodejs", "node"],
    "next js": ["nextjs"],
    "react": ["reactjs", "react js"],
    "postgresql": ["postgres", "postgre"],
    "javascript": ["java script"],
    "python": ["django", "flask"],
}

# Tecnologias que, como foco principal da vaga, indicam que ela não é para o perfil.
# Só contam no título e nas etiquetas: na descrição aparecem como "desejável".
TECNOLOGIAS_CONHECIDAS = [
    "java", "kotlin", "csharp", "dotnet", "php", "ruby", "rails", "golang", "go",
    "angular", "vue", "salesforce", "delphi", "cobol", "scala", "elixir", "swift",
    "flutter", "dart", "abap", "sap", "cplusplus", "react native", "laravel", "spring",
]

_NIVEIS_ACIMA = ["senior", "pleno", "sr", "especialista"]
_NIVEIS_DE_ENTRADA = ["junior", "jr", "estagio", "estagiario", "estagiaria", "trainee"]
_NOMES_DOS_NIVEIS = {"estagio": "estágio", "junior": "júnior", "trainee": "trainee"}


def texto_tecnico(texto: str | None) -> str:
    """Como `limpar`, mas preservando nomes que a pontuação destruiria: C#, C++, .NET."""
    texto = html.unescape(texto or "").lower()
    texto = texto.replace("c#", " csharp ").replace("c++", " cplusplus ")
    texto = re.sub(r"(asp)?\.net\b", " dotnet ", texto)
    return limpar(texto)


class VagaPontuavel(Protocol):
    titulo: str
    descricao: str
    tags: Sequence[str]
    modalidade: str
    cidade: str | None


@dataclass
class Nota:
    total: int
    detalhes: list[str] = field(default_factory=list)  # "+40 tecnologias no título: Python, React"

    def __str__(self) -> str:
        return f"{self.total} ({'; '.join(self.detalhes)})"


@dataclass
class VagaComNota:
    vaga: VagaPontuavel
    nota: Nota


def _contem(texto: str, tecnologia: str) -> bool:
    termo = texto_tecnico(tecnologia)
    nomes = [termo, *SINONIMOS.get(termo, [])]
    return any(contem_termo(texto, n) for n in nomes)


class CalculadoraDeNota:
    def __init__(self, perfil: Perfil, agora: datetime | None = None):
        self.tecnologias = perfil.tecnologias
        self.niveis = set(perfil.niveis)
        meus = {texto_tecnico(t) for t in perfil.tecnologias}
        meus |= {s for t in meus for s in SINONIMOS.get(t, [])}
        self.fora_do_perfil = [t for t in TECNOLOGIAS_CONHECIDAS if t not in meus]
        f = perfil.filtros
        self.cidade_principal = {limpar(c) for c in f.cidades[:1]}
        self.regiao = {limpar(c) for c in f.todas_cidades} - self.cidade_principal
        self._agora = agora

    def _fantasma(self, vaga: VagaPontuavel) -> tuple[int, list[str]]:
        pontos, detalhes = 0, []
        texto = limpar(f"{vaga.titulo} {vaga.descricao}")
        achado = next((t for t in _BANCO_DE_TALENTOS if contem_termo(texto, t)), None)
        if achado:
            pontos -= DESCONTO_BANCO_DE_TALENTOS
            detalhes.append(f"-{DESCONTO_BANCO_DE_TALENTOS} parece banco de talentos (\"{achado}\")")
        publicada = getattr(vaga, "publicada_em", None)
        if publicada is not None:
            if publicada.tzinfo is None:
                publicada = publicada.replace(tzinfo=UTC)
            dias = ((self._agora or datetime.now(UTC)) - publicada).days
            if dias > DIAS_ANUNCIO_ANTIGO:
                pontos -= DESCONTO_ANUNCIO_ANTIGO
                detalhes.append(f"-{DESCONTO_ANUNCIO_ANTIGO} anúncio antigo ({dias} dias)")
        return pontos, detalhes

    def _tecnologias(self, destaque: str, descricao: str) -> tuple[int, list[str]]:
        no_destaque = [t for t in self.tecnologias if _contem(destaque, t)]
        so_descricao = [t for t in self.tecnologias if t not in no_destaque and _contem(descricao, t)]
        pontos = min(
            MAX_TECNOLOGIAS,
            PONTOS_TEC_TITULO * len(no_destaque) + PONTOS_TEC_DESCRICAO * len(so_descricao),
        )
        detalhes = []
        if no_destaque:
            detalhes.append(f"tecnologias no título/etiquetas: {', '.join(no_destaque)}")
        if so_descricao:
            detalhes.append(f"tecnologias na descrição: {', '.join(so_descricao)}")
        if pontos:
            detalhes = [f"+{pontos} " + "; ".join(detalhes)]

        fora = [t for t in self.fora_do_perfil if contem_termo(destaque, t)]
        # "rails" e "ruby" na mesma vaga são a mesma coisa: desconta uma vez por vaga até o limite.
        desconto = min(MAX_DESCONTO_TEC_FORA, DESCONTO_TEC_FORA * len(fora))
        if desconto:
            detalhes.append(f"-{desconto} tecnologia fora do perfil: {', '.join(fora)}")
        return pontos - desconto, detalhes

    def _nivel(self, destaque: str, tags: Sequence[str], descricao: str) -> tuple[int, list[str]]:
        niveis = {NIVEIS_DAS_ETIQUETAS[n] for n in map(limpar, tags) if n in NIVEIS_DAS_ETIQUETAS}
        niveis |= {
            NIVEIS_DAS_ETIQUETAS[p] for p in _NIVEIS_DE_ENTRADA if contem_termo(destaque, p)
        }
        certos = sorted(niveis & self.niveis)
        if certos:
            nomes = ", ".join(_NOMES_DOS_NIVEIS.get(n, n) for n in certos)
            return PONTOS_NIVEL_CERTO, [f"+{PONTOS_NIVEL_CERTO} nível: {nomes}"]
        acima = [p for p in _NIVEIS_ACIMA if contem_termo(descricao, p)]
        entrada = any(contem_termo(descricao, p) for p in _NIVEIS_DE_ENTRADA)
        if acima and not entrada:
            return -DESCONTO_NIVEL_NA_DESCRICAO, [
                f"-{DESCONTO_NIVEL_NA_DESCRICAO} descrição fala em {acima[0]} e não em júnior"
            ]
        return PONTOS_NIVEL_NAO_INFORMADO, [f"+{PONTOS_NIVEL_NAO_INFORMADO} nível não informado"]

    def _local(self, vaga: VagaPontuavel) -> tuple[int, list[str]]:
        cidade = limpar(vaga.cidade)
        if vaga.modalidade in ("hibrido", "presencial") and cidade in self.cidade_principal:
            return PONTOS_CIDADE_PRINCIPAL, [f"+{PONTOS_CIDADE_PRINCIPAL} {vaga.modalidade} em {vaga.cidade}"]
        if cidade and cidade in self.regiao:
            return PONTOS_REGIAO, [f"+{PONTOS_REGIAO} na região ({vaga.cidade})"]
        if vaga.modalidade == "remoto":
            return PONTOS_REMOTO, [f"+{PONTOS_REMOTO} remoto"]
        if vaga.modalidade == "nao_informado":
            return PONTOS_LOCAL_NAO_INFORMADO, [f"+{PONTOS_LOCAL_NAO_INFORMADO} modalidade não informada"]
        return 0, []

    def calcular(self, vaga: VagaPontuavel) -> Nota:
        destaque = texto_tecnico(" ".join([vaga.titulo, *vaga.tags]))
        descricao = texto_tecnico(vaga.descricao)
        total, detalhes = 0, []
        for pontos, textos in (
            self._tecnologias(destaque, descricao),
            self._nivel(destaque, vaga.tags, descricao),
            self._local(vaga),
            self._fantasma(vaga),
        ):
            total += pontos
            detalhes += textos
        return Nota(total=max(0, min(100, total)), detalhes=detalhes)

    def ordenar(self, vagas: Sequence[VagaPontuavel]) -> list[VagaComNota]:
        """Da maior nota para a menor; no empate, a ordem que veio (mais recente primeiro)."""
        com_nota = [VagaComNota(v, self.calcular(v)) for v in vagas]
        return sorted(com_nota, key=lambda c: c.nota.total, reverse=True)
