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

# Ruta -> (modulo, vista). Empleados y Contratistas son modulos aparte.
RUTAS_Y_PESTANAS = {
    "/nomina-contabilidad": ("empleados", "nomina"),
    "/nomina": ("empleados", "nomina"),
    "/prestamos": ("prestamos", ""),
    "/liquidaciones": ("contratistas", "semanal"),
    "/ingresos-egresos": ("contabilidad", ""),
}

VISTAS = (
    "empleados/lista", "empleados/nomina", "empleados/laborales",
    "contratistas/lista", "contratistas/diaria", "contratistas/semanal",
    "prestamos", "contabilidad",
)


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
    repositorio.crear_operador("pipe", hash_password("clave"), "PIPE")
    repositorio.actualizar_datos_empleado("pipe", {
        "apellidos": "MARTINEZ", "cargo": "REPARTIDOR", "tipo_contrato": "SERVICIOS",
        "valor_encomienda": 1_500,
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
    pagina.wait_for_timeout(150)


@sin_navegador
def test_cada_ruta_vieja_abre_su_pestana(navegador, panel) -> None:
    pagina = _abrir(navegador, panel)
    errores: list[str] = []
    pagina.on("pageerror", lambda error: errores.append(str(error)))
    for ruta, (pestana, vista) in RUTAS_Y_PESTANAS.items():
        pagina.goto(f"{panel}{ruta}")
        _esperar(pagina)
        assert pagina.locator(f"#nc-tab-{pestana}.activa").count() == 1, ruta
        if vista:
            assert pagina.locator(f"#nc-vista-{pestana}-{vista}.activa").count() == 1, ruta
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
    for vista in VISTAS:
        pagina.goto(f"{panel}/nomina-contabilidad#{vista}")
        _esperar(pagina)
        ancho = pagina.evaluate("document.documentElement.scrollWidth")
        assert ancho <= 390, (vista, ancho)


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

    pagina.click("#nc-tab-contabilidad")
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


# --------------------- Empleados y contratistas por separado ---------------------


def _entregar(repositorio: GuiaRepository, operador: str, dia: str, cantidad: int) -> None:
    from test_repository import build_dataframe

    for indice in range(cantidad):
        guia = f"7{dia.replace('-', '')}{indice:03d}"
        repositorio.save_consolidated(build_dataframe(guia, "Cliente"))
        repositorio.update_guide_details(
            guia=guia, planilla="1", destinatario="Cliente", direccion="", municipio="SAN GIL",
            valor="0", operador=operador, estado="E", causal="", entrega=dia,
        )


def test_el_pago_diario_solo_acepta_contratistas(panel) -> None:
    cookie = _entrar(panel)
    respuesta = _post(panel, "/api/liquidaciones/dia/guardar", {
        "fecha": "2026-11-24", "empleado": "CARLOS", "entregas": "5", "valor_encomienda": "1500",
    }, cookie)
    assert respuesta["ok"] is False
    assert "no es contratista" in respuesta["output"]


def test_una_semana_liquidada_rechaza_el_pago_diario_en_el_servidor(panel) -> None:
    cookie = _entrar(panel)
    _post(panel, "/api/liquidaciones/semana/guardar", {
        "fecha": "2026-11-25", "empleado": "PIPE", "entregas": "20", "valor_encomienda": "1500",
    }, cookie)

    respuesta = _post(panel, "/api/liquidaciones/dia/guardar", {
        "fecha": "2026-11-26", "empleado": "PIPE", "entregas": "5", "valor_encomienda": "1500",
    }, cookie)

    assert respuesta["ok"] is False
    assert "ya esta pagado" in respuesta["output"]
    assert ls.REPOSITORY.listar_liquidaciones_diarias() == []


def test_el_pago_diario_se_guarda_y_suma_en_el_mes(panel) -> None:
    cookie = _entrar(panel)
    _entregar(ls.REPOSITORY, "PIPE", "2026-11-24", 6)

    dia = _post(panel, "/api/liquidaciones/dia", {"fecha": "2026-11-24"}, cookie)
    pipe = next(e for e in dia["empleados"] if e["nombre"] == "PIPE")
    assert [e["nombre"] for e in dia["empleados"]] == ["PIPE"]  # Carlos es de nomina
    assert (pipe["entregas"], pipe["subtotal"]) == (6, 9_000)

    guardado = _post(panel, "/api/liquidaciones/dia/guardar", {
        "fecha": "2026-11-24", "empleado": "PIPE", "entregas": "6", "valor_encomienda": "1500",
        "descuento_prestamos": "0", "otros_descuentos": "0", "forma_pago": "NEQUI",
    }, cookie)
    assert guardado["ok"] is True

    mes = _post(panel, "/api/liquidaciones/contratistas/mes", {"mes": "2026-11"}, cookie)
    assert (mes["total_pagado"], mes["entregas_pagadas"], mes["diarias"]) == (9_000, 6, 1)

    informe = _post(panel, "/api/liquidaciones/dia/informe", {"fecha": "2026-11-24"}, cookie)
    assert informe["descargas"] == ["liquidacion diaria contratistas 24 noviembre.xlsx"]


@sin_navegador
def test_cada_listado_muestra_solo_su_grupo(navegador, panel) -> None:
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/lista")
    _esperar(pagina)
    assert pagina.locator(".nc-tabla", has_text="CARLOS PEREZ").count() == 1
    assert pagina.locator(".nc-tabla", has_text="PIPE MARTINEZ").count() == 0

    pagina.click("#nc-tab-contratistas")
    pagina.click("#nc-vista-contratistas-lista")
    _esperar(pagina)
    assert pagina.locator(".nc-tabla", has_text="PIPE MARTINEZ").count() == 1
    assert pagina.locator(".nc-tabla", has_text="CARLOS PEREZ").count() == 0


@sin_navegador
def test_liquidar_el_dia_desde_la_pantalla(navegador, panel) -> None:
    _entregar(ls.REPOSITORY, "PIPE", "2026-11-24", 4)
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#contratistas/diaria")
    _esperar(pagina)
    pagina.fill("#nc-pago-fecha", "2026-11-24")
    pagina.wait_for_selector("text=Martes 24 de noviembre de 2026")
    _esperar(pagina)
    fila = pagina.locator("tr", has=pagina.locator("text=PIPE MARTINEZ"))
    assert fila.locator("[data-campo=entregas]").input_value() == "4"

    fila.locator("[data-accion=liquidar-pago]").click()
    pagina.wait_for_selector("tr:has-text('PIPE MARTINEZ') .nc-insignia-ok", timeout=10_000)

    [registro] = ls.REPOSITORY.listar_liquidaciones_diarias()
    assert (registro["fecha"], registro["empleado"], registro["total_pagar"]) == ("2026-11-24", "PIPE", 6_000)


@sin_navegador
def test_el_dia_de_una_semana_pagada_queda_bloqueado(navegador, panel) -> None:
    from gestor_guias.liquidaciones import calcular_liquidacion_semanal

    ls.REPOSITORY.guardar_liquidacion_semanal("2026-11-23", "PIPE", calcular_liquidacion_semanal(10, 1_500))
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#contratistas/diaria")
    _esperar(pagina)
    pagina.fill("#nc-pago-fecha", "2026-11-25")
    pagina.wait_for_selector("text=Miércoles 25 de noviembre de 2026")
    _esperar(pagina)
    fila = pagina.locator("tr", has=pagina.locator("text=PIPE MARTINEZ"))
    assert fila.locator("[data-campo=entregas]").is_disabled()
    assert fila.locator("[data-accion=liquidar-pago]").count() == 0
    assert pagina.locator("[data-accion=liquidar-pago-todos]").is_disabled()


@sin_navegador
def test_la_liquidacion_laboral_solo_ofrece_empleados(navegador, panel) -> None:
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/laborales")
    _esperar(pagina)
    pagina.click("[data-accion=nueva-liquidacion]")
    opciones = pagina.locator("#m-liq-empleado option").all_inner_texts()
    assert any("CARLOS" in texto for texto in opciones)
    assert not any("PIPE" in texto for texto in opciones)


@sin_navegador
def test_los_datos_laborales_quedan_limpios_al_guardar(navegador, panel) -> None:
    """Pedido del usuario: despues de guardar, el formulario de Modulo Usuarios
    se limpia para el siguiente empleado."""
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/usuarios")
    pagina.wait_for_selector("#emp-usuario option[value=carlos]", state="attached")
    assert pagina.input_value("#emp-usuario") == ""  # arranca sin nadie elegido

    pagina.select_option("#emp-usuario", "carlos")
    assert pagina.input_value("#emp-nombre") == "CARLOS"
    pagina.fill("#emp-cargo", "COORDINADOR")
    pagina.click("#btn-guardar-empleado")
    pagina.wait_for_function("document.getElementById('emp-nombre').value === ''", timeout=10_000)

    assert pagina.input_value("#emp-usuario") == ""
    assert pagina.input_value("#emp-cargo") == ""
    assert pagina.input_value("#emp-salario") == ""
    carlos = next(e for e in ls.REPOSITORY.listar_empleados_nomina() if e["usuario"] == "carlos")
    assert carlos["cargo"] == "COORDINADOR"
    assert carlos["salario_base"] == 1_423_500  # lo que no se toco, no cambio


@sin_navegador
def test_guardar_sin_elegir_a_nadie_no_envia_nada(navegador, panel) -> None:
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/usuarios")
    pagina.wait_for_selector("#emp-usuario option[value=carlos]", state="attached")
    pagina.click("#btn-guardar-empleado")
    pagina.wait_for_selector("text=Elija primero a quién quiere editar")
