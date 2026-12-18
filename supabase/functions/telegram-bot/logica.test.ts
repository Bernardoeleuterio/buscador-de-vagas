// Rodar com: node --test supabase/functions/telegram-bot/
import { test } from "node:test";
import assert from "node:assert/strict";
import { decidir, extrairComando, segredoConfere } from "./logica.ts";

const DONO = "42";
const mensagem = (texto: string, chat: number | string = 42) => ({ update_id: 1, message: { chat: { id: chat }, text: texto } });

test("extrai o comando, sem o @nome do bot e sem diferenciar maiúsculas", () => {
  assert.equal(extrairComando("/itajai"), "/itajai");
  assert.equal(extrairComando("/Remoto@MeuBuscadorBot"), "/remoto");
  assert.equal(extrairComando("  /todas por favor"), "/todas");
});

test("texto que não é comando não vira comando", () => {
  for (const texto of ["oi", "", "   ", "/", undefined, null]) assert.equal(extrairComando(texto), null);
});

test("responde o comando do dono", () => {
  assert.deepEqual(decidir(mensagem("/itajai"), DONO), { chatId: "42", comando: "/itajai" });
});

test("mensagem comum do dono ganha a ajuda", () => {
  assert.deepEqual(decidir(mensagem("oi"), DONO), { chatId: "42", comando: "/ajuda" });
});

test("não responde estranhos", () => {
  assert.equal(decidir(mensagem("/vagas", 999), DONO), null);
});

test("sem chat configurado, não responde ninguém", () => {
  assert.equal(decidir(mensagem("/vagas"), undefined), null);
});

test("ignora atualização sem mensagem (edição, botão, entrada em grupo)", () => {
  assert.equal(decidir({ update_id: 1, edited_message: { chat: { id: 42 } } }, DONO), null);
  assert.equal(decidir(null, DONO), null);
  assert.equal(decidir("lixo", DONO), null);
});

test("segredo do webhook", () => {
  assert.equal(segredoConfere("abc123", "abc123"), true);
  assert.equal(segredoConfere("abc124", "abc123"), false);
  assert.equal(segredoConfere("abc", "abc123"), false);
  assert.equal(segredoConfere(null, "abc123"), false);
  assert.equal(segredoConfere("abc123", undefined), false); // sem segredo configurado, recusa tudo
  assert.equal(segredoConfere("", ""), false);
});

// --- botões de status --------------------------------------------------------------

import { aplicarClique, avisoDoStatus, decidirClique } from "./logica.ts";

const clique = (data: string, chat: number | string = 42) => ({
  update_id: 3,
  callback_query: { id: "cb1", data, message: { message_id: 77, chat: { id: chat } } },
});
const teclado = () => [
  [
    { text: "✅ 1", callback_data: "st:7:candidatada" },
    { text: "👀 1", callback_data: "st:7:vista" },
    { text: "❌ 1", callback_data: "st:7:descartada" },
  ],
  [{ text: "✅ 2", callback_data: "st:9:candidatada" }],
];

test("clique do dono vira pedido de status", () => {
  assert.deepEqual(decidirClique(clique("st:7:candidatada"), DONO), {
    callbackId: "cb1", chatId: "42", messageId: 77, vagaId: 7, status: "candidatada",
  });
});

test("clique de estranho, status inventado ou dado malformado é ignorado", () => {
  assert.equal(decidirClique(clique("st:7:candidatada", 999), DONO), null);
  assert.equal(decidirClique(clique("st:7:contratado"), DONO), null);
  assert.equal(decidirClique(clique("st:abc:vista"), DONO), null);
  assert.equal(decidirClique(clique("st:7:vista; drop table"), DONO), null);
  assert.equal(decidirClique(mensagem("/vagas"), DONO), null); // mensagem não é clique
});

test("clique marca só o botão escolhido da vaga certa", () => {
  const r = aplicarClique(teclado(), 7, "candidatada");
  assert.equal(r.status, "candidatada");
  assert.deepEqual(r.teclado[0].map((b) => b.text), ["• ✅ 1", "👀 1", "❌ 1"]);
  assert.deepEqual(r.teclado[1].map((b) => b.text), ["✅ 2"]); // outra vaga intacta
});

test("trocar de status move a marca", () => {
  const primeiro = aplicarClique(teclado(), 7, "candidatada");
  const segundo = aplicarClique(primeiro.teclado, 7, "descartada");
  assert.equal(segundo.status, "descartada");
  assert.deepEqual(segundo.teclado[0].map((b) => b.text), ["✅ 1", "👀 1", "• ❌ 1"]);
});

test("clicar de novo no mesmo botão desfaz", () => {
  const marcado = aplicarClique(teclado(), 7, "vista");
  const desfeito = aplicarClique(marcado.teclado, 7, "vista");
  assert.equal(desfeito.status, "nova");
  assert.deepEqual(desfeito.teclado, teclado());
});

test("cada status tem um aviso", () => {
  for (const s of ["candidatada", "vista", "descartada", "nova"] as const) assert.ok(avisoDoStatus(s).length > 0);
});
