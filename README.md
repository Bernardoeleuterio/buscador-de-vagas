# Buscador de Vagas

Um app que **procura vaga de emprego por mim todo dia**: busca em três fontes, tira as repetidas,
filtra pelo meu perfil (cargo, nível, tecnologias, home office ou Itajaí e região), dá uma nota
de 0 a 100 para cada vaga e manda as 10 melhores no Telegram às 8h, sem o PC ligado.

[![Buscar vagas](https://github.com/Bernardoeleuterio/buscador-de-vagas/actions/workflows/buscar-vagas.yml/badge.svg)](https://github.com/Bernardoeleuterio/buscador-de-vagas/actions/workflows/buscar-vagas.yml)

<p align="center">
  <img src="docs/telegram-vagas.jpg" alt="Resposta do comando /vagas no Telegram: vagas com nota, link, empresa e modalidade" width="420">
</p>

## O que ele faz

- **Busca todo dia às 8h** na Gupy, na Remotar e nos repositórios de vagas do GitHub (GitHub Actions).
- **Nunca repete vaga:** a mesma vaga em duas fontes, ou publicada duas vezes, vira uma só.
- **Filtra pelo perfil** do [`perfil.yaml`](perfil.yaml) e diz o motivo de cada vaga eliminada.
- **Dá uma nota explicada** ("+20 Python no título; +12 remoto; −15 pede Java").
- **Manda o top 10 no Telegram**, com botões ✅ me candidatei · 👀 vi · ❌ descartar em cada vaga.
- **Responde comandos no bot:** `/vagas`, `/remoto`, `/itajai`, `/regiao`, `/todas`, `/semana`.
- **Grava a nota do dia no Obsidian** (`Vagas/AAAA-MM-DD.md`), em checklist.
- **Toda segunda, um resumo da semana:** candidaturas e tecnologias mais pedidas.
- **Painel de pesquisa no navegador** para eu mesmo filtrar as vagas guardadas ou buscar na hora.
- **Alerta às 14h e às 19h** se aparecer vaga nova com nota 70 ou mais (sem vaga assim, silêncio).
- **Vagas quase iguais juntadas** (mesma vaga escrita de outro jeito em outra fonte, ou republicada)
  e **sinais de vaga-fantasma** na nota: "banco de talentos" e anúncio com mais de 30 dias descontam.

```
Resumo da coleta:
  ✅ gupy       41 vaga(s)    21.9 s
  ✅ remotar   256 vaga(s)    15.3 s
  ✅ github      2 vaga(s)     1.3 s
  Total: 299 vaga(s) de 3 fonte(s)
  Novas: 248 · já vistas antes: 40 · repetidas entre fontes: 11
  Fila de envio: 288 vaga(s) → 28 passam no filtro (local: perfil)
  Eliminadas: palavra proibida: 174 · cargo fora do perfil: 55 · nível: 26 · modalidade/cidade: 5

Top 10 por nota:
   82  Consultor(a) de Tecnologia - Desenvolvedor Full Stack — Houer [remoto]
   82  Desenvolvedor Front-end — Semantix [remoto]
   82  Fullstack Software Engineer — Zallpy Digital [remoto]
   72  Desenvolvedor Fullstack — CRP Tech [remoto]
   ...
```

## Como funciona

```mermaid
flowchart LR
    subgraph Actions["GitHub Actions — todo dia às 8h"]
        T[Testes<br/>Python + Postgres + TS] --> C
        C[Coletores<br/>Gupy · Remotar · GitHub] --> N[Formato único<br/>modalidade, cidade, UF]
        N --> D[Sem repetidas<br/>id_hash]
        D --> F[Filtros<br/>regras + local]
        F --> S[Nota 0–100<br/>explicada]
    end
    D <--> DB[(Supabase<br/>Postgres)]
    S --> TG[Telegram<br/>top 10 + botões]
    S --> OB[Obsidian<br/>Vagas/AAAA-MM-DD.md]
    S --> R[Respostas prontas<br/>dos comandos]
    R --> DB
    TG -- comando ou clique --> EF[Edge Function<br/>Supabase]
    EF <--> DB
    EF --> TG
```

1. **Coleta.** Cada fonte é um coletor com a mesma interface (`buscar() -> list[Vaga]`). Se uma
   cair, por rede, site que mudou ou bug no coletor, as outras continuam e o resumo mostra qual falhou.
2. **Formato único.** Cada site escreve local e modalidade de um jeito ("Itajaí - SC", "Híbrido -
   Itajaí/SC", "100% Remote"); tudo vira `modalidade` + `cidade` + `uf` padronizados.
3. **Sem repetidas.** Cada vaga ganha uma impressão digital (empresa + título + cidade, sem acento
   nem pontuação). Já vista, nunca volta como novidade.
4. **Filtros.** Empresa ignorada → palavra proibida no título → nível e contrato pelas etiquetas →
   cargo do perfil → modalidade e cidade. Cada eliminação guarda o motivo.
5. **Nota.** Tecnologias do perfil (no título valem mais), nível e local.
6. **Entrega.** Telegram, Obsidian e as respostas dos comandos do bot.

## Fontes

| Fonte | Como | Observação |
| :--- | :--- | :--- |
| **Gupy** | **Servidor MCP oficial da Gupy para candidatos** (`search_jobs`), com a página pública de busca como reserva | Cada termo é buscado duas vezes: remoto (Brasil todo) e no estado do perfil; 100 vagas por chamada |
| **Remotar** | API JSON do site, categorias Programação e Data Science (conforme os cargos do perfil) | ~200 vagas remotas por semana; as republicadas da Gupy são ignoradas |
| **GitHub** | API do GitHub, issues abertas de `backend-br`, `frontendbr` e `react-brasil` | Lê `[Local] Cargo na Empresa` e as etiquetas de nível e contrato |
| **Sólides** | API JSON do portal `vagas.solides.com.br` (a mesma do site), por termo | Muitas empresas pequenas e médias; nível, contrato e habilidades viram etiquetas |
| **InHire** | API pública da página de carreira de cada empresa (`<empresa>.inhire.app`) | Lista inicial de empresas + as que aparecem em links de vagas já coletadas; só abre o detalhe de vagas com cara de TI |
| **Greenhouse** | API pública de quadros de vagas: iFood, QuintoAndar, XP e Stone | Uma requisição por empresa |
| **Lever** | API pública de quadros de vagas: CI&T | Vagas fora do Brasil são ignoradas |
| **Trabalha Brasil** | Dados `JobPosting` (schema.org) das páginas de vaga, para cada cidade do perfil | Vagas presenciais de empresas de Itajaí e região; 4 s entre páginas e para na hora se o site responder 429 |

Antes de escolher, pesquisei: a Programathor bloqueia automação já no primeiro acesso (HTTP 429), e
o bloqueio foi respeitado; a Remotive e a Trampos têm pouca vaga relevante para dev júnior no Brasil.
Para vagas locais, a InfoJobs proíbe robôs nos termos de uso e o BNE bloqueia automação com uma
verificação: os dois ficaram de fora. A Vagas.com.br tinha só 8 vagas em Itajaí, nenhuma de TI.

Sólides, InHire e as empresas de Greenhouse/Lever vieram do catálogo de fontes do
[Q.U.A.T.I.](https://github.com/obscvraa/quati-buscador-de-vagas-BR) (licença MIT); nenhum código foi
copiado, só a lista de onde procurar.

## Decisões técnicas

- **Gupy pelo canal oficial, não por API privada.** A própria Gupy publica um servidor MCP para
  candidatos (`gupy-io/gupy-skills-candidato`), público e sem login: é o caminho principal. Se ele
  falhar, o coletor volta para a página pública de busca (o `robots.txt` libera). O endereço
  `private-api` do site nunca é usado.
- **Filtro por regras, sem LLM.** É barato, previsível e testável, e cada eliminação tem motivo.
  A nota com LLM foi estudada (custo de US$ 0,20 a US$ 6 por mês, conforme o modelo) e ficou para depois.
- **Cargo por famílias de título, não por frase exata.** "Desenvolvedor back-end" ao pé da letra
  eliminaria "Pessoa Desenvolvedora Fullstack" e "AI Engineer Jr.". Falsos positivos ("Programador
  de Produção", "Desenvolvedor de Negócios") são barrados explicitamente.
- **`pl` proibido sem perder PL/SQL.** O texto é limpo juntando "PL/SQL" antes de comparar.
- **Cidade na impressão digital da vaga.** Sem ela, a vaga de Itajaí sumiria se a mesma empresa
  tivesse aberto o mesmo cargo em São Paulo antes. Sem empresa conhecida, entra o link.
- **Datas sempre em UTC e com fuso** (tipo `DataUTC`): o SQLite devolve data sem fuso e o
  Postgres com fuso; o mesmo código se comporta igual nos dois.
- **Banco fora do Actions.** Cada execução começa numa máquina nova; um SQLite seria apagado
  todo dia. Produção é o Postgres do Supabase (Session pooler, porque o Actions não tem IPv6).
- **RLS em todas as tabelas.** O Supabase publica o schema `public` numa API REST com chave
  pública; com RLS e nenhuma política, ela não lê nada.
- **Lógica num lugar só.** Os comandos do bot são respondidos por uma Edge Function, mas os
  filtros e a nota ficam no Python: ele grava o texto pronto de cada comando, e a função só busca
  e devolve. A função responde só com o segredo do webhook **e** só para o meu chat.
- **Token nunca em log.** `SecretStr` na configuração, e erros de rede não repetem a URL da API do
  Telegram, que contém o token. Um teste garante.
- **Falha não perde vaga.** Se o Telegram falhar, nada é marcado como enviado e a vaga vai no
  dia seguinte; o código de saída faz o Actions avisar. Uma fonte fora do ar sozinha não é falha.
- **A nota é calculada na hora, não guardada:** mudar o perfil reordena até as vagas antigas.

## Testes

**455 testes em Python** (9 deles só rodam contra o Postgres do GitHub Actions) e **14 em
TypeScript** para a lógica da função do bot.

- Os coletores são testados **sem internet**, com respostas **reais** salvas em
  [`tests/fixtures/`](tests/fixtures/) (campos usados, descrições cortadas, e-mails e telefones removidos).
- Anúncio real lido errado vira caso de teste **antes** da correção ("Belo Horizonte ou São Paulo",
  "Tempo Determinado/5 meses", `#SANGUELARANJA` virando tag no Obsidian).
- Um teste roda as migrações do Alembic num banco novo e compara com as tabelas do código.
- Todo teste roda isolado do `.env` real: nenhum teste manda mensagem de verdade.

```powershell
pytest
node --test supabase/functions/telegram-bot/logica.test.ts
```

## Como rodar localmente

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env
alembic upgrade head
python -m buscador --listar
```

| Comando | O que faz |
| :--- | :--- |
| `python -m buscador` | Busca, guarda as novas e mostra o resumo + top 10 |
| `--listar` / `--eliminadas` | Cada vaga aprovada com a nota explicada / cada eliminada com o motivo |
| `--filtro remoto` | Só home office (também `itajai`, `itajai-regiao`, `remoto+itajai`, `todas`) |
| `--enviar` | Manda o top 10 no Telegram (segunda-feira: com o resumo da semana) |
| `--obsidian PASTA_DO_COFRE` | Grava a nota do dia em `Vagas/` |
| `python -m buscador.perfil` | Mostra o perfil carregado ou os erros dele |
| `python -m buscador.telegram` | Mostra o `TELEGRAM_CHAT_ID` de quem mandou mensagem ao bot |

## Painel de pesquisa

Um painel no navegador (Streamlit), que roda só neste PC (`localhost`, sem enviar estatísticas
de uso), para pesquisar com filtros sem esperar a mensagem do dia:

- **Vagas guardadas:** pesquisa no banco por texto (título, empresa, descrição), local, modalidade,
  nota mínima, fonte, período e status; muda o status (✅ 👀 ❌) direto na tabela.
- **Buscar agora:** consulta Gupy, Remotar e GitHub na hora com os termos escolhidos. Nada é
  gravado, então a mensagem diária não muda; as vagas que o banco já tem aparecem marcadas.
- Com o filtro do perfil desligado, mostra tudo e diz o que ele eliminaria e por quê.

```powershell
pip install -r requirements-painel.txt
streamlit run painel/app.py      # ou o atalho abrir_painel.cmd
```

O painel lê o banco do `DATABASE_URL`: com o SQLite, vê as vagas das buscas feitas no PC; com o
Supabase (Session pooler) no `.env`, vê as mesmas vagas da mensagem diária.

## Configuração em produção

Segredos do repositório (*Settings → Secrets and variables → Actions*):

| Segredo | Valor |
| :--- | :--- |
| `DATABASE_URL` | Connection string do Supabase, modo **Session pooler** |
| `TELEGRAM_TOKEN` / `TELEGRAM_CHAT_ID` | Token do bot (@BotFather) e o chat |
| `VAULT_TOKEN` (opcional) | Token *fine-grained* só do repositório do cofre do Obsidian, *Contents: Read and write* |

Função do bot: publicar `supabase/functions/telegram-bot` (`verify_jwt = false`), cadastrar nos
segredos dela `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` e `TELEGRAM_WEBHOOK_SECRET`, e ligar o webhook:

```powershell
python -m buscador.telegram webhook https://<projeto>.supabase.co/functions/v1/telegram-bot
```

## Estrutura

```
buscador/
  coletores/        base (contrato), gupy, remotar, github
  normalizar.py     modalidade, cidade e UF a partir do texto do anúncio
  modelos.py        Vaga (Pydantic): o formato único
  perfil.py         leitura e validação do perfil.yaml
  historico.py      impressão digital, gravar só as novas, fila de envio
  filtros.py        filtro por regras e filtro de modalidade/cidade
  nota.py           nota de aderência explicada
  telegram.py       mensagem, botões, webhook
  bot.py            respostas prontas dos comandos
  resumo.py         resumo da semana
  obsidian.py       nota diária no cofre
  banco.py, tabelas.py, config.py
  main.py           python -m buscador
migrations/         Alembic (3 migrações, revisadas à mão)
supabase/functions/telegram-bot/   Edge Function (index.ts + logica.ts testada)
tests/              455 testes + fixtures reais
.github/workflows/buscar-vagas.yml
```

## Stack

Python 3.13 · httpx · Pydantic · SQLAlchemy 2 + Alembic · SQLite (desenvolvimento) / Postgres do
Supabase (produção, psycopg 3) · Supabase Edge Functions (Deno/TypeScript) · API de bots do
Telegram · GitHub Actions · pytest · `node --test`

## Status

Em uso diário desde dezembro de 2026. Desenvolvido em etapas, com pelo menos um commit por etapa
(e commits próprios para as correções): o histórico mostra o processo, não só o resultado. A nota de aderência com LLM (etapa 16) está adiada.
