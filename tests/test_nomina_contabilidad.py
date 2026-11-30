"""Modulo Nomina y Contabilidad: una sola pantalla con pestanas.

Reemplaza a Nomina, Prestamos, Liquidaciones e Ingresos y Egresos. Se
prueba que las rutas viejas sigan abriendo (cada una en su pestana), que el
servidor entregue lo que la pantalla necesita (colilla, oficina, fechas del
empleado) y, en un navegador de verdad, que reabrir un mes liquidado no
vuelva a partir el auxilio de transporte.
"""

from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path
import json
import threading
import urllib.request

import pytest

from gestor_guias.operadores import hash_password
from gestor_guias.repository import GuiaRepository

import gestor_guias.launcher_server as ls

CHROMIUM = Path("/opt/pw-browsers/chromium-1194/chrome-linux/chrome")

RUTAS_Y_PESTANAS = {
    "/nomina-contabilidad": "nomina",
    "/nomina": "nomina",
    "/prestamos": "prestamos",
    "/liquidaciones": "semanal",
    "/ingresos-egresos": "contabilidad",
}


@pytest.fixture
def panel(tmp_path: Path, monkeypatch):
    repositorio = GuiaRepository(tmp_path / "guias.db")
    repositorio.crear_operador("jefe", hash_password("clave"), "JEFE", "admin")
    repositorio.crear_operador("carlos", hash_password("clave"), "CARLOS")
    repositorio.actualizar_datos_empleado("carlos", {
        "apellidos": "PEREZ", "cedula": "1100223344", "cargo": "AUXILIAR",
        "fecha_ingreso": "2024-06-10", "tipo_contrato": "NOMINA",
        "salario_base": 1_423_500, "auxilio_transporte": 200_000,
    })
    monkeypatch.setattr(ls, "REPOSITORY", repositorio)
    monkeypatch.setattr(
        ls, "SETTINGS", replace(ls.SETTINGS, paths=replace(ls.SETTINGS.paths, output_dir=tmp_path / "salida"))
    )
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), ls.LauncherHandler)
    puerto = servidor.server_address[1]
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{puerto}"
    finally:
        servidor.shutdown()
        servidor.server_close()


def _entrar(panel: str) -> str:
    peticion = urllib.request.Request(
        f"{panel}/api/operador/login",
        data=json.dumps({"usuario": "jefe", "password": "clave"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(peticion) as respuesta:
        return respuesta.headers.get("Set-Cookie", "").split(";")[0]


def _post(panel: str, ruta: str, datos: dict, cookie: str) -> dict:
    peticion = urllib.request.Request(
        f"{panel}{ruta}",
        data=json.dumps(datos).encode(),
        headers={"Content-Type": "application/json", "Cookie": cookie},
    )
    with urllib.request.urlopen(peticion) as respuesta:
        return json.loads(respuesta.read())


# ------------------------------- Servidor ---------------------------------


@pytest.mark.parametrize("ruta", sorted(RUTAS_Y_PESTANAS))
def test_las_rutas_viejas_abren_el_modulo_nuevo(panel, ruta: str) -> None:
    with urllib.request.urlopen(f"{panel}{ruta}") as respuesta:
        html = respuesta.read().decode("utf-8")
    assert "nomina-contabilidad.js" in html
    assert "avisos.js" in html


def test_reabrir_un_mes_liquidado_devuelve_el_auxilio_mensual(panel) -> None:
    cookie = _entrar(panel)
    _post(panel, "/api/nomina/liquidar", {
        "mes": "2026-11", "empleado": "CARLOS", "salario_base": "1423500",
        "dias_trabajados": "15", "auxilio_transporte": "200000",
        "bonificaciones": "0", "otros_descuentos": "0", "descuento_prestamos": "0",
    }, cookie)

    respuesta = _post(panel, "/api/nomina", {"mes": "2026-11"}, cookie)
    carlos = next(e for e in respuesta["empleados"] if e["nombre"] == "CARLOS")

    assert carlos["liquidado"] is True
    assert carlos["auxilio_transporte"] == 200_000  # el mensual, no los 100.000 guardados
    assert carlos["detalle"]["auxilio_transporte"] == 100_000
    assert carlos["detalle"]["total_pagar"] == carlos["total_pagar"]
    assert carlos["fecha_ingreso"] == "2024-06-10"
    assert set(respuesta["oficina"]) == {"nombre", "admin_name", "direccion", "telefono"}


def test_el_mes_sin_liquidar_no_trae_detalle(panel) -> None:
    respuesta = _post(panel, "/api/nomina", {"mes": "2026-10"}, _entrar(panel))
    carlos = next(e for e in respuesta["empleados"] if e["nombre"] == "CARLOS")
    assert carlos["liquidado"] is False
    assert carlos["detalle"] is None


def test_el_libro_de_caja_se_exporta_desde_el_panel(panel) -> None:
    cookie = _entrar(panel)
    _post(panel, "/api/movimientos/crear", {
        "tipo": "INGRESO", "fecha": "2026-11-05", "categoria": "COMISION ENVIA", "valor": "950000",
    }, cookie)

    respuesta = _post(panel, "/api/movimientos/informe", {"mes": "2026-11"}, cookie)

    assert respuesta["ok"] is True
    assert respuesta["descargas"] == ["libro de caja noviembre 2026.xlsx"]
    assert (ls.SETTINGS.paths.output_dir / "libro de caja noviembre 2026.xlsx").is_file()


def test_el_libro_de_caja_pide_el_mes(panel) -> None:
    respuesta = _post(panel, "/api/movimientos/informe", {}, _entrar(panel))
    assert respuesta["ok"] is False


# ------------------------------- Navegador --------------------------------

sin_navegador = pytest.mark.skipif(not CHROMIUM.is_file(), reason="no hay Chromium instalado")


@pytest.fixture
def navegador():
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="Playwright no esta instalado"
    ).sync_playwright
    with sync_playwright() as playwright:
        instancia = playwright.chromium.launch(executable_path=str(CHROMIUM))
        try:
            yield instancia
        finally:
            instancia.close()


def _abrir(navegador, panel: str, ancho: int = 1366, movil: bool = False):
    contexto = navegador.new_context(
        viewport={"width": ancho, "height": 900}, is_mobile=movil, has_touch=movil
    )
    pagina = contexto.new_page()
    pagina.goto(f"{panel}/panel")
    pagina.fill("#login-usuario", "jefe")
    pagina.fill("#login-password", "clave")
    pagina.click("#btn-login")
    pagina.wait_for_selector("#pantalla-principal:not(.oculto)")
    return pagina


def _esperar(pagina) -> None:
    pagina.wait_for_selector("#nc-contenido .nc-cargando", state="detached", timeout=10_000)


@sin_navegador
def test_cada_ruta_vieja_abre_su_pestana(navegador, panel) -> None:
    pagina = _abrir(navegador, panel)
    errores: list[str] = []
    pagina.on("pageerror", lambda error: errores.append(str(error)))
    for ruta, pestana in RUTAS_Y_PESTANAS.items():
        pagina.goto(f"{panel}{ruta}")
        _esperar(pagina)
        assert pagina.locator(f"#nc-tab-{pestana}.activa").count() == 1, ruta
    assert errores == []


@sin_navegador
def test_actualizar_un_mes_parcial_no_cambia_el_neto(navegador, panel) -> None:
    """La regresion de fondo: antes cada "Actualizar" volvia a partir el auxilio."""
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#nomina")
    _esperar(pagina)
    fila = pagina.locator("tr", has=pagina.locator("text=CARLOS PEREZ"))
    fila.locator("[data-campo=dias]").fill("15")
    neto = fila.locator("[data-salida=neto]").inner_text()

    for _ in range(2):
        fila.locator("[data-accion=liquidar]").click()
        pagina.wait_for_selector("tr:has-text('CARLOS PEREZ') .nc-insignia-ok", timeout=10_000)
        fila = pagina.locator("tr", has=pagina.locator("text=CARLOS PEREZ"))
        assert fila.locator("[data-campo=auxilio]").input_value() == "200.000"
        assert fila.locator("[data-salida=neto]").inner_text() == neto


@sin_navegador
def test_sin_sesion_de_administrador_no_muestra_datos(navegador, panel) -> None:
    contexto = navegador.new_context()
    pagina = contexto.new_page()
    pagina.goto(f"{panel}/nomina-contabilidad")
    pagina.wait_for_selector(".nc-sesion")
    assert pagina.locator(".nc-tabla").count() == 0


@sin_navegador
def test_en_el_celular_ninguna_pestana_se_sale_de_la_pantalla(navegador, panel) -> None:
    pagina = _abrir(navegador, panel, ancho=390, movil=True)
    for pestana in ("empleados", "nomina", "prestamos", "semanal", "laborales", "contabilidad"):
        pagina.goto(f"{panel}/nomina-contabilidad#{pestana}")
        _esperar(pagina)
        ancho = pagina.evaluate("document.documentElement.scrollWidth")
        assert ancho <= 390, (pestana, ancho)


@sin_navegador
def test_liquidar_todos_no_guarda_ceros_si_se_cambia_de_pestana(navegador, panel) -> None:
    """Revision de Codex (P1): el lote se lee completo antes de enviar.

    Se retiene la primera peticion, se cambia de pestana (la tabla de nomina
    desaparece) y luego se sueltan. Antes, la segunda fila se leia del DOM ya
    vacio y quedaba guardada con salario y dias en cero.
    """
    ls.REPOSITORY.crear_operador("diana", hash_password("clave"), "DIANA")
    ls.REPOSITORY.actualizar_datos_empleado("diana", {
        "tipo_contrato": "NOMINA", "salario_base": 1_500_000, "auxilio_transporte": 200_000,
    })
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#nomina")
    _esperar(pagina)
    mes = pagina.input_value("#nc-mes")

    retenidas = []

    def retener_la_primera(ruta) -> None:
        if retenidas:
            ruta.continue_()
        else:
            retenidas.append(ruta)

    pagina.route("**/api/nomina/liquidar", retener_la_primera)
    pagina.click("[data-accion=liquidar-todos]")
    pagina.click("[data-accion=confirmar-liquidar-todos]")
    for _ in range(50):
        if retenidas:
            break
        pagina.wait_for_timeout(100)
    assert retenidas, "la primera peticion no salio"

    pagina.click("#nc-tab-empleados")
    _esperar(pagina)
    assert pagina.locator("input[data-campo=salario]").count() == 0  # la tabla ya no esta
    retenidas[0].continue_()
    pagina.wait_for_selector("text=Se liquidaron 2 de 2", timeout=10_000)

    nomina = {fila["empleado"]: fila for fila in ls.REPOSITORY.listar_nomina(mes)}
    assert nomina["CARLOS"]["salario_base"] == 1_423_500
    assert nomina["DIANA"]["salario_base"] == 1_500_000
    assert nomina["DIANA"]["dias_trabajados"] == 30


@sin_navegador
def test_los_totales_de_la_nomina_siguen_a_la_fila_editada(navegador, panel) -> None:
    """Revision de Codex (P2): el pie de la tabla se recalcula al escribir."""
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#nomina")
    _esperar(pagina)
    antes = pagina.inner_text("#nc-tot-neto")
    pagina.locator("tr", has=pagina.locator("text=CARLOS PEREZ")).locator("[data-campo=dias]").fill("10")
    assert pagina.inner_text("#nc-tot-neto") != antes
    fila = pagina.locator("tr", has=pagina.locator("text=CARLOS PEREZ"))
    assert pagina.inner_text("#nc-tot-neto") == fila.locator("[data-salida=neto]").inner_text()


@sin_navegador
def test_un_abono_de_otro_mes_no_se_frena_con_el_saldo_del_mes_visto(navegador, panel) -> None:
    """Revision de Codex (P2): 100.000 de septiembre deben 102.000 en octubre y
    104.000 en noviembre. Viendo octubre, el abono completo de noviembre es valido."""
    prestamo = ls.REPOSITORY.crear_prestamo("CARLOS", "PRESTAMO", 100_000, "2026-09-15", "EFECTIVO", 1, "")
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#prestamos")
    _esperar(pagina)
    pagina.fill("#nc-mes", "2026-10")
    pagina.wait_for_selector("text=Saldos e intereses calculados a octubre de 2026")
    _esperar(pagina)
    pagina.click(f"[data-accion=abonar][data-id='{prestamo}']")
    pagina.fill("#m-abo-fecha", "2026-11-20")
    pagina.fill("#m-abo-monto", "104000")
    pagina.click("[data-accion=guardar-abono]")
    pagina.wait_for_selector("text=Abono registrado", timeout=10_000)
    assert [a["monto"] for a in ls.REPOSITORY.listar_abonos(prestamo)] == [104_000]


@sin_navegador
def test_un_abono_del_mismo_mes_si_se_frena_si_supera_el_saldo(navegador, panel) -> None:
    prestamo = ls.REPOSITORY.crear_prestamo("CARLOS", "PRESTAMO", 100_000, "2026-09-15", "EFECTIVO", 1, "")
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#prestamos")
    _esperar(pagina)
    pagina.fill("#nc-mes", "2026-10")
    pagina.wait_for_selector("text=Saldos e intereses calculados a octubre de 2026")
    _esperar(pagina)
    pagina.click(f"[data-accion=abonar][data-id='{prestamo}']")
    pagina.fill("#m-abo-fecha", "2026-10-20")
    pagina.fill("#m-abo-monto", "104000")
    pagina.click("[data-accion=guardar-abono]")
    pagina.wait_for_selector("text=supera el saldo total", timeout=10_000)
    assert ls.REPOSITORY.listar_abonos(prestamo) == []
