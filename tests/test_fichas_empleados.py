"""Importar las fichas de los empleados desde la nomina de noviembre 2026.

Las nueve filas son las del PDF que mando el usuario. Lo importante: se
reconoce a cada persona por cedula o por nombre, el nombre del sistema no se
toca (es la clave de las planillas) y una fila con error no deja nada a medias.
"""

from pathlib import Path

import pandas as pd
import pytest

from gestor_guias import fichas_empleados as fe
from gestor_guias.operadores import hash_password
from gestor_guias.repository import GuiaRepository

NOVIEMBRE = [
    ("91073153", "ALEJANDRO ACUÑA SÁNCHEZ", "OPERADOR SERVICIOS"),
    ("PPT-5999563", "DENNY JESÚS MENDOZA PÉREZ", "OPERADOR SERVICIOS"),
    ("1100961501", "JOHAN ALEXANDER ORTIZ FERREIRA", "ADMINISTRADOR"),
    ("1100972709", "JOSÉ ENRIQUE BAYONA LEÓN", "OPERADOR"),
    ("91071064", "JUAN CARLOS PARRA", "OPERADOR SERVICIOS"),
    ("1123430779", "KEVIN SAID DÍAZ FIGUEROA", "OPERADOR SERVICIOS"),
    ("1093737862", "OMAR FERNANDO CARRILLO RODRÍGUEZ", "OPERADOR SERVICIOS"),
    ("91080684", "OMAR GUILLERMO ÁLVAREZ MARTÍNEZ", "OPERADOR SERVICIOS"),
    ("91076669", "MAURICIO VARGAS ROMERO", "OPERADOR SERVICIOS"),
]


def escribir_fichas(ruta: Path, filas=NOVIEMBRE) -> Path:
    pd.DataFrame(
        [
            {"DOCUMENTO": d, "NOMBRE COMPLETO": n, "CARGO": c, "SALARIO BASICO": "$ 1.750.905",
             "AUXILIO DE TRANSPORTE": 249095, "TIPO CONTRATO": "NÓMINA"}
            for d, n, c in filas
        ] + [{"DOCUMENTO": "", "NOMBRE COMPLETO": "TOTAL", "CARGO": ""}]
    ).to_excel(ruta, index=False)
    return ruta


@pytest.fixture
def repo(tmp_path: Path) -> GuiaRepository:
    repositorio = GuiaRepository(tmp_path / "guias.db")
    # Como estan hoy en el sistema: con el nombre corto de las planillas.
    for usuario, nombre in (("johan", "JOHAN"), ("jesus", "JESUS"), ("kevin", "KEVIN SAID"),
                            ("omarf", "OMAR FERNANDO"), ("omarg", "OMAR GUILLERMO")):
        repositorio.crear_operador(usuario, hash_password("clave"), nombre)
    return repositorio


def test_lee_las_nueve_fichas_y_salta_el_total(tmp_path) -> None:
    fichas = fe.leer_fichas(escribir_fichas(tmp_path / "f.xlsx"))
    assert len(fichas) == 9
    johan = fichas[2]
    assert johan == {
        "nombre_completo": "JOHAN ALEXANDER ORTIZ FERREIRA", "documento": "1100961501", "cargo": "ADMINISTRADOR",
        "salario_base": 1_750_905, "auxilio_transporte": 249_095, "tipo_contrato": "NOMINA",
    }


def test_reconoce_a_johan_y_a_jesus(tmp_path, repo) -> None:
    filas = {f["ficha"]["nombre_completo"]: f for f in fe.vista_previa(repo, escribir_fichas(tmp_path / "f.xlsx"))}
    johan = filas["JOHAN ALEXANDER ORTIZ FERREIRA"]
    assert johan["usuario"] == "johan" and not johan["aviso"]
    assert {"campo": "Apellidos", "antes": "", "despues": "ALEXANDER ORTIZ FERREIRA"} in johan["cambios"]
    # En el sistema se llama JESUS, que no es el comienzo de DENNY JESUS...: se
    # reconoce, pero el nombre no se toca y se avisa.
    jesus = filas["DENNY JESÚS MENDOZA PÉREZ"]
    assert jesus["usuario"] == "jesus" and "no es el comienzo" in jesus["aviso"]
    assert "Apellidos" not in {c["campo"] for c in jesus["cambios"]}
    # Los dos Omar no se confunden.
    assert filas["OMAR FERNANDO CARRILLO RODRÍGUEZ"]["usuario"] == "omarf"
    assert filas["OMAR GUILLERMO ÁLVAREZ MARTÍNEZ"]["usuario"] == "omarg"
    assert filas["JUAN CARLOS PARRA"]["usuario"] == ""


def test_la_cedula_manda_sobre_el_nombre(tmp_path, repo) -> None:
    repo.actualizar_datos_empleado("jesus", {"cedula": "PPT 5999563"})
    filas = fe.vista_previa(repo, escribir_fichas(tmp_path / "f.xlsx"))
    assert filas[1]["usuario"] == "jesus" and filas[1]["motivo"] == "misma cédula"


def test_un_nombre_ambiguo_no_se_adivina(tmp_path, repo) -> None:
    repo.crear_operador("omar", hash_password("clave"), "OMAR")
    repo.crear_operador("omar2", hash_password("clave"), "CARRILLO")
    ficha = {"nombre_completo": "OMAR CARRILLO"}
    empleado, motivo = fe.sugerir_empleado(ficha, repo.listar_empleados_nomina())
    assert empleado is None and "elija a mano" in motivo


def test_aplicar_guarda_sin_cambiar_el_nombre_y_crea_a_los_que_faltan(tmp_path, repo) -> None:
    filas = fe.vista_previa(repo, escribir_fichas(tmp_path / "f.xlsx"))
    resultado = fe.aplicar(repo, [{"ficha": f["ficha"], "usuario": f["usuario"]} for f in filas])
    assert resultado["actualizados"] == 5 and len(resultado["creados"]) == 4

    johan = repo.obtener_operador("johan")
    assert johan["nombre"] == "JOHAN" and johan["apellidos"] == "ALEXANDER ORTIZ FERREIRA"
    assert johan["cedula"] == "1100961501" and johan["salario_base"] == 1_750_905
    assert johan["tipo_contrato"] == "NOMINA"
    jesus = repo.obtener_operador("jesus")
    assert jesus["nombre"] == "JESUS" and jesus["cedula"] == "PPT-5999563"

    nuevos = {c["nombre"] for c in resultado["creados"]}
    assert "JUAN CARLOS PARRA" in nuevos
    assert len(repo.listar_empleados_nomina("NOMINA")) == 9


def test_un_error_no_deja_nada_a_medias(tmp_path, repo) -> None:
    filas = fe.vista_previa(repo, escribir_fichas(tmp_path / "f.xlsx"))
    pedido = [{"ficha": f["ficha"], "usuario": f["usuario"]} for f in filas]
    pedido[-1]["usuario"] = "johan"  # dos fichas para la misma persona
    with pytest.raises(ValueError, match="misma persona"):
        fe.aplicar(repo, pedido)
    assert repo.obtener_operador("johan")["cedula"] in ("", None)
    assert len(repo.listar_empleados_nomina()) == 5
