"""Formato único de vaga: toda fonte (GitHub, Gupy...) vira um `Vaga`."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StringConstraints,
    field_validator,
)

from buscador.normalizar import UFS, Modalidade, detectar_modalidade, extrair_cidade, normalizar_texto

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# Quando a fonte não diz a empresa (título sem "na Empresa", campo vazio).
EMPRESA_NAO_INFORMADA = "Não informada"


class Vaga(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    titulo: Texto
    empresa: Texto
    link: Texto
    fonte: Texto
    modalidade: Modalidade = "nao_informado"
    cidade: str | None = None  # normalizada: "itajai"
    uf: str | None = None  # sigla: "SC"
    local: str = ""  # texto original do anúncio, para exibir: "Itajaí - SC"
    descricao: str = ""
    publicada_em: AwareDatetime | None = None
    # Etiquetas da fonte como vieram ("Júnior", "CLT", "Python"): nível, contrato e
    # tecnologias para os filtros e a nota das Etapas 9 a 11.
    tags: tuple[str, ...] = ()

    @field_validator("link")
    @classmethod
    def _link_http(cls, valor: str) -> str:
        if not valor.startswith(("http://", "https://")):
            raise ValueError("o link precisa começar com http:// ou https://")
        return valor

    @field_validator("cidade")
    @classmethod
    def _cidade_normalizada(cls, valor: str | None) -> str | None:
        return normalizar_texto(valor) or None

    @field_validator("uf")
    @classmethod
    def _uf_valida(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        valor = valor.strip().upper()
        if valor not in UFS:
            raise ValueError(f"UF desconhecida: {valor!r}")
        return valor

    @field_validator("publicada_em")
    @classmethod
    def _em_utc(cls, valor: datetime | None) -> datetime | None:
        # Guarda sempre em UTC; o fuso de Brasília entra só na hora de exibir.
        return valor.astimezone(UTC) if valor else None

    @classmethod
    def de_anuncio(
        cls,
        *,
        titulo: str,
        empresa: str,
        link: str,
        fonte: str,
        local: str = "",
        descricao: str = "",
        publicada_em: datetime | None = None,
        modalidade: Modalidade | None = None,
        cidade: str | None = None,
        uf: str | None = None,
        tags: tuple[str, ...] | list[str] = (),
    ) -> "Vaga":
        """Monta a vaga a partir dos campos crus de um anúncio.

        Campos que a fonte já traz estruturados (modalidade, cidade, UF) têm prioridade;
        o que faltar é deduzido do texto: modalidade pelo título, local e descrição,
        nessa ordem, e cidade/UF pelo campo de local.
        """
        if modalidade is None or modalidade == "nao_informado":
            modalidade = detectar_modalidade(titulo, local, descricao)
        if cidade is None or uf is None:
            cidade_lida, uf_lida = extrair_cidade(local)
            cidade = cidade or cidade_lida
            uf = uf or uf_lida
        return cls(
            titulo=titulo,
            empresa=empresa,
            link=link,
            fonte=fonte,
            modalidade=modalidade,
            cidade=cidade,
            uf=uf,
            local=local.strip(),
            descricao=descricao.strip(),
            publicada_em=publicada_em,
            tags=tuple(t.strip() for t in tags if t and t.strip()),
        )
