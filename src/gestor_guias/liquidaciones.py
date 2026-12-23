"""Liquidaciones: pago de contratistas y liquidacion laboral definitiva.

Dos cosas distintas, en modulos separados del panel:

- **Contratistas (contrato de SERVICIOS)**: se les paga un valor fijo por
  cada encomienda entregada (estado `E`, por F_ENTREGA), menos las cuotas de
  prestamos o adelantos que tengan pendientes. Se liquidan **por dia** o
  **por semana**, sin pagar dos veces lo mismo: un dia ya pagado por dia no
  vuelve a contar en la semana, y una semana ya liquidada no admite pagos
  diarios.
- **Laboral definitiva (contrato de NOMINA)**: al retirar a un empleado se
  liquidan cesantias, intereses de cesantias, prima y vacaciones segun su
  fecha de ingreso, mas la indemnizacion si aplica.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .exporter import MONTHS_ES
from .nomina import CURRENCY_FORMAT, HEADER_FILL, HEADER_FONT, TITLE_FONT, descuento_nomina_empleado
from .repository import GuiaRepository


CONTRATO_NOMINA = "NOMINA"
CONTRATO_SERVICIOS = "SERVICIOS"
CONTRATOS_VALIDOS = (CONTRATO_NOMINA, CONTRATO_SERVICIOS)

# Clases de liquidacion laboral. Todas liquidan cesantias, intereses,
# prima y vacaciones de ley sobre el periodo indicado; lo que cambia es el
# motivo y si hay indemnizacion:
#
# - ANUAL: corte de fin de anio con el contrato vigente. Se liquida el
#   periodo del anio (las fechas son el inicio y el fin del periodo, no
#   el ingreso y el retiro del empleado).
# - RETIRO_VOLUNTARIO (renuncia) y PENSION: liquidacion final SIN
#   indemnizacion.
# - RETIRO_FORZOSO (despido sin justa causa): liquidacion final MAS la
#   indemnizacion del articulo 64 del CST.
LIQ_ANUAL = "ANUAL"
LIQ_RETIRO_VOLUNTARIO = "RETIRO_VOLUNTARIO"
LIQ_RETIRO_FORZOSO = "RETIRO_FORZOSO"
LIQ_PENSION = "PENSION"
TIPOS_LIQUIDACION = (LIQ_ANUAL, LIQ_RETIRO_VOLUNTARIO, LIQ_RETIRO_FORZOSO, LIQ_PENSION)

# Etiquetas para informes y pantallas.
ETIQUETAS_LIQUIDACION = {
    LIQ_ANUAL: "Liquidacion anual de cesantias",
    LIQ_RETIRO_VOLUNTARIO: "Retiro voluntario (renuncia)",
    LIQ_RETIRO_FORZOSO: "Retiro forzoso (despido sin justa causa)",
    LIQ_PENSION: "Se pensiona",
}

# Solo el despido sin justa causa genera indemnizacion.
TIPOS_CON_INDEMNIZACION = (LIQ_RETIRO_FORZOSO,)

# Convenciones laborales colombianas para la liquidacion definitiva.
DIAS_ANIO_LABORAL = 360
TASA_INTERESES_CESANTIAS = 0.12
DIAS_VACACIONES_BASE = 720  # 15 dias habiles por anio trabajado

# En el corte anual el administrador elige, empleado por empleado, si las
# cesantias se retienen completas para consignarlas a su fondo o se le
# entregan completas. Por defecto se consignan: es lo que manda el articulo 99
# de la Ley 50 de 1990, antes del 15 de febrero del anio siguiente. Al
# retirarse se le pagan siempre a el (numeral 4 del mismo articulo).
DIA_LIMITE_CONSIGNACION = (2, 14)

# Vacaciones en el corte anual: con el contrato vigente se disfrutan. Solo se
# pagan en dinero a quien lo solicite, y la ley permite hasta la mitad (numeral
# 1 del articulo 189 del CST, con acuerdo escrito). En los retiros se paga todo.
VACACIONES_DISFRUTA = "DISFRUTA"
VACACIONES_MITAD = "MITAD"
VACACIONES_TODAS = "TODAS"

# Indemnizacion por despido sin justa causa (art. 64 CST, contrato a
# termino indefinido con salario inferior a 10 SMMLV): 30 dias de salario
# por el primer anio y 20 dias por cada anio siguiente, proporcional por
# fraccion. Si el salario supera 10 SMMLV la ley usa 20 y 15 dias; ese
# caso no aplica en la oficina, pero el valor siempre se puede editar.
DIAS_INDEMNIZACION_PRIMER_ANIO = 30
DIAS_INDEMNIZACION_ANIO_ADICIONAL = 20
DIAS_MES_INDEMNIZACION = 30


def calcular_indemnizacion(salario_base: int, dias_trabajados: int) -> int:
    """Indemnizacion sugerida por despido sin justa causa."""
    salario_base = int(salario_base or 0)
    dias_trabajados = max(0, int(dias_trabajados or 0))
    if salario_base <= 0 or dias_trabajados <= 0:
        return 0

    salario_diario = salario_base / DIAS_MES_INDEMNIZACION
    if dias_trabajados <= DIAS_ANIO_LABORAL:
        dias_a_pagar = DIAS_INDEMNIZACION_PRIMER_ANIO
    else:
        adicionales = dias_trabajados - DIAS_ANIO_LABORAL
        dias_a_pagar = (
            DIAS_INDEMNIZACION_PRIMER_ANIO
            + DIAS_INDEMNIZACION_ANIO_ADICIONAL * adicionales / DIAS_ANIO_LABORAL
        )
    return round(salario_diario * dias_a_pagar)


def inicio_de_semana(fecha: str | date) -> date:
    """Lunes de la semana a la que pertenece la fecha."""
    dia = date.fromisoformat(str(fecha)[:10]) if isinstance(fecha, str) else fecha
    return dia - timedelta(days=dia.weekday())


def rango_semana(fecha: str | date) -> tuple[date, date]:
    """(lunes, domingo) de la semana de la fecha."""
    lunes = inicio_de_semana(fecha)
    return lunes, lunes + timedelta(days=6)


def dias_laborales_360(desde: str, hasta: str) -> int:
    """Dias entre dos fechas con la convencion de 360 dias (meses de 30).

    Es la base que usa la liquidacion laboral en Colombia. El ultimo dia
    tambien se trabajo y cuenta: del 1 de enero al 31 de diciembre son 360.
    """
    inicio = date.fromisoformat(str(desde)[:10])
    fin = date.fromisoformat(str(hasta)[:10])
    if fin < inicio:
        return 0
    dias_inicio = min(inicio.day, 30)
    dias_fin = min(fin.day, 30)
    return (fin.year - inicio.year) * 360 + (fin.month - inicio.month) * 30 + (dias_fin - dias_inicio) + 1


def calcular_liquidacion_semanal(
    entregas: int,
    valor_encomienda: int,
    descuento_prestamos: int = 0,
    otros_descuentos: int = 0,
) -> dict:
    """Pago semanal de un contratista por encomiendas entregadas."""
    entregas = max(0, int(entregas or 0))
    valor_encomienda = int(valor_encomienda or 0)
    subtotal = entregas * valor_encomienda
    descuentos = int(descuento_prestamos or 0) + int(otros_descuentos or 0)
    return {
        "entregas": entregas,
        "valor_encomienda": valor_encomienda,
        "subtotal": subtotal,
        "descuento_prestamos": int(descuento_prestamos or 0),
        "otros_descuentos": int(otros_descuentos or 0),
        "total_pagar": subtotal - descuentos,
    }


# La cuenta del dia es la misma que la de la semana.
calcular_liquidacion_contratista = calcular_liquidacion_semanal


def descuento_ya_aplicado(
    repository: GuiaRepository,
    empleado: str,
    periodo_mes: str,
    excluir_dia: str = "",
    excluir_semana: str = "",
) -> int:
    """Cuanto se le desconto ya en el mes al contratista, por dia y por semana.

    Una semana cuenta en el mes en que empieza (su lunes), igual que la
    propuesta de descuento de `preparar_semana`. Se excluye el registro que se
    esta preparando, para que al reabrirlo no se descuente de si mismo.
    """
    ultimo_dia = f"{periodo_mes}-31"
    total = sum(
        int(registro["descuento_prestamos"] or 0)
        for registro in repository.listar_liquidaciones_diarias(f"{periodo_mes}-01", ultimo_dia, empleado)
        if registro["fecha"] != excluir_dia
    )
    total += sum(
        int(registro["descuento_prestamos"] or 0)
        for registro in repository.listar_liquidaciones_semanales(empleado=empleado)
        if str(registro["semana_inicio"]).startswith(periodo_mes)
        and registro["semana_inicio"] != excluir_semana
    )
    return total


def descuento_pendiente_contratista(
    repository: GuiaRepository,
    empleado: str,
    periodo_mes: str,
    excluir_dia: str = "",
    excluir_semana: str = "",
) -> int:
    """Descuento del mes que todavia no se le ha hecho al contratista.

    `descuento_nomina_empleado` da el descuento de **todo el mes** (cuotas de
    prestamos y adelantos). Antes se proponia completo en cada semana; con el
    pago diario seria hasta treinta veces. Se propone una sola vez: el total
    del mes menos lo ya descontado en otras liquidaciones de ese mes.
    """
    total_mes = descuento_nomina_empleado(repository, empleado, periodo_mes)
    aplicado = descuento_ya_aplicado(repository, empleado, periodo_mes, excluir_dia, excluir_semana)
    return max(0, total_mes - aplicado)


def descuento_propuesto(pendiente: int, entregas: int, valor_encomienda: int) -> int:
    """El descuento que se propone en un pago: lo pendiente, sin pasar de lo ganado.

    Un adelanto de 100.000 contra un dia de 7.500 dejaria el neto en negativo.
    Se descuenta hasta lo que gano en ese pago y el resto sigue pendiente para
    los siguientes, porque `descuento_pendiente_contratista` mira lo aplicado.
    """
    ganado = max(0, int(entregas or 0)) * int(valor_encomienda or 0)
    return max(0, min(int(pendiente or 0), ganado))


def preparar_semana(repository: GuiaRepository, fecha: str) -> dict:
    """Datos de la semana para liquidar a todos los contratistas de servicios.

    Los dias que el contratista ya cobro por liquidacion diaria no cuentan:
    sus entregas ya se pagaron.
    """
    lunes, domingo = rango_semana(fecha)
    semana_inicio = lunes.isoformat()
    dias = [(lunes + timedelta(days=i)).isoformat() for i in range(7)]

    guardadas = {
        registro["empleado"]: registro
        for registro in repository.listar_liquidaciones_semanales(semana_inicio)
    }
    pagados_por_dia: dict[str, set[str]] = {}
    for registro in repository.listar_liquidaciones_diarias(semana_inicio, domingo.isoformat()):
        pagados_por_dia.setdefault(registro["empleado"], set()).add(registro["fecha"])
    entregas_por_dia = {dia: repository.contar_entregas_periodo(dia, dia) for dia in dias}
    periodo_mes = semana_inicio[:7]

    empleados = []
    for empleado in repository.listar_empleados_nomina(CONTRATO_SERVICIOS):
        nombre = empleado["nombre"]
        dias_pagados = sorted(pagados_por_dia.get(nombre, set()))
        # Entregas de la semana en los dias que no se pagaron por dia.
        entregas_reales = sum(
            entregas_por_dia[dia].get(nombre, 0) for dia in dias if dia not in dias_pagados
        )
        guardada = guardadas.get(nombre)
        # Un desactivado o de solo registro no se ofrece, salvo que ese pago ya este hecho.
        if not guardada and not se_ofrece_para_pago(empleado):
            continue
        entregas = guardada["entregas"] if guardada else entregas_reales
        valor = guardada["valor_encomienda"] if guardada else empleado["valor_encomienda"]
        descuento = (
            guardada["descuento_prestamos"] if guardada
            else descuento_propuesto(
                descuento_pendiente_contratista(repository, nombre, periodo_mes, excluir_semana=semana_inicio),
                entregas, valor,
            )
        )
        calculo = calcular_liquidacion_semanal(
            entregas, valor, descuento, guardada["otros_descuentos"] if guardada else 0
        )
        empleados.append({
            "usuario": empleado["usuario"],
            "nombre": nombre,
            "apellidos": empleado["apellidos"],
            "cargo": empleado["cargo"],
            "entregas_reales": entregas_reales,
            "dias_pagados_por_dia": dias_pagados,
            "observaciones": guardada["observaciones"] if guardada else "",
            "forma_pago": guardada["forma_pago"] if guardada else "",
            "liquidada": guardada is not None,
            **calculo,
        })

    return {
        "semana_inicio": semana_inicio,
        "semana_fin": domingo.isoformat(),
        "empleados": empleados,
    }


def esta_activo(empleado: dict) -> bool:
    """`activo` en 0 es un contratista desactivado (no se le ofrece pago nuevo)."""
    valor = empleado.get("activo")
    return valor is None or int(valor) != 0


def es_pagable(empleado: dict) -> bool:
    """`pagable` en 0 es un contratista de solo registro (p. ej. OFICINA): nunca se le paga."""
    valor = empleado.get("pagable")
    return valor is None or int(valor) != 0


def se_ofrece_para_pago(empleado: dict) -> bool:
    return esta_activo(empleado) and es_pagable(empleado)


def preparar_dia(repository: GuiaRepository, fecha: str) -> dict:
    """Datos de un dia para liquidar a los contratistas de servicios.

    Si la semana de ese dia ya se le liquido a un contratista, su dia queda
    **bloqueado**: esas entregas ya estan pagadas en la semana.
    """
    dia = date.fromisoformat(str(fecha)[:10]).isoformat()
    lunes = inicio_de_semana(dia).isoformat()
    entregas_por_operador = repository.contar_entregas_periodo(dia, dia)
    guardadas = {
        registro["empleado"]: registro
        for registro in repository.listar_liquidaciones_diarias(dia, dia)
    }
    semanales = {registro["empleado"] for registro in repository.listar_liquidaciones_semanales(lunes)}
    periodo_mes = dia[:7]

    empleados = []
    for empleado in repository.listar_empleados_nomina(CONTRATO_SERVICIOS):
        nombre = empleado["nombre"]
        guardada = guardadas.get(nombre)
        # Un desactivado o de solo registro no se ofrece, salvo que ese pago ya este hecho.
        if not guardada and not se_ofrece_para_pago(empleado):
            continue
        entregas_reales = entregas_por_operador.get(nombre, 0)
        entregas = guardada["entregas"] if guardada else entregas_reales
        valor = guardada["valor_encomienda"] if guardada else empleado["valor_encomienda"]
        descuento = (
            guardada["descuento_prestamos"] if guardada
            else descuento_propuesto(
                descuento_pendiente_contratista(repository, nombre, periodo_mes, excluir_dia=dia),
                entregas, valor,
            )
        )
        calculo = calcular_liquidacion_contratista(
            entregas, valor, descuento, guardada["otros_descuentos"] if guardada else 0
        )
        empleados.append({
            "usuario": empleado["usuario"],
            "nombre": nombre,
            "apellidos": empleado["apellidos"],
            "cargo": empleado["cargo"],
            "entregas_reales": entregas_reales,
            "observaciones": guardada["observaciones"] if guardada else "",
            "forma_pago": guardada["forma_pago"] if guardada else "",
            "liquidada": guardada is not None,
            "semana_liquidada": nombre in semanales,
            **calculo,
        })

    return {"fecha": dia, "semana_inicio": lunes, "empleados": empleados}


def semana_ya_liquidada(repository: GuiaRepository, fecha: str, empleado: str) -> bool:
    """La semana del dia ya tiene liquidacion semanal para el contratista."""
    lunes = inicio_de_semana(fecha).isoformat()
    return bool(repository.listar_liquidaciones_semanales(lunes, empleado))


def resumen_contratistas_mes(repository: GuiaRepository, periodo_mes: str) -> dict:
    """Lo pagado a contratistas en el mes, por dia y por semana.

    Una semana cuenta en el mes de su lunes, como el descuento.
    """
    diarias = repository.listar_liquidaciones_diarias(f"{periodo_mes}-01", f"{periodo_mes}-31")
    semanales = [
        registro for registro in repository.listar_liquidaciones_semanales()
        if str(registro["semana_inicio"]).startswith(periodo_mes)
    ]
    por_contratista: dict[str, dict] = {}
    for registro in [*diarias, *semanales]:
        fila = por_contratista.setdefault(
            registro["empleado"], {"total_pagado": 0, "entregas": 0, "liquidaciones": 0}
        )
        fila["total_pagado"] += int(registro["total_pagar"] or 0)
        fila["entregas"] += int(registro["entregas"] or 0)
        fila["liquidaciones"] += 1
    # Historial de pagos del mes, uno por fila, en el mismo criterio que el
    # libro de caja: lo que suma aqui es lo que entra como egreso.
    pagos = [
        {**registro, "tipo": "DIA", "periodo": registro["fecha"]} for registro in diarias
    ] + [
        {**registro, "tipo": "SEMANA", "periodo": registro["semana_inicio"]} for registro in semanales
    ]
    pagos.sort(key=lambda p: (str(p["periodo"]), str(p.get("registrada_en") or "")), reverse=True)
    return {
        "periodo": periodo_mes,
        "total_pagado": sum(fila["total_pagado"] for fila in por_contratista.values()),
        "entregas_pagadas": sum(fila["entregas"] for fila in por_contratista.values()),
        "diarias": len(diarias),
        "semanales": len(semanales),
        "por_contratista": por_contratista,
        "pagos": pagos,
    }


def calcular_liquidacion_laboral(
    salario_base: int,
    auxilio_transporte: int,
    fecha_ingreso: str,
    fecha_retiro: str,
    tipo_liquidacion: str = LIQ_RETIRO_VOLUNTARIO,
    dias_prima: int | None = None,
    dias_vacaciones: int | None = None,
    indemnizacion: int | None = None,
    otros_descuentos: int = 0,
    consignar_cesantias: bool = True,
    pago_vacaciones: str = VACACIONES_DISFRUTA,
) -> dict:
    """Liquidacion laboral de un empleado de nomina, segun su clase.

    Todas las clases liquidan cesantias, intereses, prima y vacaciones de
    ley sobre el periodo entre las dos fechas. Cesantias, intereses y prima
    se calculan sobre salario + auxilio de transporte; las vacaciones solo
    sobre el salario. Los dias de prima y de vacaciones se pueden ajustar
    (por defecto, todos los dias del periodo).

    Lo que cambia entre clases:

    - ANUAL: corte de fin de anio con el contrato vigente; las fechas
      delimitan el periodo del anio, no el ingreso y retiro del empleado.
      Con `consignar_cesantias` las cesantias se retienen completas para el
      fondo del empleado; sin el, se le entregan completas. Las vacaciones
      se pagan segun `pago_vacaciones` (nada, la mitad o todas), salvo que se
      indiquen los dias a mano.
    - RETIRO_VOLUNTARIO y PENSION: liquidacion final sin indemnizacion.
    - RETIRO_FORZOSO: agrega la indemnizacion sugerida por el articulo 64
      del CST si no se indica una a mano.
    """
    salario_base = int(salario_base or 0)
    auxilio_transporte = int(auxilio_transporte or 0)
    tipo = str(tipo_liquidacion or LIQ_RETIRO_VOLUNTARIO).strip().upper()
    if tipo not in TIPOS_LIQUIDACION:
        tipo = LIQ_RETIRO_VOLUNTARIO
    dias_trabajados = dias_laborales_360(fecha_ingreso, fecha_retiro)

    base_prestacional = salario_base + auxilio_transporte
    cesantias = round(base_prestacional * dias_trabajados / DIAS_ANIO_LABORAL)
    intereses = round(cesantias * dias_trabajados * TASA_INTERESES_CESANTIAS / DIAS_ANIO_LABORAL)

    # Prima de ley sobre todos los dias del periodo; las vacaciones igual, salvo
    # en el corte anual, donde se disfrutan.
    dias_prima_efectivos = dias_trabajados if dias_prima is None else max(0, int(dias_prima))
    if dias_vacaciones is not None:
        dias_vacaciones_efectivos = max(0, int(dias_vacaciones))
    elif tipo != LIQ_ANUAL or pago_vacaciones == VACACIONES_TODAS:
        dias_vacaciones_efectivos = dias_trabajados
    elif pago_vacaciones == VACACIONES_MITAD:
        # Conservar medio día cuando el periodo tiene días impares.
        dias_vacaciones_efectivos = dias_trabajados / 2
    else:
        dias_vacaciones_efectivos = 0

    prima = round(base_prestacional * dias_prima_efectivos / DIAS_ANIO_LABORAL)
    vacaciones = round(salario_base * dias_vacaciones_efectivos / DIAS_VACACIONES_BASE)

    # Solo el corte anual consigna al fondo; al retirarse se le pagan a el.
    cesantias_consignadas = cesantias if tipo == LIQ_ANUAL and consignar_cesantias else 0
    cesantias_pagadas = cesantias - cesantias_consignadas

    # La indemnizacion solo existe en el despido sin justa causa; si no se
    # indica un valor, se sugiere el de ley.
    indemnizacion_sugerida = (
        calcular_indemnizacion(salario_base, dias_trabajados)
        if tipo in TIPOS_CON_INDEMNIZACION else 0
    )
    if tipo not in TIPOS_CON_INDEMNIZACION:
        indemnizacion_final = 0
    elif indemnizacion is None or str(indemnizacion).strip() == "":
        indemnizacion_final = indemnizacion_sugerida
    else:
        indemnizacion_final = int(indemnizacion or 0)

    total = (
        cesantias + intereses + prima + vacaciones
        + indemnizacion_final - int(otros_descuentos or 0)
    )
    return {
        "tipo_liquidacion": tipo,
        "etiqueta_tipo": ETIQUETAS_LIQUIDACION[tipo],
        "fecha_ingreso": str(fecha_ingreso)[:10],
        "fecha_retiro": str(fecha_retiro)[:10],
        "dias_trabajados": dias_trabajados,
        "dias_prima": dias_prima_efectivos,
        "dias_vacaciones": dias_vacaciones_efectivos,
        "salario_base": salario_base,
        "auxilio_transporte": auxilio_transporte,
        "cesantias": cesantias,
        "intereses_cesantias": intereses,
        "cesantias_pagadas": cesantias_pagadas,
        "cesantias_consignadas": cesantias_consignadas,
        "prima": prima,
        "vacaciones": vacaciones,
        "indemnizacion": indemnizacion_final,
        "indemnizacion_sugerida": indemnizacion_sugerida,
        "otros_descuentos": int(otros_descuentos or 0),
        "total_pagar": total,
        "total_al_empleado": total - cesantias_consignadas,
    }


def _escribir_hoja(sheet, titulo: str, columnas: list[str], filas: list[list], monedas: set[int]) -> None:
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(columnas))
    celda = sheet.cell(row=1, column=1, value=titulo)
    celda.fill = HEADER_FILL
    celda.font = TITLE_FONT
    celda.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 22

    for indice, nombre in enumerate(columnas, start=1):
        encabezado = sheet.cell(row=3, column=indice, value=nombre)
        encabezado.fill = HEADER_FILL
        encabezado.font = HEADER_FONT
        encabezado.alignment = Alignment(horizontal="center", vertical="center")

    fila_actual = 4
    for valores in filas:
        for indice, valor in enumerate(valores, start=1):
            celda = sheet.cell(row=fila_actual, column=indice, value=valor)
            if indice in monedas:
                celda.number_format = CURRENCY_FORMAT
        fila_actual += 1

    if not filas:
        sheet.merge_cells(start_row=fila_actual, start_column=1, end_row=fila_actual, end_column=len(columnas))
        sheet.cell(row=fila_actual, column=1, value="Sin registros").alignment = Alignment(horizontal="center")
        fila_actual += 1

    total_fila = sheet.cell(row=fila_actual, column=1, value="TOTALES")
    total_fila.fill = HEADER_FILL
    total_fila.font = HEADER_FONT
    for columna in monedas:
        letra = get_column_letter(columna)
        celda = sheet.cell(row=fila_actual, column=columna, value=f"=SUM({letra}4:{letra}{fila_actual - 1})")
        celda.fill = HEADER_FILL
        celda.font = HEADER_FONT
        celda.number_format = CURRENCY_FORMAT

    for indice in range(1, len(columnas) + 1):
        sheet.column_dimensions[get_column_letter(indice)].width = 18
    sheet.column_dimensions["A"].width = 24


def generate_liquidacion_semanal_excel(
    repository: GuiaRepository, output_dir: Path, fecha: str
) -> Path:
    """Soporte de pago de la semana para los contratistas de servicios."""
    lunes, domingo = rango_semana(fecha)
    registros = repository.listar_liquidaciones_semanales(lunes.isoformat())

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"liquidacion semanal {lunes.isoformat()}.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "LIQUIDACION"
    _escribir_hoja(
        sheet,
        f"LIQUIDACION SEMANAL DE SERVICIOS - {lunes.isoformat()} al {domingo.isoformat()}",
        ["EMPLEADO", "ENTREGAS", "VALOR X ENCOMIENDA", "SUBTOTAL",
         "PRESTAMOS", "OTROS DESCUENTOS", "NETO A PAGAR", "FORMA DE PAGO", "OBSERVACIONES"],
        [
            [
                r["empleado"], r["entregas"], r["valor_encomienda"], r["subtotal"],
                r["descuento_prestamos"], r["otros_descuentos"], r["total_pagar"],
                r["forma_pago"], r["observaciones"],
            ]
            for r in registros
        ],
        monedas={3, 4, 5, 6, 7},
    )
    workbook.save(output_path)
    return output_path


def generate_liquidacion_diaria_excel(
    repository: GuiaRepository, output_dir: Path, fecha: str
) -> Path:
    """Soporte de pago del dia para los contratistas de servicios."""
    dia = date.fromisoformat(str(fecha)[:10])
    registros = repository.listar_liquidaciones_diarias(dia.isoformat(), dia.isoformat())

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"liquidacion diaria contratistas {dia.day:02d} {MONTHS_ES[dia.month]}.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "LIQUIDACION"
    _escribir_hoja(
        sheet,
        f"LIQUIDACION DIARIA DE CONTRATISTAS - {dia.isoformat()}",
        ["CONTRATISTA", "ENTREGAS", "VALOR X ENCOMIENDA", "SUBTOTAL",
         "PRESTAMOS", "OTROS DESCUENTOS", "NETO A PAGAR", "FORMA DE PAGO", "OBSERVACIONES"],
        [
            [
                r["empleado"], r["entregas"], r["valor_encomienda"], r["subtotal"],
                r["descuento_prestamos"], r["otros_descuentos"], r["total_pagar"],
                r["forma_pago"], r["observaciones"],
            ]
            for r in registros
        ],
        monedas={3, 4, 5, 6, 7},
    )
    workbook.save(output_path)
    return output_path


def cesantias_por_consignar(repository: GuiaRepository, empleado: str = "") -> list[dict]:
    """Cesantias retenidas en los cortes anuales, ordenadas por fondo.

    El fondo es el que tenia el empleado al liquidarlo; si entonces no estaba
    en la ficha, se usa el que tenga hoy.
    """
    fichas = {ficha["nombre"]: ficha for ficha in repository.listar_empleados_nomina()}
    filas = []
    for registro in repository.listar_liquidaciones_laborales(empleado):
        if not int(registro["cesantias_consignadas"] or 0):
            continue
        ficha = fichas.get(registro["empleado"], {})
        anio = int(str(registro["fecha_retiro"])[:4])
        filas.append({
            "fondo": registro.get("fondo_cesantias") or ficha.get("fondo_cesantias") or "SIN FONDO",
            "empleado": f"{registro['empleado']} {ficha.get('apellidos') or ''}".strip(),
            "cedula": ficha.get("cedula") or "",
            "desde": registro["fecha_ingreso"],
            "hasta": registro["fecha_retiro"],
            "valor": int(registro["cesantias_consignadas"]),
            "fecha_limite": date(anio + 1, *DIA_LIMITE_CONSIGNACION).isoformat(),
        })
    return sorted(filas, key=lambda fila: (-int(fila["hasta"][:4]), fila["fondo"], fila["empleado"]))


def generate_liquidaciones_laborales_excel(
    repository: GuiaRepository, output_dir: Path, empleado: str = ""
) -> Path:
    """Historico de liquidaciones laborales definitivas."""
    registros = repository.listar_liquidaciones_laborales(empleado)

    output_dir.mkdir(parents=True, exist_ok=True)
    sufijo = f" {empleado}" if empleado else ""
    output_path = output_dir / f"liquidaciones laborales{sufijo}.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "LIQUIDACIONES"
    _escribir_hoja(
        sheet,
        "LIQUIDACIONES LABORALES DEFINITIVAS",
        ["EMPLEADO", "CLASE", "INGRESO", "RETIRO", "DIAS", "SALARIO", "AUXILIO", "CESANTIAS",
         "CES. AL EMPLEADO", "CES. CONSIGNADAS", "INT. CESANTIAS", "PRIMA", "VACACIONES",
         "INDEMNIZACION", "DESCUENTOS", "TOTAL LIQUIDADO", "OBSERVACIONES"],
        [
            [
                r["empleado"],
                ETIQUETAS_LIQUIDACION.get(r.get("tipo_liquidacion", ""), r.get("tipo_liquidacion", "")),
                r["fecha_ingreso"], r["fecha_retiro"], r["dias_trabajados"],
                r["salario_base"], r["auxilio_transporte"], r["cesantias"],
                r["cesantias_pagadas"], r["cesantias_consignadas"],
                r["intereses_cesantias"], r["prima"], r["vacaciones"],
                r["indemnizacion"], r["otros_descuentos"], r["total_pagar"],
                r["observaciones"],
            ]
            for r in registros
        ],
        monedas={6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16},
    )
    _escribir_hoja(
        workbook.create_sheet("CONSIGNACION CESANTIAS"),
        "CESANTIAS PARA CONSIGNAR AL FONDO",
        ["EMPLEADO", "CEDULA", "FONDO", "DESDE", "HASTA", "VALOR A CONSIGNAR", "CONSIGNAR A MAS TARDAR"],
        [
            [f["empleado"], f["cedula"], f["fondo"], f["desde"], f["hasta"], f["valor"], f["fecha_limite"]]
            for f in cesantias_por_consignar(repository, empleado)
        ],
        monedas={6},
    )
    workbook.save(output_path)
    return output_path
