"""Balances de caja mes a mes, por rango de meses o por anio, y su comparacion.

El libro de caja muestra un mes a la vez. Aqui se arma el **balance de varios
meses seguidos** (ingresos, egresos abiertos por origen, saldo y saldo
acumulado) y se compara con otro periodo del mismo largo: el mismo del anio
anterior, el inmediatamente anterior o uno que elija el usuario.

Cada mes sale de `repository.resumen_ingresos_egresos`, lo mismo que pinta el
libro de caja: el balance no puede contradecir a la pantalla del mes ni al
Excel del libro.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .exporter import MONTHS_ES
from .nomina import CURRENCY_FORMAT, HEADER_FILL, HEADER_FONT, TOTAL_FILL, _encabezados, _titulo
from .repository import GuiaRepository

# Tres anios: alcanza para comparar un anio contra otro y no deja que una
# peticion mal armada recorra decadas de meses vacios.
MAX_MESES_BALANCE = 36

# Como se reparten los egresos en el balance (y en que orden se muestran).
GRUPOS_EGRESO = (
    ("nomina", "NOMINA"),
    ("contratistas", "CONTRATISTAS"),
    ("gastos_cierre", "GASTOS DEL CIERRE"),
    ("prestamos", "PRESTAMOS Y ADELANTOS"),
    ("otros_egresos", "OTROS EGRESOS"),
)

MODOS_COMPARACION = ("", "anio_anterior", "periodo_anterior", "personalizado")


def parse_periodo(texto: str) -> tuple[int, int] | None:
    """'2026-03' -> (2026, 3); None si no es un mes valido."""
    partes = str(texto or "").strip().split("-")
    if len(partes) != 2 or not all(parte.isdigit() for parte in partes):
        return None
    anio, mes = int(partes[0]), int(partes[1])
    if not (2000 <= anio <= 2100 and 1 <= mes <= 12):
        return None
    return anio, mes


def _indice(anio: int, mes: int) -> int:
    return anio * 12 + (mes - 1)


def _periodo(indice: int) -> str:
    return f"{indice // 12:04d}-{indice % 12 + 1:02d}"


def meses_del_rango(desde: str, hasta: str) -> list[str]:
    """Los meses de `desde` a `hasta`, ambos incluidos (AAAA-MM)."""
    inicio, fin = parse_periodo(desde), parse_periodo(hasta)
    if inicio is None or fin is None:
        raise ValueError("Indica los meses en formato AAAA-MM.")
    a, b = _indice(*inicio), _indice(*fin)
    if b < a:
        raise ValueError("El mes final no puede ser anterior al inicial.")
    if b - a + 1 > MAX_MESES_BALANCE:
        raise ValueError(f"El balance admite hasta {MAX_MESES_BALANCE} meses seguidos.")
    return [_periodo(i) for i in range(a, b + 1)]


def rango_comparado(
    desde: str, hasta: str, modo: str, comparar_desde: str = ""
) -> tuple[str, str] | None:
    """El periodo contra el que se compara, del mismo largo que el elegido.

    - `anio_anterior`: los mismos meses, un anio antes.
    - `periodo_anterior`: los meses justo antes de `desde`.
    - `personalizado`: tantos meses como el elegido, desde `comparar_desde`.
    """
    meses = meses_del_rango(desde, hasta)
    a = _indice(*parse_periodo(meses[0]))
    largo = len(meses)
    modo = str(modo or "").strip()
    if not modo:
        return None
    if modo == "anio_anterior":
        inicio = a - 12
    elif modo == "periodo_anterior":
        inicio = a - largo
    elif modo == "personalizado":
        otro = parse_periodo(comparar_desde)
        if otro is None:
            raise ValueError("Indica desde que mes comparar (AAAA-MM).")
        inicio = _indice(*otro)
    else:
        raise ValueError("Modo de comparacion desconocido.")
    return _periodo(inicio), _periodo(inicio + largo - 1)


def grupo_de(movimiento: dict) -> str:
    """A que columna del balance va un movimiento."""
    if movimiento.get("tipo") == "INGRESO":
        return "ingresos"
    if not movimiento.get("automatico"):
        return "otros_egresos"
    categoria = str(movimiento.get("categoria") or "").upper()
    if categoria == "NOMINA":
        return "nomina"
    if categoria == "PAGO A CONTRATISTAS":
        return "contratistas"
    if categoria == "ADELANTOS DEL CIERRE" or categoria.endswith("S ENTREGADOS"):
        return "prestamos"
    # Lo demas automatico son los gastos del cierre, por concepto.
    return "gastos_cierre"


def _vacio() -> dict:
    return {"ingresos": 0, "egresos": 0, "saldo": 0, **{clave: 0 for clave, _ in GRUPOS_EGRESO}}


def balance_periodo(repository: GuiaRepository, desde: str, hasta: str) -> dict:
    """Balance de cada mes del rango, con totales y suma por categoria."""
    meses = meses_del_rango(desde, hasta)
    filas: list[dict] = []
    totales = _vacio()
    por_categoria: dict[str, dict[str, int]] = {}
    acumulado = 0
    for periodo in meses:
        anio, mes = parse_periodo(periodo)
        resumen = repository.resumen_ingresos_egresos(anio, mes)
        fila = {"mes": periodo, **_vacio()}
        for movimiento in resumen["movimientos"]:
            valor = int(movimiento.get("valor") or 0)
            grupo = grupo_de(movimiento)
            fila[grupo] += valor
            if grupo != "ingresos":
                fila["egresos"] += valor
            categoria = movimiento.get("categoria") or "SIN CATEGORIA"
            suma = por_categoria.setdefault(categoria, {"INGRESO": 0, "EGRESO": 0})
            suma[movimiento["tipo"]] += valor
        fila["saldo"] = fila["ingresos"] - fila["egresos"]
        acumulado += fila["saldo"]
        fila["acumulado"] = acumulado
        filas.append(fila)
        for clave in totales:
            totales[clave] += fila[clave]

    con_movimiento = [f for f in filas if f["ingresos"] or f["egresos"]]
    mejor = max(con_movimiento, key=lambda f: f["saldo"], default=None)
    peor = min(con_movimiento, key=lambda f: f["saldo"], default=None)
    return {
        "desde": meses[0],
        "hasta": meses[-1],
        "meses": filas,
        "totales": totales,
        "por_categoria": por_categoria,
        "meses_con_movimiento": len(con_movimiento),
        "promedio_saldo": round(totales["saldo"] / len(con_movimiento)) if con_movimiento else 0,
        "mejor_mes": mejor["mes"] if mejor else "",
        "peor_mes": peor["mes"] if peor else "",
    }


def variacion(actual: int, anterior: int) -> float | None:
    """Cambio porcentual; None si antes era cero (no hay contra que medir)."""
    if not anterior:
        return None
    return round((actual - anterior) / abs(anterior) * 100, 1)


def balance_con_comparacion(
    repository: GuiaRepository, desde: str, hasta: str, modo: str = "", comparar_desde: str = ""
) -> dict:
    """El balance elegido y, si se pide, el del periodo con que se compara."""
    actual = balance_periodo(repository, desde, hasta)
    rango = rango_comparado(desde, hasta, modo, comparar_desde)
    if rango is None:
        return {"actual": actual, "comparado": None, "variaciones": {}}
    comparado = balance_periodo(repository, *rango)
    variaciones = {
        clave: variacion(actual["totales"][clave], comparado["totales"][clave])
        for clave in actual["totales"]
    }
    return {"actual": actual, "comparado": comparado, "variaciones": variaciones}


def _nombre_periodo(periodo: str) -> str:
    anio, mes = parse_periodo(periodo)
    return f"{MONTHS_ES[mes]} {anio}"


def _rango_visible(balance: dict) -> str:
    desde, hasta = balance["desde"], balance["hasta"]
    if desde.endswith("-01") and hasta.endswith("-12") and desde[:4] == hasta[:4]:
        return f"anio {desde[:4]}"
    if desde == hasta:
        return _nombre_periodo(desde)
    return f"{_nombre_periodo(desde)} a {_nombre_periodo(hasta)}"


def _fila_totales(hoja, fila: int, columnas: int) -> None:
    for columna in range(1, columnas + 1):
        celda = hoja.cell(row=fila, column=columna)
        celda.fill = HEADER_FILL
        celda.font = HEADER_FONT


def generate_balance_excel(
    repository: GuiaRepository,
    output_dir: Path,
    desde: str,
    hasta: str,
    modo: str = "",
    comparar_desde: str = "",
) -> Path:
    """Excel del balance: hoja BALANCE, CATEGORIAS y, si hay, COMPARATIVO."""
    datos = balance_con_comparacion(repository, desde, hasta, modo, comparar_desde)
    actual, comparado = datos["actual"], datos["comparado"]

    output_dir.mkdir(parents=True, exist_ok=True)
    nombre = f"balance {actual['desde']} a {actual['hasta']}"
    if comparado:
        nombre += f" vs {comparado['desde']} a {comparado['hasta']}"
    output_path = output_dir / f"{nombre}.xlsx"
    workbook = Workbook()

    # -------------------------------- BALANCE --------------------------------
    hoja = workbook.active
    hoja.title = "BALANCE"
    columnas = ["MES", "INGRESOS", *[titulo for _, titulo in GRUPOS_EGRESO], "TOTAL EGRESOS", "SALDO", "ACUMULADO"]
    claves = ["ingresos", *[clave for clave, _ in GRUPOS_EGRESO], "egresos", "saldo", "acumulado"]
    _titulo(hoja, f"BALANCE DE CAJA - {_rango_visible(actual).upper()}", len(columnas))
    hoja.cell(
        row=2,
        column=1,
        value="Mismo calculo del libro de caja: lo digitado mas la nomina, contratistas, gastos del cierre y prestamos.",
    )
    _encabezados(hoja, columnas, 4)
    fila = 5
    for mes in actual["meses"]:
        hoja.cell(row=fila, column=1, value=_nombre_periodo(mes["mes"]).upper())
        for indice, clave in enumerate(claves, start=2):
            celda = hoja.cell(row=fila, column=indice, value=int(mes[clave]))
            celda.number_format = CURRENCY_FORMAT
            if clave in ("saldo", "acumulado") and mes[clave] < 0:
                celda.font = Font(color="A31515")
        fila += 1
    hoja.cell(row=fila, column=1, value="TOTAL")
    for indice, clave in enumerate(claves[:-1], start=2):
        letra = get_column_letter(indice)
        hoja.cell(row=fila, column=indice, value=f"=SUM({letra}5:{letra}{fila - 1})").number_format = CURRENCY_FORMAT
    _fila_totales(hoja, fila, len(columnas))
    for indice in range(2, len(columnas) + 1):
        hoja.cell(row=fila, column=indice).number_format = CURRENCY_FORMAT
    for indice, ancho in enumerate([18] + [17] * (len(columnas) - 1), start=1):
        hoja.column_dimensions[get_column_letter(indice)].width = ancho
    hoja.freeze_panes = "B5"

    # ------------------------------- CATEGORIAS ------------------------------
    hoja = workbook.create_sheet("CATEGORIAS")
    con_comparacion = comparado is not None
    cabeceras = ["CATEGORIA", "TIPO", "PERIODO"]
    if con_comparacion:
        cabeceras += ["COMPARADO", "DIFERENCIA"]
    _titulo(hoja, f"POR CATEGORIA - {_rango_visible(actual).upper()}", len(cabeceras))
    if con_comparacion:
        hoja.cell(row=2, column=1, value=f"Comparado con {_rango_visible(comparado)}")
    _encabezados(hoja, cabeceras, 4)
    fila = 5
    categorias = set(actual["por_categoria"]) | set((comparado or {}).get("por_categoria", {}))
    for tipo in ("INGRESO", "EGRESO"):
        for categoria in sorted(categorias):
            valor = int(actual["por_categoria"].get(categoria, {}).get(tipo, 0))
            otro = int((comparado or {}).get("por_categoria", {}).get(categoria, {}).get(tipo, 0))
            if not valor and not otro:
                continue
            valores = [categoria, tipo, valor]
            if con_comparacion:
                valores += [otro, valor - otro]
            for indice, contenido in enumerate(valores, start=1):
                celda = hoja.cell(row=fila, column=indice, value=contenido)
                if indice >= 3:
                    celda.number_format = CURRENCY_FORMAT
            fila += 1
    for indice, ancho in enumerate([30, 10, 17, 17, 17], start=1):
        hoja.column_dimensions[get_column_letter(indice)].width = ancho

    # ------------------------------ COMPARATIVO ------------------------------
    if comparado:
        hoja = workbook.create_sheet("COMPARATIVO")
        cabeceras = [
            "MES", "INGRESOS", "EGRESOS", "SALDO",
            "MES COMPARADO", "INGRESOS ", "EGRESOS ", "SALDO ", "DIFERENCIA SALDO",
        ]
        _titulo(
            hoja,
            f"{_rango_visible(actual).upper()} FRENTE A {_rango_visible(comparado).upper()}",
            len(cabeceras),
        )
        _encabezados(hoja, cabeceras, 3)
        fila = 4
        for uno, otro in zip(actual["meses"], comparado["meses"]):
            valores = [
                _nombre_periodo(uno["mes"]).upper(), uno["ingresos"], uno["egresos"], uno["saldo"],
                _nombre_periodo(otro["mes"]).upper(), otro["ingresos"], otro["egresos"], otro["saldo"],
                uno["saldo"] - otro["saldo"],
            ]
            for indice, contenido in enumerate(valores, start=1):
                celda = hoja.cell(row=fila, column=indice, value=contenido)
                if indice not in (1, 5):
                    celda.number_format = CURRENCY_FORMAT
            fila += 1
        hoja.cell(row=fila, column=1, value="TOTAL")
        hoja.cell(row=fila, column=5, value="TOTAL")
        for indice in (2, 3, 4, 6, 7, 8, 9):
            letra = get_column_letter(indice)
            hoja.cell(row=fila, column=indice, value=f"=SUM({letra}4:{letra}{fila - 1})").number_format = CURRENCY_FORMAT
        _fila_totales(hoja, fila, len(cabeceras))
        fila += 2
        for etiqueta, clave in (("INGRESOS", "ingresos"), ("EGRESOS", "egresos"), ("SALDO", "saldo")):
            cambio = datos["variaciones"].get(clave)
            hoja.cell(row=fila, column=1, value=f"VARIACION {etiqueta}").font = Font(bold=True)
            celda = hoja.cell(row=fila, column=2, value="sin base" if cambio is None else cambio / 100)
            if cambio is not None:
                celda.number_format = "0.0%"
            for columna in (1, 2):
                hoja.cell(row=fila, column=columna).fill = TOTAL_FILL
            fila += 1
        for indice, ancho in enumerate([18, 16, 16, 16, 18, 16, 16, 16, 18], start=1):
            hoja.column_dimensions[get_column_letter(indice)].width = ancho
        hoja.freeze_panes = "A4"

    workbook.save(output_path)
    return output_path
