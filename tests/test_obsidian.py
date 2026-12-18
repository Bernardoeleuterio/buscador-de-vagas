from datetime import date

import pytest

from buscador.modelos import Vaga
from buscador.nota import Nota, VagaComNota
from buscador.obsidian import caminho_da_nota, linha_da_vaga, montar_nota, salvar_nota

DIA = date(2026, 12, 19)


def _item(nota=82, titulo="Desenvolvedor Python", link="https://x.com/1", modalidade="remoto", local="", detalhes=()):
    vaga = Vaga(titulo=titulo, empresa="Coodesh", link=link, fonte="teste", modalidade=modalidade, local=local)
    return VagaComNota(vaga, Nota(nota, list(detalhes)))


# --- conteúdo -----------------------------------------------------------------------


def test_nota_segue_as_convencoes_do_cofre():
    texto = montar_nota(DIA, [_item()])
    assert texto.startswith("---\ndata: 2026-12-19\ntipo: vagas\ntags:\n  - vagas\n  - buscador-de-vagas\n---\n")
    assert "# Vagas de 19 de dezembro de 2026" in texto
    assert "[[Projetos/Buscador de Vagas/Buscador de Vagas|Buscador de Vagas]]" in texto
    assert "[[Diario/2026-12-19]]" in texto


def test_vaga_vira_item_de_checklist_com_nota_link_e_local():
    item = _item(detalhes=["+20 tecnologias no título/etiquetas: Python", "+12 remoto"])
    assert linha_da_vaga(item) == (
        "- [ ] **82** · [Desenvolvedor Python](https://x.com/1) — Coodesh · 🏠 remoto\n"
        "    - +20 tecnologias no título/etiquetas: Python; +12 remoto"
    )


@pytest.mark.parametrize(
    "kwargs, onde",
    [
        ({"modalidade": "presencial", "local": "Itajaí, Santa Catarina"}, "📍 presencial · Itajaí, Santa Catarina"),
        ({"modalidade": "nao_informado"}, "⚠️ modalidade não informada"),
    ],
)
def test_local_na_linha(kwargs, onde):
    assert linha_da_vaga(_item(**kwargs)).endswith(onde)


def test_colchetes_no_titulo_nao_quebram_o_link():
    linha = linha_da_vaga(_item(titulo="[Remoto] Dev | Python"))
    assert "[Remoto Dev Python](https://x.com/1)" in linha


def test_hashtag_no_nome_nao_vira_tag_do_obsidian():
    """Caso real: empresa "VENHA SER #SANGUELARANJA" na Gupy."""
    item = _item()
    item.vaga = item.vaga.model_copy(update={"empresa": "VENHA SER #SANGUELARANJA", "titulo": "Dev C# #remoto"})
    linha = linha_da_vaga(item)
    assert "VENHA SER \\#SANGUELARANJA" in linha
    assert "[Dev C# \\#remoto]" in linha  # o "#" do C# fica como está: não é começo de palavra


def test_nota_sem_vagas():
    assert "Nenhuma vaga nova passou no filtro hoje." in montar_nota(DIA, [])


def test_plural_e_singular():
    assert "## 1 vaga nova," in montar_nota(DIA, [_item()])
    assert "## 2 vagas novas," in montar_nota(DIA, [_item(), _item(link="https://x.com/2")])


# --- arquivo ------------------------------------------------------------------------


def test_salvar_cria_a_pasta_vagas_e_a_nota(tmp_path):
    caminho, escritas = salvar_nota(tmp_path, DIA, [_item()])
    assert caminho == tmp_path / "Vagas" / "2026-12-19.md"
    assert escritas == 1
    assert "Desenvolvedor Python" in caminho.read_text(encoding="utf-8")


def test_segunda_execucao_no_dia_so_acrescenta_e_preserva_as_marcacoes(tmp_path):
    salvar_nota(tmp_path, DIA, [_item()])
    caminho = caminho_da_nota(tmp_path, DIA)
    # Você marcou a candidatura no Obsidian...
    caminho.write_text(caminho.read_text(encoding="utf-8").replace("- [ ]", "- [x]"), encoding="utf-8")
    # ...e o app rodou de novo, com a mesma vaga e uma nova.
    _, escritas = salvar_nota(tmp_path, DIA, [_item(), _item(titulo="Front-end React", link="https://x.com/2")])
    texto = caminho.read_text(encoding="utf-8")
    assert escritas == 1
    assert "- [x] **82** · [Desenvolvedor Python]" in texto  # marcação preservada
    assert texto.count("https://x.com/1") == 1  # sem repetir
    assert "## Mais vagas do dia" in texto and "Front-end React" in texto


def test_nada_novo_nao_mexe_no_arquivo(tmp_path):
    caminho, _ = salvar_nota(tmp_path, DIA, [_item()])
    antes = caminho.read_text(encoding="utf-8")
    _, escritas = salvar_nota(tmp_path, DIA, [_item()])
    assert escritas == 0
    assert caminho.read_text(encoding="utf-8") == antes


def test_so_escreve_dentro_de_vagas(tmp_path):
    (tmp_path / "Diario").mkdir()
    diario = tmp_path / "Diario" / "2026-12-19.md"
    diario.write_text("meu diário", encoding="utf-8")
    salvar_nota(tmp_path, DIA, [_item()])
    assert diario.read_text(encoding="utf-8") == "meu diário"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Diario", "Vagas"]


def test_cofre_inexistente(tmp_path):
    with pytest.raises(FileNotFoundError, match="cofre"):
        salvar_nota(tmp_path / "nao-existe", DIA, [_item()])
