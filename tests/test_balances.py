"""Balances de caja de varios meses (un anio o un rango) y su comparacion.

Pedido del usuario: ver el balance de cada mes y poder compararlos por
fechas o por anio. Cada mes debe dar exactamente lo mismo que el libro de
caja de ese mes, porque sale de la misma cuenta.
"""

from pathlib import Path

import pytest

from gestor_guias.balances import (
    MAX_MESES_BALANCE,
    balance_con_comparacion,
    balance_periodo,
    generate_balance_excel,
    grupo_de,
    meses_del_rango,
    rango_comparado,
    variacion,
)
from gestor_guias.repository import GuiaRepository


@pytest.fixture
def repositorio(tmp_path: Path) -> GuiaRepository:
    return GuiaRepository(tmp_path / "guias.db")


def _movimiento(repositorio: GuiaRepository, tipo: str, fecha: str, valor: int, categoria: str = "X") -> None:
    repositorio.crear_movimiento({"tipo": tipo, "fecha": fecha, "categoria": categoria, "valor": valor})


def _nomina(repositorio: GuiaRepository, periodo: str, total: int) -> None:
    repositorio.guardar_nomina(
        periodo,
        "PIPE",
        {
            "salario_base": total, "dias_trabajados": 30, "auxilio_transporte": 0,
            "bonificaciones": 0, "salud": 0, "pension": 0, "descuento_prestamos": 0,
            "otros_descuentos": 0, "total_pagar": total,
        },
    )


# ------------------------------- Rangos ----------------------------------

def test_los_meses_del_rango_cruzan_el_anio() -> None:
    assert meses_del_rango("2025-11", "2026-02") == ["2025-11", "2025-12", "2026-01", "2026-02"]


def test_un_rango_al_reves_o_muy_largo_se_rechaza() -> None:
    with pytest.raises(ValueError, match="anterior"):
        meses_del_rango("2026-05", "2026-01")
    with pytest.raises(ValueError, match=str(MAX_MESES_BALANCE)):
        meses_del_rango("2020-01", "2026-12")
    with pytest.raises(ValueError, match="AAAA-MM"):
        meses_del_rango("2026-13", "2026-12")


def test_el_periodo_comparado_tiene_el_mismo_largo() -> None:
    assert rango_comparado("2026-01", "2026-12", "anio_anterior") == ("2025-01", "2025-12")
    assert rango_comparado("2026-03", "2026-05", "periodo_anterior") == ("2025-12", "2026-02")
    assert rango_comparado("2026-01", "2026-06", "personalizado", "2024-07") == ("2024-07", "2024-12")
    assert rango_comparado("2026-01", "2026-06", "") is None
    with pytest.raises(ValueError):
        rango_comparado("2026-01", "2026-06", "personalizado", "")


def test_cada_movimiento_va_a_su_columna() -> None:
    assert grupo_de({"tipo": "INGRESO", "categoria": "COMISION"}) == "ingresos"
    assert grupo_de({"tipo": "EGRESO", "categoria": "NOMINA", "automatico": True}) == "nomina"
    assert grupo_de({"tipo": "EGRESO", "categoria": "PAGO A CONTRATISTAS", "automatico": True}) == "contratistas"
    assert grupo_de({"tipo": "EGRESO", "categoria": "PRESTAMOS ENTREGADOS", "automatico": True}) == "prestamos"
    assert grupo_de({"tipo": "EGRESO", "categoria": "ADELANTOS DEL CIERRE", "automatico": True}) == "prestamos"
    assert grupo_de({"tipo": "EGRESO", "categoria": "COMBUSTIBLE VAN", "automatico": True}) == "gastos_cierre"
    # Una categoria NOMINA digitada a mano no es la nomina liquidada.
    assert grupo_de({"tipo": "EGRESO", "categoria": "NOMINA", "automatico": False}) == "otros_egresos"


def test_la_variacion_sin_base_no_se_inventa() -> None:
    assert variacion(150, 100) == 50.0
    assert variacion(-50, -100) == 50.0
    assert variacion(100, 0) is None


# ------------------------------- Balance ---------------------------------

def test_cada_mes_cuadra_con_el_libro_de_caja(repositorio: GuiaRepository) -> None:
    _movimiento(repositorio, "INGRESO", "2026-01-10", 3_000_000, "COMISION ENVIA")
    _movimiento(repositorio, "EGRESO", "2026-01-05", 800_000, "ARRIENDO")
    _nomina(repositorio, "2026-01", 1_200_000)
    _movimiento(repositorio, "INGRESO", "2026-03-10", 2_000_000, "COMISION ENVIA")

    balance = balance_periodo(repositorio, "2026-01", "2026-03")

    assert [m["mes"] for m in balance["meses"]] == ["2026-01", "2026-02", "2026-03"]
    for fila in balance["meses"]:
        anio, mes = map(int, fila["mes"].split("-"))
        libro = repositorio.resumen_ingresos_egresos(anio, mes)
        assert (fila["ingresos"], fila["egresos"], fila["saldo"]) == (
            libro["ingresos"], libro["egresos"], libro["saldo"],
        )
    enero = balance["meses"][0]
    assert enero["nomina"] == 1_200_000
    assert enero["otros_egresos"] == 800_000
    assert enero["saldo"] == 1_000_000
    # El acumulado arrastra el saldo de los meses anteriores.
    assert [m["acumulado"] for m in balance["meses"]] == [1_000_000, 1_000_000, 3_000_000]
    assert balance["totales"]["saldo"] == 3_000_000
    assert balance["meses_con_movimiento"] == 2
    assert balance["promedio_saldo"] == 1_500_000
    assert balance["mejor_mes"] == "2026-03"
    assert balance["peor_mes"] == "2026-01"
    assert balance["por_categoria"]["COMISION ENVIA"]["INGRESO"] == 5_000_000


def test_comparar_un_anio_con_el_anterior(repositorio: GuiaRepository) -> None:
    _movimiento(repositorio, "INGRESO", "2026-02-01", 2_000_000)
    _movimiento(repositorio, "INGRESO", "2025-02-01", 1_000_000)

    datos = balance_con_comparacion(repositorio, "2026-01", "2026-12", "anio_anterior")

    assert datos["comparado"]["desde"] == "2025-01"
    assert datos["comparado"]["totales"]["ingresos"] == 1_000_000
    assert datos["variaciones"]["ingresos"] == 100.0
    assert datos["variaciones"]["egresos"] is None
    assert len(datos["comparado"]["meses"]) == 12


def test_sin_comparar_no_trae_el_otro_periodo(repositorio: GuiaRepository) -> None:
    datos = balance_con_comparacion(repositorio, "2026-01", "2026-03")
    assert datos["comparado"] is None
    assert datos["actual"]["meses_con_movimiento"] == 0


def test_el_balance_sale_en_excel_con_las_mismas_cifras(
    repositorio: GuiaRepository, tmp_path: Path
) -> None:
    from openpyxl import load_workbook

    _movimiento(repositorio, "INGRESO", "2026-01-10", 3_000_000, "COMISION ENVIA")
    _nomina(repositorio, "2026-01", 1_200_000)
    _movimiento(repositorio, "INGRESO", "2025-01-10", 1_000_000, "COMISION ENVIA")

    ruta = generate_balance_excel(repositorio, tmp_path, "2026-01", "2026-12", "anio_anterior")

    assert ruta.name == "balance 2026-01 a 2026-12 vs 2025-01 a 2025-12.xlsx"
    libro = load_workbook(ruta)
    assert libro.sheetnames == ["BALANCE", "CATEGORIAS", "COMPARATIVO"]
    filas = list(libro["BALANCE"].iter_rows(min_row=5, max_row=16, values_only=True))
    assert filas[0][0] == "ENERO 2026"
    assert filas[0][1] == 3_000_000  # ingresos
    assert filas[0][2] == 1_200_000  # nomina
    assert filas[0][8] == 1_800_000  # saldo
    comparativo = list(libro["COMPARATIVO"].iter_rows(min_row=4, max_row=4, values_only=True))[0]
    assert comparativo[4] == "ENERO 2025"
    assert comparativo[8] == 3_000_000 - 1_200_000 - 1_000_000

    sin_comparar = generate_balance_excel(repositorio, tmp_path, "2026-01", "2026-06")
    assert load_workbook(sin_comparar).sheetnames == ["BALANCE", "CATEGORIAS"]
