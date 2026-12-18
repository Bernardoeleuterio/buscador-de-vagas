"""Mensagem diária no Telegram: o top do dia, uma vaga por bloco, com botões de status."""

import html
from collections.abc import Sequence
from dataclasses import dataclass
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


# Botões de status (Etapa 17). O texto do callback ("st:<id>:<status>") é lido pela
# função do Supabase, que grava o status e marca o botão escolhido.
BOTOES_DE_STATUS = (("✅", "candidatada"), ("👀", "vista"), ("❌", "descartada"))
_MARCAS_DE_STATUS = {"candidatada": " · ✅ candidatei", "vista": " · 👀 vista"}


@dataclass
class Mensagem:
    texto: str
    teclado: list[list[dict]] | None = None  # inline_keyboard do Telegram


def formatar_vaga(item: VagaComNota, numero: int | None = None) -> str:
    v = item.vaga
    titulo = html.escape(v.titulo)
    link = html.escape(v.link, quote=True)
    prefixo = f"{numero}. " if numero is not None else ""
    marca = _MARCAS_DE_STATUS.get(getattr(v, "status", "nova"), "")
    return (
        f'{prefixo}<b>{item.nota.total}</b> · <a href="{link}">{titulo}</a>\n'
        f"{html.escape(v.empresa)} · {_onde(v)}{marca}"
    )


def botoes_da_vaga(item: VagaComNota, numero: int) -> list[dict] | None:
    """Uma linha de botões "✅ 1  👀 1  ❌ 1"; vaga sem id (fora do banco) não tem botões."""
    vaga_id = getattr(item.vaga, "id", None)
    if vaga_id is None:
        return None
    return [
        {"text": f"{emoji} {numero}", "callback_data": f"st:{vaga_id}:{status}"}
        for emoji, status in BOTOES_DE_STATUS
    ]


def montar_mensagens(
    top: Sequence[VagaComNota], dia: date, total_aprovadas: int | None = None, alerta: bool = False
) -> list[Mensagem]:
    """Mensagem(ns) do dia, em HTML do Telegram, divididas no limite de tamanho.

    Cada vaga ganha um número e uma linha de botões com o mesmo número, presos à
    mensagem em que a vaga está.
    """
    titulo = f"🔎 <b>Vagas do dia — {dia:%d/%m}</b>"
    if alerta:
        # Alerta (Etapa 24): só vagas novas com nota alta, fora da mensagem das 8h.
        titulo = f"⚡ <b>Vaga nova com nota alta — {dia:%d/%m}</b>"
        if not top:
            return []
    if not top:
        return [Mensagem(f"{titulo}\nNenhuma vaga nova hoje.")]

    total = total_aprovadas if total_aprovadas is not None else len(top)
    if total > len(top):
        subtitulo = f"{total} vagas passaram no filtro · as {len(top)} melhores:"
    else:
        subtitulo = f"{total} vaga{'s' if total != 1 else ''} nova{'s' if total != 1 else ''}:"

    mensagens: list[Mensagem] = []
    atual = Mensagem(f"{titulo}\n{subtitulo}", [])
    for numero, item in enumerate(top, start=1):
        bloco = "\n\n" + formatar_vaga(item, numero)
        if len(atual.texto) + len(bloco) > LIMITE_DA_MENSAGEM:
            mensagens.append(atual)
            atual = Mensagem(bloco.lstrip("\n"), [])
        else:
            atual.texto += bloco
        linha = botoes_da_vaga(item, numero)
        if linha:
            atual.teclado.append(linha)
    mensagens.append(atual)
    for m in mensagens:
        if not m.teclado:
            m.teclado = None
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

    def enviar(self, texto: str, teclado: list[list[dict]] | None = None) -> None:
        dados = {
            "chat_id": self.chat_id,
            "text": texto,
            "parse_mode": "HTML",
            # Sem prévia do link: com 10 vagas, as prévias tomariam a tela inteira.
            "link_preview_options": {"is_disabled": True},
        }
        if teclado:
            dados["reply_markup"] = {"inline_keyboard": teclado}
        self._chamar("sendMessage", dados)

    def registrar_webhook(self, url: str, segredo: str) -> None:
        """Faz o Telegram mandar as mensagens do bot para a função do Supabase."""
        self._chamar(
            "setWebhook",
            {
                "url": url,
                "secret_token": segredo,
                # callback_query: os cliques nos botões de status (Etapa 17).
                "allowed_updates": ["message", "callback_query"],
                "drop_pending_updates": True,
            },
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
            from buscador.bot import itens_do_menu
            from buscador.perfil import carregar_perfil

            bot.registrar_webhook(args.url, config.telegram_webhook_secret.get_secret_value())
            itens = itens_do_menu(carregar_perfil())
            bot.registrar_comandos(itens)
            print(f"Webhook registrado e {len(itens)} comandos no menu: " + ", ".join(n for n, _ in itens))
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
