import pytest
from datetime import date
from pathlib import Path

import pandas as pd

from gestor_guias.liquidaciones import (
    LIQ_ANUAL,
    LIQ_PENSION,
    LIQ_RETIRO_FORZOSO,
    LIQ_RETIRO_VOLUNTARIO,
    calcular_indemnizacion,
    calcular_liquidacion_laboral,
    calcular_liquidacion_semanal,
    dias_laborales_360,
    generate_liquidacion_semanal_excel,
    generate_liquidaciones_laborales_excel,
    inicio_de_semana,
    preparar_semana,
    preparar_dia,
    calcular_liquidacion_contratista,
    descuento_pendiente_contratista,
    generate_liquidacion_diaria_excel,
    resumen_contratistas_mes,
    semana_ya_liquidada,
    rango_semana,
)
from gestor_guias.repository import GuiaRepository
from openpyxl import load_workbook


@pytest.fixture(autouse=True)
def _sin_fecha_de_corte(monkeypatch):
    """Estas pruebas usan prestamos de meses anteriores a diciembre de 2026, cuando
    la nomina aun no se llevaba en el sistema: se quita el corte para probar el calculo."""
    import gestor_guias.nomina as nomina_mod

    monkeypatch.setattr(nomina_mod, "INICIO_DESCUENTOS_NOMINA", "")


def build_dataframe(guia: str, operador: str = "") -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "PLANILLA": "1", "SERVICIO": "", "GUIA": guia, "UNID": "1",
                "TIPO DE SERVICIO": "PT", "DESTINATARIO": "Persona",
                "MUNICIPIO": "SAN GIL", "VALOR": "10000", "OPERADOR": operador,
                "ESTADO": "", "CAUSAL": "", "F_INGRESO": "2026-03-02 00:00:00",
                "F_ENTREGA": "",
            }
        ]
    )


def test_la_semana_va_de_lunes_a_domingo() -> None:
    # 2026-03-04 es miercoles.
    assert inicio_de_semana("2026-03-04") == date(2026, 3, 2)
    assert rango_semana("2026-03-04") == (date(2026, 3, 2), date(2026, 3, 8))
    # Un domingo sigue perteneciendo a la semana que empezo el lunes.
    assert inicio_de_semana("2026-03-08") == date(2026, 3, 2)


def test_liquidacion_semanal_paga_por_encomienda_y_descuenta() -> None:
    calculo = calcular_liquidacion_semanal(
        entregas=120, valor_encomienda=1_500, descuento_prestamos=50_000, otros_descuentos=10_000
    )

    assert calculo["subtotal"] == 180_000
    assert calculo["total_pagar"] == 120_000


def test_preparar_semana_cuenta_entregas_reales_del_contratista(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    repository.actualizar_datos_empleado(
        "pipe", {"tipo_contrato": "SERVICIOS", "valor_encomienda": 1_200, "fecha_ingreso": "2026-01-01"}
    )
    repository.crear_operador("omar", "hash", "OMAR")
    repository.actualizar_datos_empleado("omar", {"tipo_contrato": "NOMINA", "salario_base": 1_400_000})

    # Tres entregas de PIPE dentro de la semana y una fuera.
    for indice, entrega in enumerate(["2026-03-02", "2026-03-05", "2026-03-08", "2026-03-09"]):
        guia = f"10{indice}"
        repository.save_consolidated(build_dataframe(guia))
        repository.update_guide_details(
            guia=guia, planilla="1", destinatario="Persona", direccion="", municipio="SAN GIL",
            valor="10000", operador="PIPE", estado="E", causal="", entrega=entrega,
        )

    semana = preparar_semana(repository, "2026-03-04")

    assert semana["semana_inicio"] == "2026-03-02"
    assert semana["semana_fin"] == "2026-03-08"
    # Solo los de SERVICIOS entran en la liquidacion semanal.
    assert [e["nombre"] for e in semana["empleados"]] == ["PIPE"]
    pipe = semana["empleados"][0]
    assert pipe["entregas"] == 3
    assert pipe["valor_encomienda"] == 1_200
    assert pipe["subtotal"] == 3_600


def test_preparar_semana_descuenta_prestamos_pendientes(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    repository.actualizar_datos_empleado("pipe", {"tipo_contrato": "SERVICIOS", "valor_encomienda": 100_000})
    repository.crear_prestamo("PIPE", "ADELANTO", 80_000, "2026-03-01", "EFECTIVO", cuotas=1)
    repository.save_consolidated(build_dataframe("300"))
    repository.update_guide_details(
        guia="300", planilla="1", destinatario="Persona", direccion="", municipio="SAN GIL",
        valor="10000", operador="PIPE", estado="E", causal="", entrega="2026-03-03",
    )

    semana = preparar_semana(repository, "2026-03-04")

    assert semana["empleados"][0]["descuento_prestamos"] == 80_000


def test_dias_laborales_con_convencion_de_360() -> None:
    assert dias_laborales_360("2026-01-01", "2027-01-01") == 360
    assert dias_laborales_360("2026-01-01", "2026-07-01") == 180
    assert dias_laborales_360("2026-03-01", "2026-03-16") == 15
    # Una fecha de retiro anterior al ingreso no produce dias negativos.
    assert dias_laborales_360("2026-05-01", "2026-01-01") == 0


def test_liquidacion_laboral_de_un_anio_completo() -> None:
    liquidacion = calcular_liquidacion_laboral(
        salario_base=1_300_000,
        auxilio_transporte=200_000,
        fecha_ingreso="2026-01-01",
        fecha_retiro="2027-01-01",
        tipo_liquidacion=LIQ_RETIRO_VOLUNTARIO,
    )

    assert liquidacion["dias_trabajados"] == 360
    # El retiro voluntario no genera indemnizacion.
    assert liquidacion["indemnizacion"] == 0
    # Un anio completo: cesantias equivalen a un mes de salario mas auxilio.
    assert liquidacion["cesantias"] == 1_500_000
    assert liquidacion["intereses_cesantias"] == 180_000
    assert liquidacion["prima"] == 1_500_000
    # Vacaciones: 15 dias de salario por anio.
    assert liquidacion["vacaciones"] == 650_000
    assert liquidacion["total_pagar"] == 3_830_000


def test_liquidacion_laboral_ajusta_dias_de_prima_y_descuenta() -> None:
    liquidacion = calcular_liquidacion_laboral(
        salario_base=1_200_000,
        auxilio_transporte=0,
        fecha_ingreso="2026-01-01",
        fecha_retiro="2026-07-01",
        tipo_liquidacion=LIQ_RETIRO_FORZOSO,
        dias_prima=180,
        indemnizacion=500_000,
        otros_descuentos=100_000,
    )

    assert liquidacion["dias_trabajados"] == 180
    assert liquidacion["cesantias"] == 600_000
    assert liquidacion["prima"] == 600_000
    assert liquidacion["indemnizacion"] == 500_000
    assert liquidacion["total_pagar"] == (
        600_000 + liquidacion["intereses_cesantias"] + 600_000
        + liquidacion["vacaciones"] + 500_000 - 100_000
    )


def test_liquidaciones_quedan_almacenadas_como_soporte(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")

    repository.guardar_liquidacion_semanal(
        "2026-03-02",
        "PIPE",
        calcular_liquidacion_semanal(100, 1_200, 50_000, 0) | {"forma_pago": "NEQUI"},
    )
    # Volver a guardar la misma semana actualiza, no duplica.
    repository.guardar_liquidacion_semanal(
        "2026-03-02", "PIPE", calcular_liquidacion_semanal(110, 1_200, 50_000, 0)
    )
    semanales = repository.listar_liquidaciones_semanales("2026-03-02")
    assert len(semanales) == 1
    assert semanales[0]["entregas"] == 110
    assert semanales[0]["registrada_en"] != ""

    laboral = calcular_liquidacion_laboral(1_300_000, 200_000, "2026-01-01", "2027-01-01")
    repository.guardar_liquidacion_laboral({**laboral, "empleado": "KEVIN", "observaciones": "retiro"})
    laborales = repository.listar_liquidaciones_laborales("KEVIN")
    assert len(laborales) == 1
    assert laborales[0]["total_pagar"] == laboral["total_pagar"]

    ruta_semanal = generate_liquidacion_semanal_excel(repository, tmp_path, "2026-03-04")
    hoja = load_workbook(ruta_semanal)["LIQUIDACION"]
    assert hoja.cell(row=4, column=1).value == "PIPE"

    ruta_laboral = generate_liquidaciones_laborales_excel(repository, tmp_path)
    hoja_laboral = load_workbook(ruta_laboral)["LIQUIDACIONES"]
    assert hoja_laboral.cell(row=4, column=1).value == "KEVIN"


def test_liquidacion_anual_paga_prima_y_vacaciones_de_ley() -> None:
    # El corte anual liquida el periodo completo: cesantias, intereses,
    # prima y vacaciones segun la ley y el salario. No hay indemnizacion
    # porque el contrato sigue vigente.
    liquidacion = calcular_liquidacion_laboral(
        salario_base=1_300_000,
        auxilio_transporte=200_000,
        fecha_ingreso="2026-01-01",
        fecha_retiro="2027-01-01",
        tipo_liquidacion=LIQ_ANUAL,
    )

    assert liquidacion["cesantias"] == 1_500_000
    # La mitad de las cesantias se consigna al fondo y la otra mitad se le
    # entrega al empleado.
    assert liquidacion["cesantias_consignadas"] == 750_000
    assert liquidacion["cesantias_pagadas"] == 750_000
    assert liquidacion["intereses_cesantias"] == 180_000
    # Prima de ley: 30 dias de salario mas auxilio por anio trabajado.
    assert liquidacion["prima"] == 1_500_000
    # Vacaciones: 15 dias de salario por anio.
    assert liquidacion["vacaciones"] == 650_000
    assert liquidacion["indemnizacion"] == 0
    # El total liquidado no cambia; lo que cambia es cuanto recibe en mano.
    assert liquidacion["total_pagar"] == 3_830_000
    assert liquidacion["total_al_empleado"] == 3_080_000


def test_liquidacion_anual_de_medio_anio_es_proporcional() -> None:
    # Un empleado que entro a mitad de anio liquida solo ese periodo.
    liquidacion = calcular_liquidacion_laboral(
        salario_base=1_200_000,
        auxilio_transporte=0,
        fecha_ingreso="2026-07-01",
        fecha_retiro="2027-01-01",
        tipo_liquidacion=LIQ_ANUAL,
    )

    assert liquidacion["dias_trabajados"] == 180
    assert liquidacion["cesantias"] == 600_000
    assert liquidacion["prima"] == 600_000
    assert liquidacion["vacaciones"] == 300_000


def test_pension_liquida_todo_pero_sin_indemnizacion() -> None:
    pension = calcular_liquidacion_laboral(
        1_200_000, 0, "2026-01-01", "2027-01-01", tipo_liquidacion=LIQ_PENSION
    )
    voluntario = calcular_liquidacion_laboral(
        1_200_000, 0, "2026-01-01", "2027-01-01", tipo_liquidacion=LIQ_RETIRO_VOLUNTARIO
    )

    anual = calcular_liquidacion_laboral(
        1_200_000, 0, "2026-01-01", "2027-01-01", tipo_liquidacion=LIQ_ANUAL
    )

    assert pension["prima"] > 0 and pension["vacaciones"] > 0
    assert pension["indemnizacion"] == 0
    # Al retirarse, las cesantias se le pagan completas: nada al fondo.
    assert pension["cesantias_consignadas"] == 0
    assert pension["cesantias_pagadas"] == pension["cesantias"]
    assert pension["total_al_empleado"] == pension["total_pagar"]
    # Las tres clases sin indemnizacion pagan exactamente lo mismo; lo que
    # cambia es el motivo que queda registrado.
    assert pension["total_pagar"] == voluntario["total_pagar"] == anual["total_pagar"]


def test_indemnizacion_de_ley_por_despido_sin_justa_causa() -> None:
    # Hasta un anio: 30 dias de salario.
    assert calcular_indemnizacion(1_200_000, 360) == 1_200_000
    assert calcular_indemnizacion(1_200_000, 180) == 1_200_000
    # Dos anios: 30 dias del primero mas 20 del segundo.
    assert calcular_indemnizacion(1_200_000, 720) == 2_000_000
    # Sin salario o sin tiempo trabajado no hay indemnizacion.
    assert calcular_indemnizacion(0, 360) == 0
    assert calcular_indemnizacion(1_200_000, 0) == 0


def test_retiro_forzoso_sugiere_la_indemnizacion_si_no_se_indica() -> None:
    automatica = calcular_liquidacion_laboral(
        1_200_000, 0, "2026-01-01", "2027-01-01", tipo_liquidacion=LIQ_RETIRO_FORZOSO
    )

    assert automatica["indemnizacion_sugerida"] == 1_200_000
    assert automatica["indemnizacion"] == 1_200_000

    # Un valor indicado a mano manda sobre el sugerido.
    manual = calcular_liquidacion_laboral(
        1_200_000, 0, "2026-01-01", "2027-01-01",
        tipo_liquidacion=LIQ_RETIRO_FORZOSO, indemnizacion=900_000,
    )
    assert manual["indemnizacion"] == 900_000
    assert manual["total_pagar"] == automatica["total_pagar"] - 300_000


def test_la_clase_de_liquidacion_queda_guardada(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")

    for tipo in (LIQ_ANUAL, LIQ_RETIRO_FORZOSO):
        calculo = calcular_liquidacion_laboral(
            1_200_000, 0, "2026-01-01", "2027-01-01", tipo_liquidacion=tipo
        )
        repository.guardar_liquidacion_laboral({**calculo, "empleado": "KEVIN"})

    registros = repository.listar_liquidaciones_laborales("KEVIN")
    assert {r["tipo_liquidacion"] for r in registros} == {LIQ_ANUAL, LIQ_RETIRO_FORZOSO}

    ruta = generate_liquidaciones_laborales_excel(repository, tmp_path, "KEVIN")
    hoja = load_workbook(ruta)["LIQUIDACIONES"]
    clases = {hoja.cell(row=f, column=2).value for f in (4, 5)}
    assert "Retiro forzoso (despido sin justa causa)" in clases


def test_la_division_de_cesantias_queda_guardada(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    calculo = calcular_liquidacion_laboral(
        1_200_000, 0, "2026-01-01", "2027-01-01", tipo_liquidacion=LIQ_ANUAL
    )
    repository.guardar_liquidacion_laboral({**calculo, "empleado": "KEVIN"})

    registro = repository.listar_liquidaciones_laborales("KEVIN")[0]
    assert registro["cesantias_pagadas"] == 600_000
    assert registro["cesantias_consignadas"] == 600_000
    assert registro["cesantias_pagadas"] + registro["cesantias_consignadas"] == registro["cesantias"]


# --------------------- Contratistas: pago diario o semanal ---------------------


def _contratista_con_entregas(repository: GuiaRepository, entregas: list[str]) -> None:
    repository.crear_operador("pipe", "hash", "PIPE")
    repository.actualizar_datos_empleado("pipe", {"tipo_contrato": "SERVICIOS", "valor_encomienda": 1_500})
    for indice, entrega in enumerate(entregas):
        guia = f"20{indice}"
        repository.save_consolidated(build_dataframe(guia))
        repository.update_guide_details(
            guia=guia, planilla="1", destinatario="Persona", direccion="", municipio="SAN GIL",
            valor="10000", operador="PIPE", estado="E", causal="", entrega=entrega,
        )


def test_preparar_dia_cuenta_solo_las_entregas_de_ese_dia(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, ["2026-03-02", "2026-03-02", "2026-03-03"])

    dia = preparar_dia(repository, "2026-03-02")

    assert dia["fecha"] == "2026-03-02"
    pipe = dia["empleados"][0]
    assert (pipe["entregas"], pipe["subtotal"], pipe["liquidada"]) == (2, 3_000, False)


def test_un_dia_pagado_por_dia_no_se_vuelve_a_pagar_en_la_semana(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, ["2026-03-02", "2026-03-02", "2026-03-03", "2026-03-05"])
    repository.guardar_liquidacion_diaria(
        "2026-03-02", "PIPE", calcular_liquidacion_contratista(2, 1_500)
    )

    pipe = preparar_semana(repository, "2026-03-04")["empleados"][0]

    assert pipe["entregas"] == 2  # las del martes y el jueves; las del lunes ya se pagaron
    assert pipe["dias_pagados_por_dia"] == ["2026-03-02"]


def test_una_semana_liquidada_bloquea_el_pago_diario(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, ["2026-03-03"])
    repository.guardar_liquidacion_semanal("2026-03-02", "PIPE", calcular_liquidacion_semanal(1, 1_500))

    assert semana_ya_liquidada(repository, "2026-03-05", "PIPE") is True
    assert semana_ya_liquidada(repository, "2026-03-10", "PIPE") is False
    assert preparar_dia(repository, "2026-03-03")["empleados"][0]["semana_liquidada"] is True


def test_el_descuento_del_mes_se_propone_una_sola_vez(tmp_path: Path) -> None:
    """Antes la cuota del mes se proponia completa en cada semana (y con el
    pago diario seria en cada dia)."""
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, ["2026-03-02", "2026-03-03"])
    # Un valor alto por encomienda para que lo ganado alcance a cubrir el descuento.
    repository.actualizar_datos_empleado("pipe", {"tipo_contrato": "SERVICIOS", "valor_encomienda": 100_000})
    repository.crear_prestamo("PIPE", "ADELANTO", 80_000, "2026-03-01", "EFECTIVO", cuotas=1)

    lunes = preparar_dia(repository, "2026-03-02")["empleados"][0]
    assert lunes["descuento_prestamos"] == 80_000
    repository.guardar_liquidacion_diaria(
        "2026-03-02", "PIPE", calcular_liquidacion_contratista(1, 100_000, descuento_prestamos=30_000)
    )

    # Quedan 50.000 por descontar en el resto del mes, por dia o por semana.
    assert preparar_dia(repository, "2026-03-03")["empleados"][0]["descuento_prestamos"] == 50_000
    assert preparar_semana(repository, "2026-03-04")["empleados"][0]["descuento_prestamos"] == 50_000
    # Al reabrir el lunes se ve lo que se le desconto, no lo que falta.
    assert preparar_dia(repository, "2026-03-02")["empleados"][0]["descuento_prestamos"] == 30_000


def test_la_semana_siguiente_no_repite_el_descuento_ya_hecho(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, ["2026-03-03"])
    repository.crear_prestamo("PIPE", "ADELANTO", 80_000, "2026-03-01", "EFECTIVO", cuotas=1)
    repository.guardar_liquidacion_semanal(
        "2026-03-02", "PIPE", calcular_liquidacion_semanal(1, 1_500, descuento_prestamos=80_000)
    )

    assert preparar_semana(repository, "2026-03-11")["empleados"][0]["descuento_prestamos"] == 0
    assert descuento_pendiente_contratista(repository, "PIPE", "2026-03") == 0


def test_resumen_del_mes_suma_pagos_diarios_y_semanales(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, [])
    repository.guardar_liquidacion_diaria("2026-03-02", "PIPE", calcular_liquidacion_contratista(10, 1_500))
    repository.guardar_liquidacion_semanal("2026-03-09", "PIPE", calcular_liquidacion_semanal(40, 1_500))
    repository.guardar_liquidacion_semanal("2026-02-23", "PIPE", calcular_liquidacion_semanal(99, 1_500))

    resumen = resumen_contratistas_mes(repository, "2026-03")

    assert resumen["total_pagado"] == 75_000
    assert resumen["entregas_pagadas"] == 50
    assert (resumen["diarias"], resumen["semanales"]) == (1, 1)
    assert resumen["por_contratista"]["PIPE"]["liquidaciones"] == 2


def test_el_soporte_del_dia_sale_en_excel(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, [])
    repository.guardar_liquidacion_diaria("2026-03-02", "PIPE", calcular_liquidacion_contratista(10, 1_500))

    ruta = generate_liquidacion_diaria_excel(repository, tmp_path / "salida", "2026-03-02")

    assert ruta.name == "liquidacion diaria contratistas 02 marzo.xlsx"
    filas = list(load_workbook(ruta)["LIQUIDACION"].iter_rows(values_only=True))
    assert any(fila[0] == "PIPE" and fila[6] == 15_000 for fila in filas)


def test_renombrar_arrastra_las_liquidaciones_diarias(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, [])
    repository.guardar_liquidacion_diaria("2026-03-02", "PIPE", calcular_liquidacion_contratista(1, 1_500))

    repository.renombrar_operador("pipe", "FELIPE")

    assert [r["empleado"] for r in repository.listar_liquidaciones_diarias()] == ["FELIPE"]


def test_el_descuento_propuesto_no_deja_el_pago_en_negativo(tmp_path: Path) -> None:
    """Un adelanto de 80.000 contra un dia de 3.000: se proponen 3.000 y el resto
    queda pendiente para los dias siguientes."""
    repository = GuiaRepository(tmp_path / "guias.db")
    _contratista_con_entregas(repository, ["2026-03-02", "2026-03-02", "2026-03-03"])
    repository.crear_prestamo("PIPE", "ADELANTO", 80_000, "2026-03-01", "EFECTIVO", cuotas=1)

    lunes = preparar_dia(repository, "2026-03-02")["empleados"][0]
    assert (lunes["subtotal"], lunes["descuento_prestamos"], lunes["total_pagar"]) == (3_000, 3_000, 0)
    repository.guardar_liquidacion_diaria(
        "2026-03-02", "PIPE", calcular_liquidacion_contratista(2, 1_500, descuento_prestamos=3_000)
    )

    martes = preparar_dia(repository, "2026-03-03")["empleados"][0]
    assert (martes["descuento_prestamos"], martes["total_pagar"]) == (1_500, 0)
    assert descuento_pendiente_contratista(repository, "PIPE", "2026-03") == 77_000
