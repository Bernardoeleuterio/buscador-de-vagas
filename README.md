# Buscador de Vagas

App que roda todo dia, busca vagas de emprego em várias fontes, filtra pelo meu perfil
(cargo, tecnologias, home office ou cidade), remove as repetidas e manda só as novas no Telegram.

> 🚧 Em desenvolvimento — Etapa 3 (modelo de vaga e normalização).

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

## Stack

- Python 3.13
- Pydantic (validação do perfil)
- PyYAML
- pytest
