# Buscador de Vagas

App que roda todo dia, busca vagas de emprego em várias fontes, filtra pelo meu perfil
(cargo, tecnologias, home office ou cidade), remove as repetidas e manda só as novas no Telegram.

> 🚧 Em desenvolvimento — Etapa 18 (mais fontes).

[![Buscar vagas](https://github.com/Bernardoeleuterio/buscador-de-vagas/actions/workflows/buscar-vagas.yml/badge.svg)](https://github.com/Bernardoeleuterio/buscador-de-vagas/actions/workflows/buscar-vagas.yml)

## Como rodar localmente

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
```

## Rodar a busca

```powershell
alembic upgrade head          # uma vez: cria as tabelas do banco
python -m buscador            # roda todas as fontes, guarda as vagas novas e mostra o resumo
python -m buscador --listar   # todas as vagas que passaram, com link e a nota explicada
python -m buscador --eliminadas  # mostra as eliminadas e o motivo de cada uma
python -m buscador --filtro remoto        # só home office
python -m buscador --filtro itajai        # só vagas presenciais/híbridas em Itajaí
python -m buscador --enviar   # manda o top 10 do dia no Telegram
python -m buscador --obsidian "C:\caminho\do\cofre"   # grava Vagas/AAAA-MM-DD.md no cofre
python -m buscador -v         # mostra o log de cada requisição
```

Primeira execução e, logo depois, a segunda:

```
Resumo da coleta:
  ✅ gupy       41 vaga(s)    22.4 s
  ✅ github      2 vaga(s)     1.7 s
  Total: 43 vaga(s) de 2 fonte(s)
  Novas: 40 · já vistas antes: 0 · repetidas entre fontes: 3
  Fila de envio: 40 vaga(s) → 7 passam no filtro (local: perfil)
  Eliminadas: palavra proibida: 18 · cargo fora do perfil: 13 · nível: 1 · modalidade/cidade: 1

Top 7 por nota:
   82  Desenvolvedor(a) Full Stack – IA (Python / LangGraph) — Coodesh [remoto]
   52  Desenvolvedor(a) Full Stack - PJ — Ativa GR [remoto]
   47  DESENVOLVEDOR FRONT-END REACT — VENHA SER #SANGUELARANJA [remoto]
   27  22793-Desenvolvedor Java - Full Stack — Hitss Brasil [remoto]
   ...

  ...
  Novas: 0 · já vistas antes: 40 · repetidas entre fontes: 3
```

Cada vaga ganha uma impressão digital (`id_hash`) de empresa + título + cidade, sem acento,
pontuação ou maiúsculas. A mesma vaga em duas fontes (ou publicada duas vezes pela empresa)
vira um registro só, e uma vaga já vista nunca volta como novidade. Quem ainda não foi
enviada continua na fila: se o envio falhar num dia, ela vai no dia seguinte.

Os termos de busca saem do perfil (cargos + `desenvolvedor` + um termo por nível: `estágio`, `júnior`,
`trainee`) e as vagas híbridas/presenciais são buscadas no `estado` do perfil.

Cada fonte roda isolada: se uma cair (rede, site mudou, erro no código), as outras continuam e o
resumo mostra qual falhou. O programa só sai com código 1 se **nenhuma** fonte funcionar, e com 2 se o
perfil estiver inválido ou o banco não tiver as tabelas.

## Filtro por regras

[`buscador/filtros.py`](buscador/filtros.py) elimina o que obviamente não serve, sempre com o motivo,
sem LLM. As regras, na ordem:

1. **Empresa ignorada** (`empresas_ignoradas` do perfil).
2. **Palavra proibida no título**, por palavra inteira e sem diferenciar acento: `sr` elimina
   "Desenvolvedor Sr." mas não "SRV"; `pl` elimina "Desenvolvedor PL" mas não "PL/SQL".
3. **Nível pelas etiquetas da fonte** (`Pleno`, `Especialista`...) fora dos `niveis` do perfil.
4. **Contrato pelas etiquetas** (`Autônomo`, `Banco de talentos`...) fora dos `contratos` do perfil.
5. **Cargo**: cada cargo do perfil ativa uma família de títulos ("Desenvolvedor back-end" reconhece
   `developer`, `programador`, `software engineer`, `full stack`, `estágio em TI`...). Títulos de outra
   área que parecem do cargo ("Programador de Produção", "Desenvolvedor de Negócios") são barrados.

Depois das regras vem o **filtro de modalidade e cidade** (`--filtro`):

| Filtro | O que passa |
| :--- | :--- |
| `perfil` (padrão) | O que está no `perfil.yaml`: hoje, remoto + Itajaí e região |
| `remoto` | Só home office, de qualquer lugar |
| `itajai` | Só presencial/híbrido em Itajaí |
| `itajai-regiao` | Presencial/híbrido em Itajaí, Balneário Camboriú, Navegantes, Camboriú e Brusque |
| `remoto+itajai` / `remoto+itajai-regiao` | As duas coisas juntas |
| `todas` | Sem filtro de local |

Os nomes seguem a primeira cidade do perfil. Híbrida em outra cidade **não** conta como remota.
Vaga sem modalidade informada não some: passa com aviso ⚠️ se estiver numa das cidades, ou se não
disser a cidade e o filtro aceitar remoto (pode ser remota).

Os filtros rodam sobre a fila de envio, não na hora de guardar: mudar o perfil vale também para as
vagas já guardadas.

## Rodando todo dia (GitHub Actions)

O workflow [`.github/workflows/buscar-vagas.yml`](.github/workflows/buscar-vagas.yml) roda todo dia
às 8h de Brasília (11h UTC), sem o PC ligado:

1. **testes** — a suíte inteira, incluindo testes contra um **Postgres de verdade** (serviço do
   Actions), já que produção é Postgres. Se algum quebrar, nada é buscado nem enviado.
2. **buscar** — confere os segredos, roda `alembic upgrade head` no banco de produção e
   `python -m buscador --enviar`.

A cada push só os testes rodam. Para buscar na hora: aba **Actions → Buscar vagas → Run workflow**.

Configuração (uma vez), em **Settings → Secrets and variables → Actions → New repository secret**:

| Segredo | Valor |
| :--- | :--- |
| `DATABASE_URL` | Connection string do Supabase, modo **Session pooler** (o Actions não fala IPv6, e a conexão direta do Supabase é só IPv6) |
| `TELEGRAM_TOKEN` | Token do bot (@BotFather) |
| `TELEGRAM_CHAT_ID` | Seu chat, de `python -m buscador.telegram` |

O banco de produção precisa ficar fora do Actions: cada execução começa numa máquina nova, e um
SQLite seria apagado no fim. O passo de conferência recusa um `DATABASE_URL` que não seja Postgres.

## Mensagem no Telegram

Com `--enviar`, o top 10 do dia vai para o Telegram, uma vaga por bloco com a nota, o link,
a empresa e o local (🏠 remoto · 📍 cidade · ⚠️ modalidade não informada). Sem vaga nova,
chega um aviso curto. As vagas enviadas saem da fila; as que passaram mas ficaram fora do
top 10 vão no dia seguinte. Se o Telegram falhar, nada é marcado como enviado.

Configuração (uma vez):

1. Crie o bot no **@BotFather** (`/newbot`) e coloque o token no `.env`: `TELEGRAM_TOKEN=...`
2. Mande um "oi" para o bot e descubra o seu chat:
   ```powershell
   python -m buscador.telegram   # mostra TELEGRAM_CHAT_ID=...
   ```
3. Coloque `TELEGRAM_CHAT_ID=...` no `.env`.

O token nunca aparece em log ou mensagem de erro (nem quando a rede falha).

## Nota diária no Obsidian

Com `--obsidian PASTA_DO_COFRE`, as vagas **novas** do dia que passaram no filtro vão para
`Vagas/AAAA-MM-DD.md`, em checklist (marque `[x]` ao se candidatar), com nota, link, empresa,
local e a explicação da nota. A nota tem propriedades YAML e links para o diário do dia e para
a nota do projeto.

- Só cria arquivos dentro de `Vagas/`: nunca edita o diário nem outras notas.
- Rodou duas vezes no mesmo dia? Só as vagas que faltavam são acrescentadas; as caixas já
  marcadas ficam como estão.
- `#palavra` em nome de empresa é escapado, para não virar tag no Obsidian.

No GitHub Actions, com o segredo `VAULT_TOKEN` (token com acesso **só** ao repositório do cofre,
permissão *Contents: Read and write*), o workflow baixa o cofre, grava a nota e faz o commit.
O plugin Obsidian Git do PC puxa sozinho. Sem esse segredo, a busca roda normalmente, sem a nota.

## Comandos do bot

| Comando | Responde com |
| :--- | :--- |
| `/vagas` | As melhores vagas da semana, com o filtro do perfil |
| `/remoto` | Só home office |
| `/itajai` | Só Itajaí (o nome segue a 1ª cidade do perfil) |
| `/regiao` | Itajaí e região |
| `/todas` | Todas, sem filtro de local |
| `/semana` | Resumo da semana: vagas encontradas, candidaturas e tecnologias mais pedidas |
| `/ajuda` | A lista de comandos (qualquer mensagem que não é comando também) |

Cada comando mostra as 10 melhores vagas dos últimos 7 dias, enviadas ou não.

**Como funciona:** toda a lógica (filtros e nota) fica no Python. A cada execução, o app monta o
texto de cada comando e guarda na tabela `respostas_bot`. Uma Edge Function do Supabase
([`supabase/functions/telegram-bot`](supabase/functions/telegram-bot/index.ts)) recebe as mensagens
do Telegram por webhook, procura o comando nessa tabela e responde na hora. Ela só responde se o
pedido trouxer o segredo do webhook **e** vier do seu chat; o bot não fala com estranhos.

No Postgres, as tabelas têm RLS ligado e nenhuma política: a API REST pública do Supabase não lê
nada. O app (conexão direta) e a função (chave secreta) continuam com acesso.

Configuração (uma vez, depois do projeto no Supabase):

1. Gere um segredo e coloque em `TELEGRAM_WEBHOOK_SECRET` no `.env`:
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. Publique a função (`supabase functions deploy telegram-bot`) e cadastre nos segredos dela
   (*Edge Functions → Secrets*): `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` e `TELEGRAM_WEBHOOK_SECRET`.
3. Ligue o bot à função e registre o menu de comandos:
   ```powershell
   python -m buscador.telegram webhook https://<projeto>.supabase.co/functions/v1/telegram-bot
   ```

## Status de candidatura

Na mensagem diária, cada vaga tem um número e uma linha de botões com o mesmo número:
**✅ me candidatei · 👀 vi · ❌ descartar**. O clique vai para a função do Supabase, que grava o
status da vaga (`vagas.status`) e marca o botão escolhido com "•". Clicar de novo desfaz.

- Vaga **descartada** sai dos comandos (`/vagas`, `/remoto`...) na próxima atualização.
- Vaga **candidatada** aparece com "✅ candidatei" nos comandos.
- Toda **segunda-feira** o resumo da semana vai junto com a mensagem do dia (e está sempre
  em `/semana`): vagas encontradas, quantas passaram, candidaturas com link, vistas,
  descartadas e as tecnologias mais pedidas nas vagas que passaram no filtro.

## Nota de aderência

[`buscador/nota.py`](buscador/nota.py) dá a cada vaga que passou no filtro uma nota de 0 a 100,
explicada ponto a ponto (`--listar` mostra os detalhes):

| Parte | Pontos |
| :--- | :--- |
| Tecnologias do perfil | +20 cada no título/etiquetas, +10 só na descrição (até 60); −15 por tecnologia principal fora do perfil no título/etiquetas, como Java ou .NET (até −30) |
| Nível | +25 estágio/júnior/trainee; +10 não informado; −15 se a descrição fala em sênior/pleno e não em júnior |
| Local | +15 na cidade principal; +12 na região ou remoto; +5 sem modalidade informada |

```
82  Desenvolvedor(a) Full Stack – IA (Python / LangGraph) — Coodesh
    +60 tecnologias no título/etiquetas: Python; tecnologias na descrição: FastAPI, TypeScript,
    React, Next.js, PostgreSQL; +10 nível não informado; +12 remoto
```

A nota é calculada na hora, não guardada no banco: mudar o perfil reordena também as vagas antigas.

## Banco de dados

Duas tabelas ([`buscador/tabelas.py`](buscador/tabelas.py)): `vagas` (toda vaga já vista, com
`id_hash` único para barrar repetidas) e `envios` (o que já foi mandado e por qual canal).

- **Desenvolvimento:** SQLite local (`vagas.db`, fora do Git).
- **Produção:** Postgres do Supabase. O GitHub Actions não guarda arquivos entre execuções,
  então o banco precisa morar fora dele. Trocar é só mudar o `DATABASE_URL`.

```powershell
alembic upgrade head   # cria/atualiza as tabelas no banco do DATABASE_URL
```

Datas são sempre gravadas e lidas em UTC, com fuso, nos dois bancos (tipo `DataUTC`).
Um teste confere que as migrações do Alembic criam exatamente as tabelas do código.

## Perfil de busca

Tudo o que o app filtra vem do [`perfil.yaml`](perfil.yaml): cargos, níveis, tecnologias,
tipos de contrato, palavras que eliminam a vaga e o filtro de local (remoto e/ou cidades).

O arquivo é validado com Pydantic antes de qualquer busca: valor errado (`remotto`),
chave com erro de digitação (`cidade` em vez de `cidades`) ou lista obrigatória vazia
param o app com uma mensagem clara, em vez de ele rodar filtrando errado em silêncio.

```powershell
python -m buscador.perfil   # mostra o perfil carregado ou os erros encontrados
```

## Formato único de vaga

Toda fonte vira um `Vaga` ([`buscador/modelos.py`](buscador/modelos.py)). Como cada site escreve
o local e a modalidade de um jeito, [`buscador/normalizar.py`](buscador/normalizar.py) padroniza:

| Anúncio | `modalidade` | `cidade` | `uf` |
| :--- | :--- | :--- | :--- |
| `Desenvolvedor Python Júnior (Remoto)` | `remoto` | — | — |
| `Híbrido - Itajaí/SC` | `hibrido` | `itajai` | `SC` |
| `ITAJAÍ, Santa Catarina` | `nao_informado` | `itajai` | `SC` |
| `On-site - Brusque, SC` | `presencial` | `brusque` | `SC` |

A cidade fica sem acento e em minúsculas, então "Itajaí", "ITAJAI" e "itajai" contam igual nos filtros.
Datas são guardadas em UTC.

## Fontes de vagas

Cada fonte é um coletor com a mesma interface (`buscar() -> list[Vaga]`), em [`buscador/coletores/`](buscador/coletores/).

| Fonte | Como | Observação |
| :--- | :--- | :--- |
| **Gupy** (fonte principal) | Página pública de busca do portal (`portal.gupy.io/job-search/...`), lendo o bloco `__NEXT_DATA__` | Cada termo é buscado 2 vezes: vagas remotas (Brasil todo) e vagas no estado escolhido. Modalidade, cidade e contrato vêm estruturados |
| **Remotar** | API JSON do site (`api.remotar.com.br/jobs`), categorias Programação e Data Science conforme os cargos do perfil | Vagas remotas no Brasil, ~200 por semana. Etiquetas trazem nível e contrato. Vagas republicadas da Gupy são ignoradas (a Gupy já é fonte) |
| Repositórios de vagas do GitHub (`backend-br/vagas`, `frontendbr/vagas`, `react-brasil/vagas`) | API do GitHub (issues abertas) | Lê o título `[Local] Cargo na Empresa` e usa as etiquetas (nível, contrato, modalidade) |

```powershell
python -m buscador.coletores.gupy     # vagas da Gupy dos últimos 7 dias (cargos do perfil)
python -m buscador.coletores.remotar  # vagas da Remotar dos últimos 7 dias
python -m buscador.coletores.github   # vagas dos repositórios do GitHub dos últimos 7 dias
```

> **Sobre a Gupy:** não existe API pública documentada. O endpoint JSON antigo saiu do ar,
> e o outro endereço usado pelo site se chama `private-api`, então não é usado aqui. O coletor lê a mesma
> página pública que qualquer pessoa abre no navegador (o `robots.txt` do portal libera tudo),
> com 1 segundo de pausa entre as páginas. Se a Gupy mudar a página, o coletor avisa com uma
> mensagem clara e as outras fontes continuam.

Sem token, a API do GitHub permite 60 requisições por hora, o que é suficiente para uso diário.
Com `GITHUB_TOKEN` definido (no GitHub Actions ele já existe), o limite sobe para 5.000.

## Stack

- Python 3.13
- Pydantic (validação do perfil)
- PyYAML
- httpx
- SQLAlchemy 2 + Alembic (SQLite / Postgres com psycopg 3)
- GitHub Actions (agendamento diário + Postgres nos testes)
- pytest
