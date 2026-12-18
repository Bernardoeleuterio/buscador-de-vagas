# Buscador de Vagas

App que roda todo dia, busca vagas de emprego em várias fontes, filtra pelo meu perfil
(cargo, tecnologias, home office ou cidade), remove as repetidas e manda só as novas no Telegram.

> 🚧 Em desenvolvimento — Etapa 5 (coletor da Gupy).

## Como rodar localmente

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
```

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
| Repositórios de vagas do GitHub (`backend-br/vagas`, `frontendbr/vagas`, `react-brasil/vagas`) | API do GitHub (issues abertas) | Lê o título `[Local] Cargo na Empresa` e usa as etiquetas (nível, contrato, modalidade) |

```powershell
python -m buscador.coletores.gupy     # vagas da Gupy dos últimos 7 dias (cargos do perfil)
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
- pytest
