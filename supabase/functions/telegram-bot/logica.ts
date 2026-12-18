// Lógica pura do bot (sem Deno, sem rede), para ser testada com `node --test`.
// Toda a inteligência (filtros, nota) fica no Python, que grava as respostas prontas
// na tabela respostas_bot. Aqui só se decide QUAL resposta buscar e para QUEM.

export type Pedido = { chatId: string; comando: string };

/** "/Itajai@MeuBot extra" -> "/itajai". Texto que não é comando -> null. */
export function extrairComando(texto: string | undefined | null): string | null {
  if (!texto) return null;
  const primeiro = texto.trim().split(/\s+/)[0] ?? "";
  if (!primeiro.startsWith("/") || primeiro.length < 2) return null;
  return primeiro.split("@")[0].toLowerCase();
}

/** Compara o segredo do webhook em tempo constante (não vaza o tamanho do acerto). */
export function segredoConfere(recebido: string | null, esperado: string | undefined): boolean {
  if (!esperado || recebido === null || recebido.length !== esperado.length) return false;
  let diferenca = 0;
  for (let i = 0; i < esperado.length; i++) diferenca |= recebido.charCodeAt(i) ^ esperado.charCodeAt(i);
  return diferenca === 0;
}

/**
 * O que fazer com uma atualização do Telegram: responder um comando ou ignorar.
 * Só o chat do dono (TELEGRAM_CHAT_ID) recebe resposta — o bot não fala com estranhos.
 */
export function decidir(atualizacao: unknown, chatPermitido: string | undefined): Pedido | null {
  const mensagem = (atualizacao as { message?: { chat?: { id?: number | string }; text?: string } })?.message;
  const chatId = mensagem?.chat?.id;
  if (chatId === undefined || chatPermitido === undefined || String(chatId) !== String(chatPermitido)) {
    return null;
  }
  const comando = extrairComando(mensagem?.text);
  // Mensagem que não é comando ("oi") ganha a ajuda.
  return { chatId: String(chatId), comando: comando ?? "/ajuda" };
}

// --- botões de status (Etapa 17) -------------------------------------------------

export const STATUS = ["candidatada", "vista", "descartada"] as const;
export type Status = (typeof STATUS)[number] | "nova";
export type Botao = { text: string; callback_data?: string };
export type Clique = { callbackId: string; chatId: string; messageId: number; vagaId: number; status: Status };

const MARCA = "• ";

/** Clique num botão "st:<id>:<status>" vindo do chat do dono; qualquer outra coisa -> null. */
export function decidirClique(atualizacao: unknown, chatPermitido: string | undefined): Clique | null {
  const cq = (atualizacao as {
    callback_query?: { id?: string; data?: string; message?: { message_id?: number; chat?: { id?: number | string } } };
  })?.callback_query;
  const chatId = cq?.message?.chat?.id;
  if (!cq?.id || chatId === undefined || chatPermitido === undefined || String(chatId) !== String(chatPermitido)) {
    return null;
  }
  const m = /^st:(\d+):([a-z]+)$/.exec(cq.data ?? "");
  if (!m || !(STATUS as readonly string[]).includes(m[2]) || cq.message?.message_id === undefined) return null;
  return {
    callbackId: cq.id,
    chatId: String(chatId),
    messageId: cq.message.message_id,
    vagaId: Number(m[1]),
    status: m[2] as Status,
  };
}

/**
 * Novo status e novo teclado depois do clique. O botão escolhido ganha "• "; clicar de
 * novo no botão já marcado desfaz (status volta a "nova"). Botões de outras vagas não mudam.
 */
export function aplicarClique(teclado: Botao[][], vagaId: number, status: Status): { status: Status; teclado: Botao[][] } {
  const prefixo = `st:${vagaId}:`;
  const jaMarcado = teclado.some((linha) =>
    linha.some((b) => b.callback_data === `${prefixo}${status}` && b.text.startsWith(MARCA))
  );
  const novo: Status = jaMarcado ? "nova" : status;
  const novoTeclado = teclado.map((linha) =>
    linha.map((b) => {
      if (!b.callback_data?.startsWith(prefixo)) return b;
      const texto = b.text.startsWith(MARCA) ? b.text.slice(MARCA.length) : b.text;
      return { ...b, text: b.callback_data === `${prefixo}${novo}` ? MARCA + texto : texto };
    })
  );
  return { status: novo, teclado: novoTeclado };
}

/** Aviso curto que aparece no topo do Telegram depois do clique. */
export function avisoDoStatus(status: Status): string {
  return {
    candidatada: "✅ Marcada: você se candidatou",
    vista: "👀 Marcada como vista",
    descartada: "❌ Descartada: some dos comandos na próxima atualização",
    nova: "↩️ Marcação desfeita",
  }[status];
}
