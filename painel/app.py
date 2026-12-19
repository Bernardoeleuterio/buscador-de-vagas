"""Painel de pesquisa de vagas — abre no navegador, roda só no seu PC.

    streamlit run painel/app.py        (ou o atalho "Buscador de Vagas" na área de trabalho)

Duas abas:
- Vagas guardadas: pesquisa com filtros nas vagas que o app já coletou (o banco do DATABASE_URL)
  e muda o status (✅ 👀 ❌), igual aos botões do Telegram.
- Buscar agora: consulta Gupy, Remotar e GitHub na hora, com o termo e os filtros escolhidos.
  Nada é gravado: a mensagem diária não muda.
"""

import os
import sys
from datetime import timedelta, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # para achar o pacote buscador
# O .env e o vagas.db ficam na pasta do projeto: vale também quando o painel é aberto pelo
# atalho da área de trabalho, que começa em outra pasta.
os.chdir(RAIZ)

from buscador.banco import criar_engine, fabrica_de_sessoes  # noqa: E402
from buscador.config import carregar_config  # noqa: E402
from buscador.filtros import filtros_de_local  # noqa: E402
from buscador.main import termos_de_busca  # noqa: E402
from buscador.painel_dados import (  # noqa: E402
    MODALIDADES,
    NOMES_DAS_MODALIDADES,
    NOMES_DOS_STATUS,
    FiltrosDoPainel,
    buscar_agora,
    fontes_guardadas,
    mudar_status,
    vagas_guardadas,
)
from buscador.perfil import PerfilInvalido, carregar_perfil  # noqa: E402

BRASILIA = timezone(timedelta(hours=-3))
FONTES = ("gupy", "remotar", "github", "solides", "inhire", "greenhouse", "lever", "trabalhabrasil")

st.set_page_config(page_title="Buscador de Vagas", page_icon="🔎", layout="wide")


@st.cache_resource
def _fabrica(url: str):
    return fabrica_de_sessoes(criar_engine(url))


def _nome_do_filtro(nome: str) -> str:
    return {
        "perfil": "Do meu perfil",
        "remoto": "Só home office",
        "todas": "Todas (sem filtro de local)",
    }.get(nome, nome.replace("+", " + ").replace("-regiao", " e região").title())


def _tabela(linhas, mostrar_motivo: bool) -> pd.DataFrame:
    dados = []
    for l in linhas:
        publicada = l.vaga.publicada_em.astimezone(BRASILIA).strftime("%d/%m") if l.vaga.publicada_em else ""
        item = {
            "id": l.id,
            "Nota": l.nota,
            "Vaga": l.vaga.titulo,
            "Empresa": l.vaga.empresa,
            "Onde": l.onde,
            "Fonte": l.fonte,
            "Publicada": publicada,
            "Status": NOMES_DOS_STATUS.get(l.status, l.status) if l.ja_guardada else "—",
            "Link": l.vaga.link,
        }
        if mostrar_motivo:
            item["Fora do perfil?"] = l.motivo or ""
        dados.append(item)
    return pd.DataFrame(dados)


def _mostrar(linhas, chave: str, sessao, mostrar_motivo: bool) -> None:
    if not linhas:
        st.info("Nenhuma vaga com esses filtros.")
        return
    tabela = _tabela(linhas, mostrar_motivo)
    editada = st.data_editor(
        tabela,
        key=f"tabela-{chave}",
        hide_index=True,
        width="stretch",
        height=min(38 * (len(tabela) + 1), 640),
        column_order=[c for c in tabela.columns if c != "id"],
        disabled=[c for c in tabela.columns if c != "Status"],
        column_config={
            "Nota": st.column_config.ProgressColumn("Nota", min_value=0, max_value=100, format="%d"),
            "Link": st.column_config.LinkColumn("Link", display_text="abrir ↗"),
            "Status": st.column_config.SelectboxColumn(
                "Status", options=[*NOMES_DOS_STATUS.values(), "—"], help="Mude aqui como no Telegram"
            ),
        },
    )
    # Status mudado na tabela -> grava no banco (só para vagas que estão no banco).
    valores = {v: k for k, v in NOMES_DOS_STATUS.items()}
    mudou = False
    for antes, depois in zip(tabela.itertuples(), editada.itertuples()):
        if antes.Status != depois.Status and depois.Status in valores and antes.id is not None and not pd.isna(antes.id):
            mudar_status(sessao, int(antes.id), valores[depois.Status])
            mudou = True
    if mudou:
        st.toast("Status salvo ✅")

    with st.expander("Ver a nota explicada e a descrição de uma vaga"):
        escolha = st.selectbox(
            "Vaga", range(len(linhas)), key=f"detalhe-{chave}",
            format_func=lambda i: f"{linhas[i].nota} · {linhas[i].vaga.titulo} — {linhas[i].vaga.empresa}",
        )
        linha = linhas[escolha]
        st.markdown(f"**Nota {linha.nota}** — {linha.detalhes}")
        if linha.motivo:
            st.warning(f"O filtro do perfil eliminaria esta vaga: {linha.motivo}")
        st.markdown(f"[Abrir a vaga ↗]({linha.vaga.link})")
        st.text(linha.vaga.descricao[:3000] or "(sem descrição)")


# --- carregar perfil e banco ----------------------------------------------------------

try:
    perfil = carregar_perfil()
except PerfilInvalido as erro:
    st.error(f"Erro no perfil.yaml: {erro}")
    st.stop()

config = carregar_config()
sessao = _fabrica(config.database_url)()
banco = "Supabase (produção)" if config.database_url.startswith("postgres") else "SQLite deste PC"

st.title("🔎 Buscador de Vagas")
st.caption(f"Banco: {banco} · perfil: {', '.join(perfil.cargos)}")

# --- filtros (barra lateral) ----------------------------------------------------------

with st.sidebar:
    st.header("Filtros")
    texto = st.text_input("Procurar no título, empresa ou descrição", placeholder="ex.: python, react, estágio")
    nomes_locais = list(filtros_de_local(perfil))
    filtro_local = st.selectbox(
        "Local", nomes_locais, index=nomes_locais.index("todas"), format_func=_nome_do_filtro
    )
    modalidades = st.multiselect(
        "Modalidade", MODALIDADES, default=list(MODALIDADES), format_func=lambda m: NOMES_DAS_MODALIDADES[m]
    )
    nota_minima = st.slider("Nota mínima", 0, 100, 0, step=5)
    regras = st.toggle(
        "Aplicar o filtro do meu perfil",
        value=True,
        help="Palavras proibidas (sênior, pleno...), nível, contrato e cargo do perfil.yaml. "
        "Desligado, mostra tudo e diz o que o filtro eliminaria.",
    )

filtros = FiltrosDoPainel(
    texto=texto,
    modalidades=set(modalidades),
    filtro_local=filtro_local,
    nota_minima=nota_minima,
    regras_do_perfil=regras,
)

aba_guardadas, aba_agora = st.tabs(["📚 Vagas guardadas", "🔎 Buscar agora"])

# --- aba: vagas guardadas -------------------------------------------------------------

with aba_guardadas:
    c1, c2, c3 = st.columns([2, 2, 1])
    filtros.dias = c1.slider(
        "Publicadas nos últimos (dias)", 1, 60, 14, key="dias-guardadas",
        help="Pela data em que a vaga foi publicada (sem essa data, a data em que o buscador a encontrou).",
    )
    disponiveis = fontes_guardadas(sessao) or list(FONTES)
    filtros.fontes = set(c2.multiselect("Fontes", disponiveis, default=disponiveis, key="fontes-guardadas"))
    status = c3.multiselect(
        "Status", list(NOMES_DOS_STATUS), default=["nova", "vista", "candidatada"],
        format_func=lambda s: NOMES_DOS_STATUS[s], key="status-guardadas",
    )
    filtros.status = set(status)
    linhas = vagas_guardadas(sessao, perfil, filtros)
    st.metric("Vagas encontradas", len(linhas))
    _mostrar(linhas, "guardadas", sessao, mostrar_motivo=not regras)

# --- aba: buscar agora ----------------------------------------------------------------

with aba_agora:
    st.write("Consulta as fontes **agora**, com o termo e os filtros da barra lateral. Nada é gravado no banco.")
    c1, c2, c3 = st.columns([3, 2, 1])
    termos_texto = c1.text_input(
        "Termos de busca (separados por vírgula)", value="desenvolvedor", key="termos-vivo",
        help="Cada termo é buscado na Gupy e filtra o que vem da Remotar e do GitHub. "
        f"Os termos da busca diária são: {', '.join(termos_de_busca(perfil))}",
    )
    fontes_vivo = set(c2.multiselect("Fontes", FONTES, default=list(FONTES), key="fontes-vivo"))
    dias_vivo = c3.number_input("Últimos dias", 1, 30, 7, key="dias-vivo")
    if st.button("🔎 Buscar agora", type="primary"):
        termos = [t for t in termos_texto.split(",") if t.strip()]
        filtros_vivo = FiltrosDoPainel(**{**filtros.__dict__, "fontes": None, "dias": dias_vivo})
        with st.spinner("Consultando as fontes (leva uns 30 segundos)..."):
            linhas_vivo, resultado = buscar_agora(perfil, termos, fontes_vivo, int(dias_vivo) * 24, filtros_vivo, sessao)
        st.session_state["vivo"] = (linhas_vivo, resultado)
    if "vivo" in st.session_state:
        linhas_vivo, resultado = st.session_state["vivo"]
        colunas = st.columns(len(resultado.fontes) + 1)
        for coluna, fonte in zip(colunas, resultado.fontes):
            coluna.metric(f"{fonte.nome} (vagas)", len(fonte.vagas) if fonte.ok else "falhou", help=fonte.erro)
        colunas[-1].metric("Passaram nos filtros", len(linhas_vivo))
        novas = sum(1 for l in linhas_vivo if not l.ja_guardada)
        st.caption(f"{novas} ainda não estão no banco (aparecem com status —).")
        _mostrar(linhas_vivo, "vivo", sessao, mostrar_motivo=not regras)
