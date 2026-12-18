import pytest

from buscador.modelos import Vaga
from buscador.nota import CalculadoraDeNota, texto_tecnico
from buscador.perfil import Perfil

PERFIL = Perfil.model_validate(
    {
        "cargos": ["Desenvolvedor back-end"],
        "niveis": ["estagio", "junior", "trainee"],
        "tecnologias": [
            "Python", "FastAPI", "JavaScript", "TypeScript", "Node.js", "React", "Next.js", "SQL", "PostgreSQL",
        ],
        "contratos": ["clt"],
        "filtros": {
            "modalidade": ["remoto", "hibrido", "presencial"],
            "cidades": ["Itajaí"],
            "incluir_regiao": True,
            "regiao": ["Navegantes", "Brusque"],
            "estado": "Santa Catarina",
        },
    }
)
CALC = CalculadoraDeNota(PERFIL)


def _vaga(titulo="Desenvolvedor", descricao="", tags=(), modalidade="remoto", cidade=None) -> Vaga:
    return Vaga(
        titulo=titulo, empresa="X", link="https://x.com/1", fonte="teste",
        descricao=descricao, tags=tags, modalidade=modalidade, cidade=cidade,
    )


def _nota(**kwargs) -> int:
    return CALC.calcular(_vaga(**kwargs)).total


# --- texto técnico ----------------------------------------------------------------


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("Desenvolvedor C# .NET", "desenvolvedor csharp dotnet"),
        ("ASP.NET Core", "dotnet core"),
        ("C++ e Python", "cplusplus e python"),
        ("front-end&nbsp;Sênior", "front end senior"),  # entidade HTML da Gupy
        ("Node.js / Next.js", "node js next js"),
    ],
)
def test_texto_tecnico(texto, esperado):
    assert texto_tecnico(texto) == esperado


# --- tecnologias ------------------------------------------------------------------


def test_tecnologia_no_titulo_vale_mais_que_na_descricao():
    no_titulo = _nota(titulo="Desenvolvedor Python")
    na_descricao = _nota(descricao="Vamos usar Python no dia a dia")
    assert no_titulo - na_descricao == 10


def test_etiqueta_conta_como_titulo():
    assert _nota(tags=("Python",)) == _nota(titulo="Desenvolvedor Python")


def test_tecnologias_somam_ate_60():
    nota = CALC.calcular(_vaga(titulo="Dev Python React TypeScript Node.js", modalidade="nao_informado"))
    assert nota.detalhes[0].startswith("+60 ")


@pytest.mark.parametrize(
    "texto, tecnologia",
    [
        ("Experiência com NodeJS", "Node.js"),
        ("Stack: ReactJS e NextJS", "React"),
        ("Banco Postgres", "PostgreSQL"),
        ("APIs em Django", "Python"),
    ],
)
def test_sinonimos_das_tecnologias(texto, tecnologia):
    nota = CALC.calcular(_vaga(descricao=texto))
    assert tecnologia in nota.detalhes[0]


def test_java_nao_conta_como_javascript():
    nota = CALC.calcular(_vaga(titulo="Desenvolvedor Java"))
    assert not any("JavaScript" in d for d in nota.detalhes)


@pytest.mark.parametrize(
    "titulo, fora",
    [
        ("22793-Desenvolvedor Java - Full Stack", "java"),
        ("Desenvolvedor Salesforce Junior", "salesforce"),
        ("Desenvolvedor C# Pleno", "csharp"),
        ("Desenvolvedor Angular", "angular"),
    ],
)
def test_tecnologia_principal_fora_do_perfil_desconta(titulo, fora):
    nota = CALC.calcular(_vaga(titulo=titulo))
    assert any(d.startswith("-15 tecnologia fora do perfil") and fora in d for d in nota.detalhes)


def test_desconto_de_tecnologia_fora_tem_limite():
    nota = CALC.calcular(_vaga(titulo="Desenvolvedor Java Kotlin PHP Ruby"))
    assert any(d.startswith("-30 ") for d in nota.detalhes)


def test_tecnologia_fora_so_na_descricao_nao_desconta():
    """Na descrição ela costuma ser "desejável", não o foco da vaga."""
    nota = CALC.calcular(_vaga(titulo="Desenvolvedor Python", descricao="Desejável: Java"))
    assert not any("fora do perfil" in d for d in nota.detalhes)


# --- nível ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"titulo": "Desenvolvedor Python Júnior"},
        {"titulo": "Dev Jr"},
        {"titulo": "Estágio em Desenvolvimento"},
        {"tags": ("Estagiário",)},
        {"titulo": "Trainee de Tecnologia"},
    ],
)
def test_nivel_do_perfil_vale_25(kwargs):
    nota = CALC.calcular(_vaga(**kwargs))
    assert any(d.startswith("+25 nível") for d in nota.detalhes)


def test_nivel_nao_informado_vale_10():
    assert "+10 nível não informado" in CALC.calcular(_vaga()).detalhes


def test_descricao_senior_sem_junior_desconta():
    """Caso real: 'DESENVOLVEDOR FRONT-END REACT', que só diz Sênior na descrição."""
    nota = CALC.calcular(_vaga(titulo="DESENVOLVEDOR FRONT-END REACT", descricao="Buscamos um Desenvolvedor front-end&nbsp;Sênior"))
    assert "-15 descrição fala em senior e não em júnior" in nota.detalhes


def test_descricao_que_fala_de_junior_e_senior_nao_desconta():
    nota = CALC.calcular(_vaga(descricao="Vaga júnior, com mentoria de um sênior"))
    assert "+10 nível não informado" in nota.detalhes


# --- local ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "modalidade, cidade, pontos",
    [
        ("presencial", "Itajaí", 15),
        ("hibrido", "itajai", 15),
        ("presencial", "Navegantes", 12),
        ("remoto", None, 12),
        ("nao_informado", None, 5),
        ("nao_informado", "Brusque", 12),  # na região, mesmo sem modalidade
    ],
)
def test_pontos_de_local(modalidade, cidade, pontos):
    base = _nota(modalidade="presencial", cidade="Blumenau")  # fora de tudo: 0 de local
    assert _nota(modalidade=modalidade, cidade=cidade) - base == pontos


# --- total e ordem ----------------------------------------------------------------


def test_nota_fica_entre_0_e_100():
    pior = CALC.calcular(_vaga(titulo="Desenvolvedor Java .NET", descricao="Sênior", modalidade="presencial", cidade="Recife"))
    melhor = CALC.calcular(_vaga(titulo="Dev Python React TypeScript Júnior", modalidade="presencial", cidade="Itajaí"))
    assert pior.total == 0
    assert melhor.total == 100


def test_nota_explicada():
    nota = CALC.calcular(_vaga(titulo="Desenvolvedor Python Júnior"))
    assert nota.total == 20 + 25 + 12
    assert nota.detalhes == ["+20 tecnologias no título/etiquetas: Python", "+25 nível: júnior", "+12 remoto"]
    assert str(nota).startswith("57 (")


def test_ordenar_da_maior_para_a_menor_mantendo_a_ordem_no_empate():
    vagas = [
        _vaga(titulo="Desenvolvedor Java"),
        _vaga(titulo="Desenvolvedor Python Júnior"),
        _vaga(titulo="Desenvolvedor A"),
        _vaga(titulo="Desenvolvedor B"),
    ]
    ordem = [c.vaga.titulo for c in CALC.ordenar(vagas)]
    assert ordem == ["Desenvolvedor Python Júnior", "Desenvolvedor A", "Desenvolvedor B", "Desenvolvedor Java"]


def test_funciona_com_vaga_do_banco(sessao):
    from buscador.historico import salvar_novas

    salva = salvar_novas(sessao, [_vaga(titulo="Desenvolvedor Python", tags=("Júnior",))]).novas[0]
    assert CALC.calcular(salva).total == 20 + 25 + 12
