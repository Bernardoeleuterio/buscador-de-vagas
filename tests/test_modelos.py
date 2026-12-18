from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from buscador.modelos import Vaga

BASE = {
    "titulo": "Desenvolvedor Python Júnior",
    "empresa": "Empresa X",
    "link": "https://exemplo.com/vaga/1",
    "fonte": "teste",
}

BRASILIA = timezone(timedelta(hours=-3))


def test_vaga_minima_tem_valores_padrao():
    vaga = Vaga(**BASE)
    assert vaga.modalidade == "nao_informado"
    assert vaga.cidade is None and vaga.uf is None
    assert vaga.publicada_em is None


def test_cidade_e_uf_sao_padronizadas():
    vaga = Vaga(**BASE, cidade="ITAJAÍ", uf="sc")
    assert vaga.cidade == "itajai"
    assert vaga.uf == "SC"


def test_uf_desconhecida_e_rejeitada():
    with pytest.raises(ValidationError, match="UF desconhecida"):
        Vaga(**BASE, uf="XX")


def test_modalidade_fora_da_lista_e_rejeitada():
    with pytest.raises(ValidationError, match="modalidade"):
        Vaga(**BASE, modalidade="semi-remoto")


@pytest.mark.parametrize("link", ["exemplo.com/vaga", "javascript:alert(1)", "ftp://x.com"])
def test_link_precisa_ser_http(link):
    with pytest.raises(ValidationError, match="http"):
        Vaga(**{**BASE, "link": link})


@pytest.mark.parametrize("campo", ["titulo", "empresa", "link", "fonte"])
def test_campo_obrigatorio_em_branco_e_rejeitado(campo):
    with pytest.raises(ValidationError, match=campo):
        Vaga(**{**BASE, campo: "   "})


def test_data_e_guardada_em_utc():
    vaga = Vaga(**BASE, publicada_em=datetime(2026, 12, 18, 8, 0, tzinfo=BRASILIA))
    assert vaga.publicada_em == datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    assert vaga.publicada_em.utcoffset() == timedelta(0)


def test_data_sem_fuso_e_rejeitada():
    """Data sem fuso é ambígua: 8h de Brasília ou 8h UTC? Melhor recusar."""
    with pytest.raises(ValidationError, match="publicada_em"):
        Vaga(**BASE, publicada_em=datetime(2026, 12, 18, 8, 0))


def test_vaga_e_imutavel():
    vaga = Vaga(**BASE)
    with pytest.raises(ValidationError):
        vaga.titulo = "outro"


def test_de_anuncio_deduz_modalidade_e_cidade():
    vaga = Vaga.de_anuncio(**BASE, local="Híbrido - Itajaí/SC")
    assert (vaga.modalidade, vaga.cidade, vaga.uf) == ("hibrido", "itajai", "SC")
    assert vaga.local == "Híbrido - Itajaí/SC"


def test_de_anuncio_le_modalidade_do_titulo():
    vaga = Vaga.de_anuncio(**{**BASE, "titulo": "[Remoto] Dev Back-end Jr"}, local="Brasil")
    assert vaga.modalidade == "remoto"
    assert vaga.cidade is None


def test_de_anuncio_prefere_campos_da_fonte():
    """Quando a fonte já informa (ex.: Gupy), o dado estruturado vence o texto."""
    vaga = Vaga.de_anuncio(
        **BASE,
        local="Remoto",
        descricao="Trabalho remoto",
        modalidade="presencial",
        cidade="Navegantes",
        uf="SC",
    )
    assert (vaga.modalidade, vaga.cidade, vaga.uf) == ("presencial", "navegantes", "SC")


def test_de_anuncio_sem_informacao_fica_nao_informado():
    vaga = Vaga.de_anuncio(**BASE)
    assert vaga.modalidade == "nao_informado"
    assert vaga.cidade is None
