import pytest
from pathlib import Path

from gestor_guias.nomina import (
    aplicar_descuento_nomina,
    auxilio_base_liquidado,
    calcular_nomina_empleado,
    descuento_nomina_empleado,
    detalle_descuento_nomina,
    detalle_nomina_guardada,
    estado_prestamo,
    estados_prestamos,
    generate_informe_prestamos_excel,
    generate_nomina_excel,
    generate_nomina_pdf,
)
from gestor_guias.repository import GuiaRepository
from openpyxl import load_workbook


@pytest.fixture(autouse=True)
def _sin_fecha_de_corte(monkeypatch):
    """Estas pruebas usan prestamos de meses anteriores a diciembre de 2026, cuando
    la nomina aun no se llevaba en el sistema: se quita el corte para probar el calculo."""
    import gestor_guias.nomina as nomina_mod

    monkeypatch.setattr(nomina_mod, "INICIO_DESCUENTOS_NOMINA", "")


def test_prestamo_causa_2_por_ciento_mensual_sobre_el_saldo() -> None:
    prestamo = {"id": 1, "empleado": "KEVIN", "tipo": "PRESTAMO", "monto": 1_000_000,
                "fecha": "2026-01-15", "cuotas": 4}

    # El mes del desembolso no causa interes.
    inicial = estado_prestamo(prestamo, [], hasta="2026-01")
    assert inicial["interes_pendiente"] == 0
    assert inicial["saldo_total"] == 1_000_000

    # Un mes despues: 2% de 1.000.000.
    un_mes = estado_prestamo(prestamo, [], hasta="2026-02")
    assert un_mes["interes_del_mes"] == 20_000
    assert un_mes["saldo_total"] == 1_020_000

    # Dos meses sin abonar: se suma otro 2% del capital vigente.
    dos_meses = estado_prestamo(prestamo, [], hasta="2026-03")
    assert dos_meses["interes_pendiente"] == 40_000
    assert dos_meses["saldo_total"] == 1_040_000


def test_abono_se_aplica_primero_a_intereses_y_luego_a_capital() -> None:
    prestamo = {"id": 1, "empleado": "KEVIN", "tipo": "PRESTAMO", "monto": 1_000_000,
                "fecha": "2026-01-15", "cuotas": 4}
    abonos = [{"fecha": "2026-02-20", "monto": 270_000}]

    estado = estado_prestamo(prestamo, abonos, hasta="2026-02")

    # 20.000 cubren el interes del mes y 250.000 bajan el capital.
    assert estado["interes_pendiente"] == 0
    assert estado["saldo_capital"] == 750_000
    assert estado["saldo_total"] == 750_000

    # El mes siguiente el interes se calcula sobre el nuevo saldo.
    siguiente = estado_prestamo(prestamo, abonos, hasta="2026-03")
    assert siguiente["interes_del_mes"] == 15_000


def test_adelanto_de_nomina_no_cobra_interes() -> None:
    adelanto = {"id": 2, "empleado": "OMAR", "tipo": "ADELANTO", "monto": 300_000,
                "fecha": "2026-01-10", "cuotas": 1}

    estado = estado_prestamo(adelanto, [], hasta="2026-04")

    assert estado["interes_pendiente"] == 0
    assert estado["saldo_total"] == 300_000
    assert estado["cuota_sugerida"] == 300_000


def test_prestamo_pagado_queda_en_cero_y_marcado() -> None:
    prestamo = {"id": 3, "empleado": "PIPE", "tipo": "PRESTAMO", "monto": 100_000,
                "fecha": "2026-01-05", "cuotas": 1}
    abonos = [{"fecha": "2026-02-05", "monto": 102_000}]

    estado = estado_prestamo(prestamo, abonos, hasta="2026-02")

    assert estado["saldo_total"] == 0
    assert estado["estado"] == "PAGADO"


def test_calcular_nomina_proporcional_con_deducciones() -> None:
    liquidacion = calcular_nomina_empleado(
        salario_base=1_500_000,
        dias_trabajados=15,
        auxilio_transporte=200_000,
        bonificaciones=100_000,
        descuento_prestamos=120_000,
        otros_descuentos=0,
    )

    assert liquidacion["salario_devengado"] == 750_000
    assert liquidacion["auxilio_transporte"] == 100_000
    assert liquidacion["total_devengado"] == 950_000
    # Salud y pension solo sobre el salario, no sobre el auxilio.
    assert liquidacion["salud"] == 30_000
    assert liquidacion["pension"] == 30_000
    assert liquidacion["total_descuentos"] == 180_000
    assert liquidacion["total_pagar"] == 770_000


def test_nomina_mes_completo_no_prorratea() -> None:
    liquidacion = calcular_nomina_empleado(salario_base=1_300_000, dias_trabajados=30)

    assert liquidacion["salario_devengado"] == 1_300_000
    assert liquidacion["total_pagar"] == 1_300_000 - 52_000 * 2


def test_descuento_de_nomina_suma_las_cuotas_del_mes(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_prestamo("KEVIN", "PRESTAMO", 1_000_000, "2026-01-15", "EFECTIVO", cuotas=4)
    repository.crear_prestamo("KEVIN", "ADELANTO", 200_000, "2026-02-01", "NEQUI", cuotas=1)
    repository.crear_prestamo("OMAR", "ADELANTO", 500_000, "2026-02-01", "NEQUI", cuotas=1)

    # Cuota del prestamo: 250.000 de capital + 20.000 de interes; mas el adelanto.
    assert descuento_nomina_empleado(repository, "KEVIN", "2026-02") == 470_000
    assert descuento_nomina_empleado(repository, "OMAR", "2026-02") == 500_000


def test_prestamo_anulado_no_aparece_ni_descuenta(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    prestamo_id = repository.crear_prestamo("KEVIN", "PRESTAMO", 400_000, "2026-01-10", cuotas=2)

    assert repository.anular_prestamo(prestamo_id) is True
    assert estados_prestamos(repository, hasta="2026-02") == []
    assert descuento_nomina_empleado(repository, "KEVIN", "2026-02") == 0


def test_informe_de_prestamos_y_nomina_se_generan(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_prestamo("KEVIN", "PRESTAMO", 1_000_000, "2026-01-15", "EFECTIVO", cuotas=4)
    repository.guardar_nomina(
        "2026-02",
        "KEVIN",
        calcular_nomina_empleado(1_500_000, 30, 200_000, 0, 270_000, 0),
    )

    ruta_prestamos = generate_informe_prestamos_excel(repository, tmp_path, 2026, 2)
    hoja = load_workbook(ruta_prestamos)["PRESTAMOS"]
    empleados = [hoja.cell(row=f, column=1).value for f in range(5, hoja.max_row + 1)]
    assert "KEVIN" in empleados

    ruta_nomina = generate_nomina_excel(repository, tmp_path, 2026, 2)
    hoja_nomina = load_workbook(ruta_nomina)["NOMINA"]
    assert hoja_nomina.cell(row=4, column=1).value == "KEVIN"

    ruta_pdf = generate_nomina_pdf(repository, tmp_path, 2026, 2)
    assert ruta_pdf.exists() and ruta_pdf.stat().st_size > 0


def test_guardar_y_listar_nomina_actualiza_el_registro(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")

    repository.guardar_nomina("2026-02", "OMAR", calcular_nomina_empleado(1_000_000, 30))
    repository.guardar_nomina("2026-02", "OMAR", calcular_nomina_empleado(1_200_000, 30))

    registros = repository.listar_nomina("2026-02")
    assert len(registros) == 1
    assert registros[0]["salario_base"] == 1_200_000


def _cierre_con_adelanto(repository, fecha: str, operador: str, adelanto: int) -> None:
    repository.guardar_cierre(
        fecha=fecha, operador=operador, gestionadas=1, ro=0, n=0, d=0, e=1,
        recaudado=500000, bancos=0, nequi=0, envia=0,
        efectivo=500000 - adelanto, gastos=0, adelanto_salario=adelanto,
    )


def test_el_adelanto_del_cierre_se_descuenta_de_la_nomina(tmp_path: Path) -> None:
    """Antes el repartidor se llevaba la plata y cobraba el sueldo completo."""
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    _cierre_con_adelanto(repository, "2026-09-10", "PIPE", 100000)

    detalle = detalle_descuento_nomina(repository, "PIPE", "2026-09")

    assert detalle["adelantos_cierre"] == 100000
    assert detalle["total"] == 100000


def test_se_suman_los_adelantos_de_todo_el_mes(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    _cierre_con_adelanto(repository, "2026-09-10", "PIPE", 100000)
    _cierre_con_adelanto(repository, "2026-09-20", "PIPE", 50000)

    assert detalle_descuento_nomina(repository, "PIPE", "2026-09")["adelantos_cierre"] == 150000


def test_el_adelanto_de_otro_mes_no_se_descuenta_en_este(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    _cierre_con_adelanto(repository, "2026-08-31", "PIPE", 100000)

    assert detalle_descuento_nomina(repository, "PIPE", "2026-09")["adelantos_cierre"] == 0


def test_el_adelanto_de_otro_operador_no_se_le_descuenta(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    repository.crear_operador("ana", "hash", "ANA")
    _cierre_con_adelanto(repository, "2026-09-10", "ANA", 100000)

    assert detalle_descuento_nomina(repository, "PIPE", "2026-09")["adelantos_cierre"] == 0


def test_el_descuento_suma_las_cuotas_y_los_adelantos(tmp_path: Path) -> None:
    """Son dos fuentes distintas y las dos tienen que llegar a la nomina."""
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    _cierre_con_adelanto(repository, "2026-09-10", "PIPE", 100000)
    repository.crear_prestamo(
        empleado="PIPE", tipo="PRESTAMO", monto=500000, fecha="2026-01-10", cuotas=5
    )

    detalle = detalle_descuento_nomina(repository, "PIPE", "2026-09")

    assert detalle["cuotas_prestamos"] > 0
    assert detalle["adelantos_cierre"] == 100000
    assert detalle["total"] == detalle["cuotas_prestamos"] + detalle["adelantos_cierre"]
    assert descuento_nomina_empleado(repository, "PIPE", "2026-09") == detalle["total"]


# ------------- Volver a abrir un mes ya liquidado (Nomina y Contabilidad) -------------
#
# La tabla `nomina` guarda el auxilio ya prorrateado. Antes se devolvia asi al
# formulario y "Actualizar" lo volvia a prorratear: 200.000 a 15 dias quedaba
# en 100.000 y despues en 50.000.


def test_el_auxilio_guardado_vuelve_al_mensual_del_empleado() -> None:
    calculo = calcular_nomina_empleado(1_423_500, 15, auxilio_transporte=200_000)
    assert calculo["auxilio_transporte"] == 100_000

    assert auxilio_base_liquidado(calculo["auxilio_transporte"], 15, 200_000) == 200_000


def test_actualizar_un_mes_parcial_no_vuelve_a_partir_el_auxilio() -> None:
    primera = calcular_nomina_empleado(1_423_500, 15, auxilio_transporte=200_000)
    auxilio = auxilio_base_liquidado(primera["auxilio_transporte"], 15, 200_000)
    segunda = calcular_nomina_empleado(1_423_500, 15, auxilio_transporte=auxilio)
    assert segunda["auxilio_transporte"] == primera["auxilio_transporte"]
    assert segunda["total_pagar"] == primera["total_pagar"]


def test_auxilio_ajustado_a_mano_se_reconstruye_desde_lo_guardado() -> None:
    """Si ese mes se liquido con otro auxilio, manda lo guardado, no la ficha."""
    calculo = calcular_nomina_empleado(1_423_500, 10, auxilio_transporte=180_000)
    assert auxilio_base_liquidado(calculo["auxilio_transporte"], 10, 200_000) == 180_000


def test_auxilio_redondeado_sigue_estable_al_actualizar() -> None:
    """Con dias que no dividen exacto, reabrir y guardar no mueve el neto."""
    primera = calcular_nomina_empleado(1_423_500, 7, auxilio_transporte=199_999)
    auxilio = auxilio_base_liquidado(primera["auxilio_transporte"], 7, 0)
    segunda = calcular_nomina_empleado(1_423_500, 7, auxilio_transporte=auxilio)
    assert segunda["auxilio_transporte"] == primera["auxilio_transporte"]


def test_auxilio_con_cero_dias_toma_el_del_empleado() -> None:
    assert auxilio_base_liquidado(0, 0, 200_000) == 200_000


def test_detalle_de_la_colilla_cuadra_con_el_neto_guardado(tmp_path: Path) -> None:
    repositorio = GuiaRepository(tmp_path / "guias.db")
    calculo = calcular_nomina_empleado(
        1_423_500, 20, auxilio_transporte=200_000, bonificaciones=50_000,
        descuento_prestamos=120_000, otros_descuentos=10_000,
    )
    repositorio.guardar_nomina("2026-11", "PIPE", calculo)

    detalle = detalle_nomina_guardada(repositorio.listar_nomina("2026-11")[0])

    assert detalle["salario_devengado"] == calculo["salario_devengado"]
    assert detalle["total_devengado"] == calculo["total_devengado"]
    assert detalle["total_descuentos"] == calculo["total_descuentos"]
    assert detalle["total_devengado"] - detalle["total_descuentos"] == detalle["total_pagar"]
    assert detalle["total_pagar"] == calculo["total_pagar"]


def test_solo_se_descuenta_lo_entregado_desde_el_inicio_de_la_nomina(tmp_path: Path, monkeypatch) -> None:
    """La nomina se lleva en el sistema desde diciembre de 2026: los adelantos de
    septiembre siguen guardados, pero la nomina de diciembre no los descuenta."""
    import gestor_guias.nomina as nomina_mod

    monkeypatch.setattr(nomina_mod, "INICIO_DESCUENTOS_NOMINA", "2026-12-01")
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_prestamo("JOSE", "ADELANTO", 750_000, "2026-09-04", "EFECTIVO", cuotas=1)
    repository.crear_prestamo("JOSE", "ADELANTO", 550_000, "2026-11-30", "EFECTIVO", cuotas=1)
    repository.crear_prestamo("JOSE", "ADELANTO", 100_000, "2026-12-01", "EFECTIVO", cuotas=1)
    repository.crear_prestamo("JOSE", "PRESTAMO", 400_000, "2026-12-10", "EFECTIVO", cuotas=4)

    detalle = detalle_descuento_nomina(repository, "JOSE", "2026-12")
    assert detalle["cuotas_prestamos"] == 100_000 + 100_000
    # Los anteriores no se borran: siguen en la lista de prestamos.
    assert len(estados_prestamos(repository, "JOSE", "2026-12")) == 4


# ------ Al liquidar, lo descontado queda pagado y el saldo pasa al mes siguiente ------


def _liquidar(repository: GuiaRepository, empleado: str, periodo: str, descontado: int | None = None) -> int:
    """Guarda la nomina del mes como lo hace el panel y aplica lo descontado."""
    if descontado is None:
        descontado = descuento_nomina_empleado(repository, empleado, periodo)
    repository.guardar_nomina(periodo, empleado, {"salario_base": 1_750_905, "dias_trabajados": 30,
                                                  "descuento_prestamos": descontado})
    aplicar_descuento_nomina(repository, empleado, periodo, descontado)
    return descontado


def test_lo_descontado_en_la_nomina_no_se_vuelve_a_cobrar(tmp_path: Path, monkeypatch) -> None:
    import gestor_guias.nomina as nomina_mod

    monkeypatch.setattr(nomina_mod, "INICIO_DESCUENTOS_NOMINA", "2026-12-01")
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_prestamo("JOSE", "ADELANTO", 300_000, "2026-12-05", "EFECTIVO", cuotas=1)
    repository.crear_prestamo("JOSE", "PRESTAMO", 400_000, "2026-12-10", "EFECTIVO", cuotas=4)

    assert _liquidar(repository, "JOSE", "2026-12") == 300_000 + 100_000
    # Volver a liquidar el mismo mes propone lo mismo y no duplica los abonos.
    assert descuento_nomina_empleado(repository, "JOSE", "2026-12") == 400_000
    _liquidar(repository, "JOSE", "2026-12")
    adelanto, prestamo = sorted(estados_prestamos(repository, "JOSE", "2026-12"), key=lambda e: e["fecha"])
    assert (adelanto["abonado"], adelanto["saldo_total"]) == (300_000, 0)
    assert (prestamo["abonado"], prestamo["saldo_capital"]) == (100_000, 300_000)

    # Enero: el adelanto ya se pago; del prestamo, la cuota de capital mas el 2% del saldo.
    detalle = detalle_descuento_nomina(repository, "JOSE", "2027-01")
    assert detalle["cuotas_prestamos"] == 100_000 + 6_000


def test_si_no_se_cobra_todo_queda_el_saldo_para_el_mes_siguiente(tmp_path: Path, monkeypatch) -> None:
    import gestor_guias.nomina as nomina_mod

    monkeypatch.setattr(nomina_mod, "INICIO_DESCUENTOS_NOMINA", "2026-12-01")
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("jose", "hash", "JOSE")
    repository.crear_prestamo("JOSE", "ADELANTO", 500_000, "2026-12-05", "EFECTIVO", cuotas=1)
    _cierre_con_adelanto(repository, "2026-12-12", "JOSE", 100_000)
    _cierre_con_adelanto(repository, "2026-11-20", "JOSE", 70_000)  # antes del inicio: no cuenta

    assert descuento_nomina_empleado(repository, "JOSE", "2026-12") == 600_000
    # Solo se descontaron 250.000: cubren el adelanto del cierre y 150.000 del otro.
    _liquidar(repository, "JOSE", "2026-12", 250_000)
    (adelanto,) = estados_prestamos(repository, "JOSE", "2026-12")
    assert (adelanto["abonado"], adelanto["saldo_total"]) == (150_000, 350_000)

    detalle = detalle_descuento_nomina(repository, "JOSE", "2027-01")
    assert (detalle["cuotas_prestamos"], detalle["adelantos_cierre"]) == (350_000, 0)

    # Si no alcanzo ni para el adelanto del cierre, lo que falta tambien pasa.
    _liquidar(repository, "JOSE", "2026-12", 40_000)
    detalle = detalle_descuento_nomina(repository, "JOSE", "2027-01")
    assert (detalle["cuotas_prestamos"], detalle["adelantos_cierre_anteriores"]) == (500_000, 60_000)
    assert detalle["total"] == 560_000


def test_un_prestamo_de_un_mes_posterior_no_se_cobra_antes(tmp_path: Path, monkeypatch) -> None:
    import gestor_guias.nomina as nomina_mod

    monkeypatch.setattr(nomina_mod, "INICIO_DESCUENTOS_NOMINA", "2026-12-01")
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_prestamo("JOSE", "ADELANTO", 90_000, "2027-01-03", "EFECTIVO", cuotas=1)

    assert descuento_nomina_empleado(repository, "JOSE", "2026-12") == 0
    assert descuento_nomina_empleado(repository, "JOSE", "2027-01") == 90_000
