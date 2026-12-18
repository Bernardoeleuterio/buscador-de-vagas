from datetime import UTC, datetime, timedelta

from buscador.historico import registrar_envio, salvar_novas
from buscador.modelos import Vaga
from buscador.perfil import Perfil
from buscador.resumo import montar_resumo_semanal, tecnologias_mais_pedidas

PERFIL = Perfil.model_validate(
    {
        "cargos": ["Desenvolvedor back-end"],
        "niveis": ["junior"],
        "tecnologias": ["Python", "React", "SQL", "Node.js"],
        "contratos": ["clt"],
        "palavras_proibidas": ["sênior"],
        "filtros": {"modalidade": ["remoto"]},
    }
)
AGORA = datetime(2026, 12, 21, 11, 0, tzinfo=UTC)  # segunda, 8h em Brasília


def _vaga(n, titulo="Desenvolvedor Python", descricao="", tags=()):
    return Vaga(
        titulo=titulo, empresa=f"Empresa {n}", link=f"https://x.com/{n}", fonte="teste",
        modalidade="remoto", descricao=descricao, tags=tags,
    )


def _salvar(sessao, vagas, coletada_em=None):
    novas = salvar_novas(sessao, vagas).novas
    for v in novas:
        v.coletada_em = coletada_em or AGORA - timedelta(days=1)
    sessao.commit()
    return novas


def test_tecnologias_contam_uma_vez_por_vaga_com_sinonimos(sessao):
    vagas = _salvar(sessao, [
        _vaga(1, "Desenvolvedor Python", "Python, Python e mais Python; Postgres"),
        _vaga(2, "Dev Node", "NodeJS e ReactJS", tags=("SQL",)),
        _vaga(3, "Desenvolvedor Java", "Java 17, Spring"),
        _vaga(4, "Dev C#", "C# e .NET"),
    ])
    contagem = dict(tecnologias_mais_pedidas(vagas, PERFIL))
    assert contagem["Python"] == 1  # citado 3 vezes na mesma vaga, conta 1
    assert contagem["Node.js"] == 1 and contagem["React"] == 1 and contagem["SQL"] == 1
    assert contagem["Java"] == 1 and contagem["C#"] == 1 and contagem[".NET"] == 1


def test_go_solto_em_texto_em_ingles_nao_conta(sessao):
    vagas = _salvar(sessao, [_vaga(1, "Desenvolvedor Python", "ready to go live with our team")])
    assert "Go" not in dict(tecnologias_mais_pedidas(vagas, PERFIL))


def test_resumo_da_semana(sessao):
    a, b, c, d = _salvar(sessao, [
        _vaga(1), _vaga(2, "Desenvolvedor React"), _vaga(3, "Desenvolvedor SQL"), _vaga(4, "Desenvolvedor Sênior"),
    ])
    _salvar(sessao, [_vaga(9)], coletada_em=AGORA - timedelta(days=10))  # fora da semana
    registrar_envio(sessao, [a, b])
    for vaga, status in ((a, "candidatada"), (b, "vista"), (c, "descartada")):
        vaga.status, vaga.status_em = status, AGORA - timedelta(hours=2)
    sessao.commit()

    texto = montar_resumo_semanal(sessao, PERFIL, AGORA)
    assert texto.startswith("📊 <b>Resumo da semana — 14/12 a 21/12</b>")
    assert "Vagas encontradas: 4 · passaram no filtro: 3 · enviadas: 2" in texto
    assert "✅ <b>Candidaturas: 1</b>" in texto
    assert '<a href="https://x.com/1">Desenvolvedor Python</a> — Empresa 1' in texto
    assert "👀 Vistas: 1 · ❌ Descartadas: 1" in texto
    assert "Mais pedidas nas vagas que passaram:</b> Python (1), React (1), SQL (1)" in texto


def test_resumo_de_semana_vazia(sessao):
    texto = montar_resumo_semanal(sessao, PERFIL, AGORA)
    assert "Vagas encontradas: 0" in texto and "Candidaturas: 0" in texto
    assert "Nenhuma vaga passou no filtro esta semana." in texto


def test_resumo_lista_no_maximo_10_candidaturas(sessao):
    vagas = _salvar(sessao, [_vaga(n) for n in range(12)])
    for v in vagas:
        v.status, v.status_em = "candidatada", AGORA - timedelta(hours=1)
    sessao.commit()
    texto = montar_resumo_semanal(sessao, PERFIL, AGORA)
    assert texto.count("  • <a href") == 10 and "… e mais 2" in texto
