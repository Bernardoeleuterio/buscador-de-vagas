"""Contrato que toda fonte de vagas segue."""

from abc import ABC, abstractmethod

from buscador.modelos import Vaga

USER_AGENT = "buscador-de-vagas (+https://github.com/Bernardoeleuterio/buscador-de-vagas)"
# Janela de 7 dias, não 48h: se o app falhar um dia, a vaga não se perde.
# A repetição entre execuções é barrada na Etapa 8.
HORAS_PADRAO = 24 * 7


class ColetaFalhou(Exception):
    """A fonte inteira não respondeu (rede fora, limite de requisições, site mudou)."""


class Coletor(ABC):
    """Uma fonte de vagas.

    Cada fonte nova é só uma subclasse com `nome` e `buscar()`. Se uma fonte quebrar,
    ela lança `ColetaFalhou` e as outras continuam (Etapa 6).
    """

    nome: str

    @abstractmethod
    def buscar(self) -> list[Vaga]:
        """Vagas publicadas recentemente, já no formato único `Vaga`."""
