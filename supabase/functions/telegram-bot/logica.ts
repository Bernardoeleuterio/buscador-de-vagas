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
