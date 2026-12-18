"""Roda todas as fontes de vagas e mostra o resumo: `python -m buscador`."""

import argparse
import logging
from pathlib import Path
import sys
import time
from datetime import UTC, datetime, timedelta, timezone
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from buscador.banco import criar_engine, fabrica_de_sessoes
from buscador.coletores.base import Coletor
from buscador.coletores.empresas import (
    EMPRESAS_INHIRE,
    ColetorGreenhouse,
    ColetorInhire,
    ColetorLever,
    empresas_inhire_dos_links,
)
from buscador.coletores.github import ColetorGitHub
from buscador.coletores.gupy import ColetorGupy
from buscador.coletores.remotar import CATEGORIAS_POR_FAMILIA, ColetorRemotar
from buscador.coletores.solides import ColetorSolides
from buscador.coletores.trabalhabrasil import ColetorTrabalhaBrasil
from buscador.bot import montar_respostas, salvar_respostas
from buscador.resumo import montar_resumo_semanal
from buscador.config import carregar_config
from buscador.filtros import FiltroDeRegras, ResultadoFiltro, familias_do_perfil, filtros_de_local, juntar
from buscador.historico import ResultadoGravacao, registrar_envio, salvar_novas, vagas_nao_enviadas
from buscador.modelos import Vaga
from buscador.normalizar import ESTADOS, normalizar_texto
from buscador.nota import CalculadoraDeNota, VagaComNota
from buscador.obsidian import salvar_nota
from buscador.perfil import CAMINHO_PADRAO, Perfil, PerfilInvalido, carregar_perfil
from buscador.tabelas import VagaDB
from buscador.telegram import ErroTelegram, Telegram, montar_mensagens

log = logging.getLogger("buscador")

# Termos amplos somados aos cargos do perfil. A busca da Gupy é literal e casa pedaço
# de palavra; é melhor buscar amplo e deixar o filtro de cargo (Etapa 9) limpar.
TERMOS_GERAIS = ("desenvolvedor",)
TERMOS_POR_NIVEL = {"estagio": "estágio", "junior": "júnior", "trainee": "trainee"}


@dataclass
class ResultadoFonte:
    nome: str
    vagas: list[Vaga] = field(default_factory=list)
    erro: str | None = None
    segundos: float = 0.0

    @property
    def ok(self) -> bool:
        return self.erro is None


@dataclass
class ResultadoColeta:
    fontes: list[ResultadoFonte]

    @property
    def vagas(self) -> list[Vaga]:
        return [v for f in self.fontes for v in f.vagas]

    @property
    def falhas(self) -> list[ResultadoFonte]:
        return [f for f in self.fontes if not f.ok]

    @property
    def tudo_falhou(self) -> bool:
        return bool(self.fontes) and len(self.falhas) == len(self.fontes)


def termos_de_busca(perfil: Perfil) -> list[str]:
    """Cargos do perfil + termos gerais + um termo por nível (estágio, júnior, trainee)."""
    termos = [*perfil.cargos, *TERMOS_GERAIS]
    termos += [TERMOS_POR_NIVEL[n] for n in perfil.niveis if n in TERMOS_POR_NIVEL]
    # Sem repetir, ignorando maiúsculas: "Desenvolvedor" e "desenvolvedor" são a mesma busca.
    vistos: dict[str, str] = {}
    for termo in termos:
        vistos.setdefault(termo.casefold(), termo)
    return list(vistos.values())


def categorias_da_remotar(perfil: Perfil) -> list[int]:
    """Categorias da Remotar para as famílias de cargo do perfil (Programação, Dados)."""
    familias = familias_do_perfil(perfil.cargos)
    return [cat for familia, cat in CATEGORIAS_POR_FAMILIA.items() if familia in familias]


def montar_coletores(
    perfil: Perfil, empresas_inhire: Sequence[str] = (), links_guardados: Sequence[str] = ()
) -> list[Coletor]:
    """As fontes configuradas a partir do perfil.

    A ordem importa: quando a mesma vaga vem de duas fontes, fica a primeira (Etapa 8).
    A Gupy vem antes porque traz cidade e modalidade estruturadas; as fontes da Etapa 23
    (Sólides e páginas de empresas) vêm depois das que já existiam.
    `empresas_inhire`: empresas achadas em links de vagas antigas, somadas à lista inicial.
    `links_guardados`: vagas locais já no banco, para a Trabalha Brasil não abrir de novo.
    """
    estados = [perfil.filtros.estado] if perfil.filtros.estado else []
    termos = termos_de_busca(perfil)
    coletores: list[Coletor] = [ColetorGupy(termos=termos, estados=estados)]
    categorias = categorias_da_remotar(perfil)
    if categorias:
        coletores.append(ColetorRemotar(categorias=categorias))
    coletores.append(ColetorGitHub())
    coletores.append(ColetorSolides(termos=termos))
    coletores.append(ColetorInhire(empresas=[*EMPRESAS_INHIRE, *empresas_inhire]))
    coletores.append(ColetorGreenhouse())
    coletores.append(ColetorLever())
    # Vagas presenciais de empresas da cidade e da região (só com cidades no perfil).
    cidades = perfil.filtros.todas_cidades
    if cidades:
        uf = ESTADOS.get(normalizar_texto(perfil.filtros.estado or ""), "SC")
        coletores.append(ColetorTrabalhaBrasil(cidades=cidades, uf=uf, ja_vistos=links_guardados))
    return coletores


def links_da_trabalhabrasil(sessao: Session) -> list[str]:
    return list(sessao.scalars(select(VagaDB.link).where(VagaDB.fonte == "trabalhabrasil")))


def empresas_inhire_conhecidas(sessao: Session) -> list[str]:
    """Empresas da InHire que já apareceram em links de vagas (pela Remotar, por exemplo)."""
    links = sessao.scalars(select(VagaDB.link).where(VagaDB.link.like("%.inhire.app/%"))).all()
    return empresas_inhire_dos_links(links)


def coletar(
    coletores: Sequence[Coletor], relogio: Callable[[], float] = time.perf_counter
) -> ResultadoColeta:
    """Roda cada fonte isolada: se uma quebrar, por qualquer motivo, as outras continuam."""
    fontes = []
    for coletor in coletores:
        inicio = relogio()
        try:
            vagas = coletor.buscar()
            resultado = ResultadoFonte(coletor.nome, vagas=vagas)
        except Exception as erro:  # noqa: BLE001 — isolar a fonte é o objetivo aqui
            # Qualquer erro (rede, site mudou, bug no coletor) fica só nesta fonte.
            log.exception("fonte %s falhou", coletor.nome)
            resultado = ResultadoFonte(coletor.nome, erro=f"{type(erro).__name__}: {erro}")
        resultado.segundos = relogio() - inicio
        log.info("%s: %d vaga(s) em %.1f s", coletor.nome, len(resultado.vagas), resultado.segundos)
        fontes.append(resultado)
    return ResultadoColeta(fontes)


class BancoNaoPreparado(Exception):
    """O banco existe mas as tabelas ainda não foram criadas pelo Alembic."""


def abrir_sessao(url: str) -> Session:
    engine = criar_engine(url)
    if not inspect(engine).has_table(VagaDB.__tablename__):
        engine.dispose()
        raise BancoNaoPreparado(
            "as tabelas do banco não existem; rode `alembic upgrade head` antes"
        )
    return fabrica_de_sessoes(engine)()


_NOMES_DAS_REGRAS = {
    "palavra": "palavra proibida",
    "cargo": "cargo fora do perfil",
    "nivel": "nível",
    "contrato": "contrato",
    "empresa": "empresa ignorada",
    "local": "modalidade/cidade",
}


def resumo(
    resultado: ResultadoColeta,
    gravacao: ResultadoGravacao | None = None,
    filtro: ResultadoFiltro | None = None,
    nome_do_filtro: str = "perfil",
) -> str:
    linhas = ["Resumo da coleta:"]
    for f in resultado.fontes:
        if f.ok:
            linhas.append(f"  ✅ {f.nome:<8} {len(f.vagas):>4} vaga(s)   {f.segundos:5.1f} s")
        else:
            linhas.append(f"  ❌ {f.nome:<8}  falhou    {f.segundos:5.1f} s — {f.erro}")
    total = len(resultado.vagas)
    linhas.append(f"  Total: {total} vaga(s) de {len(resultado.fontes)} fonte(s)")
    if gravacao is not None:
        partes = [f"Novas: {len(gravacao.novas)}", f"já vistas antes: {gravacao.ja_vistas}"]
        if gravacao.repetidas:
            partes.append(f"repetidas entre fontes: {gravacao.repetidas}")
        if gravacao.quase_iguais:
            partes.append(f"quase iguais a outra: {gravacao.quase_iguais}")
        linhas.append("  " + " · ".join(partes))
    if filtro is not None:
        na_fila = len(filtro.aprovadas) + len(filtro.eliminadas)
        linhas.append(
            f"  Fila de envio: {na_fila} vaga(s) → {len(filtro.aprovadas)} passam no filtro"
            f" (local: {nome_do_filtro})"
        )
        if filtro.eliminadas:
            motivos = " · ".join(
                f"{_NOMES_DAS_REGRAS.get(regra, regra)}: {n}"
                for regra, n in filtro.por_regra().most_common()
            )
            linhas.append(f"  Eliminadas: {motivos}")
    if resultado.falhas:
        nomes = ", ".join(f.nome for f in resultado.falhas)
        linhas.append(f"  ⚠️  Fonte(s) com falha: {nomes}")
    return "\n".join(linhas)


TOP = 10
NOTA_DO_ALERTA = 70  # --alerta: só vagas novas a partir desta nota
# Só entram na fila as vagas coletadas nos últimos 7 dias: as eliminadas pelo filtro
# nunca saem da fila, e sem limite ela cresceria (e seria filtrada) para sempre.
JANELA_DA_FILA = timedelta(days=7)
BRASILIA = timezone(timedelta(hours=-3))  # sem horário de verão desde 2019; evita depender do tzdata no Windows


def _onde(v: Vaga | VagaDB) -> str:
    if v.modalidade == "nao_informado":
        return f"⚠️ modalidade não informada{' · ' + v.cidade if v.cidade else ''}"
    return v.modalidade if not v.cidade else f"{v.modalidade} · {v.cidade}/{v.uf or '?'}"


def _top(ordenadas: list[VagaComNota], quantas: int = TOP) -> str:
    if not ordenadas:
        return "Nenhuma vaga passou no filtro."
    linhas = [f"Top {min(quantas, len(ordenadas))} por nota:"]
    for c in ordenadas[:quantas]:
        v = c.vaga
        linhas.append(f"  {c.nota.total:>3}  {v.titulo} — {v.empresa} [{_onde(v)}]")
    return "\n".join(linhas)


def _listar_com_nota(ordenadas: list[VagaComNota]) -> str:
    linhas = []
    for c in ordenadas:
        v = c.vaga
        linhas.append(
            f"- [{c.nota.total}] {v.titulo} — {v.empresa} [{_onde(v)}] ({v.fonte})\n"
            f"  {v.link}\n  " + "; ".join(c.nota.detalhes)
        )
    return "\n".join(linhas)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m buscador", description=__doc__)
    parser.add_argument(
        "--listar",
        action="store_true",
        help="mostra todas as vagas que passaram no filtro, com a nota explicada",
    )
    parser.add_argument(
        "--eliminadas", action="store_true", help="mostra as vagas eliminadas e o motivo de cada uma"
    )
    parser.add_argument("--perfil", default=CAMINHO_PADRAO, help="caminho do perfil.yaml")
    parser.add_argument(
        "--filtro",
        default="perfil",
        help="filtro de modalidade/cidade: perfil (padrão), remoto, itajai, itajai-regiao, "
        "remoto+itajai, remoto+itajai-regiao ou todas (os nomes seguem a 1ª cidade do perfil)",
    )
    parser.add_argument(
        "--enviar", action="store_true", help="manda o top do dia no Telegram e marca as vagas como enviadas"
    )
    parser.add_argument(
        "--resumo",
        action="store_true",
        help="com --enviar, manda também o resumo da semana (sem isso, ele vai só às segundas)",
    )
    parser.add_argument(
        "--alerta",
        action="store_true",
        help=f"com --enviar, manda só as vagas NOVAS desta busca com nota a partir de {NOTA_DO_ALERTA} "
        "(sem mensagem se não houver nenhuma) e sem o resumo da semana",
    )
    parser.add_argument(
        "--obsidian",
        metavar="PASTA_DO_COFRE",
        help="grava a nota do dia em PASTA_DO_COFRE/Vagas/AAAA-MM-DD.md com as vagas novas que passaram no filtro",
    )
    parser.add_argument("-v", "--verboso", action="store_true", help="mostra o log de cada fonte")
    args = parser.parse_args(argv)

    sys.stdout.reconfigure(errors="replace")  # títulos com emoji em terminais antigos
    logging.basicConfig(
        level=logging.INFO if args.verboso else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    try:
        perfil = carregar_perfil(args.perfil)
    except PerfilInvalido as erro:
        print(f"Erro no perfil: {erro}", file=sys.stderr)
        return 2

    filtros = filtros_de_local(perfil)
    filtro_local = filtros.get(args.filtro.strip().lower())
    if filtro_local is None:
        print(
            f"Filtro desconhecido: {args.filtro!r}. Opções: {', '.join(filtros)}",
            file=sys.stderr,
        )
        return 2

    if args.obsidian and not Path(args.obsidian).is_dir():
        print(f"Pasta do cofre não encontrada: {args.obsidian}", file=sys.stderr)
        return 2

    config = carregar_config()
    telegram = None
    if args.enviar:
        if not config.telegram_configurado:
            print(
                "Para --enviar, defina TELEGRAM_TOKEN e TELEGRAM_CHAT_ID no .env "
                "(o chat_id sai de `python -m buscador.telegram`).",
                file=sys.stderr,
            )
            return 2
        telegram = Telegram(config.telegram_token.get_secret_value(), config.telegram_chat_id)

    # O banco é conferido antes da coleta: não adianta ler 12 páginas da Gupy
    # para descobrir no fim que não há onde guardar.
    try:
        sessao = abrir_sessao(config.database_url)
    except BancoNaoPreparado as erro:
        print(f"Erro no banco: {erro}", file=sys.stderr)
        return 2

    codigo = 0
    with sessao:
        resultado = coletar(
            montar_coletores(perfil, empresas_inhire_conhecidas(sessao), links_da_trabalhabrasil(sessao))
        )
        gravacao = salvar_novas(sessao, resultado.vagas)
        ids_novos = {v.id for v in gravacao.novas}
        # O banco guarda tudo o que foi coletado; o filtro roda sobre a fila de envio.
        # Assim, mudar o perfil vale também para as vagas que já estavam guardadas.
        fila = vagas_nao_enviadas(sessao, coletadas_desde=datetime.now(UTC) - JANELA_DA_FILA)
        regras = FiltroDeRegras(perfil).aplicar(fila)
        filtro = juntar(regras, filtro_local.aplicar(regras.aprovadas))
        ordenadas = CalculadoraDeNota(perfil).ordenar(filtro.aprovadas)
        if args.listar and ordenadas:
            print(_listar_com_nota(ordenadas) + "\n")
        if args.eliminadas and filtro.eliminadas:
            print("\n".join(f"- {e.vaga.titulo} — {e.vaga.empresa}\n  ✗ {e.motivo}" for e in filtro.eliminadas) + "\n")
        print(resumo(resultado, gravacao, filtro, filtro_local.nome))
        print("\n" + _top(ordenadas))

        if telegram is not None:
            dia = datetime.now(BRASILIA).date()
            if args.alerta:
                top = [c for c in ordenadas if c.vaga.id in ids_novos and c.nota.total >= NOTA_DO_ALERTA][:TOP]
                mensagens = montar_mensagens(top, dia, alerta=True)
            else:
                top = ordenadas[:TOP]
                mensagens = montar_mensagens(top, dia, total_aprovadas=len(ordenadas))
            try:
                for mensagem in mensagens:
                    telegram.enviar(mensagem.texto, mensagem.teclado)
            except ErroTelegram as erro:
                # Nada é marcado como enviado: as vagas continuam na fila para amanhã.
                print(f"\n❌ Telegram: {erro}", file=sys.stderr)
                codigo = 1
            else:
                registrar_envio(sessao, [c.vaga for c in top])
                print(f"\n📨 Enviado no Telegram: {len(top)} vaga(s)")
                # Segunda-feira (ou --resumo): o resumo da semana vai junto. No alerta, nunca.
                if not args.alerta and (args.resumo or dia.weekday() == 0):
                    try:
                        telegram.enviar(montar_resumo_semanal(sessao, perfil, datetime.now(UTC)))
                        print("📊 Resumo da semana enviado")
                    except ErroTelegram as erro:
                        print(f"\n❌ Telegram (resumo): {erro}", file=sys.stderr)
                        codigo = 1

        if args.obsidian:
            # Só as vagas NOVAS desta execução: cada vaga aparece em uma nota só, no dia
            # em que foi encontrada (a fila do Telegram pode repetir sobras de outros dias).
            calculadora = CalculadoraDeNota(perfil)
            regras_novas = FiltroDeRegras(perfil).aplicar(gravacao.novas)
            do_dia = calculadora.ordenar(filtro_local.aplicar(regras_novas.aprovadas).aprovadas)
            caminho, escritas = salvar_nota(args.obsidian, datetime.now(BRASILIA).date(), do_dia)
            print(f"\n📝 Obsidian: {escritas} vaga(s) em {caminho}")

        # Respostas prontas dos comandos do bot (/remoto, /itajai...), lidas pela função
        # do Supabase quando você manda um comando. Atualizadas a cada execução.
        salvar_respostas(sessao, montar_respostas(sessao, perfil, datetime.now(UTC)))
    sessao.get_bind().dispose()  # fecha o arquivo/conexão do banco (depois de fechar a sessão)
    # Código de saída 1 se nenhuma fonte funcionou ou se o Telegram falhou: o GitHub Actions
    # marca a execução como falha e avisa. Uma fonte fora do ar sozinha não é motivo para isso.
    return 1 if resultado.tudo_falhou else codigo
