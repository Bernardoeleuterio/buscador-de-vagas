"""Etapa 24: vagas quase iguais, sinais de vaga-fantasma e alerta de nota alta."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from buscador import main as modulo_main
from buscador.historico import _Assinatura, quase_iguais, salvar_novas
from buscador.main import main
from buscador.modelos import EMPRESA_NAO_INFORMADA, Vaga
from buscador.nota import CalculadoraDeNota
from buscador.perfil import Perfil
from buscador.tabelas import VagaDB
from buscador.telegram import montar_mensagens
from tests.test_main import ColetorFalso, banco, fontes_falsas, perfil_de_teste, telegram_falso  # noqa: F401

AGORA = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)


def _a(titulo, empresa="Semantix", cidade=None) -> _Assinatura:
    return _Assinatura.de(empresa, titulo, cidade)


# --- quase iguais ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "titulo_a, titulo_b",
    [
        ("Desenvolvedor(a) Front-end React", "Desenvolvedora Front-End React"),
        ("Analista de Sistemas", "Analista de Sistemas."),
        ("Desenvolvedor Back-end Python", "Desenvolvedor(a) Back-end Python"),
        ("Engenheiro de Software", "Engenheira de Software"),
        ("Desenvolvedor Back-end Python - Remoto", "Desenvolvedor Back-end Python"),
    ],
)
def test_titulos_escritos_de_outro_jeito_sao_quase_iguais(titulo_a, titulo_b):
    assert quase_iguais(_a(titulo_a), _a(titulo_b))


@pytest.mark.parametrize(
    "titulo_a, titulo_b",
    [
        ("Desenvolvedor Python Júnior", "Desenvolvedor Python Pleno"),  # nível diferente
        ("Desenvolvedor Front-end React", "Desenvolvedor Front-end Angular"),  # tecnologia diferente
        ("Desenvolvedor Back-end", "Desenvolvedor Front-end"),
        ("Analista de Dados I", "Analista de Dados II"),
        ("Desenvolvedor Python 1", "Desenvolvedor Python 2"),
        ("Desenvolvedor Python", "Gerente de Projetos"),
        # Casos reais de 18/12/2026: títulos longos parecidos que são vagas diferentes.
        ("Work From Home Senior Security Engineer", "Work From Home Senior Cloud Security Engineer"),
        ("Work From Home Senior Disaster Recovery Engineer", "Work From Home Senior Disaster Recovery Analyst"),
        ("Especialista SAP SD", "Especialista SAP MM"),
        ("Analista de Sistemas DWH", "Analista de Sistemas DWH (OGS)"),
    ],
)
def test_vagas_diferentes_nao_sao_juntadas(titulo_a, titulo_b):
    assert not quase_iguais(_a(titulo_a), _a(titulo_b))


def test_empresa_ou_cidade_diferente_nao_junta():
    assert not quase_iguais(_a("Desenvolvedora Front-End", "Semantix"), _a("Desenvolvedor(a) Front-end", "Outra"))
    assert not quase_iguais(_a("Desenvolvedor Front-end", cidade="Itajaí"), _a("Desenvolvedora Front-end", cidade="Blumenau"))
    # Uma fonte com cidade e outra sem: pode ser a mesma vaga.
    assert quase_iguais(_a("Desenvolvedor Front-end", cidade="Itajaí"), _a("Desenvolvedora Front-end"))


def test_empresa_nao_informada_nunca_junta():
    assert not quase_iguais(_a("Desenvolvedor Front-end", EMPRESA_NAO_INFORMADA), _a("Desenvolvedora Front-end", EMPRESA_NAO_INFORMADA))


def _vaga(titulo, link, empresa="Semantix", **campos) -> Vaga:
    return Vaga(titulo=titulo, empresa=empresa, link=link, fonte=campos.pop("fonte", "remotar"), **campos)


def test_salvar_junta_quase_iguais_da_mesma_coleta(sessao):
    gravacao = salvar_novas(sessao, [
        _vaga("Desenvolvedor(a) Front-end React", "https://a/1", fonte="inhire"),
        _vaga("Desenvolvedora Front-End React", "https://b/1"),
        _vaga("Desenvolvedor Front-end Angular", "https://b/2"),
    ], agora=AGORA)
    assert [v.link for v in gravacao.novas] == ["https://a/1", "https://b/2"]
    assert gravacao.quase_iguais == 1


def test_salvar_reconhece_republicacao_de_vaga_recente_do_banco(sessao):
    salvar_novas(sessao, [_vaga("Desenvolvedor(a) Front-end React", "https://a/1")], agora=AGORA)
    gravacao = salvar_novas(sessao, [_vaga("Desenvolvedora Front-End React", "https://a/2", empresa="SEMANTIX")], agora=AGORA)
    assert gravacao.novas == [] and gravacao.quase_iguais == 1
    assert sessao.scalar(select(func.count()).select_from(VagaDB)) == 1


def test_vaga_antiga_do_banco_nao_impede_a_nova(sessao):
    salvar_novas(sessao, [_vaga("Desenvolvedor(a) Front-end React", "https://a/1")])
    # Coletada há mais de 30 dias: fora da janela de comparação.
    sessao.query(VagaDB).update({VagaDB.coletada_em: AGORA - timedelta(days=45)})
    sessao.commit()
    gravacao = salvar_novas(sessao, [_vaga("Desenvolvedora Front-End React", "https://a/2")], agora=AGORA)
    assert len(gravacao.novas) == 1 and gravacao.quase_iguais == 0


# --- vaga-fantasma na nota -----------------------------------------------------------------

from tests.test_nota import PERFIL  # noqa: E402


def _nota(**campos):
    vaga = Vaga(titulo=campos.pop("titulo", "Desenvolvedor Python Júnior"), empresa="X", link="https://x/1",
                fonte="gupy", modalidade="remoto", **campos)
    return CalculadoraDeNota(PERFIL, agora=AGORA).calcular(vaga)


def test_vaga_normal_nao_tem_desconto_de_fantasma():
    nota = _nota(publicada_em=AGORA - timedelta(days=2))
    assert not any("banco de talentos" in d or "antigo" in d for d in nota.detalhes)


def test_banco_de_talentos_desconta():
    normal = _nota().total
    nota = _nota(descricao="Esta vaga é para o nosso Banco de Talentos.")
    assert nota.total == normal - 20
    assert any('parece banco de talentos ("banco de talentos")' in d for d in nota.detalhes)
    assert _nota(titulo="Cadastro Reserva - Desenvolvedor Python Júnior").total < normal


def test_anuncio_antigo_desconta():
    normal = _nota(publicada_em=AGORA - timedelta(days=5)).total
    nota = _nota(publicada_em=AGORA - timedelta(days=60))
    assert nota.total == normal - 10
    assert "-10 anúncio antigo (60 dias)" in nota.detalhes


def test_data_sem_fuso_e_tratada_como_utc():
    # O SQLite pode devolver data sem fuso; a nota trata como UTC em vez de quebrar.
    vaga = SimpleNamespace(titulo="Desenvolvedor Python", descricao="", tags=(), modalidade="remoto",
                           cidade=None, publicada_em=(AGORA - timedelta(days=40)).replace(tzinfo=None))
    nota = CalculadoraDeNota(PERFIL, agora=AGORA).calcular(vaga)
    assert any("anúncio antigo" in d for d in nota.detalhes)


# --- alerta de nota alta -------------------------------------------------------------------


def test_mensagem_de_alerta_sem_vagas_nao_manda_nada():
    assert montar_mensagens([], AGORA.date(), alerta=True) == []


def test_alerta_manda_so_as_novas_com_nota_alta(fontes_falsas, telegram_falso, monkeypatch, capsys):
    falso = telegram_falso()
    monkeypatch.setattr(modulo_main, "NOTA_DO_ALERTA", 0)
    fontes_falsas(ColetorFalso("gupy", 2))
    assert main(["--enviar", "--alerta", "--resumo"]) == 0
    assert len(falso.mensagens) == 1  # sem o resumo da semana, mesmo com --resumo
    assert falso.mensagens[0].startswith("⚡ <b>Vaga nova com nota alta")
    assert falso.mensagens[0].count("<a href") == 2
    # As mesmas vagas não são novas na próxima execução: nada é mandado.
    assert main(["--enviar", "--alerta"]) == 0
    assert len(falso.mensagens) == 1


def test_alerta_sem_vaga_acima_da_nota_fica_quieto_e_nao_tira_da_fila(fontes_falsas, telegram_falso, monkeypatch):
    falso = telegram_falso()
    monkeypatch.setattr(modulo_main, "NOTA_DO_ALERTA", 101)
    fontes_falsas(ColetorFalso("gupy", 2))
    assert main(["--enviar", "--alerta"]) == 0
    assert falso.mensagens == []
    # A mensagem das 8h ainda traz as duas.
    monkeypatch.setattr(modulo_main, "NOTA_DO_ALERTA", 70)
    main(["--enviar"])
    assert falso.mensagens[0].count("<a href") == 2
