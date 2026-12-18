"""Leitura e validação do perfil de busca (perfil.yaml)."""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from buscador.normalizar import ESTADOS, normalizar_texto

CAMINHO_PADRAO = Path(__file__).resolve().parent.parent / "perfil.yaml"

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Nivel = Literal["estagio", "junior", "trainee", "pleno", "senior"]
Contrato = Literal["clt", "estagio", "pj", "freelance"]
Modalidade = Literal["remoto", "hibrido", "presencial"]


class PerfilInvalido(Exception):
    """O perfil.yaml não existe, não é YAML válido ou tem valores errados."""


class _Modelo(BaseModel):
    # forbid: chave com erro de digitação (ex.: "cidade" em vez de "cidades")
    # vira erro, em vez de ser ignorada e o filtro rodar errado em silêncio.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Filtros(_Modelo):
    modalidade: list[Modalidade] = Field(min_length=1)
    cidades: list[Texto] = []
    incluir_regiao: bool = False
    regiao: list[Texto] = []
    # Estado das cidades, por extenso ("Santa Catarina"): é onde as fontes buscam
    # as vagas híbridas e presenciais (a Gupy filtra por estado, não por cidade).
    estado: Texto | None = None

    @field_validator("estado")
    @classmethod
    def _estado_conhecido(cls, valor: str | None) -> str | None:
        if valor is not None and normalizar_texto(valor) not in ESTADOS:
            raise ValueError(f"estado desconhecido: {valor!r} (escreva por extenso, ex.: Santa Catarina)")
        return valor

    @model_validator(mode="after")
    def _cidades_coerentes(self):
        aceita_local = {"hibrido", "presencial"} & set(self.modalidade)
        if aceita_local and not self.cidades:
            raise ValueError(
                "modalidade inclui hibrido/presencial, mas nenhuma cidade foi informada"
            )
        if aceita_local and not self.estado:
            raise ValueError(
                "modalidade inclui hibrido/presencial, mas o estado das cidades não foi informado"
            )
        if self.incluir_regiao and not self.regiao:
            raise ValueError("incluir_regiao é true, mas a lista regiao está vazia")
        return self

    @property
    def todas_cidades(self) -> list[str]:
        """Cidades aceitas para vagas híbridas/presenciais (com a região, se ligada)."""
        return self.cidades + (self.regiao if self.incluir_regiao else [])


class Perfil(_Modelo):
    cargos: list[Texto] = Field(min_length=1)
    niveis: list[Nivel] = Field(min_length=1)
    tecnologias: list[Texto] = Field(min_length=1)
    contratos: list[Contrato] = Field(min_length=1)
    salario_minimo: PositiveInt | None = None
    palavras_proibidas: list[Texto] = []
    empresas_ignoradas: list[Texto] = []
    filtros: Filtros


def _formatar_erros(erro: ValidationError) -> str:
    linhas = []
    for e in erro.errors():
        campo = ".".join(str(parte) for parte in e["loc"]) or "(raiz)"
        linha = f"  - {campo}: {e['msg']}"
        if e["type"] not in ("missing", "value_error"):
            linha += f" (recebido: {e['input']!r})"
        linhas.append(linha)
    return "\n".join(linhas)


def carregar_perfil(caminho: str | Path = CAMINHO_PADRAO) -> Perfil:
    """Lê o perfil.yaml e devolve um Perfil validado, ou lança PerfilInvalido."""
    caminho = Path(caminho)
    try:
        dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PerfilInvalido(f"arquivo de perfil não encontrado: {caminho}") from None
    except yaml.YAMLError as erro:
        raise PerfilInvalido(f"{caminho} não é um YAML válido:\n{erro}") from None

    if not isinstance(dados, dict):
        raise PerfilInvalido(f"{caminho} está vazio ou não tem chaves do perfil")

    try:
        return Perfil.model_validate(dados)
    except ValidationError as erro:
        raise PerfilInvalido(
            f"{caminho} tem {erro.error_count()} erro(s):\n{_formatar_erros(erro)}"
        ) from None


def _resumo(perfil: Perfil) -> str:
    f = perfil.filtros
    salario = f"R$ {perfil.salario_minimo}" if perfil.salario_minimo else "sem mínimo"
    return "\n".join(
        [
            "Perfil carregado:",
            f"  Cargos:       {', '.join(perfil.cargos)}",
            f"  Níveis:       {', '.join(perfil.niveis)}",
            f"  Tecnologias:  {', '.join(perfil.tecnologias)}",
            f"  Contratos:    {', '.join(perfil.contratos)}",
            f"  Salário:      {salario}",
            f"  Modalidade:   {', '.join(f.modalidade)}",
            f"  Cidades:      {', '.join(f.todas_cidades) or '-'}",
            f"  Proibidas:    {len(perfil.palavras_proibidas)} palavra(s)",
        ]
    )


if __name__ == "__main__":
    import sys

    try:
        print(_resumo(carregar_perfil()))
    except PerfilInvalido as erro:
        print(f"Erro no perfil: {erro}", file=sys.stderr)
        sys.exit(1)
