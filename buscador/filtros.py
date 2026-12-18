"""Filtro por regras: elimina o que obviamente não serve, sempre dizendo o motivo.

Barato e previsível (sem LLM). As regras, na ordem em que são aplicadas:
1. empresa na lista de ignoradas;
2. palavra proibida no título (por palavra inteira);
3. nível das etiquetas fora do perfil (ex.: "Pleno", "Especialista");
4. tipo de contrato das etiquetas fora do perfil (ex.: "Autônomo", "Banco de talentos");
5. título que não é de nenhum cargo do perfil.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Protocol, Sequence

from buscador.normalizar import normalizar_texto
from buscador.perfil import Perfil


class VagaFiltravel(Protocol):
    """Serve tanto o `Vaga` da coleta quanto o `VagaDB` do banco."""

    titulo: str
    empresa: str
    tags: Sequence[str]


def limpar(texto: str | None) -> str:
    """Minúsculo, sem acento, pontuação vira espaço: "Sr. (Back-end)" -> "sr back end".

    "PL/SQL" é juntado antes ("plsql"): sem isso, a palavra proibida "pl" (pleno)
    eliminaria toda vaga de banco de dados Oracle.
    """
    texto = re.sub(r"\bpl\s*/\s*sql\b", "plsql", normalizar_texto(texto))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", texto).split())


def contem_termo(texto_limpo: str, termo: str) -> bool:
    """Termo inteiro dentro do texto já limpo: "sr" casa com "dev sr", não com "srv"."""
    termo = limpar(termo)
    return bool(termo) and re.search(rf"\b{re.escape(termo)}\b", texto_limpo) is not None


# --- nível e contrato, a partir das etiquetas das fontes ---------------------------

NIVEIS_DAS_ETIQUETAS = {
    "estagio": "estagio", "estagiario": "estagio", "estagiaria": "estagio",
    "junior": "junior", "jr": "junior",
    "trainee": "trainee",
    "pleno": "pleno",
    "senior": "senior", "especialista": "senior",
}
_CONTRATOS_DAS_ETIQUETAS = {
    "clt": "clt", "pj": "pj", "estagio": "estagio", "freelance": "freelance",
    "autonomo": "autonomo", "temporario": "temporario", "jovem aprendiz": "aprendiz",
    "associado": "associado", "banco de talentos": "banco de talentos",
}


def _das_etiquetas(tags: Sequence[str], tabela: dict[str, str]) -> set[str]:
    return {tabela[n] for n in map(limpar, tags) if n in tabela}


# --- cargos ------------------------------------------------------------------------

# Cada família reconhece os títulos de um tipo de cargo, escritos de vários jeitos.
# Um cargo do perfil ativa a família cujo gatilho aparece nele.
_DEV = [
    r"desenvolvedor[a]?", r"desenvolvedores", r"developer", r"dev",
    r"programador[a]?", r"engenheir[oa] de software", r"software engineer",
    r"(back|front) ?end", r"full ?stack", r"fullcycle", r"full cycle",
    r"(backend|frontend|fullstack|software|ai|ia|product|platform) engineer",
    r"engenheir[oa] (backend|frontend|full ?stack|de ia)",
    # Estágio de tecnologia escrito sem "desenvolvedor": "Estágio em Engenharia de IA".
    r"estagi\w* (em|de) (desenvolvimento|programacao|software|sistemas|ti|tecnologia"
    r"|engenharia de (software|ia|dados)|ia|dados|python|web)",
]
_DADOS = [
    r"analista de dados", r"data analyst", r"cientista de dados", r"data scientist",
    r"engenheir[oa] de dados", r"data engineer", r"analista de bi", r"business intelligence",
    r"analytics",
]
FAMILIAS: dict[str, tuple[list[str], list[str]]] = {
    # nome: (gatilhos no cargo do perfil, padrões no título da vaga)
    "desenvolvimento": (["desenvolvedor", "desenvolvedora", "programador", "developer", "engenheiro de software"], _DEV),
    "dados": (["dados", "data", "bi"], _DADOS),
}
# Títulos que casam com uma família mas são de outra área.
_FALSOS_POSITIVOS = [
    r"programador[a]? de (producao|cnc|maquina|maquinas|torno|pcp)",
    r"desenvolvedor[a]? de (negocios|produto[s]? (de moda|textil|cosmetico)|mercado)",
    r"dev(elopment)? (de )?(negocios|business)", r"business developer",
    r"desenvolvimento (humano|organizacional|de pessoas|de negocios)",
]


def familias_do_cargo(cargo: str) -> list[str]:
    """Famílias que um cargo do perfil ativa: "Desenvolvedor back-end" -> ["desenvolvimento"]."""
    return [
        nome for nome, (gatilhos, _) in FAMILIAS.items()
        if any(contem_termo(limpar(cargo), g) for g in gatilhos)
    ]


def familias_do_perfil(cargos: Sequence[str]) -> set[str]:
    return {f for cargo in cargos for f in familias_do_cargo(cargo)}


def padroes_de_cargo(cargos: Sequence[str]) -> list[str]:
    """Padrões (regex sobre título limpo) que reconhecem os cargos do perfil."""
    padroes: list[str] = []
    for cargo in cargos:
        familias = familias_do_cargo(cargo)
        if not familias:
            # Cargo que nenhuma família conhece: vale a frase do perfil, por palavra inteira.
            padroes.append(re.escape(limpar(cargo)))
        for nome in familias:
            padroes.extend(p for p in FAMILIAS[nome][1] if p not in padroes)
    return padroes


def eh_do_cargo(titulo: str, padroes: Sequence[str]) -> bool:
    texto = limpar(titulo)
    if any(re.search(rf"\b{p}\b", texto) for p in _FALSOS_POSITIVOS):
        return False
    return any(re.search(rf"\b{p}\b", texto) for p in padroes)


# --- o filtro ----------------------------------------------------------------------


@dataclass
class Eliminada:
    vaga: VagaFiltravel
    regra: str  # "empresa", "palavra", "nivel", "contrato", "cargo"
    motivo: str  # para gente ler: "palavra proibida: sênior"


@dataclass
class ResultadoFiltro:
    aprovadas: list[VagaFiltravel] = field(default_factory=list)
    eliminadas: list[Eliminada] = field(default_factory=list)

    def por_regra(self) -> Counter[str]:
        return Counter(e.regra for e in self.eliminadas)


class FiltroDeRegras:
    def __init__(self, perfil: Perfil):
        self.perfil = perfil
        self.niveis = set(perfil.niveis)
        self.contratos = set(perfil.contratos)
        self.padroes = padroes_de_cargo(perfil.cargos)

    def motivo(self, vaga: VagaFiltravel) -> Eliminada | None:
        """Por que a vaga sai (a primeira regra que falhar), ou None se ela passa."""
        empresa = limpar(vaga.empresa)
        for ignorada in self.perfil.empresas_ignoradas:
            if contem_termo(empresa, ignorada):
                return Eliminada(vaga, "empresa", f"empresa ignorada: {ignorada}")

        titulo = limpar(vaga.titulo)
        for palavra in self.perfil.palavras_proibidas:
            if contem_termo(titulo, palavra):
                return Eliminada(vaga, "palavra", f"palavra proibida: {palavra}")

        # Etiqueta de nível só elimina se NENHUM nível dela está no perfil:
        # "Júnior, Pleno" passa para quem aceita júnior; "Pleno, Sênior" não.
        niveis = _das_etiquetas(vaga.tags, NIVEIS_DAS_ETIQUETAS)
        if niveis and not niveis & self.niveis:
            return Eliminada(vaga, "nivel", f"nível fora do perfil: {', '.join(sorted(niveis))}")

        contratos = _das_etiquetas(vaga.tags, _CONTRATOS_DAS_ETIQUETAS)
        if contratos and not contratos & self.contratos:
            return Eliminada(vaga, "contrato", f"contrato fora do perfil: {', '.join(sorted(contratos))}")

        if not eh_do_cargo(vaga.titulo, self.padroes):
            return Eliminada(vaga, "cargo", "cargo fora do perfil")
        return None

    def aplicar(self, vagas: Sequence[VagaFiltravel]) -> ResultadoFiltro:
        resultado = ResultadoFiltro()
        for vaga in vagas:
            eliminada = self.motivo(vaga)
            if eliminada:
                resultado.eliminadas.append(eliminada)
            else:
                resultado.aprovadas.append(vaga)
        return resultado


# --- filtro de local (modalidade e cidade) -----------------------------------------


class VagaComLocal(VagaFiltravel, Protocol):
    modalidade: str
    cidade: str | None
    local: str  # texto original do anúncio, para mostrar no motivo


_LOCAIS = frozenset({"hibrido", "presencial"})


def slug_de(texto: str) -> str:
    return "-".join(limpar(texto).split())


@dataclass(frozen=True)
class FiltroDeLocal:
    """Quais modalidades e cidades passam.

    - `remoto`: vagas remotas de qualquer lugar.
    - `locais` + `cidades`: vagas híbridas/presenciais, só nessas cidades.
    - Vaga sem modalidade informada não some: passa com aviso se estiver numa das
      cidades, ou se não disser a cidade e o filtro aceitar remoto (pode ser remota).
    """

    nome: str
    remoto: bool = False
    locais: frozenset[str] = frozenset()
    cidades: frozenset[str] = frozenset()  # normalizadas: "balneario camboriu"
    todas: bool = False

    def motivo(self, vaga: VagaComLocal) -> Eliminada | None:
        if self.todas:
            return None
        cidade = limpar(vaga.cidade) or None
        onde = vaga.local or vaga.cidade or "cidade não informada"

        if vaga.modalidade == "remoto":
            if self.remoto:
                return None
            return Eliminada(vaga, "local", f"remota, e o filtro '{self.nome}' não aceita remoto")

        if vaga.modalidade in _LOCAIS:
            if vaga.modalidade in self.locais and cidade in self.cidades:
                return None
            return Eliminada(vaga, "local", f"{vaga.modalidade} em {onde}, fora do filtro '{self.nome}'")

        # nao_informado
        if cidade is not None and cidade in self.cidades:
            return None
        if cidade is None and self.remoto:
            return None
        return Eliminada(vaga, "local", f"modalidade não informada em {onde}, fora do filtro '{self.nome}'")

    def aplicar(self, vagas: Sequence[VagaComLocal]) -> ResultadoFiltro:
        resultado = ResultadoFiltro()
        for vaga in vagas:
            eliminada = self.motivo(vaga)
            if eliminada:
                resultado.eliminadas.append(eliminada)
            else:
                resultado.aprovadas.append(vaga)
        return resultado


def filtros_de_local(perfil: Perfil) -> dict[str, FiltroDeLocal]:
    """Os filtros com nome, montados a partir das cidades do perfil.

    Com "Itajaí" como primeira cidade: perfil, remoto, itajai, itajai-regiao,
    remoto+itajai, remoto+itajai-regiao e todas.
    """
    f = perfil.filtros
    cidades = frozenset(limpar(c) for c in f.cidades)
    com_regiao = cidades | frozenset(limpar(c) for c in f.regiao)
    filtros = {
        # O padrão da mensagem diária: exatamente o que está no perfil.yaml.
        "perfil": FiltroDeLocal(
            "perfil",
            remoto="remoto" in f.modalidade,
            locais=frozenset(f.modalidade) & _LOCAIS,
            cidades=frozenset(limpar(c) for c in f.todas_cidades),
        ),
        "remoto": FiltroDeLocal("remoto", remoto=True),
        "todas": FiltroDeLocal("todas", todas=True),
    }
    if f.cidades:
        cidade = slug_de(f.cidades[0])
        variantes = {cidade: cidades}
        if f.regiao:
            variantes[f"{cidade}-regiao"] = com_regiao
        for nome, conjunto in variantes.items():
            filtros[nome] = FiltroDeLocal(nome, locais=_LOCAIS, cidades=conjunto)
            filtros[f"remoto+{nome}"] = FiltroDeLocal(
                f"remoto+{nome}", remoto=True, locais=_LOCAIS, cidades=conjunto
            )
    return filtros


def juntar(*resultados: ResultadoFiltro) -> ResultadoFiltro:
    """Filtros em sequência: as aprovadas são as do último; as eliminadas, de todos."""
    return ResultadoFiltro(
        aprovadas=resultados[-1].aprovadas,
        eliminadas=[e for r in resultados for e in r.eliminadas],
    )
