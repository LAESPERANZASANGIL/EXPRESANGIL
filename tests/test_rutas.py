"""Ruta de reparto en el mapa (rutas.py) y la entrega confirmada desde la ruta.

Las consultas al mapa (Nominatim, Google) se reemplazan por respuestas fijas:
las pruebas no salen a internet.
"""

from http.server import ThreadingHTTPServer
from pathlib import Path
import json
import threading
import urllib.request

import pandas as pd
import pytest

from gestor_guias import rutas
from gestor_guias.operadores import cerrar_dia, hash_password, registrar_salidas, tablero_del_dia
from gestor_guias.repository import GuiaRepository

import gestor_guias.launcher_server as ls

FECHA = "2026-12-20"


def _planilla(filas: list[tuple[str, str, str]]) -> pd.DataFrame:
    """filas: (guia, direccion, valor)."""
    return pd.DataFrame([
        {
            "PLANILLA": "1", "SERVICIO": "", "GUIA": guia, "UNID": "1",
            "TIPO DE SERVICIO": "PT", "DESTINATARIO": f"Cliente {guia[-3:]}",
            "DIRECCION": direccion, "MUNICIPIO": "SAN GIL", "VALOR": valor,
            "OPERADOR": "", "ESTADO": "", "CAUSAL": "",
            "F_INGRESO": "2026-12-19 00:00:00", "F_ENTREGA": "",
        }
        for guia, direccion, valor in filas
    ])


@pytest.fixture
def repo(tmp_path: Path) -> GuiaRepository:
    repositorio = GuiaRepository(tmp_path / "guias.db")
    repositorio.save_consolidated(_planilla([
        ("064108000001", "CRA 9 # 17-22", "$ 10.000"),
        ("064108000002", "CL 12 # 8-45", "$ 20.000"),
        ("064108000003", "VEREDA EL CUCHARO", "$ 0"),
    ]))
    registrar_salidas(repositorio, "PIPE", "064108000001\n064108000002\n064108000003")
    return repositorio


# ------------------------------------------------------------- direcciones


@pytest.mark.parametrize("texto,esperado", [
    ("CRA 9 # 17-22", ("Carrera", "9", "Calle", "17", "22")),
    ("Cl. 12 No. 8-45 barrio centro", ("Calle", "12", "Carrera", "8", "45")),
    ("KR 11 N 15 40 APTO 2", ("Carrera", "11", "Calle", "15", "40")),
    ("CALLE 10A #11 B 20", ("Calle", "10A", "Carrera", "11B", "20")),
    ("Carrera 9 N° 17-22", ("Carrera", "9", "Calle", "17", "22")),
    ("DG 15 # 3-10", ("Diagonal", "15", "Transversal", "3", "10")),
])
def test_entiende_la_nomenclatura_colombiana(texto, esperado) -> None:
    partes = rutas.interpretar_direccion(texto)
    assert (partes["tipo"], partes["via"], partes["cruce_tipo"], partes["cruce"], partes["placa"]) == esperado


def test_lo_que_no_es_una_direccion_no_se_inventa() -> None:
    assert rutas.interpretar_direccion("VEREDA EL CUCHARO") is None
    assert rutas.interpretar_direccion("") is None


def test_la_misma_direccion_escrita_distinto_tiene_la_misma_clave() -> None:
    assert rutas.clave_direccion("Cra. 9 # 17-22", "San Gil") == rutas.clave_direccion("CRA 9 #17 - 22", "SAN GIL")
    assert rutas.clave_direccion("CRA 9 # 17-22", "SAN GIL") != rutas.clave_direccion("CRA 9 # 17-22", "CURITI")


def test_sin_municipio_es_san_gil() -> None:
    assert rutas.municipio_de("") == "San Gil"
    assert rutas.municipio_de("CURITI (SANT)") == "Curiti"


# ---------------------------------------------------------------- geometria


def test_el_cruce_de_dos_vias_es_donde_se_cortan() -> None:
    carrera = [[(6.550, -73.135), (6.560, -73.135)]]
    calle = [[(6.555, -73.140), (6.555, -73.130)]]
    lat, lon = rutas.cruce_de_vias(carrera, calle)
    assert lat == pytest.approx(6.555, abs=1e-6)
    assert lon == pytest.approx(-73.135, abs=1e-6)


def test_dos_vias_que_no_se_acercan_no_forman_un_cruce() -> None:
    carrera = [[(6.550, -73.135), (6.560, -73.135)]]
    lejana = [[(6.555, -73.120), (6.556, -73.110)]]  # mas de 1 km
    assert rutas.cruce_de_vias(carrera, lejana) is None


def test_si_casi_se_tocan_toma_el_punto_mas_cercano() -> None:
    carrera = [[(6.550, -73.135), (6.5549, -73.135)]]  # termina 11 m antes de la calle
    calle = [[(6.555, -73.140), (6.555, -73.130)]]
    punto = rutas.cruce_de_vias(carrera, calle)
    assert punto is not None
    assert rutas.distancia_metros(punto, (6.555, -73.135)) < 20


def test_el_orden_visita_primero_lo_mas_cerca() -> None:
    origen = (6.55, -73.13)
    paradas = [(6.55, -73.10), (6.55, -73.12), (6.55, -73.11)]
    assert rutas.ordenar_paradas(origen, paradas) == [1, 2, 0]


def test_el_recorrido_queda_cerca_del_mejor_posible() -> None:
    """Contra todas las permutaciones, en 40 dias de 6 paradas al azar."""
    import itertools
    import random

    azar = random.Random(3)
    peor = 1.0
    for _ in range(40):
        origen = (6.55, -73.13)
        paradas = [(6.54 + azar.random() * 0.03, -73.15 + azar.random() * 0.03) for _ in range(6)]
        orden = rutas.ordenar_paradas(origen, paradas)
        assert sorted(orden) == list(range(6))
        obtenido = rutas.largo_recorrido(origen, [paradas[i] for i in orden])
        mejor = min(
            rutas.largo_recorrido(origen, [paradas[i] for i in permutacion])
            for permutacion in itertools.permutations(range(6))
        )
        peor = max(peor, obtenido / mejor)
    assert peor < 1.10


def test_ninguna_o_una_parada() -> None:
    assert rutas.ordenar_paradas((0, 0), []) == []
    assert rutas.ordenar_paradas((0, 0), [(1, 1)]) == [0]


# ---------------------------------------------------------- geocodificacion


def _geojson(*puntos):
    return {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in puntos]}


class MapaFalso:
    """Responde como Nominatim, y cuenta las consultas."""

    def __init__(self) -> None:
        self.consultas: list[dict] = []
        self.vias = {
            "Carrera 9": _geojson((6.550, -73.135), (6.560, -73.135)),
            "Calle 17": _geojson((6.555, -73.140), (6.555, -73.130)),
            "Calle 12": _geojson((6.552, -73.140), (6.552, -73.130)),
            "Carrera 8": _geojson((6.550, -73.136), (6.560, -73.136)),
        }

    def __call__(self, parametros: dict) -> list[dict]:
        self.consultas.append(parametros)
        if "street" in parametros:
            via = parametros["street"]
            if via in self.vias:
                return [
                    {"name": via, "geojson": self.vias[via]},
                    # Otra via con nombre parecido que no debe mezclarse.
                    {"name": via + "A", "geojson": _geojson((7.0, -74.0), (7.1, -74.0))},
                ]
            return []
        if "CUCHARO" in parametros.get("q", "").upper():
            return [{"lat": "6.57", "lon": "-73.12", "addresstype": "hamlet"}]
        return [{"lat": "6.5553", "lon": "-73.1338", "addresstype": "town"}]


def test_ubica_por_el_cruce_y_guarda_las_vias(repo) -> None:
    mapa = MapaFalso()
    geo = rutas.Geocodificador(repo, nominatim=mapa, clave_google="")
    resultado = geo.ubicar("CRA 9 # 17-22", "SAN GIL")
    assert resultado["precision"] == rutas.PRECISION_CRUCE
    assert resultado["lat"] == pytest.approx(6.555, abs=1e-5)
    assert resultado["lon"] == pytest.approx(-73.135, abs=1e-5)

    # La Carrera 9 ya esta guardada: la segunda direccion sobre ella solo pide la otra via.
    antes = len(mapa.consultas)
    geo.ubicar("CRA 9 # 12-10", "SAN GIL")
    assert [c.get("street") for c in mapa.consultas[antes:]] == ["Calle 12"]


def test_si_no_hay_cruce_busca_el_texto_y_no_acepta_el_pueblo(repo) -> None:
    geo = rutas.Geocodificador(repo, nominatim=MapaFalso(), clave_google="")
    vereda = geo.ubicar("VEREDA EL CUCHARO", "SAN GIL")
    assert vereda["precision"] == rutas.PRECISION_APROXIMADA
    # Solo encuentra "San Gil" entero: eso no es la casa del cliente.
    nada = geo.ubicar("MANZANA Z CASA 99", "SAN GIL")
    assert nada["precision"] == rutas.PRECISION_SIN_UBICAR and nada["lat"] is None


def test_google_se_usa_primero_si_hay_clave(repo) -> None:
    pedidas = []

    def google(texto, clave):
        pedidas.append((texto, clave))
        return (6.5, -73.1)

    mapa = MapaFalso()
    geo = rutas.Geocodificador(repo, nominatim=mapa, google=google, clave_google="xyz")
    resultado = geo.ubicar("CRA 9 # 17-22", "SAN GIL")
    assert resultado == {"lat": 6.5, "lon": -73.1, "precision": rutas.PRECISION_GOOGLE}
    assert pedidas == [("Carrera 9 # 17-22, San Gil, Santander, Colombia", "xyz")]
    assert mapa.consultas == []


def test_lo_puesto_a_mano_no_lo_pisa_el_calculo(repo) -> None:
    clave = rutas.clave_direccion("CRA 9 # 17-22", "SAN GIL")
    repo.guardar_geocodificacion(clave, "CRA 9 # 17-22", "SAN GIL", 1.0, 2.0, rutas.PRECISION_MANUAL, pisar_humanas=True)
    rutas.Geocodificador(repo, nominatim=MapaFalso(), clave_google="").ubicar_y_guardar("CRA 9 # 17-22", "SAN GIL")
    guardada = repo.obtener_geocodificaciones([clave])[clave]
    assert (guardada["lat"], guardada["lon"], guardada["exactitud"]) == (1.0, 2.0, "manual")


def test_ubicar_pendientes_va_por_tandas(repo) -> None:
    geo = rutas.Geocodificador(repo, nominatim=MapaFalso(), clave_google="")
    primera = rutas.ubicar_pendientes(repo, "PIPE", geo, maximo=2)
    assert primera["intentadas"] == 2 and primera["faltan"] == 1
    segunda = rutas.ubicar_pendientes(repo, "PIPE", geo, maximo=2)
    assert segunda["intentadas"] == 1 and segunda["faltan"] == 0
    assert rutas.ubicar_pendientes(repo, "PIPE", geo)["intentadas"] == 0


def test_sin_internet_no_revienta_y_queda_pendiente(repo) -> None:
    def caido(_parametros):
        raise OSError("sin red")

    geo = rutas.Geocodificador(repo, nominatim=caido, clave_google="")
    resultado = rutas.ubicar_pendientes(repo, "PIPE", geo)
    assert resultado["errores"] == 3 and resultado["ubicadas"] == 0
    assert len(rutas.direcciones_por_ubicar(repo, repo.guias_en_salida("PIPE", "R"))) == 3


# ------------------------------------------------------------- la ruta


def test_la_ruta_ordena_las_ubicadas_y_deja_al_final_las_que_no(repo) -> None:
    rutas.ubicar_pendientes(repo, "PIPE", rutas.Geocodificador(repo, nominatim=MapaFalso(), clave_google=""))
    ruta = rutas.armar_ruta(repo, "PIPE", FECHA, (6.5521, -73.1399))
    guias = [p["guia"] for p in ruta["paradas"]]
    # Desde cerca de la Calle 12: primero la de la Calle 12, luego la Carrera 9 y
    # la vereda (aproximada, mas lejos). Ninguna queda sin ubicar.
    assert guias == ["064108000002", "064108000001", "064108000003"]
    assert [p["orden"] for p in ruta["paradas"]] == [1, 2, 3]
    assert ruta["en_reparto"] == 3 and ruta["sin_ubicar"] == 0 and ruta["por_ubicar"] == 0
    assert ruta["por_recaudar"] == 30_000
    assert ruta["origen"] == {"lat": 6.5521, "lon": -73.1399, "es_gps": True}


def test_sin_ubicacion_las_paradas_van_sin_numero(repo) -> None:
    ruta = rutas.armar_ruta(repo, "PIPE", FECHA, None)
    assert all(p["orden"] is None for p in ruta["paradas"])
    assert ruta["sin_ubicar"] == 3 and ruta["por_ubicar"] == 3
    assert ruta["origen"]["es_gps"] is False


def test_dos_guias_a_la_misma_direccion_son_una_parada(tmp_path) -> None:
    repositorio = GuiaRepository(tmp_path / "g.db")
    repositorio.save_consolidated(_planilla([
        ("064108000011", "CRA 9 # 17-22", "$ 1.000"),
        ("064108000012", "Cra. 9 #17 - 22", "$ 2.000"),
    ]))
    registrar_salidas(repositorio, "PIPE", "064108000011\n064108000012")
    rutas.ubicar_pendientes(repositorio, "PIPE", rutas.Geocodificador(repositorio, nominatim=MapaFalso(), clave_google=""))
    ruta = rutas.armar_ruta(repositorio, "PIPE", FECHA, (6.55, -73.13))
    assert [p["orden"] for p in ruta["paradas"]] == [1, 1]
    assert ruta["numero_paradas"] == 1


# ------------------------------------------------------------- la entrega


def test_la_entrega_queda_en_e_a_su_nombre_con_la_fecha(repo) -> None:
    assert repo.registrar_entrega("064108000001", "PIPE", FECHA) == "ok"
    guia = repo.obtener_guia("064108000001")
    assert (guia["estado"], guia["operador"], guia["ingreso"]) == ("E", "PIPE", f"{FECHA} 00:00:00")
    assert repo.registrar_entrega("064108000001", "PIPE", FECHA) == "ya_entregada"
    assert repo.registrar_entrega("064108000002", "OTRO", FECHA) == "de_otro"
    assert repo.registrar_entrega("999999999999", "PIPE", FECHA) == "no_encontrada"


def test_la_ruta_muestra_la_entregada_como_hecha(repo) -> None:
    repo.registrar_entrega("064108000001", "PIPE", FECHA)
    ruta = rutas.armar_ruta(repo, "PIPE", FECHA, None)
    assert [p["guia"] for p in ruta["hechas"]] == ["064108000001"]
    assert "064108000001" not in [p["guia"] for p in ruta["paradas"]]
    assert tablero_del_dia(repo, "PIPE", FECHA)["entregadas"] == 1


def test_el_cierre_cuenta_las_entregadas_en_la_calle_y_las_novedades(repo) -> None:
    """Lo confirmado en la ruta no cambia el cierre: cuenta igual que antes."""
    repo.registrar_entrega("064108000001", "PIPE", FECHA)
    item, _ = rutas.novedad_desde_campos("064108000002", "D", "10", "no estaba")
    repo.registrar_novedades_libres([item], "PIPE", FECHA, "pipe")
    cierre = cerrar_dia(repo, "PIPE", FECHA, 0, 0, 0)
    # 001 entregada en la calle, 002 devuelta, 003 seguia en R y el cierre la paso a E.
    assert (cierre["e"], cierre["d"], cierre["gestionadas"]) == (2, 1, 3)
    assert cierre["recaudado"] == 10_000


def test_deshacer_la_entrega_la_devuelve_a_reparto(repo) -> None:
    repo.registrar_entrega("064108000001", "PIPE", FECHA)
    assert repo.deshacer_entrega("064108000001", "PIPE", FECHA) is True
    guia = repo.obtener_guia("064108000001")
    assert (guia["estado"], guia["ingreso"]) == ("R", "")
    assert repo.deshacer_entrega("064108000001", "PIPE", FECHA) is False


def test_una_novedad_previa_se_puede_entregar_en_el_segundo_intento(repo) -> None:
    item, _ = rutas.novedad_desde_campos("064108000001", "RO", "", "")
    repo.registrar_novedades_libres([item], "PIPE", FECHA, "pipe")
    assert repo.registrar_entrega("064108000001", "PIPE", FECHA) == "ok"
    assert repo.obtener_guia("064108000001")["causal"] == ""


@pytest.mark.parametrize("estado,causal,error", [
    ("X", "", "Elige el estado"),
    ("D", "", "necesita la causal"),
    ("N", "1", "2 digitos"),
])
def test_la_novedad_de_la_ruta_valida_estado_y_causal(estado, causal, error) -> None:
    item, mensaje = rutas.novedad_desde_campos("064108000001", estado, causal, "")
    assert item is None and error in mensaje


def test_la_causal_es_opcional_en_ro_y_n() -> None:
    item, mensaje = rutas.novedad_desde_campos("064108000001", "n", "25", "  porton   cerrado ")
    assert mensaje == ""
    assert item == {"guia": "064108000001", "estado": "N", "causal": "25", "observacion": "porton cerrado"}


def test_al_entregar_aprende_donde_queda_la_direccion(repo) -> None:
    assert rutas.aprender_de_la_entrega(repo, "VEREDA EL CUCHARO", "SAN GIL", (6.6, -73.2)) is True
    clave = rutas.clave_direccion("VEREDA EL CUCHARO", "SAN GIL")
    assert repo.obtener_geocodificaciones([clave])[clave]["exactitud"] == "entrega"


def test_no_aprende_si_contradice_lo_puesto_a_mano_o_un_cruce_lejano(repo) -> None:
    clave = rutas.clave_direccion("CRA 9 # 17-22", "SAN GIL")
    repo.guardar_geocodificacion(clave, "CRA 9 # 17-22", "SAN GIL", 6.555, -73.135, "cruce")
    # 2 km del cruce: confirmo desde otro sitio.
    assert rutas.aprender_de_la_entrega(repo, "CRA 9 # 17-22", "SAN GIL", (6.573, -73.135)) is False
    assert rutas.aprender_de_la_entrega(repo, "CRA 9 # 17-22", "SAN GIL", (6.5551, -73.1351)) is True
    repo.guardar_geocodificacion(clave, "CRA 9 # 17-22", "SAN GIL", 1.0, 1.0, "manual", pisar_humanas=True)
    assert rutas.aprender_de_la_entrega(repo, "CRA 9 # 17-22", "SAN GIL", (6.5551, -73.1351)) is False


# --------------------------------------------------------------- el servidor


@pytest.fixture
def panel(repo, monkeypatch):
    repo.crear_operador("pipe", hash_password("clave"), "PIPE")
    repo.crear_operador("otro", hash_password("clave"), "OTRO")
    monkeypatch.setattr(ls, "REPOSITORY", repo)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), ls.LauncherHandler)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_address[1]}"
    finally:
        servidor.shutdown()
        servidor.server_close()


def _entrar(panel: str, usuario: str) -> str:
    peticion = urllib.request.Request(
        f"{panel}/api/operador/login",
        data=json.dumps({"usuario": usuario, "password": "clave"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(peticion) as respuesta:
        return respuesta.headers.get("Set-Cookie", "").split(";")[0]


def _post(panel: str, ruta: str, datos: dict, cookie: str) -> dict:
    peticion = urllib.request.Request(
        f"{panel}{ruta}", data=json.dumps(datos).encode(),
        headers={"Content-Type": "application/json", "Cookie": cookie},
    )
    with urllib.request.urlopen(peticion) as respuesta:
        return json.loads(respuesta.read())


def test_el_servidor_arma_la_ruta_del_que_entro(panel) -> None:
    cookie = _entrar(panel, "pipe")
    ruta = _post(panel, "/api/operador/ruta", {"fecha": FECHA, "lat": 6.55, "lon": -73.13}, cookie)
    assert ruta["ok"] and ruta["operador"] == "PIPE" and ruta["en_reparto"] == 3
    assert ruta["origen"]["es_gps"] is True and ruta["cerrado"] is False

    # Otro operador no ve la ruta de PIPE aunque la pida.
    otra = _post(panel, "/api/operador/ruta", {"fecha": FECHA, "operador": "PIPE"}, _entrar(panel, "otro"))
    assert otra["operador"] == "OTRO" and otra["en_reparto"] == 0


def test_el_servidor_entrega_fija_y_deshace(panel, repo) -> None:
    cookie = _entrar(panel, "pipe")
    fijada = _post(panel, "/api/operador/ruta/fijar",
                   {"guia": "064108000003", "lat": 6.57, "lon": -73.12}, cookie)
    assert fijada["ok"]
    clave = rutas.clave_direccion("VEREDA EL CUCHARO", "SAN GIL")
    assert repo.obtener_geocodificaciones([clave])[clave]["exactitud"] == "manual"

    entregada = _post(panel, "/api/operador/ruta/entregar",
                      {"guia": "64108000001", "fecha": FECHA, "lat": 6.555, "lon": -73.135, "exactitud_gps": 12},
                      cookie)
    assert entregada["ok"], entregada
    assert repo.obtener_guia("064108000001")["estado"] == "E"
    # La entrega con buen GPS enseña donde queda esa direccion.
    clave_1 = rutas.clave_direccion("CRA 9 # 17-22", "SAN GIL")
    assert repo.obtener_geocodificaciones([clave_1])[clave_1]["exactitud"] == "entrega"

    otro = _post(panel, "/api/operador/ruta/entregar", {"guia": "064108000002", "fecha": FECHA}, _entrar(panel, "otro"))
    assert otro["ok"] is False and "no esta en reparto a tu nombre" in otro["output"]

    deshecha = _post(panel, "/api/operador/ruta/deshacer", {"guia": "064108000001", "fecha": FECHA}, cookie)
    assert deshecha["ok"] and repo.obtener_guia("064108000001")["estado"] == "R"


def test_el_servidor_registra_la_novedad_con_su_causal(panel, repo) -> None:
    cookie = _entrar(panel, "pipe")
    sin_causal = _post(panel, "/api/operador/ruta/novedad",
                       {"guia": "064108000002", "estado": "D", "fecha": FECHA}, cookie)
    assert sin_causal["ok"] is False
    assert repo.obtener_guia("064108000002")["estado"] == "R"

    novedad = _post(panel, "/api/operador/ruta/novedad",
                    {"guia": "064108000002", "estado": "D", "causal": "10",
                     "observacion": "no vive ahi", "fecha": FECHA}, cookie)
    assert novedad["ok"], novedad
    guia = repo.obtener_guia("064108000002")
    assert (guia["estado"], guia["causal"], guia["operador"]) == ("D", "10", "PIPE")
    assert repo.historial_novedades_guia("064108000002")[0]["observacion"] == "no vive ahi"


def test_despues_del_cierre_no_se_entrega_desde_la_ruta(panel, repo) -> None:
    cookie = _entrar(panel, "pipe")
    repo.guardar_cierre(
        fecha=FECHA, operador="PIPE", gestionadas=0, ro=0, n=0, d=0, e=0, recaudado=0,
        bancos=0, nequi=0, envia=0, efectivo=0,
    )
    respuesta = _post(panel, "/api/operador/ruta/entregar", {"guia": "064108000001", "fecha": FECHA}, cookie)
    assert respuesta["ok"] is False and "cierre" in respuesta["output"]
    assert repo.obtener_guia("064108000001")["estado"] == "R"
    assert _post(panel, "/api/operador/ruta", {"fecha": FECHA}, cookie)["cerrado"] is True


def test_la_pagina_y_leaflet_se_sirven(panel) -> None:
    for ruta in ("/ruta", "/ruta.js", "/ruta.css", "/vendor/leaflet/leaflet.js", "/vendor/leaflet/leaflet.css"):
        with urllib.request.urlopen(f"{panel}{ruta}") as respuesta:
            assert respuesta.status == 200
