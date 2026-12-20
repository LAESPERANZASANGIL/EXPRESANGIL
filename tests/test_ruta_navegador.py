"""Mi ruta, probada en un navegador de verdad: mapa, lista, entrega y novedad.

Igual que las demas pruebas de Chromium, se saltan si no hay Playwright o
navegador. Los mosaicos del mapa no se descargan (la prueba no sale a
internet) y la ubicacion del celular se simula en el centro de San Gil.
"""

from http.server import ThreadingHTTPServer
from pathlib import Path
import threading

import pandas as pd
import pytest

from gestor_guias import rutas
from gestor_guias.operadores import hash_password, registrar_salidas
from gestor_guias.repository import GuiaRepository

import gestor_guias.launcher_server as ls

CHROMIUM = Path("/opt/pw-browsers/chromium-1194/chrome-linux/chrome")

sync_playwright = pytest.importorskip(
    "playwright.sync_api", reason="Playwright no esta instalado"
).sync_playwright

sin_navegador = pytest.mark.skipif(not CHROMIUM.is_file(), reason="no hay Chromium instalado")


def _via(*puntos):
    return {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in puntos]}


VIAS = {
    "Carrera 9": _via((6.550, -73.135), (6.560, -73.135)),
    "Calle 17": _via((6.555, -73.140), (6.555, -73.130)),
    "Calle 12": _via((6.552, -73.140), (6.552, -73.130)),
    "Carrera 8": _via((6.550, -73.136), (6.560, -73.136)),
}


def _mapa_falso(parametros: dict) -> list[dict]:
    via = parametros.get("street")
    if via:
        return [{"name": via, "geojson": VIAS[via]}] if via in VIAS else []
    return []


@pytest.fixture
def panel(tmp_path: Path, monkeypatch):
    repositorio = GuiaRepository(tmp_path / "guias.db")
    repositorio.crear_operador("pipe", hash_password("clave"), "PIPE")
    repositorio.save_consolidated(pd.DataFrame([
        {
            "PLANILLA": "1", "SERVICIO": "", "GUIA": guia, "UNID": "1", "TIPO DE SERVICIO": "PT",
            "DESTINATARIO": destinatario, "DIRECCION": direccion, "MUNICIPIO": "SAN GIL",
            "VALOR": valor, "OPERADOR": "", "ESTADO": "", "CAUSAL": "",
            "F_INGRESO": "2026-12-19 00:00:00", "F_ENTREGA": "",
        }
        for guia, destinatario, direccion, valor in (
            ("064108000001", "<b>ANA</b>", "CRA 9 # 17-22", "$ 10.000"),
            ("064108000002", "LUIS", "CL 12 # 8-45", "$ 20.000"),
            ("064108000003", "MARTA", "MANZANA Z CASA 9", "$ 0"),
        )
    ]))
    registrar_salidas(repositorio, "PIPE", "064108000001\n064108000002\n064108000003")
    monkeypatch.setattr(ls, "REPOSITORY", repositorio)
    monkeypatch.setattr(rutas, "_consultar_nominatim", _mapa_falso)
    monkeypatch.delenv(rutas.VARIABLE_GOOGLE, raising=False)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), ls.LauncherHandler)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_address[1]}", repositorio
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.fixture
def pagina(panel):
    url, _ = panel
    with sync_playwright() as playwright:
        navegador = playwright.chromium.launch(executable_path=str(CHROMIUM))
        contexto = navegador.new_context(
            geolocation={"latitude": 6.5521, "longitude": -73.1399, "accuracy": 10},
            permissions=["geolocation"],
            viewport={"width": 390, "height": 844},
        )
        contexto.route("https://tile.openstreetmap.org/**", lambda ruta: ruta.abort())
        pagina = contexto.new_page()
        pagina.goto(f"{url}/operadores")
        pagina.fill("#login-usuario", "pipe")
        pagina.fill("#login-password", "clave")
        pagina.click("#btn-login")
        pagina.wait_for_selector("#pantalla-operador:not(.oculto)")
        pagina.goto(f"{url}/ruta?fecha=2026-12-20")
        # Las dos direcciones con cruce se ubican y la tercera queda al final.
        pagina.wait_for_function(
            "document.querySelectorAll('#rt-lista .rt-parada').length === 3"
            " && document.querySelector('#rt-lista .rt-orden').textContent === '1'"
            " && document.getElementById('rt-progreso').classList.contains('oculto')"
        )
        try:
            yield pagina
        finally:
            navegador.close()


@sin_navegador
def test_la_ruta_sale_ordenada_desde_la_ubicacion(pagina) -> None:
    guias = pagina.locator("#rt-lista .rt-guia").all_inner_texts()
    ordenes = pagina.locator("#rt-lista .rt-orden").all_inner_texts()
    assert guias == ["064108000002", "064108000001", "064108000003"]
    assert ordenes == ["1", "2", "?"]
    assert pagina.inner_text("#rt-pendientes") == "3"
    assert "ubicacion actual" in pagina.inner_text("#rt-origen-texto")
    # Marcas: la del repartidor y las dos paradas ubicadas.
    assert pagina.locator(".rt-marca-pendiente").count() == 2
    assert pagina.locator(".rt-marca-yo").count() == 1
    assert "google.com/maps/dir" in pagina.get_attribute("#rt-google", "href")


@sin_navegador
def test_los_datos_de_la_guia_no_se_interpretan_como_html(pagina) -> None:
    assert pagina.locator("#rt-lista b").count() == 0
    assert "<b>ANA</b>" in pagina.inner_text("#rt-lista")


@sin_navegador
def test_entregar_desde_la_ruta(pagina, panel) -> None:
    _, repositorio = panel
    pagina.click('#rt-lista .rt-parada[data-guia="064108000002"] [data-accion="entregar"]')
    pagina.wait_for_selector('#rt-hechas .rt-parada[data-guia="064108000002"]')
    assert repositorio.obtener_guia("064108000002")["estado"] == "E"
    assert pagina.inner_text("#rt-pendientes") == "2"

    pagina.click('#rt-hechas [data-accion="deshacer"]')
    pagina.wait_for_selector('#rt-lista .rt-parada[data-guia="064108000002"]')
    assert repositorio.obtener_guia("064108000002")["estado"] == "R"


@sin_navegador
def test_novedad_con_estado_y_causal(pagina, panel) -> None:
    _, repositorio = panel
    tarjeta = pagina.locator('#rt-lista .rt-parada[data-guia="064108000001"]')
    tarjeta.locator('[data-accion="novedad"]').click()
    tarjeta.locator('select[name="estado"]').select_option("D")
    tarjeta.locator('input[name="causal"]').fill("10")
    tarjeta.locator('input[name="observacion"]').fill("no vive ahi")
    tarjeta.locator('button[type="submit"]').click()
    pagina.wait_for_selector('#rt-hechas .rt-parada[data-guia="064108000001"]')
    guia = repositorio.obtener_guia("064108000001")
    assert (guia["estado"], guia["causal"]) == ("D", "10")


@sin_navegador
def test_ubicar_a_mano_una_direccion_que_el_mapa_no_encontro(pagina, panel) -> None:
    _, repositorio = panel
    pagina.click('#rt-lista .rt-parada[data-guia="064108000003"] [data-accion="ubicar"]')
    assert pagina.is_visible("#rt-fijando")
    pagina.click("#rt-fijar-aqui")
    pagina.wait_for_function(
        "[...document.querySelectorAll('#rt-lista .rt-orden')].every((n) => n.textContent !== '?')"
    )
    clave = rutas.clave_direccion("MANZANA Z CASA 9", "SAN GIL")
    assert repositorio.obtener_geocodificaciones([clave])[clave]["exactitud"] == "manual"
    assert pagina.is_hidden("#rt-fijando")


@sin_navegador
def test_en_el_celular_nada_se_sale_de_la_pantalla(pagina) -> None:
    ancho = pagina.evaluate("document.documentElement.scrollWidth")
    assert ancho <= 390
