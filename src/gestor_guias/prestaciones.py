"""Distribución gerencial estimada de las liquidaciones vigentes, sin asientos de caja."""
from datetime import date
from collections import defaultdict
from fractions import Fraction

CONCEPTOS = ("cesantias", "intereses_cesantias", "prima", "vacaciones_estimadas", "indemnizacion")
DETALLE = (*CONCEPTOS, "vacaciones_compensadas", "otros_descuentos", "total_documento", "total")


def _pesos_por_mes(valor, dias):
    """Restos mayores, con empates cronológicos; conserva exactamente cada total."""
    total = sum(dias.values())
    cuotas = {mes: divmod(valor * n, total) for mes, n in dias.items()}
    reparto = {mes: entero for mes, (entero, _) in cuotas.items()}
    sobran = valor - sum(reparto.values())
    for mes in sorted(dias, key=lambda m: (-cuotas[m][1], m))[:sobran]:
        reparto[mes] += 1
    return reparto


def _meses(inicio, fin):
    """Reproduce la convención de fechas inclusivas del liquidador 30/360."""
    a, b = inicio.year * 12 + inicio.month - 1, fin.year * 12 + fin.month - 1
    return {
        f"{i // 12:04d}-{i % 12 + 1:02d}": (min(fin.day, 30) if i == b else 30)
        - (min(inicio.day, 30) if i == a else 1) + 1
        for i in range(a, b + 1)
    }


def reporte_prestaciones(registros, anio):
    """Solo estimación: no inferir pagos, primas previas ni provisiones ya contabilizadas."""
    validas = []
    alertas = []
    for r in registros:
        try:
            ini = date.fromisoformat(r["fecha_ingreso"])
            fin = date.fromisoformat(r["fecha_retiro"])
            if fin < ini or not r["empleado"].strip():
                raise ValueError()
            if not ini.year <= anio <= fin.year:
                continue
            dias = _meses(ini, fin)
            if sum(dias.values()) != int(r["dias_trabajados"]):
                raise ValueError()
            montos = {c: int(r[c]) for c in CONCEPTOS if c != "vacaciones_estimadas"}
            montos["vacaciones_estimadas"] = round(Fraction(int(r["salario_base"]) * sum(dias.values()), 720))
            base = int(r["salario_base"]) + int(r["auxilio_transporte"])
            if base < 0:
                raise ValueError()
            montos["vacaciones_compensadas"] = int(r["vacaciones"])
            montos["otros_descuentos"] = int(r["otros_descuentos"])
            esperado = sum(montos[c] for c in ("cesantias", "intereses_cesantias", "prima", "vacaciones_compensadas", "indemnizacion")) - montos["otros_descuentos"]
            if esperado != int(r["total_pagar"]):
                raise ValueError()
            if min(*(montos[c] for c in CONCEPTOS), montos["vacaciones_compensadas"]) < 0:
                raise ValueError()
        except (KeyError, ValueError, TypeError, AttributeError):
            alertas.append({"id": r.get("id"), "empleado": r.get("empleado", ""), "mensaje": "Datos inválidos o días inconsistentes: excluida."})
            continue
        validas.append((r, ini, fin, dias, montos, base))
    # Excluir todos los registros que se solapan para un mismo empleado, sin
    # escoger arbitrariamente una liquidación que pudiera ser parcial.
    conflictivas = set()
    for i, (r, ini, fin, _, _, _) in enumerate(validas):
        for j, (s, inicio, final, _, _, _) in enumerate(validas[:i]):
            if r["empleado"].strip().casefold() == s["empleado"].strip().casefold() and max(ini, inicio) <= min(fin, final):
                conflictivas.update((i, j))
    filas = []
    for i, (r, ini, fin, dias, montos, base) in enumerate(validas):
        if i in conflictivas:
            alertas.append({"id": r["id"], "empleado": r["empleado"], "mensaje": "Período solapado con otra liquidación: excluida hasta conciliar."})
            continue
        # Un valor de prima parcial guardado no indica a qué días correspondió.
        # Se distribuye únicamente el valor guardado, como aproximación visible.
        if montos["prima"] != round(Fraction(base * sum(dias.values()), 360)):
            alertas.append({"id": r["id"], "empleado": r["empleado"], "mensaje": "Prima guardada parcial o ajustada: faltan fechas exactas y pagos anteriores."})
        if montos["vacaciones_estimadas"] != int(r["vacaciones"]):
            alertas.append({"id": r["id"], "empleado": r["empleado"], "mensaje": "Vacaciones estimadas por servicio, distintas de compensación guardada; verificar disfrutes y provisiones anteriores."})
        repartos = {c: _pesos_por_mes(montos[c], dias) for c in (*CONCEPTOS, "vacaciones_compensadas", "otros_descuentos") if c != "indemnizacion"}
        for mes, n in dias.items():
            if int(mes[:4]) != anio:
                continue
            fila = {"mes": mes, "id": r["id"], "empleado": r["empleado"], "dias": n,
                    **{c: reparto[mes] for c, reparto in repartos.items()},
                    "indemnizacion": montos["indemnizacion"] if mes == fin.isoformat()[:7] else 0}
            fila["total"] = sum(fila[c] for c in CONCEPTOS)
            fila["total_documento"] = sum(fila[c] for c in ("cesantias", "intereses_cesantias", "prima", "vacaciones_compensadas", "indemnizacion")) - fila["otros_descuentos"]
            filas.append(fila)
    resumen = defaultdict(lambda: {c: 0 for c in DETALLE})
    for f in filas:
        for c in DETALLE:
            resumen[f["mes"]][c] += f[c]
    return {
        "filas": sorted(filas, key=lambda f: (f["mes"], f["empleado"], f["id"])),
        "meses": [{"mes": f"{anio:04d}-{m:02d}", **resumen[f"{anio:04d}-{m:02d}"]} for m in range(1, 13)],
        "alertas": alertas,
    }
