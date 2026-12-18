"""Telegram testado sem internet e sem mandar mensagem de verdade (API simulada)."""

import json
from datetime import date

import httpx
import pytest

from buscador.modelos import Vaga
from buscador.nota import Nota, VagaComNota
from buscador import telegram as modulo_telegram
from buscador.telegram import (
    LIMITE_DA_MENSAGEM,
    ErroTelegram,
    Telegram,
    formatar_vaga,
    montar_mensagens,
    montar_resposta,
)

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


def test_mensagem_do_dia_tem_titulo_e_uma_vaga_numerada_por_bloco():
    [m] = montar_mensagens([_item(82), _item(52, titulo="Front-end React")], DIA)
    assert m.texto.startswith("🔎 <b>Vagas do dia — 18/12</b>\n2 vagas novas:")
    assert "\n\n1. <b>82</b>" in m.texto and "\n\n2. <b>52</b>" in m.texto
    assert m.texto.index("Desenvolvedor Python") < m.texto.index("Front-end React")
    assert m.teclado is None  # vaga sem id (fora do banco) não tem botões


def test_mensagem_diz_quando_mostra_so_as_melhores():
    [m] = montar_mensagens([_item()] * 10, DIA, total_aprovadas=25)
    assert "25 vagas passaram no filtro · as 10 melhores:" in m.texto


def test_uma_vaga_no_singular():
    [m] = montar_mensagens([_item()], DIA)
    assert "1 vaga nova:" in m.texto


def test_sem_vagas_manda_aviso_curto():
    [m] = montar_mensagens([], DIA)
    assert m.texto == "🔎 <b>Vagas do dia — 18/12</b>\nNenhuma vaga nova hoje."
    assert m.teclado is None


def test_mensagem_grande_e_dividida_sem_quebrar_vaga():
    itens = [_item(titulo="Desenvolvedor " + "X" * 300, link=f"https://x.com/{n}") for n in range(40)]
    mensagens = [m.texto for m in montar_mensagens(itens, DIA)]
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


def test_resposta_de_comando_cabe_numa_mensagem_so():
    itens = [_item(titulo="Desenvolvedor " + "X" * 900, link=f"https://x.com/{n}") for n in range(10)]
    texto = montar_resposta("/remoto — Só vagas home office", itens, 10)
    assert len(texto) <= LIMITE_DA_MENSAGEM
    assert texto.count("<a href") == texto.count("</a>")


def test_resposta_de_comando_sem_vagas():
    assert montar_resposta("/itajai — Só vagas em Itajaí", [], 0) == (
        "🔎 <b>/itajai — Só vagas em Itajaí</b>\nNenhuma vaga nos últimos 7 dias."
    )


def test_registrar_webhook_com_segredo_e_so_mensagens():
    pedidos: list[httpx.Request] = []
    bot = Telegram(TOKEN, "42", cliente=_api(httpx.Response(200, json={"ok": True, "result": True}), pedidos))
    bot.registrar_webhook("https://abc.supabase.co/functions/v1/telegram-bot", "segredo")
    corpo = json.loads(pedidos[0].content)
    assert pedidos[0].url.path.endswith("/setWebhook")
    assert corpo["secret_token"] == "segredo"
    assert corpo["allowed_updates"] == ["message", "callback_query"]


def test_registrar_comandos_sem_a_barra():
    pedidos: list[httpx.Request] = []
    bot = Telegram(TOKEN, "42", cliente=_api(httpx.Response(200, json={"ok": True, "result": True}), pedidos))
    bot.registrar_comandos([("/remoto", "Só vagas home office")])
    assert json.loads(pedidos[0].content) == {"commands": [{"command": "remoto", "description": "Só vagas home office"}]}


def test_cli_webhook_sem_segredo_pede_para_configurar(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TELEGRAM_TOKEN", TOKEN)
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    assert modulo_telegram.main(["webhook", "https://abc.supabase.co/functions/v1/telegram-bot"]) == 2
    assert "TELEGRAM_WEBHOOK_SECRET" in capsys.readouterr().err


def test_cli_sem_token_pede_para_configurar(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    assert modulo_telegram.main([]) == 2
    assert "TELEGRAM_TOKEN" in capsys.readouterr().err


# --- botões de status (Etapa 17) ----------------------------------------------------


def _item_do_banco(id_, nota=82, status="nova"):
    item = _item(nota, link=f"https://x.com/{id_}")
    return VagaComNota(VagaFalsaDoBanco(id_, item.vaga, status), item.nota)


class VagaFalsaDoBanco:
    """Imita o VagaDB: os campos do Vaga mais id e status."""

    def __init__(self, id_, vaga, status):
        self.__dict__.update(vaga.model_dump())
        self.id = id_
        self.status = status


def test_cada_vaga_ganha_uma_linha_de_botoes_com_o_mesmo_numero():
    [m] = montar_mensagens([_item_do_banco(7), _item_do_banco(9, 52)], DIA)
    assert m.teclado == [
        [
            {"text": "✅ 1", "callback_data": "st:7:candidatada"},
            {"text": "👀 1", "callback_data": "st:7:vista"},
            {"text": "❌ 1", "callback_data": "st:7:descartada"},
        ],
        [
            {"text": "✅ 2", "callback_data": "st:9:candidatada"},
            {"text": "👀 2", "callback_data": "st:9:vista"},
            {"text": "❌ 2", "callback_data": "st:9:descartada"},
        ],
    ]
    assert all(len(b["callback_data"]) <= 64 for linha in m.teclado for b in linha)  # limite do Telegram


def test_botoes_ficam_na_mensagem_em_que_a_vaga_esta():
    itens = [_item_do_banco(n) for n in range(1, 41)]
    for item in itens:
        item.vaga.titulo = "Desenvolvedor " + "X" * 300
    mensagens = montar_mensagens(itens, DIA)
    assert len(mensagens) > 1
    for m in mensagens:
        numeros_no_texto = {int(l.split(".")[0]) for l in m.texto.split("\n\n") if l[:1].isdigit()}
        numeros_nos_botoes = {int(linha[0]["text"].split()[1]) for linha in m.teclado}
        assert numeros_no_texto == numeros_nos_botoes


def test_status_aparece_na_linha_da_vaga():
    assert formatar_vaga(_item_do_banco(1, status="candidatada")).endswith("· ✅ candidatei")
    assert formatar_vaga(_item_do_banco(1, status="vista")).endswith("· 👀 vista")
    assert formatar_vaga(_item_do_banco(1, status="nova")).endswith("🏠 remoto")


def test_enviar_com_teclado():
    pedidos: list[httpx.Request] = []
    bot = Telegram(TOKEN, "42", cliente=_api(httpx.Response(200, json={"ok": True, "result": {}}), pedidos))
    bot.enviar("oi", [[{"text": "✅ 1", "callback_data": "st:1:candidatada"}]])
    assert json.loads(pedidos[0].content)["reply_markup"] == {
        "inline_keyboard": [[{"text": "✅ 1", "callback_data": "st:1:candidatada"}]]
    }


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
