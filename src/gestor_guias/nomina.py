"""Prestamos, adelantos de nomina y liquidacion mensual de nomina.

Reglas de negocio (definidas por la oficina):

- **Prestamo**: cobra 2% mensual sobre el saldo pendiente de capital. Las
  cuotas se pactan al momento de otorgarlo. Los abonos se aplican primero
  a los intereses causados y el resto a capital.
- **Adelanto de nomina**: no cobra interes; se descuenta de la nomina.
- **Nomina mensual**: salario proporcional a los dias trabajados, mas
  auxilio de transporte y bonificaciones, menos salud (4%), pension (4%),
  las cuotas de prestamos/adelantos y otros descuentos.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .exporter import MONTHS_ES
from .repository import GuiaRepository


TIPO_PRESTAMO = "PRESTAMO"
TIPO_ADELANTO = "ADELANTO"
TIPOS_VALIDOS = (TIPO_PRESTAMO, TIPO_ADELANTO)

# Interes mensual sobre el saldo pendiente de un prestamo.
TASA_INTERES_MENSUAL = 0.02

# Porcentajes de ley que se descuentan al empleado.
PORCENTAJE_SALUD = 0.04
PORCENTAJE_PENSION = 0.04

# La nomina se empezo a llevar en el sistema en diciembre de 2026 (decision del
# usuario): solo se descuentan los prestamos y adelantos entregados desde esta
# fecha. Los anteriores no se borran; quedan registrados para cuando se suban
# las nominas de los meses anteriores, pero ninguna nomina ni pago los propone.
INICIO_DESCUENTOS_NOMINA = "2026-12-01"

# Base de dias de un mes de nomina en Colombia.
DIAS_MES_NOMINA = 30

HEADER_FILL = PatternFill(fill_type="solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TITLE_FONT = Font(bold=True, size=14, color="FFFFFF")
TOTAL_FILL = PatternFill(fill_type="solid", fgColor="FFF2CC")
CURRENCY_FORMAT = '"$" #,##0'


def _periodo(fecha: str) -> tuple[int, int]:
    """De 'YYYY-MM-DD' (o 'YYYY-MM') a (anio, mes)."""
    partes = str(fecha).strip()[:7].split("-")
    return int(partes[0]), int(partes[1])


def _meses_transcurridos(desde: tuple[int, int], hasta: tuple[int, int]) -> int:
    return (hasta[0] - desde[0]) * 12 + (hasta[1] - desde[1])


def _siguiente_mes(periodo: tuple[int, int]) -> tuple[int, int]:
    anio, mes = periodo
    return (anio + 1, 1) if mes == 12 else (anio, mes + 1)


def estado_prestamo(prestamo: dict, abonos: list[dict], hasta: str = "") -> dict:
    """Calcula el estado de un prestamo o adelanto a una fecha de corte.

    Para prestamos, causa 2% mensual sobre el saldo de capital vigente al
    inicio de cada mes posterior al desembolso. Los abonos del mes se
    aplican primero a intereses y el remanente a capital.
    """
    monto = int(prestamo.get("monto", 0) or 0)
    tipo = str(prestamo.get("tipo", TIPO_PRESTAMO)).strip().upper()
    cuotas = max(1, int(prestamo.get("cuotas", 1) or 1))
    inicio = _periodo(prestamo.get("fecha", ""))
    corte = _periodo(hasta) if hasta else (date.today().year, date.today().month)

    abonos_por_mes: dict[tuple[int, int], int] = {}
    for abono in abonos:
        periodo = _periodo(abono.get("fecha", ""))
        abonos_por_mes[periodo] = abonos_por_mes.get(periodo, 0) + int(abono.get("monto", 0) or 0)

    saldo_capital = monto
    interes_pendiente = 0
    interes_causado_total = 0
    interes_del_mes_corte = 0

    periodo = inicio
    while _meses_transcurridos(periodo, corte) >= 0:
        if periodo != inicio and tipo == TIPO_PRESTAMO and saldo_capital > 0:
            interes_mes = round(saldo_capital * TASA_INTERES_MENSUAL)
            interes_pendiente += interes_mes
            interes_causado_total += interes_mes
            if periodo == corte:
                interes_del_mes_corte = interes_mes

        abono_mes = abonos_por_mes.get(periodo, 0)
        if abono_mes:
            aplicado_interes = min(abono_mes, interes_pendiente)
            interes_pendiente -= aplicado_interes
            saldo_capital = max(0, saldo_capital - (abono_mes - aplicado_interes))

        if periodo == corte:
            break
        periodo = _siguiente_mes(periodo)

    total_abonado = sum(abonos_por_mes.values())
    saldo_total = saldo_capital + interes_pendiente

    cuota_capital = round(monto / cuotas) if cuotas else monto
    if tipo == TIPO_PRESTAMO:
        cuota_sugerida = min(saldo_capital, cuota_capital) + interes_pendiente
    else:
        cuota_sugerida = min(saldo_capital, cuota_capital)

    return {
        "id": prestamo.get("id"),
        "empleado": prestamo.get("empleado", ""),
        "tipo": tipo,
        "monto": monto,
        "fecha": prestamo.get("fecha", ""),
        "forma_pago": prestamo.get("forma_pago", ""),
        "cuotas": cuotas,
        "observaciones": prestamo.get("observaciones", ""),
        "abonado": total_abonado,
        "saldo_capital": saldo_capital,
        "interes_del_mes": interes_del_mes_corte,
        "interes_pendiente": interes_pendiente,
        "interes_causado": interes_causado_total,
        "saldo_total": saldo_total,
        "cuota_sugerida": min(cuota_sugerida, saldo_total),
        "estado": "PAGADO" if saldo_total <= 0 else str(prestamo.get("estado", "ACTIVO")),
    }


def estados_prestamos(
    repository: GuiaRepository, empleado: str = "", hasta: str = "", solo_pendientes: bool = False
) -> list[dict]:
    """Estado de todos los prestamos (opcionalmente de un empleado)."""
    resultado = []
    for prestamo in repository.listar_prestamos(empleado=empleado):
        estado = estado_prestamo(prestamo, repository.listar_abonos(int(prestamo["id"])), hasta)
        if solo_pendientes and estado["saldo_total"] <= 0:
            continue
        resultado.append(estado)
    return resultado


def concepto_abono_nomina(periodo: str) -> str:
    """Marca de los abonos que crea la liquidacion de la nomina de un mes."""
    return f"NOMINA {periodo}"


def _estados_para_nomina(repository: GuiaRepository, empleado: str, periodo: str) -> list[dict]:
    """Prestamos y adelantos que la nomina del periodo debe cobrar, del mas viejo al mas nuevo.

    Los abonos que creo la propia nomina de este periodo no cuentan: asi el mes
    ya liquidado sigue proponiendo el mismo descuento al reabrirlo, y volver a
    liquidarlo reemplaza esos abonos en vez de sumarles otros.
    """
    propio = concepto_abono_nomina(periodo)
    estados = []
    for prestamo in repository.listar_prestamos(empleado=empleado):
        if str(prestamo.get("fecha") or "")[:10] < INICIO_DESCUENTOS_NOMINA:
            continue
        if str(prestamo.get("fecha") or "")[:7] > periodo:
            continue
        abonos = [a for a in repository.listar_abonos(int(prestamo["id"])) if a.get("concepto") != propio]
        estado = estado_prestamo(prestamo, abonos, periodo)
        if estado["saldo_total"] > 0:
            estados.append(estado)
    return sorted(estados, key=lambda e: (str(e.get("fecha") or ""), int(e.get("id") or 0)))


def _meses_desde_inicio(periodo: str) -> list[str]:
    """Meses de nomina desde INICIO_DESCUENTOS_NOMINA hasta antes del periodo."""
    if not INICIO_DESCUENTOS_NOMINA:
        return []
    actual = _periodo(INICIO_DESCUENTOS_NOMINA)
    final = _periodo(f"{periodo}-01")
    meses = []
    while _meses_transcurridos(actual, final) > 0:
        meses.append(f"{actual[0]:04d}-{actual[1]:02d}")
        actual = _siguiente_mes(actual)
    return meses


def adelantos_cierre_pendientes(repository: GuiaRepository, empleado: str, periodo: str) -> int:
    """Adelantos del cierre de meses anteriores que su nomina no alcanzo a cobrar.

    En cada nomina liquidada lo descontado se aplica primero a los adelantos del
    cierre (plata que el repartidor ya se llevo) y despues a los prestamos. Lo que
    no alcanzo pasa al mes siguiente. Un mes sin liquidar no pasa nada: se
    cobra cuando se liquide ese mes.
    """
    pendiente = 0
    for mes in _meses_desde_inicio(periodo):
        guardada = next((r for r in repository.listar_nomina(mes)
                         if str(r.get("empleado", "")).strip().upper() == empleado.strip().upper()), None)
        if guardada is None:
            continue
        debido = pendiente + repository.sumar_adelantos_cierre_periodo(empleado, mes)
        pendiente = debido - min(int(guardada.get("descuento_prestamos") or 0), debido)
    return pendiente


def detalle_descuento_nomina(repository: GuiaRepository, empleado: str, periodo: str) -> dict:
    """De donde sale cada peso que se le descuenta al empleado en el mes.

    Son dos fuentes distintas y las dos tienen que llegar a la nomina:

    - Las **cuotas** de los prestamos y adelantos que el admin registro en
      el modulo de Prestamos.
    - Los **adelantos que el repartidor se tomo del recaudo** al cerrar su
      dia. Antes no se descontaban: el repartidor se llevaba la plata y a
      fin de mes cobraba el sueldo completo.

    Lo que ya se cobro en nominas anteriores no se vuelve a proponer: la
    liquidacion deja abonos en los prestamos (`aplicar_descuento_nomina`) y el
    saldo de los adelantos del cierre que no alcanzo pasa al mes siguiente.
    """
    cuotas = sum(estado["cuota_sugerida"] for estado in _estados_para_nomina(repository, empleado, periodo))
    del_mes = repository.sumar_adelantos_cierre_periodo(empleado, periodo)
    anteriores = adelantos_cierre_pendientes(repository, empleado, periodo)
    return {
        "cuotas_prestamos": cuotas,
        "adelantos_cierre": del_mes + anteriores,
        "adelantos_cierre_del_mes": del_mes,
        "adelantos_cierre_anteriores": anteriores,
        "total": cuotas + del_mes + anteriores,
    }


def aplicar_descuento_nomina(repository: GuiaRepository, empleado: str, periodo: str, descontado: int) -> list[dict]:
    """Deja como pagado en Prestamos lo que la nomina del periodo descontó.

    Primero se cubren los adelantos del cierre del mes (y los que quedaron de
    meses anteriores); lo que sobra abona a los prestamos y adelantos, del mas
    viejo al mas nuevo, hasta su cuota del mes y luego hasta su saldo. Si se
    descontó menos de lo debido, el resto queda como saldo para el mes
    siguiente. Volver a liquidar el mes reemplaza los abonos que ya habia dejado.
    """
    concepto = concepto_abono_nomina(periodo)
    estados = _estados_para_nomina(repository, empleado, periodo)
    for prestamo in repository.listar_prestamos(empleado=empleado):
        for abono in repository.listar_abonos(int(prestamo["id"])):
            if abono.get("concepto") == concepto:
                repository.eliminar_abono(int(abono["id"]))

    resto = max(0, int(descontado or 0))
    cierre = (repository.sumar_adelantos_cierre_periodo(empleado, periodo)
              + adelantos_cierre_pendientes(repository, empleado, periodo))
    resto -= min(resto, cierre)

    fecha = f"{periodo}-{monthrange(*(int(x) for x in periodo.split('-')[:2]))[1]:02d}"
    abonos: dict[int, int] = {}
    for tope in ("cuota_sugerida", "saldo_total"):
        for estado in estados:
            if resto <= 0:
                break
            ya = abonos.get(int(estado["id"]), 0)
            pago = min(resto, max(0, int(estado[tope]) - ya))
            if pago:
                abonos[int(estado["id"])] = ya + pago
                resto -= pago
    creados = []
    for prestamo_id, monto in abonos.items():
        repository.registrar_abono(prestamo_id, fecha, monto, concepto)
        creados.append({"prestamo_id": prestamo_id, "monto": monto, "fecha": fecha})
    return creados


def descuento_nomina_empleado(repository: GuiaRepository, empleado: str, periodo: str) -> int:
    """Cuanto se le debe descontar al empleado en la nomina del periodo."""
    return detalle_descuento_nomina(repository, empleado, periodo)["total"]


# --------------------------- Novedades de nomina ---------------------------
#
# Lo que cada novedad le quita al mes (pedido del usuario):
# - INCAPACIDAD: se paga el salario, pero no el auxilio de transporte.
# - PERMISO_NO_REMUNERADO y SUSPENSION: ni salario ni auxilio.
NOVEDAD_INCAPACIDAD = "INCAPACIDAD"
NOVEDADES_SIN_SALARIO = ("PERMISO_NO_REMUNERADO", "SUSPENSION")
TIPOS_NOVEDAD = {
    NOVEDAD_INCAPACIDAD: "Incapacidad",
    "PERMISO_NO_REMUNERADO": "Permiso no remunerado",
    "SUSPENSION": "Suspensión",
}


def dias_novedad_en_mes(fecha_inicio: str, fecha_fin: str, periodo: str) -> int:
    """Dias de la novedad que caen en el mes, con la convencion de 30 dias.

    El dia 31 no cuenta (el mes de nomina tiene 30); en febrero, una novedad
    que llega al ultimo dia completa hasta 30, igual que se paga el mes.
    """
    anio, mes = (int(x) for x in periodo.split("-")[:2])
    ultimo = monthrange(anio, mes)[1]
    inicio_mes, fin_mes = date(anio, mes, 1), date(anio, mes, ultimo)
    inicio = max(date.fromisoformat(fecha_inicio[:10]), inicio_mes)
    fin = min(date.fromisoformat(fecha_fin[:10]), fin_mes)
    if fin < inicio:
        return 0
    dias = min(fin.day, DIAS_MES_NOMINA) - min(inicio.day, DIAS_MES_NOMINA) + 1
    if inicio.day == 31:
        dias = 0
    if fin == fin_mes and ultimo < DIAS_MES_NOMINA:
        dias += DIAS_MES_NOMINA - ultimo
    return max(0, min(dias, DIAS_MES_NOMINA))


def resumen_novedades_mes(repository: GuiaRepository, empleado: str, periodo: str) -> dict:
    """Dias sin salario y dias de incapacidad del empleado en el mes."""
    anio, mes = (int(x) for x in periodo.split("-")[:2])
    desde = f"{anio:04d}-{mes:02d}-01"
    hasta = f"{anio:04d}-{mes:02d}-{monthrange(anio, mes)[1]:02d}"
    sin_salario, incapacidad, detalle = 0, 0, []
    for novedad in repository.listar_novedades_nomina(desde, hasta, empleado):
        dias = dias_novedad_en_mes(novedad["fecha_inicio"], novedad["fecha_fin"], periodo)
        if not dias:
            continue
        if novedad["tipo"] == NOVEDAD_INCAPACIDAD:
            incapacidad += dias
        else:
            sin_salario += dias
        detalle.append({
            "id": novedad["id"], "tipo": novedad["tipo"], "etiqueta": TIPOS_NOVEDAD.get(novedad["tipo"], novedad["tipo"]),
            "fecha_inicio": novedad["fecha_inicio"], "fecha_fin": novedad["fecha_fin"], "dias": dias,
        })
    sin_salario = min(sin_salario, DIAS_MES_NOMINA)
    return {
        "dias_sin_salario": sin_salario,
        "dias_incapacidad": min(incapacidad, DIAS_MES_NOMINA - sin_salario),
        "detalle": sorted(detalle, key=lambda d: d["fecha_inicio"]),
    }


def calcular_nomina_empleado(
    salario_base: int,
    dias_trabajados: int,
    auxilio_transporte: int = 0,
    bonificaciones: int = 0,
    descuento_prestamos: int = 0,
    otros_descuentos: int = 0,
    dias_incapacidad: int = 0,
) -> dict:
    """Liquida la nomina mensual de un empleado.

    Salud y pension se calculan sobre el salario devengado; el auxilio de
    transporte no es base de esos aportes. Los dias de incapacidad se pagan
    de salario (estan dentro de `dias_trabajados`) pero no de auxilio.
    """
    salario_base = int(salario_base or 0)
    dias = max(0, min(int(dias_trabajados or 0), DIAS_MES_NOMINA))
    incapacidad = max(0, min(int(dias_incapacidad or 0), dias))
    salario_devengado = round(salario_base * dias / DIAS_MES_NOMINA)
    auxilio = round(int(auxilio_transporte or 0) * (dias - incapacidad) / DIAS_MES_NOMINA)

    salud = round(salario_devengado * PORCENTAJE_SALUD)
    pension = round(salario_devengado * PORCENTAJE_PENSION)

    total_devengado = salario_devengado + auxilio + int(bonificaciones or 0)
    total_descuentos = salud + pension + int(descuento_prestamos or 0) + int(otros_descuentos or 0)

    return {
        "salario_base": salario_base,
        "dias_trabajados": dias,
        "dias_incapacidad": incapacidad,
        "salario_devengado": salario_devengado,
        "auxilio_transporte": auxilio,
        "bonificaciones": int(bonificaciones or 0),
        "total_devengado": total_devengado,
        "salud": salud,
        "pension": pension,
        "descuento_prestamos": int(descuento_prestamos or 0),
        "otros_descuentos": int(otros_descuentos or 0),
        "total_descuentos": total_descuentos,
        "total_pagar": total_devengado - total_descuentos,
    }


def auxilio_base_liquidado(auxilio_liquidado: int, dias: int, auxilio_configurado: int) -> int:
    """El auxilio mensual con el que se liquido un mes ya guardado.

    La tabla `nomina` guarda el auxilio **ya prorrateado** por los dias
    trabajados. Si ese valor se devuelve tal cual al formulario, al pulsar
    "Actualizar" se vuelve a prorratear: un mes de 15 dias con auxilio de
    200.000 quedaba en 100.000 y luego en 50.000. Aqui se deshace el
    prorrateo. Si el auxilio configurado del empleado da exactamente lo
    guardado, se usa ese (sin el peso de redondeo de dividir); si no, porque
    se ajusto a mano ese mes, se reconstruye a partir de lo guardado.
    """
    auxilio_liquidado = int(auxilio_liquidado or 0)
    auxilio_configurado = int(auxilio_configurado or 0)
    dias = max(0, min(int(dias or 0), DIAS_MES_NOMINA))
    if dias == 0:
        # Con cero dias no hay de donde reconstruirlo: se liquida en cero igual.
        return auxilio_configurado
    if round(auxilio_configurado * dias / DIAS_MES_NOMINA) == auxilio_liquidado:
        return auxilio_configurado
    return round(auxilio_liquidado * DIAS_MES_NOMINA / dias)


def detalle_nomina_guardada(registro: dict) -> dict:
    """Desglose completo de una nomina ya liquidada, para la colilla de pago.

    La tabla `nomina` no guarda el salario devengado ni los totales; se
    recalculan con la misma formula de `calcular_nomina_empleado`, asi que
    el neto coincide con el `total_pagar` guardado.
    """
    salario_base = int(registro.get("salario_base", 0) or 0)
    dias = max(0, min(int(registro.get("dias_trabajados", 0) or 0), DIAS_MES_NOMINA))
    salario_devengado = round(salario_base * dias / DIAS_MES_NOMINA)
    auxilio = int(registro.get("auxilio_transporte", 0) or 0)
    bonificaciones = int(registro.get("bonificaciones", 0) or 0)
    salud = int(registro.get("salud", 0) or 0)
    pension = int(registro.get("pension", 0) or 0)
    prestamos = int(registro.get("descuento_prestamos", 0) or 0)
    otros = int(registro.get("otros_descuentos", 0) or 0)
    return {
        "salario_base": salario_base,
        "dias_trabajados": dias,
        "dias_incapacidad": int(registro.get("dias_incapacidad", 0) or 0),
        "salario_devengado": salario_devengado,
        "auxilio_transporte": auxilio,
        "bonificaciones": bonificaciones,
        "total_devengado": salario_devengado + auxilio + bonificaciones,
        "salud": salud,
        "pension": pension,
        "descuento_prestamos": prestamos,
        "otros_descuentos": otros,
        "total_descuentos": salud + pension + prestamos + otros,
        "total_pagar": int(registro.get("total_pagar", 0) or 0),
        "observaciones": str(registro.get("observaciones", "") or ""),
    }


def _titulo(sheet, texto: str, ultima_columna: int, fila: int = 1) -> None:
    sheet.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=ultima_columna)
    celda = sheet.cell(row=fila, column=1, value=texto)
    celda.fill = HEADER_FILL
    celda.font = TITLE_FONT
    celda.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[fila].height = 22


def _encabezados(sheet, columnas: list[str], fila: int) -> None:
    for indice, nombre in enumerate(columnas, start=1):
        celda = sheet.cell(row=fila, column=indice, value=nombre)
        celda.fill = HEADER_FILL
        celda.font = HEADER_FONT
        celda.alignment = Alignment(horizontal="center", vertical="center")


def generate_informe_prestamos_excel(
    repository: GuiaRepository, output_dir: Path, year: int, month: int
) -> Path:
    """Informe mensual de prestamos y adelantos con saldos e intereses."""
    periodo = f"{year:04d}-{month:02d}"
    estados = estados_prestamos(repository, hasta=periodo)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"prestamos y adelantos {MONTHS_ES[month]} {year}.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "PRESTAMOS"

    columnas = [
        "EMPLEADO", "TIPO", "FECHA", "MONTO", "FORMA DE PAGO", "CUOTAS",
        "ABONADO", "SALDO CAPITAL", "INTERES DEL MES", "INTERES PENDIENTE",
        "SALDO TOTAL", "CUOTA DEL MES", "ESTADO", "OBSERVACIONES",
    ]
    _titulo(sheet, f"PRESTAMOS Y ADELANTOS DE NOMINA - {MONTHS_ES[month].upper()} {year}", len(columnas))
    sheet.cell(row=2, column=1, value="Los prestamos causan 2% mensual sobre el saldo; los adelantos no causan interes.")
    _encabezados(sheet, columnas, 4)

    monedas = {4, 7, 8, 9, 10, 11, 12}
    fila = 5
    for estado in estados:
        valores = [
            estado["empleado"], estado["tipo"], estado["fecha"], estado["monto"],
            estado["forma_pago"], estado["cuotas"], estado["abonado"],
            estado["saldo_capital"], estado["interes_del_mes"], estado["interes_pendiente"],
            estado["saldo_total"], estado["cuota_sugerida"], estado["estado"],
            estado["observaciones"],
        ]
        for indice, valor in enumerate(valores, start=1):
            celda = sheet.cell(row=fila, column=indice, value=valor)
            if indice in monedas:
                celda.number_format = CURRENCY_FORMAT
        fila += 1

    if fila == 5:
        sheet.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=len(columnas))
        sheet.cell(row=fila, column=1, value="Sin prestamos ni adelantos registrados").alignment = Alignment(
            horizontal="center"
        )
        fila += 1

    total_fila = fila
    celda_total = sheet.cell(row=total_fila, column=1, value="TOTALES")
    celda_total.fill = HEADER_FILL
    celda_total.font = HEADER_FONT
    for columna in (4, 7, 8, 9, 10, 11, 12):
        letra = get_column_letter(columna)
        celda = sheet.cell(row=total_fila, column=columna, value=f"=SUM({letra}5:{letra}{total_fila - 1})")
        celda.fill = HEADER_FILL
        celda.font = HEADER_FONT
        celda.number_format = CURRENCY_FORMAT

    anchos = [22, 12, 12, 14, 16, 8, 14, 15, 16, 17, 14, 14, 12, 30]
    for indice, ancho in enumerate(anchos, start=1):
        sheet.column_dimensions[get_column_letter(indice)].width = ancho

    workbook.save(output_path)
    return output_path


def generate_nomina_excel(repository: GuiaRepository, output_dir: Path, year: int, month: int) -> Path:
    """Informe mensual de nomina con devengados, deducciones y neto a pagar."""
    periodo = f"{year:04d}-{month:02d}"
    registros = repository.listar_nomina(periodo)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"nomina {MONTHS_ES[month]} {year}.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "NOMINA"

    columnas = [
        "EMPLEADO", "SALARIO BASE", "DIAS", "AUX. TRANSPORTE", "BONIFICACIONES",
        "SALUD (4%)", "PENSION (4%)", "PRESTAMOS", "OTROS DESCUENTOS",
        "NETO A PAGAR", "OBSERVACIONES",
    ]
    _titulo(sheet, f"NOMINA - {MONTHS_ES[month].upper()} {year}", len(columnas))
    _encabezados(sheet, columnas, 3)

    monedas = {2, 4, 5, 6, 7, 8, 9, 10}
    fila = 4
    for registro in registros:
        valores = [
            registro["empleado"], registro["salario_base"], registro["dias_trabajados"],
            registro["auxilio_transporte"], registro["bonificaciones"], registro["salud"],
            registro["pension"], registro["descuento_prestamos"], registro["otros_descuentos"],
            registro["total_pagar"], registro["observaciones"],
        ]
        for indice, valor in enumerate(valores, start=1):
            celda = sheet.cell(row=fila, column=indice, value=valor)
            if indice in monedas:
                celda.number_format = CURRENCY_FORMAT
        fila += 1

    if fila == 4:
        sheet.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=len(columnas))
        sheet.cell(row=fila, column=1, value="Sin nomina liquidada para este mes").alignment = Alignment(
            horizontal="center"
        )
        fila += 1

    total_fila = fila
    celda_total = sheet.cell(row=total_fila, column=1, value="TOTALES")
    celda_total.fill = HEADER_FILL
    celda_total.font = HEADER_FONT
    for columna in monedas:
        letra = get_column_letter(columna)
        celda = sheet.cell(row=total_fila, column=columna, value=f"=SUM({letra}4:{letra}{total_fila - 1})")
        celda.fill = HEADER_FILL
        celda.font = HEADER_FONT
        celda.number_format = CURRENCY_FORMAT

    anchos = [22, 15, 8, 16, 16, 13, 13, 14, 17, 15, 30]
    for indice, ancho in enumerate(anchos, start=1):
        sheet.column_dimensions[get_column_letter(indice)].width = ancho

    workbook.save(output_path)
    return output_path


def generate_nomina_pdf(repository: GuiaRepository, output_dir: Path, year: int, month: int) -> Path:
    """Version PDF del informe de nomina del mes."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    periodo = f"{year:04d}-{month:02d}"
    registros = repository.listar_nomina(periodo)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"nomina {MONTHS_ES[month]} {year}.pdf"

    def pesos(valor: object) -> str:
        return f"$ {int(valor or 0):,}".replace(",", ".")

    estilos = getSampleStyleSheet()
    elementos = [
        Paragraph(f"NOMINA - {MONTHS_ES[month].upper()} {year}", estilos["Title"]),
        Paragraph("Oficina Expresangil - Liquidacion mensual", estilos["Normal"]),
        Spacer(1, 0.5 * cm),
    ]

    filas = [["EMPLEADO", "SALARIO", "DIAS", "AUX.", "BONIF.", "SALUD", "PENSION", "PRESTAMOS", "NETO"]]
    for registro in registros:
        filas.append([
            str(registro["empleado"]),
            pesos(registro["salario_base"]),
            str(registro["dias_trabajados"]),
            pesos(registro["auxilio_transporte"]),
            pesos(registro["bonificaciones"]),
            pesos(registro["salud"]),
            pesos(registro["pension"]),
            pesos(registro["descuento_prestamos"]),
            pesos(registro["total_pagar"]),
        ])
    if len(filas) == 1:
        filas.append(["Sin nomina liquidada para este mes", "", "", "", "", "", "", "", ""])
    else:
        filas.append([
            "TOTAL", "", "", "", "", "", "", "",
            pesos(sum(int(r["total_pagar"] or 0) for r in registros)),
        ])

    tabla = Table(filas, colWidths=[5 * cm, 3 * cm, 1.5 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm, 3 * cm, 3 * cm])
    estilo = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
    ]
    if len(registros):
        estilo.append(("BACKGROUND", (0, len(filas) - 1), (-1, len(filas) - 1), colors.HexColor("#FFF2CC")))
        estilo.append(("FONTNAME", (0, len(filas) - 1), (-1, len(filas) - 1), "Helvetica-Bold"))
    tabla.setStyle(TableStyle(estilo))
    elementos.append(tabla)

    documento = SimpleDocTemplate(str(output_path), pagesize=landscape(letter), title=output_path.stem)
    documento.build(elementos)
    return output_path
