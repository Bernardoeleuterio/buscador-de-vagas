import buscador


def test_pacote_importa_e_tem_versao():
    assert buscador.__version__ == "0.1.0"
