"""Tabelas de casos no formato em que os anúncios costumam vir.

Quando um anúncio real for lido errado, o caso entra aqui antes da correção.
"""

import pytest

from buscador.normalizar import detectar_modalidade, extrair_cidade, normalizar_texto


@pytest.mark.parametrize(
    "entrada, esperado",
    [
        ("Itajaí", "itajai"),
        ("ITAJAÍ", "itajai"),
        ("  Balneário   Camboriú ", "balneario camboriu"),
        ("São José", "sao jose"),
        ("Desenvolvedor(a) Júnior", "desenvolvedor(a) junior"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalizar_texto(entrada, esperado):
    assert normalizar_texto(entrada) == esperado


@pytest.mark.parametrize(
    "texto, esperado",
    [
        # Remoto
        ("Desenvolvedor Python Júnior (Remoto)", "remoto"),
        ("[REMOTO] Dev Back-end Jr", "remoto"),
        ("Front-end Developer - 100% Remote", "remoto"),
        ("Analista de Dados | Home Office", "remoto"),
        ("Vaga home-office para estágio", "remoto"),
        ("Modelo de trabalho: Remota", "remoto"),
        ("Teletrabalho", "remoto"),
        # Híbrido
        ("Desenvolvedor Full Stack - Híbrido", "hibrido"),
        ("Hybrid - Itajaí/SC", "hibrido"),
        ("Modelo híbrido (3x presencial)", "hibrido"),
        ("Presencial em Itajaí, com home office às sextas", "hibrido"),
        # Presencial
        ("Estágio em Desenvolvimento - Presencial", "presencial"),
        ("On-site em Itajaí", "presencial"),
        ("Atuação presencial no escritório de Navegantes", "presencial"),
        ("Vaga não é remota", "presencial"),
        ("Trabalho sem home office", "presencial"),
        # Não informado
        ("Desenvolvedor Back-end Júnior", "nao_informado"),
        ("Itajaí - SC", "nao_informado"),
        ("", "nao_informado"),
        (None, "nao_informado"),
        # Palavras parecidas que não são modalidade
        ("Reuniões remotas semanais com o time", "nao_informado"),
    ],
)
def test_detectar_modalidade(texto, esperado):
    assert detectar_modalidade(texto) == esperado


def test_titulo_tem_prioridade_sobre_descricao():
    titulo = "Dev Python Júnior (Remoto)"
    descricao = "Ocasionalmente encontros presenciais no escritório."
    assert detectar_modalidade(titulo, descricao) == "remoto"


def test_descricao_decide_quando_titulo_nao_diz_nada():
    assert detectar_modalidade("Dev Python Júnior", None, "Trabalho 100% remoto") == "remoto"


@pytest.mark.parametrize(
    "local, esperado",
    [
        # Formatos com sigla
        ("Itajaí - SC", ("itajai", "SC")),
        ("Itajai/SC", ("itajai", "SC")),
        ("ITAJAÍ, SC", ("itajai", "SC")),
        ("Itajaí (SC)", ("itajai", "SC")),
        ("Itajaí SC", ("itajai", "SC")),
        ("Itajaí - SC - Brasil", ("itajai", "SC")),
        ("Balneário Camboriú / SC", ("balneario camboriu", "SC")),
        ("Navegantes, Santa Catarina, SC", ("navegantes", "SC")),
        # Estado por extenso
        ("ITAJAÍ, Santa Catarina", ("itajai", "SC")),
        ("Itajaí, Santa Catarina, Brasil", ("itajai", "SC")),
        ("Santa Catarina", (None, "SC")),
        # Cidade com nome de estado
        ("São Paulo, SP", ("sao paulo", "SP")),
        ("São Paulo", ("sao paulo", "SP")),
        ("Rio de Janeiro - RJ", ("rio de janeiro", "RJ")),
        # Local misturado com modalidade
        ("Híbrido - Itajaí/SC", ("itajai", "SC")),
        ("Híbrido em Itajaí", ("itajai", None)),
        ("On-site - Brusque, SC", ("brusque", "SC")),
        ("Itajaí, SC (Home-office)", ("itajai", "SC")),
        # Sem cidade
        ("Remoto", (None, None)),
        ("100% Remoto", (None, None)),
        ("Brasil", (None, None)),
        ("Remote - Brazil", (None, None)),
        ("", (None, None)),
        (None, (None, None)),
        # Cidade sem UF
        ("Brusque", ("brusque", None)),
        # Casos reais dos repositórios de vagas do GitHub (Etapa 4)
        ("Belo Horizonte ou São Paulo, Brasil", ("belo horizonte", None)),
        ("Home Office - Tempo Determinado/5 meses", (None, None)),
        ("Híbrido / São Paulo, Brasil", ("sao paulo", "SP")),
        ("Híbrido em SP", (None, "SP")),
        ("Nova Lima, Brasil", ("nova lima", None)),
        ("Recife - Híbrido", ("recife", None)),
        ("Campinas, São Paulo", ("campinas", None)),
    ],
)
def test_extrair_cidade(local, esperado):
    assert extrair_cidade(local) == esperado
