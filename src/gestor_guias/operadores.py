from __future__ import annotations

from datetime import date
import hashlib
import os
import re
import secrets

from .excel_processor import hoy_colombia, normalize_guide
from .reports import ESTADO_RECAUDO, value_to_number
from .repository import OPERADOR_BODEGA, OPERADOR_PLANILLADA, GuiaRepository


# Estado que marca una guia como "en reparto" (salio con el operador, aun sin cerrar).
ESTADO_SALIDA = "R"


# Documentos de un operador con fecha de vencimiento; campo en la tabla -> etiqueta para el usuario.
DOCUMENTOS_OPERADOR = (
    ("licencia_vencimiento", "Licencia de conduccion"),
    ("soat_vencimiento", "Seguro obligatorio (SOAT)"),
    ("tecnomecanica_vencimiento", "Tecnomecanica"),
)


def documentos_vencidos(operador: dict) -> list[str]:
    hoy = hoy_colombia()
    vencidos = []
    for campo, etiqueta in DOCUMENTOS_OPERADOR:
        valor = str(operador.get(campo, "") or "").strip()
        if not valor:
            continue
        try:
            vencimiento = date.fromisoformat(valor)
        except ValueError:
            continue
        if vencimiento < hoy:
            vencidos.append(etiqueta)
    return vencidos


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False

    salt = bytes.fromhex(salt_hex)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100_000)
    return secrets.compare_digest(digest.hex(), digest_hex)


# Conceptos de gasto que el repartidor puede reportar en su cierre. Antes el
# gasto era un solo numero sin explicacion, asi que en contabilidad no habia
# forma de saber en que se fue la plata.
CONCEPTOS_GASTO = (
    "COMBUSTIBLE VAN",
    "COMBUSTIBLE TURBO",
    "CAMBIO DE ACEITE",
    "MANTENIMIENTO MOTO",
    "OTROS MANTENIMIENTOS",
    "RESTAURANTE",
    "OTROS GASTOS DE OFICINA",
    "PAGO A TERCEROS",
)

# Cuantas lineas de gasto caben en un cierre. El limite es del negocio, no
# tecnico: mas de cinco en un dia suele ser un error de digitacion.
MAX_GASTOS = 5


def normalizar_gastos(detalle: list[dict] | None) -> list[dict]:
    """Deja solo las lineas de gasto utilizables, validadas.

    Se descartan las vacias (el formulario manda siempre cinco filas) y se
    rechaza un concepto desconocido o un valor negativo, para que no entre
    basura a la contabilidad.
    """
    limpio: list[dict] = []
    for linea in detalle or []:
        concepto = str((linea or {}).get("concepto", "") or "").strip().upper()
        try:
            valor = int(float((linea or {}).get("valor", 0) or 0))
        except (TypeError, ValueError):
            raise ValueError(f"El valor del gasto '{concepto}' no es un numero.")

        if not concepto and valor == 0:
            continue
        if concepto not in CONCEPTOS_GASTO:
            raise ValueError(f"Concepto de gasto no valido: '{concepto}'.")
        if valor <= 0:
            raise ValueError(f"El gasto de '{concepto}' debe ser mayor que cero.")
        limpio.append({"concepto": concepto, "valor": valor})

    if len(limpio) > MAX_GASTOS:
        raise ValueError(f"Solo se pueden reportar {MAX_GASTOS} gastos por cierre.")
    return limpio


def total_gastos(detalle: list[dict] | None) -> int:
    return sum(linea["valor"] for linea in normalizar_gastos(detalle))


def parse_guides(text: str) -> list[str]:
    # Las guias escaneadas o pegadas pueden traer el cero inicial que la
    # base de datos no guarda (064108... -> 64108...), por eso se normalizan.
    return [normalize_guide(match.group(0)) for match in re.finditer(r"\d{6,}", text or "")]


def parse_guias_salida(text: str) -> tuple[list[str], list[str]]:
    """Guias del campo Salidas: las validas y lo que no tiene 12 digitos.

    A diferencia de `parse_guides`, aqui no se rellena con ceros ni se ignora
    lo que no parece guia (pedido del usuario): un numero incompleto podria
    ser otra guia, y completarlo registraria una que el repartidor no lleva.
    Los guiones de la planilla (01-4-145988660) si se aceptan.
    """
    guias: list[str] = []
    invalidas: list[str] = []
    for escrito in re.split(r"[\s,;]+", text or ""):
        if not escrito:
            continue
        guia = escrito.replace("-", "")
        if re.fullmatch(r"[0-9]{12}", guia):
            guias.append(guia)
        else:
            invalidas.append(escrito)
    return guias, invalidas


def parse_guides_con_causal(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    # Cada linea de una devolucion debe traer la guia y la causal (2 digitos)
    # separados por espacio, coma o guion, ej: "064108123 10".
    items: list[tuple[str, str]] = []
    errores: list[str] = []
    for linea in (text or "").splitlines():
        linea = linea.strip()
        if not linea:
            continue
        tokens = [token for token in re.split(r"[\s,;-]+", linea) if token]
        if len(tokens) < 2 or not re.fullmatch(r"\d{6,}", tokens[0]) or not re.fullmatch(r"\d{2}", tokens[-1]):
            errores.append(linea)
            continue
        items.append((normalize_guide(tokens[0]), tokens[-1]))
    return items, errores


def guias_duplicadas(guias: list[str]) -> list[str]:
    """Guias que aparecen mas de una vez, en el orden en que se repiten.

    Escanear dos veces el mismo paquete es el error mas facil de cometer y
    el mas dificil de ver: el conteo cuadra con lo escaneado, pero no con lo
    que el repartidor lleva en la moto.
    """
    vistas: set[str] = set()
    repetidas: list[str] = []
    for guia in guias:
        if guia in vistas and guia not in repetidas:
            repetidas.append(guia)
        vistas.add(guia)
    return repetidas


def registrar_salidas(repository: GuiaRepository, operador: str, guias_texto: str) -> dict:
    guias, invalidas = parse_guias_salida(guias_texto)
    repetidas = guias_duplicadas(guias)
    if invalidas or repetidas:
        # No se registra nada: el repartidor tiene que corregir primero, o
        # saldria con menos encomiendas de las que dice el conteo.
        return {
            "ok": False,
            "recibidas": len(guias),
            "actualizadas": 0,
            "no_encontradas": [],
            "duplicadas": repetidas,
            "invalidas": invalidas,
        }

    estado = "" if operador.strip().upper() in (OPERADOR_PLANILLADA, OPERADOR_BODEGA) else ESTADO_SALIDA
    actualizadas, no_encontradas = repository.asignar_salida(guias, operador, estado)
    return {
        "ok": True,
        "recibidas": len(guias),
        "actualizadas": actualizadas,
        "no_encontradas": no_encontradas,
        "duplicadas": [],
        "invalidas": [],
    }


def registrar_novedades(
    repository: GuiaRepository,
    operador: str,
    fecha: str,
    ro_texto: str,
    n_texto: str,
    d_texto: str,
) -> dict:
    textos = {"ro": ro_texto, "n": n_texto}
    resultado = {}
    for clave, estado in (("ro", "RO"), ("n", "N")):
        guias = parse_guides(textos[clave])
        actualizadas = repository.registrar_novedad(guias, operador, fecha, estado)
        resultado[clave] = {"recibidas": len(guias), "actualizadas": actualizadas}

    items_d, errores_d = parse_guides_con_causal(d_texto)
    actualizadas_d = repository.registrar_devolucion(items_d, operador, fecha, "D")
    resultado["d"] = {"recibidas": len(items_d), "actualizadas": actualizadas_d, "errores": errores_d}
    return resultado



# Novedades que se pueden reportar sobre cualquier guia del sistema, aunque no
# este a nombre del repartidor (p. ej. guias de bodega cuyo destinatario ya no
# las recibe). La D exige causal, igual que en las novedades del dia. Despues
# de la novedad (y de la causal, si es D) puede ir una observacion libre.
NOVEDADES_LIBRES = ("RO", "N", "D")
MAX_OBSERVACION = 200


def parse_novedades_libres(text: str) -> tuple[list[dict], list[str]]:
    """Lee lineas "guia novedad [causal] [observacion]".

    Ejemplos: "064108123 RO", "064108456 D 10 ya no la recibe",
    "064108789 N cliente pide devolverla". Devuelve las lineas entendidas y las
    que no. Una guia repetida tambien es un error: con dos novedades distintas
    no se sabria cual vale.
    """
    items: list[dict] = []
    errores: list[str] = []
    vistas: set[str] = set()
    for linea in (text or "").splitlines():
        linea = linea.strip()
        if not linea:
            continue
        partes = re.match(r"^(\d{6,})[\s,;-]+([A-Za-z]{1,2})\b[\s,;-]*(.*)$", linea)
        if not partes:
            errores.append(linea)
            continue
        guia = normalize_guide(partes.group(1))
        novedad = partes.group(2).upper()
        resto = partes.group(3).strip()
        if novedad not in NOVEDADES_LIBRES:
            errores.append(linea)
            continue
        causal = ""
        if novedad == "D":
            con_causal = re.match(r"^(\d{2})\b[\s,;-]*(.*)$", resto)
            if not con_causal:
                errores.append(linea)
                continue
            causal, resto = con_causal.group(1), con_causal.group(2).strip()
        observacion = resto[:MAX_OBSERVACION]
        if guia in vistas:
            errores.append(linea)
            continue
        vistas.add(guia)
        items.append({"guia": guia, "estado": novedad, "causal": causal, "observacion": observacion})
    return items, errores


def registrar_novedades_libres(
    repository: GuiaRepository,
    operador: str,
    fecha: str,
    texto: str,
    usuario: str = "",
) -> dict:
    """Registra novedades sobre cualquier guia de la Zona de Trabajo.

    La guia queda a nombre del repartidor que la reporta, con la novedad como
    estado y F_ENTREGA = `fecha` (decision del usuario), y queda una fila en
    `novedades_guias` con el operador y el estado que tenia. Las entregadas
    por otro y las archivadas no se tocan. Si alguna linea no se
    entiende no se registra nada: el repartidor corrige y vuelve a enviar.
    """
    items, errores = parse_novedades_libres(texto)
    if errores:
        return {
            "ok": False,
            "recibidas": len(items) + len(errores),
            "actualizadas": 0,
            "errores": errores,
            "registradas": [],
            "no_encontradas": [],
            "entregadas": [],
            "reasignadas": [],
        }
    resultado = repository.registrar_novedades_libres(items, operador, fecha, usuario)
    return {"ok": True, "recibidas": len(items), "errores": [], **resultado}


DENOMINACIONES = (100_000, 50_000, 20_000, 10_000, 5_000, 2_000, 1_000, 500, 200, 100, 50)


def calcular_diferencia_caja(efectivo_esperado: int, denominaciones: dict[int, int] | None) -> dict:
    efectivo_contado = sum(
        denominacion * cantidad for denominacion, cantidad in (denominaciones or {}).items()
    )
    diferencia = efectivo_esperado - efectivo_contado
    if diferencia > 0:
        nota = f"Pendiente por entregar: $ {diferencia:,.0f}".replace(",", ".")
    elif diferencia < 0:
        nota = f"Sobrante en caja: $ {abs(diferencia):,.0f}".replace(",", ".")
    else:
        nota = ""
    return {"efectivo_contado": efectivo_contado, "diferencia": diferencia, "nota": nota}


def _contar_guias_operador(guias: list[dict]) -> tuple[dict[str, int], int, int]:
    conteos = {"RO": 0, "N": 0, "D": 0, ESTADO_RECAUDO: 0}
    recaudado = 0
    unidades = 0
    for guia in guias:
        estado = (guia["estado"] or "").strip().upper()
        if estado in conteos:
            conteos[estado] += 1
        if estado == ESTADO_RECAUDO:
            recaudado += value_to_number(guia["valor"])
            unidades += value_to_number(guia.get("unid", ""))
    return conteos, recaudado, unidades


def tablero_del_dia(repository: GuiaRepository, operador: str, fecha: str) -> dict:
    """Lo que el repartidor ve arriba de su modulo: su dia en numeros.

    Solo lee; no cambia ninguna guia ni el cierre. Las cifras salen de las
    mismas consultas que el cierre y los informes, para que cuadren con ellos:

    - en reparto: guias en `R` a su nombre (las del informe de salidas);
    - entregadas y novedades: guias gestionadas ese dia por F_ENTREGA, contando
      las ya archivadas. Una guia pasa a `E` solo al generar el cierre, asi
      que antes del cierre las entregadas van en cero (decision del usuario);
    - recaudado: suma de VALOR de sus entregadas, igual que el cierre;
    - por recaudar: suma de VALOR de lo que aun tiene en reparto.
    """
    en_reparto = repository.guias_en_salida(operador, ESTADO_SALIDA)
    gestionadas = repository.guias_gestionadas_con_archivo(operador, fecha)
    conteos, recaudado, unidades = _contar_guias_operador(gestionadas)
    entregadas = [g for g in gestionadas if (g["estado"] or "").strip().upper() == ESTADO_RECAUDO]

    cierre = repository.obtener_cierre(fecha, operador)
    resumen_cierre = None
    if cierre:
        resumen_cierre = {
            "bancos": int(cierre.get("bancos") or 0),
            "nequi": int(cierre.get("nequi") or 0),
            "envia": int(cierre.get("envia") or 0),
            "gastos": int(cierre.get("gastos") or 0),
            "adelanto_salario": int(cierre.get("adelanto_salario") or 0),
            "efectivo": int(cierre.get("efectivo") or 0),
            "efectivo_contado": calcular_diferencia_caja(
                int(cierre.get("efectivo") or 0), cierre.get("denominaciones")
            )["efectivo_contado"],
        }

    return {
        "operador": operador,
        "fecha": fecha,
        "en_reparto": len(en_reparto),
        "por_recaudar": sum(value_to_number(g["valor"]) for g in en_reparto),
        "con_cobro_en_reparto": sum(1 for g in en_reparto if value_to_number(g["valor"]) > 0),
        "entregadas": conteos[ESTADO_RECAUDO],
        "unidades_entregadas": unidades,
        "novedades": conteos["RO"] + conteos["N"] + conteos["D"],
        "ro": conteos["RO"],
        "n": conteos["N"],
        "d": conteos["D"],
        "recaudado": recaudado,
        "con_cobro_entregadas": sum(1 for g in entregadas if value_to_number(g["valor"]) > 0),
        "cerrado": cierre is not None,
        "cierre": resumen_cierre,
    }


def cerrar_dia(
    repository: GuiaRepository,
    operador: str,
    fecha: str,
    bancos: int,
    nequi: int,
    envia: int,
    denominaciones: dict[int, int] | None = None,
    gastos: int = 0,
    adelanto_salario: int = 0,
    simular: bool = False,
    gastos_detalle: list[dict] | None = None,
) -> dict:
    # El detalle manda sobre el total: si viene, `gastos` se recalcula de el
    # para que no puedan discrepar y el efectivo salga descuadrado.
    detalle = normalizar_gastos(gastos_detalle)
    if detalle:
        gastos = sum(linea["valor"] for linea in detalle)
    elif gastos_detalle is None:
        # Nadie mando detalle (p. ej. el admin regenerando el cierre): se
        # conserva el que ya estaba en vez de borrarlo, que dejaria la
        # contabilidad sin saber en que se fue esa plata.
        anterior = repository.obtener_cierre(fecha, operador)
        detalle = (anterior or {}).get("gastos_detalle") or []

    if not simular:
        repository.cerrar_dia_operador(operador, fecha, ESTADO_SALIDA, ESTADO_RECAUDO)

    guias = repository.guias_de_operador(operador, fecha)
    if simular:
        # En modo simulacion las guias en reparto (R) todavia no se movieron a
        # recaudado (E) ni tienen F_ENTREGA, asi que no aparecen en
        # guias_de_operador (que filtra por fecha de entrega): se agregan aqui
        # proyectadas como E, sin escribir nada, para que el operador pueda
        # revisar antes de confirmar el cierre real.
        en_reparto = repository.guias_en_salida(operador, ESTADO_SALIDA)
        guias = guias + [{**guia, "estado": ESTADO_RECAUDO} for guia in en_reparto]
    conteos, recaudado, unidades = _contar_guias_operador(guias)

    gestionadas = len(guias)
    efectivo = recaudado - (bancos + nequi + envia + gastos + adelanto_salario)

    if not simular:
        repository.guardar_cierre(
            fecha=fecha,
            operador=operador,
            gestionadas=gestionadas,
            ro=conteos["RO"],
            n=conteos["N"],
            d=conteos["D"],
            e=conteos[ESTADO_RECAUDO],
            recaudado=recaudado,
            bancos=bancos,
            nequi=nequi,
            envia=envia,
            efectivo=efectivo,
            gastos=gastos,
            adelanto_salario=adelanto_salario,
            denominaciones=denominaciones,
            gastos_detalle=detalle,
        )

    caja = calcular_diferencia_caja(efectivo, denominaciones)

    return {
        "gestionadas": gestionadas,
        "ro": conteos["RO"],
        "n": conteos["N"],
        "d": conteos["D"],
        "e": conteos[ESTADO_RECAUDO],
        "unidades": unidades,
        "recaudado": recaudado,
        "bancos": bancos,
        "nequi": nequi,
        "envia": envia,
        "gastos": gastos,
        "gastos_detalle": detalle,
        "adelanto_salario": adelanto_salario,
        "efectivo": efectivo,
        "efectivo_contado": caja["efectivo_contado"],
        "diferencia": caja["diferencia"],
        "nota": caja["nota"],
    }


def recalcular_cierre(repository: GuiaRepository, operador: str, fecha: str) -> dict:
    """Vuelve a calcular un cierre ya guardado con el estado actual de las guias.

    Util cuando a un operador le asignan o le entregan mas guias despues de
    haber cerrado el dia, dejando su cierre guardado desactualizado.
    """
    cierre_anterior = repository.obtener_cierre(fecha, operador)
    bancos = cierre_anterior["bancos"] if cierre_anterior else 0
    nequi = cierre_anterior["nequi"] if cierre_anterior else 0
    envia = cierre_anterior["envia"] if cierre_anterior else 0
    gastos = cierre_anterior["gastos"] if cierre_anterior else 0
    adelanto_salario = cierre_anterior["adelanto_salario"] if cierre_anterior else 0

    guias = repository.guias_de_operador(operador, fecha)
    conteos, recaudado, unidades = _contar_guias_operador(guias)

    gestionadas = len(guias)
    efectivo = recaudado - (bancos + nequi + envia + gastos + adelanto_salario)

    repository.guardar_cierre(
        fecha=fecha,
        operador=operador,
        gestionadas=gestionadas,
        ro=conteos["RO"],
        n=conteos["N"],
        d=conteos["D"],
        e=conteos[ESTADO_RECAUDO],
        recaudado=recaudado,
        bancos=bancos,
        nequi=nequi,
        envia=envia,
        efectivo=efectivo,
        gastos=gastos,
        adelanto_salario=adelanto_salario,
    )

    return {
        "gestionadas": gestionadas,
        "ro": conteos["RO"],
        "n": conteos["N"],
        "d": conteos["D"],
        "e": conteos[ESTADO_RECAUDO],
        "unidades": unidades,
        "recaudado": recaudado,
        "bancos": bancos,
        "nequi": nequi,
        "envia": envia,
        "gastos": gastos,
        "adelanto_salario": adelanto_salario,
        "efectivo": efectivo,
    }


def revertir_cierre(repository: GuiaRepository, operador: str, fecha: str) -> dict:
    guias_revertidas = repository.revertir_cierre_operador(operador, fecha)
    cierre_eliminado = repository.eliminar_cierre(fecha, operador)
    return {"guias_revertidas": guias_revertidas, "cierre_eliminado": cierre_eliminado}
