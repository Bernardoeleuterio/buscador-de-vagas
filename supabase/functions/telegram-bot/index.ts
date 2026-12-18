// Função do Supabase que recebe as mensagens do bot (webhook do Telegram):
// - comandos (/vagas, /remoto, /itajai, /regiao, /todas, /semana, /ajuda): responde com o
//   texto que o Python deixou pronto na tabela respostas_bot;
// - cliques nos botões de status (✅ 👀 ❌): grava o status da vaga e marca o botão.
import { createClient } from "npm:@supabase/supabase-js@2";
import { aplicarClique, avisoDoStatus, type Botao, decidir, decidirClique, segredoConfere } from "./logica.ts";

const TELEGRAM_TOKEN = Deno.env.get("TELEGRAM_TOKEN");
const TELEGRAM_CHAT_ID = Deno.env.get("TELEGRAM_CHAT_ID");
const SEGREDO_DO_WEBHOOK = Deno.env.get("TELEGRAM_WEBHOOK_SECRET");

function chaveSecreta(): string {
  const chaves = Deno.env.get("SUPABASE_SECRET_KEYS");
  if (chaves) return JSON.parse(chaves)["default"];
  return Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!; // projetos com as chaves antigas
}

// A tabela tem RLS sem políticas: só a chave secreta (que ignora o RLS) consegue ler.
const supabase = createClient(Deno.env.get("SUPABASE_URL")!, chaveSecreta());

async function telegram(metodo: string, corpo: Record<string, unknown>): Promise<void> {
  const resposta = await fetch(`https://api.telegram.org/bot${TELEGRAM_TOKEN}/${metodo}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corpo),
  });
  if (!resposta.ok) console.error(`Telegram recusou ${metodo}:`, resposta.status, await resposta.text());
}

async function responder(chatId: string, texto: string): Promise<void> {
  await telegram("sendMessage", {
    chat_id: chatId,
    text: texto,
    parse_mode: "HTML",
    link_preview_options: { is_disabled: true },
  });
}

async function tratarClique(atualizacao: unknown): Promise<boolean> {
  const clique = decidirClique(atualizacao, TELEGRAM_CHAT_ID);
  if (!clique) return false;
  const tecladoAtual = ((atualizacao as { callback_query: { message?: { reply_markup?: { inline_keyboard?: Botao[][] } } } })
    .callback_query.message?.reply_markup?.inline_keyboard) ?? [];
  const { status, teclado } = aplicarClique(tecladoAtual, clique.vagaId, clique.status);

  const { error } = await supabase
    .from("vagas")
    .update({ status, status_em: new Date().toISOString() })
    .eq("id", clique.vagaId);
  if (error) {
    console.error("falha ao gravar o status:", error.message);
    await telegram("answerCallbackQuery", { callback_query_id: clique.callbackId, text: "⚠️ Não consegui salvar, tente de novo" });
    return true;
  }
  await telegram("answerCallbackQuery", { callback_query_id: clique.callbackId, text: avisoDoStatus(status) });
  await telegram("editMessageReplyMarkup", {
    chat_id: clique.chatId,
    message_id: clique.messageId,
    reply_markup: { inline_keyboard: teclado },
  });
  return true;
}

async function buscarResposta(comando: string): Promise<string> {
  const { data } = await supabase
    .from("respostas_bot")
    .select("comando, texto")
    .in("comando", [comando, "/ajuda"]);
  const porComando = new Map((data ?? []).map((r) => [r.comando, r.texto]));
  return (
    porComando.get(comando) ??
    porComando.get("/ajuda") ??
    "Ainda não há respostas prontas: elas aparecem depois da primeira busca diária."
  );
}

Deno.serve(async (req) => {
  // Só o Telegram conhece o segredo (registrado junto com o webhook).
  if (!segredoConfere(req.headers.get("X-Telegram-Bot-Api-Secret-Token"), SEGREDO_DO_WEBHOOK)) {
    return new Response("não autorizado", { status: 401 });
  }
  try {
    const atualizacao = await req.json();
    if (!(await tratarClique(atualizacao))) {
      const pedido = decidir(atualizacao, TELEGRAM_CHAT_ID);
      if (pedido) await responder(pedido.chatId, await buscarResposta(pedido.comando));
    }
  } catch (erro) {
    console.error("falha ao responder:", erro);
  }
  // Sempre 200 para o Telegram: qualquer outro código faz ele reenviar a mesma mensagem.
  return new Response("ok");
});
