"""Ruta de reparto en el mapa: ubicar las direcciones y ordenar las paradas.

El repartidor abre "Mi ruta" desde el Modulo Operadores y ve en el mapa las
guias que tiene en reparto (`R`), numeradas en el orden en que conviene
visitarlas saliendo de donde esta parado (la ubicacion de su celular).

**Ubicar una direccion** (geocodificar) es lo dificil: las direcciones de las
planillas vienen como "CRA 9 # 17-22" o "CL 12 N 8 45 B. EL CARMEN", y los
mapas libres no conocen las placas de San Gil. Por eso se intenta, en orden:

1. **Google** (si hay clave en la variable `EXPRESANGIL_GOOGLE_MAPS_KEY`):
   entiende la nomenclatura colombiana mucho mejor. Es opcional y de pago.
2. **El cruce de las dos vias** que nombra la direccion: "Carrera 9 # 17-22"
   queda sobre la Carrera 9 a la altura de la Calle 17. Se piden a
   OpenStreetMap (Nominatim) los trazos de las dos vias y se toma el punto
   donde se cruzan. Los trazos se guardan, asi que cada via se pide una vez.
3. **La direccion como texto** en Nominatim (sirve para barrios y sitios
   conocidos), marcada como aproximada.

Lo que ninguno ubica queda "sin ubicar": el repartidor lo pone a mano en el
mapa, y **al confirmar una entrega se guarda donde estaba el celular**. Las
dos cosas mandan sobre lo que calculo el mapa, y la proxima vez que llegue
una guia para esa direccion ya sale en su sitio: la base se va corrigiendo
sola con el trabajo diario.

Nominatim pide no pasar de una consulta por segundo y guardar lo consultado:
`_consultar_nominatim` espera entre una y otra y todo queda en las tablas
`geocodificacion` y `geocodificacion_vias`.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from typing import Callable

from .reports import value_to_number

# Centro de San Gil (parque principal): punto de partida si no hay otro.
CENTRO_SAN_GIL = (6.5553, -73.1338)

# Precision de una ubicacion, de mejor a peor. La UI la muestra al lado de
# cada parada para que el repartidor sepa cuanto fiarse del punto.
PRECISION_MANUAL = "manual"        # la puso el repartidor en el mapa
PRECISION_ENTREGA = "entrega"      # donde estaba el celular al entregar
PRECISION_GOOGLE = "google"
PRECISION_CRUCE = "cruce"          # cruce de las dos vias de la direccion
PRECISION_APROXIMADA = "aproximada"  # la direccion como texto, sin placa
PRECISION_SIN_UBICAR = "sin_ubicar"

# Una ubicacion puesta por una persona no la pisa un calculo automatico.
PRECISIONES_HUMANAS = (PRECISION_MANUAL, PRECISION_ENTREGA)

# Una direccion que no se encontro se vuelve a intentar pasados estos dias:
# OpenStreetMap se va completando.
DIAS_REINTENTO_SIN_UBICAR = 7

# Cuantas direcciones nuevas se ubican por peticion. Nominatim admite una
# consulta por segundo y cada direccion puede gastar hasta tres: con cinco la
# peticion no pasa de unos quince segundos y el mapa se va llenando por tandas.
MAX_POR_TANDA = 5

USER_AGENT = "EXPRESANGIL-gestor-guias/1.0 (+https://expresangil.cloud)"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
GOOGLE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
VARIABLE_GOOGLE = "EXPRESANGIL_GOOGLE_MAPS_KEY"

# Una ruta que no pasa por la via de la direccion no sirve: si los trazos de
# las dos vias quedan a mas de esto, no se cruzan y no se usa el cruce.
MAX_METROS_CRUCE = 120

TIPOS_VIA = {
    "CALLE": "Calle", "CLL": "Calle", "CL": "Calle", "CALL": "Calle", "CLE": "Calle",
    "CARRERA": "Carrera", "CRA": "Carrera", "CR": "Carrera", "KR": "Carrera",
    "KRA": "Carrera", "CARR": "Carrera", "CRR": "Carrera", "CARRE": "Carrera",
    "DIAGONAL": "Diagonal", "DG": "Diagonal", "DIAG": "Diagonal",
    "TRANSVERSAL": "Transversal", "TV": "Transversal", "TR": "Transversal",
    "TRANSV": "Transversal", "TRV": "Transversal",
    "AVENIDA": "Avenida", "AV": "Avenida", "AVE": "Avenida",
}
# La via que cruza: en la cuadricula colombiana una Calle se cruza con
# Carreras y una Diagonal con Transversales.
VIA_QUE_CRUZA = {
    "Calle": "Carrera",
    "Carrera": "Calle",
    "Diagonal": "Transversal",
    "Transversal": "Diagonal",
}

_PATRON_DIRECCION = re.compile(
    r"^\s*(?P<tipo>[A-Z]+)\.?\s*(?P<via>\d{1,3}(?:\s?(?!N\s*\d)[A-Z])?)\b"
    r"(?:\s*(?:BIS|SUR|ESTE))?"
    r"\s*(?:#|N[O°º]?\.?|NRO\.?|NUMERO|NUM\.?)?\s*"
    r"(?P<cruce>\d{1,3}\s?[A-Z]?)\b\s*[-\s]\s*(?P<placa>\d{1,3})",
)


def _sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
    )


def clave_direccion(direccion: str, municipio: str) -> str:
    """Forma canonica de una direccion para guardarla y reconocerla otra vez.

    "Cra. 9 # 17-22" y "CRA 9 #17 - 22" son la misma: mayusculas, sin tildes y
    sin signos, con un solo espacio entre palabras.
    """
    texto = f"{_sin_tildes(direccion).upper()}|{_sin_tildes(municipio).upper()}"
    texto = re.sub(r"[^A-Z0-9|]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def municipio_de(municipio: str) -> str:
    """El municipio como lo entiende el mapa; las guias sin municipio son de San Gil."""
    limpio = re.sub(r"\s*\(.*?\)\s*", " ", municipio or "").strip()
    limpio = re.split(r"[-/,]", limpio)[0].strip() if limpio else ""
    return limpio.title() if limpio else "San Gil"


def interpretar_direccion(direccion: str) -> dict | None:
    """Lee la nomenclatura colombiana: tipo de via, su numero, la via que cruza y la placa.

    "CRA 9 # 17-22" -> {"tipo": "Carrera", "via": "9", "cruce_tipo": "Calle",
    "cruce": "17", "placa": "22"}. Devuelve None si no la entiende.
    """
    texto = _sin_tildes(direccion or "").upper().replace("NO.", "# ").replace("N°", "# ")
    partes = _PATRON_DIRECCION.match(texto)
    if not partes:
        return None
    tipo = TIPOS_VIA.get(partes.group("tipo"))
    if not tipo:
        return None
    via = partes.group("via").replace(" ", "")
    cruce = partes.group("cruce").replace(" ", "")
    return {
        "tipo": tipo,
        "via": via,
        "cruce_tipo": VIA_QUE_CRUZA.get(tipo, ""),
        "cruce": cruce,
        "placa": partes.group("placa"),
    }


def texto_para_buscar(direccion: str, municipio: str) -> str:
    """La direccion con las abreviaturas escritas completas, para buscarla como texto."""
    partes = interpretar_direccion(direccion)
    lugar = f"{municipio_de(municipio)}, Santander, Colombia"
    if partes:
        return f"{partes['tipo']} {partes['via']} # {partes['cruce']}-{partes['placa']}, {lugar}"
    limpia = re.sub(r"\s+", " ", direccion or "").strip()
    return f"{limpia}, {lugar}"


# ---------------------------------------------------------------- geometria


def distancia_metros(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distancia en linea recta (haversine) entre dos puntos (lat, lon)."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _a_plano(punto: tuple[float, float], origen: tuple[float, float]) -> tuple[float, float]:
    """(lat, lon) a metros (x, y) cerca de `origen`; en un pueblo el error es nulo."""
    x = math.radians(punto[1] - origen[1]) * 6_371_000 * math.cos(math.radians(origen[0]))
    y = math.radians(punto[0] - origen[0]) * 6_371_000
    return x, y


def _de_plano(xy: tuple[float, float], origen: tuple[float, float]) -> tuple[float, float]:
    lat = origen[0] + math.degrees(xy[1] / 6_371_000)
    lon = origen[1] + math.degrees(xy[0] / (6_371_000 * math.cos(math.radians(origen[0]))))
    return lat, lon


def _puntos_mas_cercanos(p1, p2, q1, q2) -> tuple[float, tuple[float, float]]:
    """Distancia minima entre los segmentos p1-p2 y q1-q2 (en el plano) y el punto medio."""

    def punto_en(a, b, t):
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t

    def proyectar(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        largo = dx * dx + dy * dy
        t = 0.0 if largo == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / largo))
        return punto_en(a, b, t)

    candidatos = []
    # Si se cortan, el punto de corte.
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (q2[0] - q1[0], q2[1] - q1[1])
    denominador = d1[0] * d2[1] - d1[1] * d2[0]
    if denominador != 0:
        t = ((q1[0] - p1[0]) * d2[1] - (q1[1] - p1[1]) * d2[0]) / denominador
        u = ((q1[0] - p1[0]) * d1[1] - (q1[1] - p1[1]) * d1[0]) / denominador
        if 0 <= t <= 1 and 0 <= u <= 1:
            corte = punto_en(p1, p2, t)
            return 0.0, corte
    for p, a, b in ((p1, q1, q2), (p2, q1, q2)):
        r = proyectar(p, a, b)
        candidatos.append((math.dist(p, r), ((p[0] + r[0]) / 2, (p[1] + r[1]) / 2)))
    for q, a, b in ((q1, p1, p2), (q2, p1, p2)):
        r = proyectar(q, a, b)
        candidatos.append((math.dist(q, r), ((q[0] + r[0]) / 2, (q[1] + r[1]) / 2)))
    return min(candidatos, key=lambda c: c[0])


def cruce_de_vias(
    via_a: list[list[tuple[float, float]]],
    via_b: list[list[tuple[float, float]]],
    max_metros: float = MAX_METROS_CRUCE,
) -> tuple[float, float] | None:
    """Donde se cruzan dos vias, dadas como listas de trazos (cada uno, puntos lat, lon).

    Si no se tocan, el punto medio de donde mas se acercan, siempre que no
    pasen de `max_metros`: dos vias que no se acercan no forman un cruce.
    """
    puntos = [p for trazo in via_a + via_b for p in trazo]
    if not puntos:
        return None
    origen = (sum(p[0] for p in puntos) / len(puntos), sum(p[1] for p in puntos) / len(puntos))
    mejor: tuple[float, tuple[float, float]] | None = None
    for trazo_a in via_a:
        plano_a = [_a_plano(p, origen) for p in trazo_a]
        for trazo_b in via_b:
            plano_b = [_a_plano(p, origen) for p in trazo_b]
            for i in range(len(plano_a) - 1):
                for j in range(len(plano_b) - 1):
                    resultado = _puntos_mas_cercanos(plano_a[i], plano_a[i + 1], plano_b[j], plano_b[j + 1])
                    if mejor is None or resultado[0] < mejor[0]:
                        mejor = resultado
    if mejor is None or mejor[0] > max_metros:
        return None
    return _de_plano(mejor[1], origen)


# ------------------------------------------------------------ orden de paradas


def ordenar_paradas(
    origen: tuple[float, float], paradas: list[tuple[float, float]]
) -> list[int]:
    """Orden de visita de las paradas saliendo de `origen` (indices de `paradas`).

    Vecino mas cercano y despues 2-opt (deshace los cruces) y or-opt (cambia
    de puesto un tramo de paradas) hasta que ningun cambio lo acorta, desde
    varias primeras paradas. Con las 20 a 60 paradas de un dia tarda menos
    de un segundo y queda cerca del optimo. Es un recorrido abierto: el
    repartidor no tiene que volver al punto de partida.
    """
    n = len(paradas)
    if n <= 1:
        return list(range(n))
    puntos = [origen] + list(paradas)
    distancia = [[distancia_metros(a, b) for b in puntos] for a in puntos]

    def largo(recorrido: list[int]) -> float:
        return sum(distancia[recorrido[a]][recorrido[a + 1]] for a in range(len(recorrido) - 1))

    def vecino_mas_cercano(primera: int) -> list[int]:
        orden = [0, primera]
        pendientes = set(range(1, n + 1)) - {primera}
        while pendientes:
            ultimo = orden[-1]
            siguiente = min(pendientes, key=lambda j: (distancia[ultimo][j], j))
            orden.append(siguiente)
            pendientes.remove(siguiente)
        return orden

    def mejorar(orden: list[int]) -> list[int]:
        actual = largo(orden)
        mejoro = True
        while mejoro:
            mejoro = False
            # 2-opt: invertir un tramo deshace un cruce.
            for i in range(1, n):
                for k in range(i + 1, n + 1):
                    candidato = orden[:i] + orden[i:k + 1][::-1] + orden[k + 1:]
                    nuevo = largo(candidato)
                    if nuevo + 1e-6 < actual:
                        orden, actual, mejoro = candidato, nuevo, True
            # Or-opt: llevar un tramo de 1 a 3 paradas a otro punto del recorrido.
            for tamano in (1, 2, 3):
                for i in range(1, n + 2 - tamano):
                    tramo = orden[i:i + tamano]
                    resto = orden[:i] + orden[i + tamano:]
                    for j in range(1, len(resto) + 1):
                        if j == i:
                            continue
                        for pieza in (tramo, tramo[::-1]):
                            candidato = resto[:j] + pieza + resto[j:]
                            nuevo = largo(candidato)
                            if nuevo + 1e-6 < actual:
                                orden, actual, mejoro = candidato, nuevo, True
                                break
                        if mejoro:
                            break
                    if mejoro:
                        break
                if mejoro:
                    break
        return orden

    # Se arranca desde varias primeras paradas (las mas cercanas al origen) y
    # se queda el mejor: una busqueda local sola se puede quedar en un minimo.
    arranques = 5 if n <= 40 else 2 if n <= 80 else 1
    primeras = sorted(range(1, n + 1), key=lambda j: (distancia[0][j], j))[:arranques]
    orden = min((mejorar(vecino_mas_cercano(primera)) for primera in primeras), key=largo)
    return [indice - 1 for indice in orden[1:]]


def largo_recorrido(origen: tuple[float, float], puntos: list[tuple[float, float]]) -> float:
    total = 0.0
    anterior = origen
    for punto in puntos:
        total += distancia_metros(anterior, punto)
        anterior = punto
    return total


# -------------------------------------------------------------- consultas web

_CANDADO_NOMINATIM = threading.Lock()
_ULTIMA_CONSULTA = [0.0]


def _pedir_json(url: str, timeout: float = 10) -> object:
    peticion = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "es"})
    with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
        return json.loads(respuesta.read().decode("utf-8"))


def _consultar_nominatim(parametros: dict) -> list[dict]:
    """Una consulta a Nominatim, respetando su limite de una por segundo."""
    with _CANDADO_NOMINATIM:
        espera = 1.1 - (time.monotonic() - _ULTIMA_CONSULTA[0])
        if espera > 0:
            time.sleep(espera)
        try:
            datos = _pedir_json(f"{NOMINATIM_URL}?{urllib.parse.urlencode({**parametros, 'format': 'jsonv2', 'countrycodes': 'co'})}")
        finally:
            _ULTIMA_CONSULTA[0] = time.monotonic()
    return datos if isinstance(datos, list) else []


def _consultar_google(texto: str, clave: str) -> tuple[float, float] | None:
    datos = _pedir_json(
        f"{GOOGLE_URL}?{urllib.parse.urlencode({'address': texto, 'region': 'co', 'key': clave})}"
    )
    resultados = (datos or {}).get("results") or [] if isinstance(datos, dict) else []
    for resultado in resultados:
        tipos = set(resultado.get("types") or [])
        # Un resultado que es solo el municipio no ubica nada: es el centro del pueblo.
        if tipos & {"locality", "administrative_area_level_1", "administrative_area_level_2", "country"}:
            continue
        ubicacion = (resultado.get("geometry") or {}).get("location") or {}
        if "lat" in ubicacion and "lng" in ubicacion:
            return float(ubicacion["lat"]), float(ubicacion["lng"])
    return None


def _trazos_de_geojson(geometria: dict) -> list[list[tuple[float, float]]]:
    tipo = (geometria or {}).get("type")
    coordenadas = (geometria or {}).get("coordinates") or []
    if tipo == "LineString":
        return [[(lat, lon) for lon, lat in coordenadas]]
    if tipo == "MultiLineString":
        return [[(lat, lon) for lon, lat in linea] for linea in coordenadas]
    return []


def _nombre_coincide(nombre: str, tipo: str, numero: str) -> bool:
    """Que el resultado sea de verdad esa via ("Calle 17", no "Calle 17A" ni "Carrera 17")."""
    nombre = _sin_tildes(nombre or "").upper()
    tipo = _sin_tildes(tipo).upper()
    partes = re.match(r"(\d+)\s*([A-Z]?)", numero.upper())
    if not partes:
        return False
    patron = partes.group(1) + (rf"\s*{partes.group(2)}" if partes.group(2) else "")
    return re.search(rf"\b{tipo}\s+{patron}(?![0-9A-Z])", nombre) is not None


class Geocodificador:
    """Ubica direcciones. Las consultas a la web se pueden reemplazar en las pruebas."""

    def __init__(
        self,
        repository,
        nominatim: Callable[[dict], list[dict]] | None = None,
        google: Callable[[str, str], tuple[float, float] | None] | None = None,
        clave_google: str | None = None,
    ) -> None:
        self.repository = repository
        self.nominatim = nominatim or _consultar_nominatim
        self.google = google or _consultar_google
        self.clave_google = (
            clave_google if clave_google is not None else os.environ.get(VARIABLE_GOOGLE, "").strip()
        )

    def trazos_via(self, tipo: str, numero: str, municipio: str) -> list[list[tuple[float, float]]]:
        clave = clave_direccion(f"{tipo} {numero}", municipio)
        guardada = self.repository.obtener_via_geocodificada(clave)
        if guardada is not None:
            return [[tuple(p) for p in trazo] for trazo in json.loads(guardada["trazos"] or "[]")]
        resultados = self.nominatim({
            "street": f"{tipo} {numero}",
            "city": municipio_de(municipio),
            "state": "Santander",
            "polygon_geojson": 1,
            "limit": 10,
        })
        trazos: list[list[tuple[float, float]]] = []
        for resultado in resultados:
            if not _nombre_coincide(resultado.get("name") or resultado.get("display_name", ""), tipo, numero):
                continue
            trazos.extend(_trazos_de_geojson(resultado.get("geojson") or {}))
        self.repository.guardar_via_geocodificada(clave, json.dumps(trazos))
        return trazos

    def ubicar(self, direccion: str, municipio: str) -> dict:
        """Ubica una direccion sin mirar lo guardado. Devuelve lat, lon y precision."""
        texto = texto_para_buscar(direccion, municipio)
        if self.clave_google:
            try:
                punto = self.google(texto, self.clave_google)
            except Exception:
                punto = None
            if punto:
                return {"lat": punto[0], "lon": punto[1], "precision": PRECISION_GOOGLE}

        partes = interpretar_direccion(direccion)
        if partes and partes["cruce_tipo"]:
            via = self.trazos_via(partes["tipo"], partes["via"], municipio)
            cruce = self.trazos_via(partes["cruce_tipo"], partes["cruce"], municipio) if via else []
            punto = cruce_de_vias(via, cruce) if via and cruce else None
            if punto:
                return {"lat": punto[0], "lon": punto[1], "precision": PRECISION_CRUCE}

        resultados = self.nominatim({"q": texto, "limit": 1})
        for resultado in resultados:
            # El pueblo entero no es una ubicacion: dejaria la parada en el parque.
            if resultado.get("addresstype") in ("city", "town", "village", "municipality", "county", "state"):
                continue
            try:
                return {
                    "lat": float(resultado["lat"]),
                    "lon": float(resultado["lon"]),
                    "precision": PRECISION_APROXIMADA,
                }
            except (KeyError, TypeError, ValueError):
                continue
        return {"lat": None, "lon": None, "precision": PRECISION_SIN_UBICAR}

    def ubicar_y_guardar(self, direccion: str, municipio: str) -> dict:
        resultado = self.ubicar(direccion, municipio)
        self.repository.guardar_geocodificacion(
            clave_direccion(direccion, municipio), direccion, municipio,
            resultado["lat"], resultado["lon"], resultado["precision"],
        )
        return resultado


# ------------------------------------------------------------- la ruta del dia


def _vencida(fila: dict, ahora) -> bool:
    """Una direccion "sin ubicar" se vuelve a intentar pasados unos dias."""
    from datetime import datetime, timedelta

    try:
        cuando = datetime.fromisoformat(fila.get("actualizada_en") or "")
    except ValueError:
        return True
    return ahora - cuando > timedelta(days=DIAS_REINTENTO_SIN_UBICAR)


def direcciones_por_ubicar(repository, guias: list[dict]) -> list[tuple[str, str, str]]:
    """Las (clave, direccion, municipio) de esas guias que aun no tienen ubicacion guardada."""
    from datetime import datetime

    ahora = datetime.now()
    claves: dict[str, tuple[str, str]] = {}
    for guia in guias:
        direccion = (guia.get("direccion") or "").strip()
        if not direccion:
            continue
        clave = clave_direccion(direccion, guia.get("municipio") or "")
        claves.setdefault(clave, (direccion, guia.get("municipio") or ""))
    guardadas = repository.obtener_geocodificaciones(list(claves))
    faltan = []
    for clave, (direccion, municipio) in claves.items():
        fila = guardadas.get(clave)
        if fila is None or (fila["exactitud"] == PRECISION_SIN_UBICAR and _vencida(fila, ahora)):
            faltan.append((clave, direccion, municipio))
    return faltan


def armar_ruta(
    repository,
    operador: str,
    fecha: str,
    origen: tuple[float, float] | None,
    estado_reparto: str = "R",
) -> dict:
    """La ruta del repartidor: sus guias en reparto en orden de visita y lo ya gestionado.

    Solo lee. Las paradas sin ubicacion van al final, sin numero de orden
    de mapa, para que el repartidor las ponga a mano. Si varias guias van a
    la misma direccion quedan seguidas (misma parada).
    """
    en_reparto = repository.guias_en_salida(operador, estado_reparto)
    gestionadas = repository.guias_gestionadas_con_archivo(operador, fecha)
    todas = list(en_reparto) + [g for g in gestionadas if g["guia"] not in {r["guia"] for r in en_reparto}]
    claves = {
        g["guia"]: clave_direccion((g.get("direccion") or "").strip(), g.get("municipio") or "")
        for g in todas
    }
    ubicaciones = repository.obtener_geocodificaciones(list(claves.values()))
    por_ubicar = len(direcciones_por_ubicar(repository, en_reparto))

    def parada(guia: dict) -> dict:
        ubicacion = ubicaciones.get(claves[guia["guia"]]) or {}
        lat, lon = ubicacion.get("lat"), ubicacion.get("lon")
        return {
            "guia": guia["guia"],
            "destinatario": guia.get("destinatario") or "",
            "direccion": guia.get("direccion") or "",
            "municipio": guia.get("municipio") or "",
            "valor": value_to_number(guia.get("valor")),
            "unid": guia.get("unid") or "",
            "estado": (guia.get("estado") or "").strip().upper(),
            "causal": guia.get("causal") or "",
            "lat": lat,
            "lon": lon,
            "precision": ubicacion.get("exactitud") or PRECISION_SIN_UBICAR,
            "orden": None,
        }

    pendientes = [parada(g) for g in en_reparto]
    hechas = [parada(g) for g in gestionadas if g["guia"] not in {r["guia"] for r in en_reparto}]
    ubicadas = [p for p in pendientes if p["lat"] is not None and p["lon"] is not None]
    sin_ubicar = [p for p in pendientes if p["lat"] is None or p["lon"] is None]

    punto_partida = origen or CENTRO_SAN_GIL
    # Varias guias a la misma direccion son una sola parada.
    puntos: list[tuple[float, float]] = []
    grupos: dict[tuple[float, float], list[dict]] = {}
    for p in ubicadas:
        punto = (round(p["lat"], 6), round(p["lon"], 6))
        if punto not in grupos:
            grupos[punto] = []
            puntos.append(punto)
        grupos[punto].append(p)
    orden_puntos = [puntos[i] for i in ordenar_paradas(punto_partida, puntos)]
    ordenadas: list[dict] = []
    for numero, punto in enumerate(orden_puntos, start=1):
        for p in grupos[punto]:
            p["orden"] = numero
            ordenadas.append(p)

    return {
        "operador": operador,
        "fecha": fecha,
        "origen": {"lat": punto_partida[0], "lon": punto_partida[1], "es_gps": origen is not None},
        "paradas": ordenadas + sin_ubicar,
        "hechas": hechas,
        "en_reparto": len(pendientes),
        "sin_ubicar": len(sin_ubicar),
        "por_ubicar": por_ubicar,
        "numero_paradas": len(orden_puntos),
        "distancia_km": round(largo_recorrido(punto_partida, orden_puntos) / 1000, 1),
        "por_recaudar": sum(p["valor"] for p in pendientes),
    }


def ubicar_pendientes(repository, operador: str, geocodificador: Geocodificador | None = None,
                      maximo: int = MAX_POR_TANDA, estado_reparto: str = "R") -> dict:
    """Ubica una tanda de las direcciones del repartidor que aun no estan en el mapa."""
    geocodificador = geocodificador or Geocodificador(repository)
    faltan = direcciones_por_ubicar(repository, repository.guias_en_salida(operador, estado_reparto))
    ubicadas = 0
    errores = 0
    for _clave, direccion, municipio in faltan[:maximo]:
        try:
            resultado = geocodificador.ubicar_y_guardar(direccion, municipio)
        except Exception:
            # Sin internet o el mapa no responde: se intenta en la proxima tanda.
            errores += 1
            continue
        if resultado["lat"] is not None:
            ubicadas += 1
    return {
        "intentadas": min(len(faltan), maximo),
        "ubicadas": ubicadas,
        "errores": errores,
        "faltan": max(0, len(faltan) - min(len(faltan), maximo)) + errores,
    }


# Un GPS que dice tener mas error que esto no sirve para ubicar una casa.
MAX_METROS_GPS_ENTREGA = 60
# Si el celular esta a mas de esto del cruce calculado, el repartidor
# probablemente confirmo la entrega desde otro sitio (la oficina, la moto).
MAX_METROS_DESDE_CALCULADA = 800


def aprender_de_la_entrega(repository, direccion: str, municipio: str, posicion: tuple[float, float]) -> bool:
    """Guarda donde estaba el celular al entregar como la ubicacion de esa direccion.

    No pisa lo que el repartidor puso a mano. Si ya habia un punto calculado
    exacto (cruce o Google) y el celular esta lejos de el, no se aprende: lo
    mas probable es que la entrega se confirmara desde otro lugar.
    """
    clave = clave_direccion(direccion, municipio)
    actual = repository.obtener_geocodificaciones([clave]).get(clave) or {}
    if actual.get("exactitud") == PRECISION_MANUAL:
        return False
    if (
        actual.get("exactitud") in (PRECISION_CRUCE, PRECISION_GOOGLE)
        and actual.get("lat") is not None
        and distancia_metros((actual["lat"], actual["lon"]), posicion) > MAX_METROS_DESDE_CALCULADA
    ):
        return False
    return repository.guardar_geocodificacion(
        clave, direccion, municipio, posicion[0], posicion[1], PRECISION_ENTREGA, pisar_humanas=True,
    )


def novedad_desde_campos(guia: str, estado, causal, observacion) -> tuple[dict | None, str]:
    """Arma la novedad de una parada desde los campos de la pantalla.

    RO, N o D, como en las demas novedades. La causal son 2 digitos: en D es
    obligatoria y en RO y N, opcional. Devuelve (item, "") o (None, error).
    """
    from .operadores import MAX_OBSERVACION, NOVEDADES_LIBRES

    estado = str(estado or "").strip().upper()
    causal = str(causal or "").strip()
    observacion = re.sub(r"\s+", " ", str(observacion or "")).strip()[:MAX_OBSERVACION]
    if estado not in NOVEDADES_LIBRES:
        return None, "Elige el estado de la novedad: RO, N o D."
    if causal and not re.fullmatch(r"\d{2}", causal):
        return None, "La causal son 2 digitos, por ejemplo 10."
    if estado == "D" and not causal:
        return None, "La devolucion (D) necesita la causal de 2 digitos."
    return {"guia": guia, "estado": estado, "causal": causal, "observacion": observacion}, ""
