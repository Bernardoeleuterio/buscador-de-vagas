"""Telegram testado sem internet e sem mandar mensagem de verdade (API simulada)."""

import json
from datetime import date

import httpx
import pytest

from buscador.modelos import Vaga
from buscador.nota import Nota, VagaComNota
from buscador.telegram import LIMITE_DA_MENSAGEM, ErroTelegram, Telegram, formatar_vaga, montar_mensagens

DIA = date(2026, 12, 18)
TOKEN = "123456:TOKEN-SECRETO"


def _item(nota=82, titulo="Desenvolvedor Python", empresa="Coodesh", modalidade="remoto", cidade=None, local="", link="https://x.com/1"):
    vaga = Vaga(titulo=titulo, empresa=empresa, link=link, fonte="teste", modalidade=modalidade, cidade=cidade, local=local)
    return VagaComNota(vaga, Nota(nota, []))


# --- formatação -------------------------------------------------------------------


def test_formatar_vaga_remota():
    assert formatar_vaga(_item()) == (
        '<b>82</b> · <a href="https://x.com/1">Desenvolvedor Python</a>\n'
        "Coodesh · 🏠 remoto"
    )


@pytest.mark.parametrize(
    "kwargs, onde",
    [
        ({"modalidade": "presencial", "cidade": "itajai", "local": "Itajaí, Santa Catarina"}, "📍 presencial · Itajaí, Santa Catarina"),
        ({"modalidade": "hibrido", "cidade": "itajai"}, "📍 hibrido · itajai"),
        ({"modalidade": "nao_informado"}, "⚠️ modalidade não informada"),
        ({"modalidade": "nao_informado", "local": "Brusque"}, "⚠️ modalidade não informada · Brusque"),
    ],
)
def test_formatar_local(kwargs, onde):
    assert formatar_vaga(_item(**kwargs)).endswith(onde)


def test_caracteres_especiais_sao_escapados():
    """Título com < ou & quebraria o HTML do Telegram (a mensagem seria recusada)."""
    texto = formatar_vaga(_item(titulo="Dev <Python> & SQL", empresa="A&B", link='https://x.com/?a=1&b="2"'))
    assert "Dev &lt;Python&gt; &amp; SQL" in texto
    assert "A&amp;B" in texto
    assert 'href="https://x.com/?a=1&amp;b=&quot;2&quot;"' in texto


# --- mensagens --------------------------------------------------------------------


def test_mensagem_do_dia_tem_titulo_e_uma_vaga_por_bloco():
    [texto] = montar_mensagens([_item(82), _item(52, titulo="Front-end React")], DIA)
    assert texto.startswith("🔎 <b>Vagas do dia — 18/12</b>\n2 vagas novas:")
    assert texto.count("\n\n<b>") == 2
    assert texto.index("Desenvolvedor Python") < texto.index("Front-end React")


def test_mensagem_diz_quando_mostra_so_as_melhores():
    [texto] = montar_mensagens([_item()] * 10, DIA, total_aprovadas=25)
    assert "25 vagas passaram no filtro · as 10 melhores:" in texto


def test_uma_vaga_no_singular():
    [texto] = montar_mensagens([_item()], DIA)
    assert "1 vaga nova:" in texto


def test_sem_vagas_manda_aviso_curto():
    assert montar_mensagens([], DIA) == ["🔎 <b>Vagas do dia — 18/12</b>\nNenhuma vaga nova hoje."]


def test_mensagem_grande_e_dividida_sem_quebrar_vaga():
    itens = [_item(titulo="Desenvolvedor " + "X" * 300, link=f"https://x.com/{n}") for n in range(40)]
    mensagens = montar_mensagens(itens, DIA)
    assert len(mensagens) > 1
    assert all(len(m) <= LIMITE_DA_MENSAGEM for m in mensagens)
    assert sum(m.count("<b>") for m in mensagens) == 40 + 1  # 40 notas + o título
    assert all(m.count("<a href") == m.count("</a>") for m in mensagens)


# --- API ----------------------------------------------------------------------------


def _api(resposta: httpx.Response | Exception, pedidos: list | None = None) -> httpx.Client:
    def responder(request: httpx.Request) -> httpx.Response:
        if pedidos is not None:
            pedidos.append(request)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    return httpx.Client(transport=httpx.MockTransport(responder))


def test_enviar_manda_html_sem_previa_de_link():
    pedidos: list[httpx.Request] = []
    bot = Telegram(TOKEN, "42", cliente=_api(httpx.Response(200, json={"ok": True, "result": {}}), pedidos))
    bot.enviar("<b>oi</b>")
    [pedido] = pedidos
    assert pedido.url.path == f"/bot{TOKEN}/sendMessage"
    corpo = json.loads(pedido.content)
    assert corpo == {
        "chat_id": "42",
        "text": "<b>oi</b>",
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }


def test_telegram_recusou_vira_erro_com_a_descricao():
    resposta = httpx.Response(400, json={"ok": False, "description": "Bad Request: chat not found"})
    bot = Telegram(TOKEN, "42", cliente=_api(resposta))
    with pytest.raises(ErroTelegram, match="400: Bad Request: chat not found"):
        bot.enviar("oi")


def test_erro_de_rede_nunca_mostra_o_token():
    bot = Telegram(TOKEN, "42", cliente=_api(httpx.ConnectError(f"falhou em https://api.telegram.org/bot{TOKEN}/sendMessage")))
    with pytest.raises(ErroTelegram) as erro:
        bot.enviar("oi")
    assert TOKEN not in str(erro.value)
    assert "ConnectError" in str(erro.value)


def test_resposta_que_nao_e_json_vira_erro():
    bot = Telegram(TOKEN, "42", cliente=_api(httpx.Response(502, text="Bad Gateway")))
    with pytest.raises(ErroTelegram, match="502"):
        bot.enviar("oi")


def test_chats_recentes_para_descobrir_o_chat_id():
    atualizacoes = {
        "ok": True,
        "result": [
            {"update_id": 1, "message": {"chat": {"id": 42, "first_name": "Ana", "type": "private"}, "text": "oi"}},
            {"update_id": 2, "message": {"chat": {"id": 42, "first_name": "Ana", "type": "private"}, "text": "oi de novo"}},
            {"update_id": 3, "edited_message": {"chat": {"id": 7}}},  # sem "message": ignorado
        ],
    }
    bot = Telegram(TOKEN, "", cliente=_api(httpx.Response(200, json=atualizacoes)))
    assert bot.chats_recentes() == [("42", "Ana")]
