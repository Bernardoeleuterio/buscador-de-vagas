# Buscador de Vagas

App que roda todo dia, busca vagas de emprego em várias fontes, filtra pelo meu perfil
(cargo, tecnologias, home office ou cidade), remove as repetidas e manda só as novas no Telegram.

> 🚧 Em desenvolvimento — Etapa 1 (fundação do projeto).

## Como rodar localmente

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
```

## Stack

- Python 3.13
- pytest
