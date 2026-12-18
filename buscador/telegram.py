"""Mensagem diária no Telegram: o top do dia, uma vaga por bloco."""

import html
from collections.abc import Sequence
from datetime import date

import httpx

from buscador.nota import VagaComNota

API = "https://api.telegram.org"
LIMITE_DA_MENSAGEM = 4096  # caracteres, limite do Telegram


class ErroTelegram(Exception):
    """O Telegram recusou ou não respondeu. A mensagem nunca contém o token."""


def _onde(vaga) -> str:
    lugar = html.escape(vaga.local or vaga.cidade or "")
    if vaga.modalidade == "remoto":
        return "🏠 remoto"
    if vaga.modalidade in ("hibrido", "presencial"):
        return f"📍 {vaga.modalidade} · {lugar}" if lugar else f"📍 {vaga.modalidade}"
    return f"⚠️ modalidade não informada{' · ' + lugar if lugar else ''}"


def formatar_vaga(item: VagaComNota) -> str:
    v = item.vaga
    titulo = html.escape(v.titulo)
    link = html.escape(v.link, quote=True)
    return (
        f'<b>{item.nota.total}</b> · <a href="{link}">{titulo}</a>\n'
        f"{html.escape(v.empresa)} · {_onde(v)}"
    )


def montar_mensagens(
    top: Sequence[VagaComNota], dia: date, total_aprovadas: int | None = None
) -> list[str]:
    """Texto(s) da mensagem do dia, em HTML do Telegram, divididos no limite de tamanho."""
    titulo = f"🔎 <b>Vagas do dia — {dia:%d/%m}</b>"
    if not top:
        return [f"{titulo}\nNenhuma vaga nova hoje."]

    total = total_aprovadas if total_aprovadas is not None else len(top)
    if total > len(top):
        subtitulo = f"{total} vagas passaram no filtro · as {len(top)} melhores:"
    else:
        subtitulo = f"{total} vaga{'s' if total != 1 else ''} nova{'s' if total != 1 else ''}:"

    mensagens: list[str] = []
    atual = f"{titulo}\n{subtitulo}"
    for item in top:
        bloco = "\n\n" + formatar_vaga(item)
        if len(atual) + len(bloco) > LIMITE_DA_MENSAGEM:
            mensagens.append(atual)
            atual = bloco.lstrip("\n")
        else:
            atual += bloco
    mensagens.append(atual)
    return mensagens


class Telegram:
    def __init__(self, token: str, chat_id: str, cliente: httpx.Client | None = None):
        self._token = token
        self.chat_id = chat_id
        self._cliente = cliente or httpx.Client(timeout=20)

    def _chamar(self, metodo: str, dados: dict | None = None) -> dict:
        url = f"{API}/bot{self._token}/{metodo}"
        try:
            resposta = self._cliente.post(url, json=dados or {})
        except httpx.HTTPError as erro:
            # Não repassar str(erro): a mensagem do httpx inclui a URL, e a URL tem o token.
            raise ErroTelegram(f"falha de rede ao falar com o Telegram ({type(erro).__name__})") from None
        try:
            corpo = resposta.json()
        except ValueError:
            corpo = {}
        if resposta.status_code != 200 or not corpo.get("ok"):
            descricao = corpo.get("description", "sem descrição")
            raise ErroTelegram(f"o Telegram respondeu {resposta.status_code}: {descricao}")
        return corpo["result"]

    def enviar(self, texto: str) -> None:
        self._chamar(
            "sendMessage",
            {
                "chat_id": self.chat_id,
                "text": texto,
                "parse_mode": "HTML",
                # Sem prévia do link: com 10 vagas, as prévias tomariam a tela inteira.
                "link_preview_options": {"is_disabled": True},
            },
        )

    def chats_recentes(self) -> list[tuple[str, str]]:
        """(chat_id, nome) de quem mandou mensagem para o bot — para descobrir o seu chat_id."""
        chats: dict[str, str] = {}
        for atualizacao in self._chamar("getUpdates"):
            chat = (atualizacao.get("message") or {}).get("chat")
            if chat:
                nome = chat.get("first_name") or chat.get("title") or chat.get("username") or "?"
                chats[str(chat["id"])] = nome
        return list(chats.items())


if __name__ == "__main__":
    import sys

    from buscador.config import carregar_config

    config = carregar_config()
    if not config.telegram_token or not config.telegram_token.get_secret_value():
        print("Defina TELEGRAM_TOKEN no arquivo .env primeiro.", file=sys.stderr)
        sys.exit(2)
    bot = Telegram(config.telegram_token.get_secret_value(), config.telegram_chat_id or "")
    chats = bot.chats_recentes()
    if not chats:
        print("Nenhuma mensagem recebida ainda. Mande um 'oi' para o seu bot no Telegram e rode de novo.")
        sys.exit(1)
    for chat_id, nome in chats:
        print(f"{nome}: TELEGRAM_CHAT_ID={chat_id}")
