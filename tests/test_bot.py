from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from buscador.bot import (
    comandos,
    itens_do_menu,
    montar_respostas,
    salvar_respostas,
    texto_de_ajuda,
    vagas_recentes,
)
from buscador.historico import registrar_envio, salvar_novas
from buscador.modelos import Vaga
from buscador.perfil import Perfil
from buscador.tabelas import RespostaBot

PERFIL = Perfil.model_validate(
    {
        "cargos": ["Desenvolvedor back-end"],
        "niveis": ["junior"],
        "tecnologias": ["Python"],
        "contratos": ["clt"],
        "palavras_proibidas": ["sênior"],
        "filtros": {
            "modalidade": ["remoto", "presencial"],
            "cidades": ["Itajaí"],
            "incluir_regiao": True,
            "regiao": ["Navegantes"],
            "estado": "Santa Catarina",
        },
    }
)
AGORA = datetime.now(UTC)


def _vaga(titulo: str, modalidade: str = "remoto", cidade: str | None = None, n: int = 1) -> Vaga:
    return Vaga(titulo=titulo, empresa=f"Empresa {n}", link=f"https://x.com/{n}", fonte="teste", modalidade=modalidade, cidade=cidade)


# --- comandos ---------------------------------------------------------------------


def test_comandos_seguem_a_primeira_cidade_do_perfil():
    assert [(c.nome, c.filtro) for c in comandos(PERFIL)] == [
        ("/vagas", "perfil"),
        ("/remoto", "remoto"),
        ("/itajai", "itajai"),
        ("/regiao", "itajai-regiao"),
        ("/todas", "todas"),
    ]


def test_cidade_com_espaco_vira_comando_com_sublinhado():
    """O Telegram só aceita letras, números e "_" no nome do comando."""
    perfil = PERFIL.model_copy(
        update={"filtros": PERFIL.filtros.model_copy(update={"cidades": ["Balneário Camboriú"], "regiao": []})}
    )
    nomes = [c.nome for c in comandos(perfil)]
    assert "/balneario_camboriu" in nomes and "/regiao" not in nomes


def test_perfil_so_remoto_nao_tem_comando_de_cidade():
    perfil = PERFIL.model_copy(update={"filtros": PERFIL.filtros.model_validate({"modalidade": ["remoto"]})})
    assert [c.nome for c in comandos(perfil)] == ["/vagas", "/remoto", "/todas"]


def test_ajuda_lista_todos_os_comandos():
    ajuda = texto_de_ajuda(itens_do_menu(PERFIL))
    for nome in ("/vagas", "/remoto", "/itajai", "/regiao", "/todas", "/semana"):
        assert nome in ajuda
    assert "✅" in ajuda and "desfaz" in ajuda  # explica os botões de status


# --- respostas --------------------------------------------------------------------


def test_cada_comando_tem_a_resposta_do_seu_filtro(sessao):
    salvar_novas(
        sessao,
        [
            _vaga("Desenvolvedor Python Remoto", n=1),
            _vaga("Desenvolvedor Python Itajaí", "presencial", "Itajaí", n=2),
            _vaga("Desenvolvedor Python Navegantes", "presencial", "Navegantes", n=3),
            _vaga("Desenvolvedor Python Blumenau", "presencial", "Blumenau", n=4),
            _vaga("Desenvolvedor Sênior", n=5),  # o filtro de regras vale para todos os comandos
        ],
    )
    r = montar_respostas(sessao, PERFIL, AGORA)
    assert set(r) == {"/vagas", "/remoto", "/itajai", "/regiao", "/todas", "/semana", "/ajuda", "/start"}
    assert r["/semana"].startswith("📊 <b>Resumo da semana")
    assert "Remoto" in r["/remoto"] and "Itajaí</a>" not in r["/remoto"]
    assert "Python Itajaí" in r["/itajai"] and "Remoto" not in r["/itajai"]
    assert "Navegantes" in r["/regiao"] and "Navegantes" not in r["/itajai"]
    assert "Blumenau" in r["/todas"] and "Blumenau" not in r["/vagas"]
    assert all("Sênior" not in texto for texto in r.values())
    assert r["/start"] == r["/ajuda"]


def test_comando_sem_vagas_avisa(sessao):
    r = montar_respostas(sessao, PERFIL, AGORA)
    assert "Nenhuma vaga nos últimos 7 dias." in r["/itajai"]


def test_vagas_ja_enviadas_continuam_nos_comandos(sessao):
    """A mensagem diária tira a vaga da fila, mas /remoto ainda deve mostrá-la na semana."""
    novas = salvar_novas(sessao, [_vaga("Desenvolvedor Python")]).novas
    registrar_envio(sessao, novas)
    assert "Desenvolvedor Python" in montar_respostas(sessao, PERFIL, AGORA)["/remoto"]


def test_vagas_de_mais_de_7_dias_saem_dos_comandos(sessao):
    [antiga] = salvar_novas(sessao, [_vaga("Desenvolvedor Python")]).novas
    antiga.coletada_em = AGORA - timedelta(days=8)
    sessao.commit()
    assert vagas_recentes(sessao, AGORA - timedelta(days=7)) == []


def test_vaga_descartada_sai_dos_comandos(sessao):
    [vaga] = salvar_novas(sessao, [_vaga("Desenvolvedor Python")]).novas
    vaga.status = "descartada"
    sessao.commit()
    assert "Desenvolvedor Python" not in montar_respostas(sessao, PERFIL, AGORA)["/remoto"]


def test_vaga_candidatada_aparece_marcada_nos_comandos(sessao):
    [vaga] = salvar_novas(sessao, [_vaga("Desenvolvedor Python")]).novas
    vaga.status = "candidatada"
    sessao.commit()
    assert "✅ candidatei" in montar_respostas(sessao, PERFIL, AGORA)["/remoto"]


def test_menu_tem_os_comandos_de_filtro_e_o_semana():
    assert [n for n, _ in itens_do_menu(PERFIL)] == ["/vagas", "/remoto", "/itajai", "/regiao", "/todas", "/semana"]


def test_comando_mostra_no_maximo_10(sessao):
    salvar_novas(sessao, [_vaga(f"Desenvolvedor Python {n}", n=n) for n in range(13)])
    texto = montar_respostas(sessao, PERFIL, AGORA)["/remoto"]
    assert texto.count("<a href") == 10
    assert "13 vagas nos últimos 7 dias · as 10 melhores:" in texto


def test_salvar_respostas_troca_as_antigas(sessao):
    salvar_respostas(sessao, {"/remoto": "velho", "/sumiu": "x"})
    salvar_respostas(sessao, {"/remoto": "novo"})
    guardadas = {r.comando: r.texto for r in sessao.scalars(select(RespostaBot))}
    assert guardadas == {"/remoto": "novo"}
