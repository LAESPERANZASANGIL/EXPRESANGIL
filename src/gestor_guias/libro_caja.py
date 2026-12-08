"""Informe en Excel del libro de caja (Ingresos y Egresos) de un mes.

Toma exactamente lo mismo que muestra la pantalla
(`repository.resumen_ingresos_egresos`): lo digitado mas los egresos que
llegan solos de la nomina, el pago a contratistas, los cierres y los
prestamos. Asi el archivo y la
pantalla no pueden contradecirse.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .exporter import MONTHS_ES
from .nomina import CURRENCY_FORMAT, HEADER_FILL, HEADER_FONT, TOTAL_FILL, _encabezados, _titulo
from .repository import GuiaRepository

INGRESO_FONT = Font(color="1E7B34")
EGRESO_FONT = Font(color="A31515")
AUTOMATICO_FILL = PatternFill(fill_type="solid", fgColor="F2F2F2")


def _fecha_visible(fecha: str) -> str:
    """Los automaticos llevan solo el mes (AAAA-MM): valen por el mes completo."""
    texto = str(fecha or "")
    return f"{texto} (mes)" if len(texto) == 7 else texto


def generate_libro_caja_excel(
    repository: GuiaRepository, output_dir: Path, year: int, month: int
) -> Path:
    """Libro de caja del mes: movimientos, totales y resumen por categoria."""
    resumen = repository.resumen_ingresos_egresos(year, month)
    movimientos = sorted(
        resumen["movimientos"],
        key=lambda m: (str(m.get("fecha", "")), m.get("tipo", ""), str(m.get("categoria", ""))),
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"libro de caja {MONTHS_ES[month]} {year}.xlsx"
    workbook = Workbook()

    # ------------------------------ MOVIMIENTOS ------------------------------
    sheet = workbook.active
    sheet.title = "MOVIMIENTOS"
    columnas = [
        "FECHA", "TIPO", "CATEGORIA", "DESCRIPCION", "FORMA DE PAGO", "ORIGEN", "INGRESO", "EGRESO",
    ]
    _titulo(sheet, f"LIBRO DE CAJA - {MONTHS_ES[month].upper()} {year}", len(columnas))
    sheet.cell(
        row=2,
        column=1,
        value=(
            "Los movimientos AUTOMATICOS vienen de la nomina, el pago a contratistas, los cierres y los prestamos; "
            "se corrigen en su modulo, no aqui. El recaudo no es ingreso de la oficina."
        ),
    )
    _encabezados(sheet, columnas, 4)

    fila = 5
    for movimiento in movimientos:
        automatico = bool(movimiento.get("automatico"))
        es_ingreso = movimiento.get("tipo") == "INGRESO"
        valor = int(movimiento.get("valor", 0) or 0)
        valores = [
            _fecha_visible(movimiento.get("fecha", "")),
            movimiento.get("tipo", ""),
            movimiento.get("categoria", "") or "SIN CATEGORIA",
            movimiento.get("descripcion", ""),
            movimiento.get("forma_pago", ""),
            "AUTOMATICO" if automatico else "DIGITADO",
            valor if es_ingreso else None,
            None if es_ingreso else valor,
        ]
        for indice, contenido in enumerate(valores, start=1):
            celda = sheet.cell(row=fila, column=indice, value=contenido)
            if indice in (7, 8):
                celda.number_format = CURRENCY_FORMAT
                celda.font = INGRESO_FONT if indice == 7 else EGRESO_FONT
            if automatico:
                celda.fill = AUTOMATICO_FILL
        fila += 1

    if fila == 5:
        sheet.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=len(columnas))
        sheet.cell(row=fila, column=1, value="Sin movimientos en el mes").alignment = Alignment(
            horizontal="center"
        )
        fila += 1

    total_fila = fila
    sheet.cell(row=total_fila, column=1, value="TOTALES")
    for columna in (7, 8):
        letra = get_column_letter(columna)
        sheet.cell(row=total_fila, column=columna, value=f"=SUM({letra}5:{letra}{total_fila - 1})")
    for columna in range(1, len(columnas) + 1):
        celda = sheet.cell(row=total_fila, column=columna)
        celda.fill = HEADER_FILL
        celda.font = HEADER_FONT
        if columna in (7, 8):
            celda.number_format = CURRENCY_FORMAT

    saldo_fila = total_fila + 1
    sheet.cell(row=saldo_fila, column=6, value="SALDO DEL MES").font = Font(bold=True)
    celda_saldo = sheet.cell(row=saldo_fila, column=7, value=f"=G{total_fila}-H{total_fila}")
    celda_saldo.number_format = CURRENCY_FORMAT
    celda_saldo.font = Font(bold=True)
    for columna in (6, 7, 8):
        sheet.cell(row=saldo_fila, column=columna).fill = TOTAL_FILL

    for indice, ancho in enumerate([14, 10, 26, 48, 16, 13, 15, 15], start=1):
        sheet.column_dimensions[get_column_letter(indice)].width = ancho
    sheet.freeze_panes = "A5"

    # ------------------------------- RESUMEN --------------------------------
    hoja = workbook.create_sheet("RESUMEN")
    _titulo(hoja, f"RESUMEN POR CATEGORIA - {MONTHS_ES[month].upper()} {year}", 4)
    _encabezados(hoja, ["CATEGORIA", "INGRESOS", "EGRESOS", "NETO"], 3)
    fila = 4
    for categoria, totales in sorted(resumen["por_categoria"].items()):
        ingresos = int(totales.get("INGRESO", 0) or 0)
        egresos = int(totales.get("EGRESO", 0) or 0)
        for indice, contenido in enumerate([categoria, ingresos, egresos, ingresos - egresos], start=1):
            celda = hoja.cell(row=fila, column=indice, value=contenido)
            if indice > 1:
                celda.number_format = CURRENCY_FORMAT
        fila += 1

    for etiqueta, valor in (
        ("TOTAL INGRESOS", resumen["ingresos"]),
        ("TOTAL EGRESOS", resumen["egresos"]),
        ("SALDO DEL MES", resumen["saldo"]),
    ):
        fila += 1 if etiqueta == "TOTAL INGRESOS" else 0
        etiqueta_celda = hoja.cell(row=fila, column=1, value=etiqueta)
        valor_celda = hoja.cell(row=fila, column=4, value=int(valor))
        valor_celda.number_format = CURRENCY_FORMAT
        for celda in (etiqueta_celda, valor_celda):
            celda.font = Font(bold=True)
            celda.fill = TOTAL_FILL
        fila += 1

    for indice, ancho in enumerate([30, 16, 16, 16], start=1):
        hoja.column_dimensions[get_column_letter(indice)].width = ancho

    workbook.save(output_path)
    return output_path
