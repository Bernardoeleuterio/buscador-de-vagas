import copy

import pytest
import yaml

from buscador.perfil import CAMINHO_PADRAO, Perfil, PerfilInvalido, carregar_perfil

PERFIL_VALIDO = {
    "cargos": ["Desenvolvedor back-end"],
    "niveis": ["junior"],
    "tecnologias": ["Python"],
    "contratos": ["clt"],
    "filtros": {
        "modalidade": ["remoto", "presencial"],
        "cidades": ["Itajaí"],
        "incluir_regiao": True,
        "regiao": ["Navegantes"],
        "estado": "Santa Catarina",
    },
}


@pytest.fixture
def escrever_perfil(tmp_path):
    """Grava um dicionário (ou texto) como perfil.yaml temporário e devolve o caminho."""

    def _escrever(conteudo):
        caminho = tmp_path / "perfil.yaml"
        texto = conteudo if isinstance(conteudo, str) else yaml.safe_dump(conteudo, allow_unicode=True)
        caminho.write_text(texto, encoding="utf-8")
        return caminho

    return _escrever


def _com(alteracao):
    """Cópia do perfil válido com uma alteração aplicada."""
    dados = copy.deepcopy(PERFIL_VALIDO)
    alteracao(dados)
    return dados


def test_perfil_valido_carrega(escrever_perfil):
    perfil = carregar_perfil(escrever_perfil(PERFIL_VALIDO))
    assert perfil.cargos == ["Desenvolvedor back-end"]
    assert perfil.salario_minimo is None
    assert perfil.palavras_proibidas == []


def test_perfil_do_repositorio_e_valido():
    """O perfil.yaml real precisa estar sempre válido — o app roda em cima dele."""
    perfil = carregar_perfil(CAMINHO_PADRAO)
    assert "remoto" in perfil.filtros.modalidade
    assert "Itajaí" in perfil.filtros.cidades


def test_todas_cidades_inclui_regiao_so_quando_ligada():
    ligada = Perfil.model_validate(PERFIL_VALIDO)
    assert ligada.filtros.todas_cidades == ["Itajaí", "Navegantes"]

    desligada = Perfil.model_validate(_com(lambda d: d["filtros"].update(incluir_regiao=False)))
    assert desligada.filtros.todas_cidades == ["Itajaí"]


def test_modalidade_invalida_e_rejeitada(escrever_perfil):
    caminho = escrever_perfil(_com(lambda d: d["filtros"].update(modalidade=["remotto"])))
    with pytest.raises(PerfilInvalido, match=r"filtros\.modalidade\.0.*remotto"):
        carregar_perfil(caminho)


def test_campo_obrigatorio_faltando_e_rejeitado(escrever_perfil):
    caminho = escrever_perfil(_com(lambda d: d.pop("cargos")))
    with pytest.raises(PerfilInvalido, match="cargos"):
        carregar_perfil(caminho)


def test_lista_obrigatoria_vazia_e_rejeitada(escrever_perfil):
    caminho = escrever_perfil(_com(lambda d: d.update(tecnologias=[])))
    with pytest.raises(PerfilInvalido, match="tecnologias"):
        carregar_perfil(caminho)


def test_chave_com_erro_de_digitacao_e_rejeitada(escrever_perfil):
    """'cidade' em vez de 'cidades' não pode ser ignorado em silêncio."""
    caminho = escrever_perfil(_com(lambda d: d["filtros"].update(cidade=["Itajaí"])))
    with pytest.raises(PerfilInvalido, match=r"filtros\.cidade"):
        carregar_perfil(caminho)


def test_presencial_sem_cidade_e_rejeitado(escrever_perfil):
    caminho = escrever_perfil(_com(lambda d: d["filtros"].update(cidades=[])))
    with pytest.raises(PerfilInvalido, match="nenhuma cidade"):
        carregar_perfil(caminho)


def test_presencial_sem_estado_e_rejeitado(escrever_perfil):
    caminho = escrever_perfil(_com(lambda d: d["filtros"].pop("estado")))
    with pytest.raises(PerfilInvalido, match="estado das cidades"):
        carregar_perfil(caminho)


@pytest.mark.parametrize("estado", ["SC", "Santa Catarna", "Itajaí"])
def test_estado_desconhecido_e_rejeitado(escrever_perfil, estado):
    caminho = escrever_perfil(_com(lambda d: d["filtros"].update(estado=estado)))
    with pytest.raises(PerfilInvalido, match="estado desconhecido"):
        carregar_perfil(caminho)


def test_estado_aceita_maiusculas_e_sem_acento():
    perfil = Perfil.model_validate(_com(lambda d: d["filtros"].update(estado="SAO PAULO")))
    assert perfil.filtros.estado == "SAO PAULO"


def test_so_remoto_nao_precisa_de_cidade():
    perfil = Perfil.model_validate(
        _com(lambda d: d.update(filtros={"modalidade": ["remoto"]}))
    )
    assert perfil.filtros.todas_cidades == []


def test_regiao_ligada_sem_cidades_e_rejeitada(escrever_perfil):
    caminho = escrever_perfil(_com(lambda d: d["filtros"].update(regiao=[])))
    with pytest.raises(PerfilInvalido, match="regiao"):
        carregar_perfil(caminho)


@pytest.mark.parametrize("valor", [0, -100, "dois mil"])
def test_salario_minimo_invalido_e_rejeitado(escrever_perfil, valor):
    caminho = escrever_perfil(_com(lambda d: d.update(salario_minimo=valor)))
    with pytest.raises(PerfilInvalido, match="salario_minimo"):
        carregar_perfil(caminho)


def test_texto_em_branco_na_lista_e_rejeitado(escrever_perfil):
    caminho = escrever_perfil(_com(lambda d: d.update(cargos=["   "])))
    with pytest.raises(PerfilInvalido, match="cargos"):
        carregar_perfil(caminho)


def test_arquivo_inexistente(tmp_path):
    with pytest.raises(PerfilInvalido, match="não encontrado"):
        carregar_perfil(tmp_path / "nao-existe.yaml")


def test_yaml_quebrado(escrever_perfil):
    with pytest.raises(PerfilInvalido, match="não é um YAML válido"):
        carregar_perfil(escrever_perfil("cargos: [aberto sem fechar"))


def test_arquivo_vazio(escrever_perfil):
    with pytest.raises(PerfilInvalido, match="vazio"):
        carregar_perfil(escrever_perfil("# só comentário\n"))
