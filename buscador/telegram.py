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


def montar_resposta(titulo: str, top: Sequence[VagaComNota], total: int) -> str:
    """Resposta de um comando do bot: uma mensagem só (as vagas que não couberem ficam de fora)."""
    cabecalho = f"🔎 <b>{html.escape(titulo)}</b>"
    if not top:
        return f"{cabecalho}\nNenhuma vaga nos últimos 7 dias."
    if total > len(top):
        cabecalho += f"\n{total} vagas nos últimos 7 dias · as {len(top)} melhores:"
    else:
        cabecalho += f"\n{total} vaga{'s' if total != 1 else ''} nos últimos 7 dias:"
    texto = cabecalho
    for item in top:
        bloco = "\n\n" + formatar_vaga(item)
        if len(texto) + len(bloco) > LIMITE_DA_MENSAGEM:
            break
        texto += bloco
    return texto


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

    def registrar_webhook(self, url: str, segredo: str) -> None:
        """Faz o Telegram mandar as mensagens do bot para a função do Supabase."""
        self._chamar(
            "setWebhook",
            {"url": url, "secret_token": segredo, "allowed_updates": ["message"], "drop_pending_updates": True},
        )

    def registrar_comandos(self, comandos: Sequence[tuple[str, str]]) -> None:
        """Menu de comandos que aparece ao digitar "/" na conversa com o bot."""
        self._chamar(
            "setMyCommands",
            {"commands": [{"command": nome.lstrip("/"), "description": desc} for nome, desc in comandos]},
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


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import sys

    from buscador.config import carregar_config

    parser = argparse.ArgumentParser(prog="python -m buscador.telegram")
    sub = parser.add_subparsers(dest="acao")
    sub.add_parser("chat", help="mostra o TELEGRAM_CHAT_ID de quem mandou mensagem para o bot (padrão)")
    webhook = sub.add_parser("webhook", help="liga o bot à função do Supabase e registra o menu de comandos")
    webhook.add_argument("url", help="URL da função: https://<projeto>.supabase.co/functions/v1/telegram-bot")
    args = parser.parse_args(argv)

    config = carregar_config()
    if not config.telegram_token or not config.telegram_token.get_secret_value():
        print("Defina TELEGRAM_TOKEN no arquivo .env primeiro.", file=sys.stderr)
        return 2
    bot = Telegram(config.telegram_token.get_secret_value(), config.telegram_chat_id or "")

    try:
        if args.acao == "webhook":
            if not config.telegram_webhook_secret:
                print(
                    "Defina TELEGRAM_WEBHOOK_SECRET no .env (e o mesmo valor nos segredos da função no "
                    'Supabase). Para gerar: python -c "import secrets; print(secrets.token_urlsafe(32))"',
                    file=sys.stderr,
                )
                return 2
            from buscador.bot import comandos
            from buscador.perfil import carregar_perfil

            bot.registrar_webhook(args.url, config.telegram_webhook_secret.get_secret_value())
            lista = comandos(carregar_perfil())
            bot.registrar_comandos([(c.nome, c.descricao) for c in lista])
            print(f"Webhook registrado e {len(lista)} comandos no menu: " + ", ".join(c.nome for c in lista))
            return 0

        chats = bot.chats_recentes()
    except ErroTelegram as erro:
        print(f"Telegram: {erro}", file=sys.stderr)
        return 1
    if not chats:
        print("Nenhuma mensagem recebida ainda. Mande um 'oi' para o seu bot no Telegram e rode de novo.")
        return 1
    for chat_id, nome in chats:
        print(f"{nome}: TELEGRAM_CHAT_ID={chat_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
