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
