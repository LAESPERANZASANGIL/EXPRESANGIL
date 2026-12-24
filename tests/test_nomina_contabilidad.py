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
import urllib.error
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
    "/ingresos-egresos": ("contabilidad", "caja"),
}

VISTAS = (
    "empleados/lista", "empleados/nomina", "empleados/laborales",
    "contratistas/lista", "contratistas/diaria", "contratistas/semanal", "contratistas/historial",
    "prestamos", "contabilidad/caja", "contabilidad/ingresos", "contabilidad/egresos",
    "contabilidad/balances",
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
    monkeypatch.setattr(ls, "UPLOADS_DIR", tmp_path / "subidos")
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


# ------------------- Alta y desactivacion de personas ----------------------


def _login(panel: str, usuario: str, clave: str) -> int:
    peticion = urllib.request.Request(
        f"{panel}/api/operador/login",
        data=json.dumps({"usuario": usuario, "password": clave}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(peticion) as respuesta:
            return respuesta.status
    except urllib.error.HTTPError as error:
        return error.code


def test_crear_un_contratista_desde_el_modulo(panel) -> None:
    cookie = _entrar(panel)
    respuesta = _post(panel, "/api/empleados/crear", {
        "usuario": "Luis", "password": "1234", "nombre": "luis", "apellidos": "ROJAS",
        "tipo_contrato": "SERVICIOS", "valor_encomienda": "1800", "fecha_ingreso": "2026-12-01",
    }, cookie)
    assert respuesta["ok"] is True

    luis = ls.REPOSITORY.obtener_operador("luis")
    assert (luis["nombre"], luis["rol"], luis["tipo_contrato"], luis["valor_encomienda"]) == (
        "LUIS", "operador", "SERVICIOS", 1_800)
    assert _login(panel, "luis", "1234") == 200


@pytest.mark.parametrize("datos, mensaje", [
    ({"usuario": "carlos", "password": "1234", "nombre": "OTRO"}, "Ya existe el usuario"),
    ({"usuario": "carlos2", "password": "1234", "nombre": "carlos"}, "Ya hay una persona"),
    ({"usuario": "con espacio", "password": "1234", "nombre": "NUEVO"}, "sin espacios"),
    ({"usuario": "nuevo", "password": "12", "nombre": "NUEVO"}, "al menos 4"),
    ({"usuario": "nuevo", "password": "1234", "nombre": "NUEVO", "salario_base": "1423500.00"}, "enteros"),
])
def test_el_alta_rechaza_lo_que_mezclaria_historiales(panel, datos, mensaje) -> None:
    respuesta = _post(panel, "/api/empleados/crear", datos, _entrar(panel))
    assert respuesta["ok"] is False
    assert mensaje in respuesta["output"]
    # Un alta rechazada no deja una cuenta a medias que impida reintentar.
    assert ls.REPOSITORY.obtener_operador("nuevo") is None


def test_un_desactivado_no_entra_ni_se_ofrece_para_liquidar(panel) -> None:
    cookie = _entrar(panel)
    for usuario in ("carlos", "pipe"):
        assert _post(panel, "/api/empleados/estado", {"usuario": usuario, "activo": "0"}, cookie)["ok"] is True

    assert _login(panel, "carlos", "clave") == 403
    nombres = [e["nombre"] for e in _post(panel, "/api/nomina", {"mes": "2026-11"}, cookie)["empleados"]]
    assert "CARLOS" not in nombres
    dia = _post(panel, "/api/liquidaciones/dia", {"fecha": "2026-11-24"}, cookie)
    assert "PIPE" not in [e["nombre"] for e in dia["empleados"]]
    # Sigue en el listado, marcado como desactivado, con su historial intacto.
    carlos = next(e for e in _post(panel, "/api/empleados", {}, cookie)["empleados"] if e["usuario"] == "carlos")
    assert carlos["activo"] == 0

    assert _post(panel, "/api/empleados/estado", {"usuario": "carlos", "activo": "1"}, cookie)["ok"] is True
    assert _login(panel, "carlos", "clave") == 200


def test_un_desactivado_ya_liquidado_sigue_en_su_mes(panel) -> None:
    cookie = _entrar(panel)
    _post(panel, "/api/nomina/liquidar", {
        "mes": "2026-11", "empleado": "CARLOS", "salario_base": "1423500", "dias_trabajados": "30",
        "auxilio_transporte": "200000", "bonificaciones": "0", "otros_descuentos": "0", "descuento_prestamos": "0",
    }, cookie)
    _post(panel, "/api/empleados/estado", {"usuario": "carlos", "activo": "0"}, cookie)
    nombres = [e["nombre"] for e in _post(panel, "/api/nomina", {"mes": "2026-11"}, cookie)["empleados"]]
    assert "CARLOS" in nombres


def test_no_se_puede_desactivar_a_si_mismo(panel) -> None:
    respuesta = _post(panel, "/api/empleados/estado", {"usuario": "jefe", "activo": "0"}, _entrar(panel))
    assert respuesta["ok"] is False


@sin_navegador
def test_agregar_y_desactivar_desde_el_listado(navegador, panel) -> None:
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#contratistas/lista")
    _esperar(pagina)
    pagina.click("[data-accion=nuevo-empleado]")
    pagina.fill("#m-usuario", "mario")
    pagina.fill("#m-clave", "1234")
    pagina.fill("#m-nombre", "MARIO")
    pagina.fill("#m-encomienda", "2000")
    pagina.click("[data-accion=crear-empleado]")
    pagina.wait_for_selector(".nc-tabla tr:has-text('MARIO')", timeout=10_000)
    assert ls.REPOSITORY.obtener_operador("mario")["tipo_contrato"] == "SERVICIOS"

    pagina.locator("tr", has_text="MARIO").locator("[data-accion=estado-empleado]").click()
    pagina.click("[data-accion=confirmar-desactivar-empleado]")
    pagina.wait_for_selector(".nc-tabla tr:has-text('MARIO')", state="detached", timeout=10_000)
    assert ls.REPOSITORY.obtener_operador("mario")["activo"] == 0

    pagina.select_option("#nc-per-estado", "desactivados")
    pagina.wait_for_selector("tr.nc-fila-inactiva:has-text('MARIO')", timeout=10_000)


def test_un_contratista_de_solo_registro_nunca_se_paga(panel) -> None:
    """OFICINA lleva el registro de las entregas del puesto, pero no cobra por ellas."""
    cookie = _entrar(panel)
    assert _post(panel, "/api/empleados/crear", {
        "usuario": "oficina", "password": "1234", "nombre": "OFICINA",
        "tipo_contrato": "SERVICIOS", "valor_encomienda": "0", "pagable": "0",
    }, cookie)["ok"] is True
    _entregar(ls.REPOSITORY, "OFICINA", "2026-11-24", 3)

    dia = _post(panel, "/api/liquidaciones/dia", {"fecha": "2026-11-24"}, cookie)
    assert "OFICINA" not in [e["nombre"] for e in dia["empleados"]]
    semana = _post(panel, "/api/liquidaciones/semana", {"fecha": "2026-11-24"}, cookie)
    assert "OFICINA" not in [e["nombre"] for e in semana["empleados"]]
    for ruta in ("/api/liquidaciones/dia/guardar", "/api/liquidaciones/semana/guardar"):
        respuesta = _post(panel, ruta, {"fecha": "2026-11-24", "empleado": "OFICINA", "entregas": "3",
                                        "valor_encomienda": "1500"}, cookie)
        assert respuesta["ok"] is False and "solo de registro" in respuesta["output"]
    # Sus entregas siguen contando para la estadistica.
    assert ls.REPOSITORY.contar_entregas_periodo("2026-11-24", "2026-11-24")["OFICINA"] == 3


def test_guardar_sin_la_marca_no_la_borra(panel) -> None:
    """El Modulo Usuarios guarda los datos laborales sin `pagable`: no debe volver pagable a OFICINA."""
    ls.REPOSITORY.actualizar_datos_empleado("pipe", {"tipo_contrato": "SERVICIOS", "pagable": "0"})
    ls.REPOSITORY.actualizar_datos_empleado("pipe", {"tipo_contrato": "SERVICIOS", "valor_encomienda": 1_500})
    assert ls.REPOSITORY.obtener_operador("pipe")["pagable"] == 0


def test_el_historial_de_pagos_cuadra_con_el_libro_de_caja(panel) -> None:
    """Cada pago queda en el historial y su suma es el egreso PAGO A CONTRATISTAS."""
    from gestor_guias.liquidaciones import calcular_liquidacion_semanal

    cookie = _entrar(panel)
    _entregar(ls.REPOSITORY, "PIPE", "2026-11-24", 4)
    assert _post(panel, "/api/liquidaciones/dia/guardar", {
        "fecha": "2026-11-24", "empleado": "PIPE", "entregas": "4", "valor_encomienda": "1500",
        "descuento_prestamos": "0", "otros_descuentos": "0", "forma_pago": "NEQUI",
    }, cookie)["ok"] is True
    ls.REPOSITORY.guardar_liquidacion_semanal("2026-11-16", "PIPE", calcular_liquidacion_semanal(10, 1_500))

    historial = _post(panel, "/api/liquidaciones/contratistas/mes", {"mes": "2026-11"}, cookie)
    assert [(p["tipo"], p["periodo"], p["total_pagar"]) for p in historial["pagos"]] == [
        ("DIA", "2026-11-24", 6_000), ("SEMANA", "2026-11-16", 15_000)]
    assert historial["pagos"][0]["forma_pago"] == "NEQUI"
    assert historial["pagos"][0]["registrada_en"]

    caja = ls.REPOSITORY.egresos_automaticos_mes(2026, 11)
    contratistas = sum(m["valor"] for m in caja if m["categoria"] == "PAGO A CONTRATISTAS")
    assert contratistas == sum(p["total_pagar"] for p in historial["pagos"]) == 21_000


def test_la_nomina_liquidada_entra_al_libro_de_caja(panel) -> None:
    cookie = _entrar(panel)
    _post(panel, "/api/nomina/liquidar", {
        "mes": "2026-11", "empleado": "CARLOS", "salario_base": "1423500", "dias_trabajados": "30",
        "auxilio_transporte": "200000", "bonificaciones": "0", "otros_descuentos": "0", "descuento_prestamos": "0",
    }, cookie)
    [registro] = ls.REPOSITORY.listar_nomina("2026-11")
    caja = ls.REPOSITORY.resumen_ingresos_egresos(2026, 11)
    nomina = [m for m in caja["movimientos"] if m["categoria"] == "NOMINA"]
    assert [m["valor"] for m in nomina] == [registro["total_pagar"]]


# ------------------------- Importar fichas ---------------------------------


def _subir_fichas(tmp_path: Path) -> Path:
    from test_fichas_empleados import escribir_fichas

    destino = ls.UPLOADS_DIR
    destino.mkdir(parents=True, exist_ok=True)
    return escribir_fichas(destino / "fichas.xlsx")


def test_importar_fichas_solo_lee_archivos_subidos(panel, tmp_path) -> None:
    cookie = _entrar(panel)
    afuera = tmp_path / "afuera.xlsx"
    afuera.write_bytes(b"x")
    respuesta = _post(panel, "/api/empleados/importar/vista-previa", {"ruta": str(afuera)}, cookie)
    assert not respuesta["ok"] and "Suba primero" in respuesta["output"]


def test_importar_fichas_por_el_servidor(panel, tmp_path) -> None:
    cookie = _entrar(panel)
    previa = _post(panel, "/api/empleados/importar/vista-previa", {"ruta": str(_subir_fichas(tmp_path))}, cookie)
    assert previa["ok"] and len(previa["filas"]) == 9
    elegidas = [{"ficha": f["ficha"], "usuario": f["usuario"]} for f in previa["filas"]]
    resultado = _post(panel, "/api/empleados/importar/aplicar", {"filas": elegidas}, cookie)
    assert resultado["ok"] and len(resultado["creados"]) == 9
    nombres = {e["nombre"] for e in ls.REPOSITORY.listar_empleados_nomina("NOMINA")}
    assert {"JOHAN ALEXANDER ORTIZ FERREIRA", "DENNY JESÚS MENDOZA PÉREZ"} <= nombres
    # Volver a aplicar lo mismo como nuevos se rechaza entero: ya existen.
    otra = _post(panel, "/api/empleados/importar/aplicar", {"filas": elegidas}, cookie)
    assert not otra["ok"] and "Ya hay una persona" in otra["output"]


def test_importar_fichas_desde_el_listado(navegador, panel, tmp_path) -> None:
    from test_fichas_empleados import escribir_fichas

    ls.REPOSITORY.crear_operador("johan", hash_password("clave"), "JOHAN")
    archivo = escribir_fichas(tmp_path / "fichas noviembre.xlsx")
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/lista")
    _esperar(pagina)
    pagina.click("[data-accion=importar-fichas]")
    pagina.set_input_files("#m-fichas-archivo", str(archivo))
    pagina.click("[data-accion=confirmar-leer-fichas]")
    pagina.wait_for_selector(".nc-ficha-check", timeout=10_000)
    assert pagina.locator(".nc-ficha-check").count() == 9
    fila_johan = pagina.locator("tr", has_text="JOHAN ALEXANDER ORTIZ FERREIRA")
    assert fila_johan.locator("select").input_value() == "johan"
    # Solo Johan: se desmarcan los demas.
    for casilla in pagina.locator(".nc-ficha-check").all():
        if casilla.get_attribute("data-indice") != "2":
            casilla.uncheck()
    pagina.click("[data-accion=confirmar-aplicar-fichas]")
    pagina.wait_for_selector(".nc-tabla tr:has-text('ALEXANDER ORTIZ FERREIRA')", timeout=10_000)
    johan = ls.REPOSITORY.obtener_operador("johan")
    assert johan["nombre"] == "JOHAN" and johan["cedula"] == "1100961501"
    assert len(ls.REPOSITORY.listar_empleados_nomina()) == 4


# ---------------------- Liquidacion laboral por lote -----------------------


def test_liquidar_varios_con_la_misma_condicion(navegador, panel) -> None:
    from datetime import date

    anio = date.today().year
    ls.REPOSITORY.crear_operador("ana", hash_password("clave"), "ANA")
    ls.REPOSITORY.actualizar_datos_empleado("ana", {
        "tipo_contrato": "NOMINA", "salario_base": 1_750_905, "auxilio_transporte": 249_095,
        "fecha_ingreso": f"{anio}-07-01",
    })
    pagina = _abrir(navegador, panel)
    pagina.on("dialog", lambda dialogo: dialogo.accept())
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/laborales")
    _esperar(pagina)
    pagina.click("[data-accion=liquidacion-lote]")
    pagina.wait_for_selector(".nc-lote-check")
    # JEFE no tiene salario: aparece, pero sin casilla y con el motivo.
    assert pagina.locator(".nc-lote-check").count() == 2
    assert "Sin salario" in pagina.locator("#m-lote-lista tr", has_text="JEFE").inner_text()
    assert pagina.locator(".nc-lote-check:checked").count() == 2

    # Solo Ana: se desmarca a Carlos.
    pagina.locator(".nc-lote-check[value=CARLOS]").uncheck()
    pagina.click("[data-accion=calcular-lote]")
    pagina.wait_for_selector("#m-lote-total")
    assert pagina.locator("#m-lote-guardar").inner_text() == "Guardar 1 liquidación(es)"
    pagina.click("[data-accion=guardar-lote]")
    pagina.wait_for_selector(".nc-tabla tr:has-text('ANA')", timeout=10_000)

    guardadas = ls.REPOSITORY.listar_liquidaciones_laborales("")
    assert [(l["empleado"], l["tipo_liquidacion"], l["fecha_ingreso"], l["fecha_retiro"]) for l in guardadas] == [
        ("ANA", "ANUAL", f"{anio}-07-01", f"{anio}-12-31"),
    ]

    # Al volver, Ana ya no cumple (ya tiene su corte) y Carlos si.
    pagina.click("[data-accion=liquidacion-lote]")
    pagina.wait_for_selector(".nc-lote-check")
    assert "Ya tiene un corte anual" in pagina.locator("#m-lote-lista tr", has_text="ANA").inner_text()
    assert pagina.locator(".nc-lote-check").count() == 1


def test_consignar_a_unos_y_reversar_varias(navegador, panel, monkeypatch, tmp_path) -> None:
    from datetime import date

    monkeypatch.setattr(ls, "AUDITORIA_FILE", tmp_path / "auditoria.log")
    anio = date.today().year
    ls.REPOSITORY.crear_operador("ana", hash_password("clave"), "ANA")
    ls.REPOSITORY.actualizar_datos_empleado("ana", {
        "tipo_contrato": "NOMINA", "salario_base": 1_200_000, "fecha_ingreso": f"{anio}-01-01",
        "fondo_cesantias": "porvenir",
    })
    pagina = _abrir(navegador, panel)
    pagina.on("dialog", lambda dialogo: dialogo.accept())
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/laborales")
    _esperar(pagina)
    pagina.click("[data-accion=liquidacion-lote]")
    pagina.wait_for_selector(".nc-lote-fondo")
    # Todos arrancan al fondo; a Carlos se le quita y la eleccion se conserva al cambiar el corte.
    assert pagina.locator(".nc-lote-fondo:checked").count() == 2
    pagina.locator(".nc-lote-fondo[value=CARLOS]").uncheck()
    assert not pagina.locator("#m-lote-fondo-todos").is_checked()
    pagina.fill("#m-lote-hasta", f"{anio}-12-30")
    assert not pagina.locator(".nc-lote-fondo[value=CARLOS]").is_checked()
    assert pagina.locator(".nc-lote-fondo[value=ANA]").is_checked()
    # Las vacaciones se disfrutan; solo Carlos pidio que le pagaran la mitad.
    assert pagina.input_value(".nc-lote-vacaciones[data-empleado=ANA]") == "DISFRUTA"
    pagina.select_option(".nc-lote-vacaciones[data-empleado=CARLOS]", "MITAD")
    pagina.fill("#m-lote-hasta", f"{anio}-12-31")
    assert pagina.input_value(".nc-lote-vacaciones[data-empleado=CARLOS]") == "MITAD"
    pagina.click("[data-accion=calcular-lote]")
    pagina.wait_for_selector("#m-lote-total-fondo")
    pagina.click("[data-accion=guardar-lote]")
    pagina.wait_for_selector(".nc-liq-check", timeout=10_000)

    guardadas = {l["empleado"]: l for l in ls.REPOSITORY.listar_liquidaciones_laborales("")}
    assert guardadas["ANA"]["cesantias_consignadas"] == guardadas["ANA"]["cesantias"] > 0
    assert guardadas["ANA"]["fondo_cesantias"] == "PORVENIR"
    assert guardadas["ANA"]["vacaciones"] == 0 and guardadas["ANA"]["prima"] > 0
    assert guardadas["CARLOS"]["vacaciones"] == round(1_423_500 * 180 / 720)
    assert guardadas["CARLOS"]["cesantias_consignadas"] == 0
    assert guardadas["CARLOS"]["cesantias_pagadas"] == guardadas["CARLOS"]["cesantias"]

    assert pagina.locator("#nc-liq-reversar").is_disabled()
    pagina.check("#nc-liq-todas")
    pagina.click("#nc-liq-reversar")
    pagina.click("[data-accion=confirmar-reversar-liquidaciones]")
    pagina.wait_for_selector("text=Aún no hay liquidaciones registradas", timeout=10_000)
    assert ls.REPOSITORY.listar_liquidaciones_laborales("") == []
    assert (tmp_path / "auditoria.log").read_text(encoding="utf-8").count("reversar-liquidacion-laboral") == 2

    # Reversadas, las dos personas vuelven a cumplir la condicion.
    pagina.click("[data-accion=liquidacion-lote]")
    pagina.wait_for_selector(".nc-lote-check")
    assert pagina.locator(".nc-lote-check").count() == 2


@sin_navegador
def test_imprimir_liquidaciones_en_un_solo_documento(navegador, panel) -> None:
    from datetime import date

    anio = date.today().year
    ls.REPOSITORY.crear_operador("ana", hash_password("clave"), "ANA")
    ls.REPOSITORY.actualizar_datos_empleado("ana", {
        "tipo_contrato": "NOMINA", "salario_base": 1_200_000,
        "fecha_ingreso": f"{anio}-01-01",
    })
    pagina = _abrir(navegador, panel)
    pagina.on("dialog", lambda dialogo: dialogo.accept())
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/laborales")
    _esperar(pagina)
    boton = pagina.locator("[data-accion=imprimir-liquidaciones]")
    assert boton.is_disabled()
    pagina.click("[data-accion=liquidacion-lote]")
    pagina.wait_for_selector(".nc-lote-check")
    pagina.click("[data-accion=calcular-lote]")
    pagina.wait_for_selector("#m-lote-total")
    pagina.click("[data-accion=guardar-lote]")
    pagina.wait_for_selector(".nc-liq-check", timeout=10_000)
    previo = ls.REPOSITORY.listar_liquidaciones_laborales("")

    assert "Imprimir todas (2)" in boton.inner_text()
    pagina.context.add_init_script("window.print = () => {};")
    with pagina.expect_popup() as resultado:
        boton.click()
    ventana = resultado.value
    ventana.wait_for_selector(".liquidacion-documento")
    assert ventana.locator(".liquidacion-documento").count() == 2
    assert ventana.locator(".doc-cabecera").count() == 2
    assert ventana.locator(".firma").count() == 4
    assert "ANA" in ventana.locator(".hoja").inner_text()
    assert "CARLOS" in ventana.locator(".hoja").inner_text()
    ventana.emulate_media(media="print")
    pdf = ventana.pdf(prefer_css_page_size=True)
    import re
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 2
    assert ventana.locator(".liquidacion-documento").nth(1).evaluate(
        "(el) => getComputedStyle(el).breakBefore"
    ) == "page"
    ventana.close()

    pagina.select_option("#nc-lab-empleado", "ANA")
    assert "Imprimir visibles (1)" in boton.inner_text()
    with pagina.expect_popup() as filtrado:
        boton.click()
    ventana = filtrado.value
    ventana.wait_for_selector(".liquidacion-documento")
    assert ventana.locator(".liquidacion-documento").count() == 1
    assert "ANA" in ventana.locator(".hoja").inner_text()
    assert "CARLOS" not in ventana.locator(".hoja").inner_text()
    ventana.close()

    with pagina.expect_popup() as individual:
        pagina.click("[data-accion=imprimir-liquidacion]")
    ventana = individual.value
    ventana.wait_for_selector(".liquidacion-documento")
    assert ventana.locator(".liquidacion-documento").count() == 1
    assert "ANA" in ventana.locator(".hoja").inner_text()
    ventana.close()
    assert ls.REPOSITORY.listar_liquidaciones_laborales("") == previo


@sin_navegador
def test_liquidar_uno_paga_vacaciones_solo_al_retiro(navegador, panel) -> None:
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/laborales")
    _esperar(pagina)
    pagina.click("[data-accion=nueva-liquidacion]")
    pagina.select_option("#m-liq-empleado", "CARLOS")
    pagina.select_option("#m-liq-clase", "ANUAL")
    assert pagina.input_value("#m-liq-pago-vacaciones") == "DISFRUTA"
    pagina.click("[data-accion=calcular-liquidacion]")
    pagina.wait_for_selector("#m-liq-calculo tr:has-text('las disfruta, no se pagan')")
    pagina.select_option("#m-liq-clase", "RETIRO_VOLUNTARIO")
    assert not pagina.locator("#m-liq-pago-vacaciones").is_visible()
    pagina.click("[data-accion=calcular-liquidacion]")
    pagina.wait_for_selector("#m-liq-calculo table")
    fila = pagina.locator("#m-liq-calculo tr", has_text="Vacaciones").inner_text()
    assert "disfruta" not in fila and "$ 0" not in fila


def test_reversar_rechaza_lo_que_no_existe(panel) -> None:
    cookie = _entrar(panel)
    for ids in ([], [999], "1", [None], ["x"]):
        assert _post(panel, "/api/liquidaciones/laboral/reversar", {"ids": ids}, cookie)["ok"] is False


# ----------------------- Registro de ingresos y egresos --------------------


def test_editar_un_movimiento_digitado(panel) -> None:
    cookie = _entrar(panel)
    creado = _post(panel, "/api/movimientos/crear", {
        "tipo": "EGRESO", "fecha": "2026-11-05", "categoria": "arriendo", "valor": "800000", "forma_pago": "EFECTIVO",
    }, cookie)
    assert creado["ok"]
    movimiento = ls.REPOSITORY.listar_movimientos(2026, 11)[0]
    editado = _post(panel, "/api/movimientos/editar", {
        "id": movimiento["id"], "tipo": "EGRESO", "fecha": "2026-11-06", "categoria": "arriendo local",
        "descripcion": "Noviembre", "valor": "850000", "forma_pago": "TRANSFERENCIA",
    }, cookie)
    assert editado["ok"], editado
    despues = ls.REPOSITORY.obtener_movimiento(movimiento["id"])
    assert (despues["fecha"], despues["categoria"], despues["valor"], despues["forma_pago"]) == (
        "2026-11-06", "ARRIENDO LOCAL", 850_000, "TRANSFERENCIA")
    assert despues["registrado_por"] == "jefe"
    assert not _post(panel, "/api/movimientos/editar", {"id": movimiento["id"], "tipo": "EGRESO",
                                                        "fecha": "2026-11-06", "valor": "0"}, cookie)["ok"]
    assert not _post(panel, "/api/movimientos/editar", {"id": 999, "tipo": "EGRESO",
                                                        "fecha": "2026-11-06", "valor": "5"}, cookie)["ok"]


def test_el_registro_de_egresos_filtra_y_edita(navegador, panel) -> None:
    from datetime import date

    mes = date.today().isoformat()[:7]
    for categoria, valor in (("ARRIENDO", 800_000), ("PAPELERIA", 40_000), ("PAPELERIA", 25_000)):
        ls.REPOSITORY.crear_movimiento({"tipo": "EGRESO", "fecha": f"{mes}-02", "categoria": categoria,
                                        "valor": valor, "forma_pago": "EFECTIVO", "registrado_por": "jefe"})
    ls.REPOSITORY.crear_movimiento({"tipo": "INGRESO", "fecha": f"{mes}-03", "categoria": "COMISION ENVIA",
                                    "valor": 2_000_000, "forma_pago": "TRANSFERENCIA"})
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#contabilidad/egresos")
    _esperar(pagina)
    pagina.wait_for_selector("#nc-registro-total")
    assert pagina.locator("#nc-registro-mes").inner_text() == "$ 865.000"
    assert "COMISION" not in pagina.locator(".nc-tabla").inner_text()  # solo egresos

    pagina.click("[data-accion=filtro-registro-categoria][data-categoria=PAPELERIA]")
    pagina.wait_for_function("(document.getElementById('nc-registro-total') || {textContent: ''}).textContent.includes('65.000')")
    assert pagina.locator(".nc-tabla tbody tr").count() == 2

    pagina.locator(".nc-tabla tbody tr").first.locator("[data-accion=editar-movimiento]").click()
    pagina.fill("#m-mov-valor", "30.000")
    pagina.click("[data-accion=guardar-movimiento]")
    pagina.wait_for_function("(document.getElementById('nc-registro-total') || {textContent: ''}).textContent.includes('70.000')")
    assert sorted(m["valor"] for m in ls.REPOSITORY.listar_movimientos(*map(int, mes.split("-")))
                  if m["categoria"] == "PAPELERIA") in ([30_000, 40_000], [25_000, 30_000])

    pagina.click("#nc-vista-contabilidad-ingresos")
    pagina.wait_for_selector("#nc-registro-mes")
    assert pagina.locator("#nc-registro-mes").inner_text() == "$ 2.000.000"


# ------------------------------- Balances ---------------------------------


def test_el_balance_por_el_servidor_y_en_excel(panel) -> None:
    ls.REPOSITORY.crear_movimiento({"tipo": "INGRESO", "fecha": "2026-03-05", "categoria": "COMISION ENVIA",
                                    "valor": 2_000_000})
    ls.REPOSITORY.crear_movimiento({"tipo": "INGRESO", "fecha": "2025-03-05", "categoria": "COMISION ENVIA",
                                    "valor": 1_000_000})
    cookie = _entrar(panel)

    datos = _post(panel, "/api/movimientos/balance",
                  {"desde": "2026-01", "hasta": "2026-12", "comparar": "anio_anterior"}, cookie)
    assert datos["ok"]
    assert len(datos["actual"]["meses"]) == 12
    assert datos["actual"]["totales"]["ingresos"] == 2_000_000
    assert datos["comparado"]["totales"]["ingresos"] == 1_000_000
    assert datos["variaciones"]["ingresos"] == 100.0

    malo = _post(panel, "/api/movimientos/balance", {"desde": "2026-06", "hasta": "2026-01"}, cookie)
    assert not malo["ok"]

    informe = _post(panel, "/api/movimientos/balance/informe",
                    {"desde": "2026-01", "hasta": "2026-03", "comparar": "periodo_anterior"}, cookie)
    assert informe["ok"]
    assert informe["descargas"] == ["balance 2026-01 a 2026-03 vs 2025-10 a 2025-12.xlsx"]


@sin_navegador
def test_ver_y_comparar_balances_en_la_pantalla(navegador, panel) -> None:
    from datetime import date

    anio = date.today().year
    ls.REPOSITORY.crear_movimiento({"tipo": "INGRESO", "fecha": f"{anio}-02-05", "categoria": "COMISION ENVIA",
                                    "valor": 3_000_000})
    ls.REPOSITORY.crear_movimiento({"tipo": "EGRESO", "fecha": f"{anio}-02-06", "categoria": "ARRIENDO",
                                    "valor": 800_000})
    ls.REPOSITORY.crear_movimiento({"tipo": "INGRESO", "fecha": f"{anio - 1}-02-05", "categoria": "COMISION ENVIA",
                                    "valor": 1_500_000})
    pagina = _abrir(navegador, panel)
    errores: list[str] = []
    pagina.on("pageerror", lambda error: errores.append(str(error)))
    pagina.goto(f"{panel}/nomina-contabilidad#contabilidad/balances")
    _esperar(pagina)

    filas = pagina.locator(".nc-tabla tbody tr")
    assert filas.count() == 12
    assert "2.200.000" in filas.nth(1).inner_text()  # saldo de febrero

    pagina.select_option("#nc-bal-comparar", "anio_anterior")
    pagina.wait_for_selector("text=frente a")
    texto = pagina.locator("#nc-vista").inner_text()
    assert f"año {anio - 1}" in texto
    assert "+100 %" in texto  # ingresos: 3.000.000 contra 1.500.000

    pagina.select_option("#nc-bal-modo", "rango")
    _esperar(pagina)
    pagina.fill("#nc-bal-desde", f"{anio}-02")
    pagina.fill("#nc-bal-hasta", f"{anio}-03")
    pagina.locator("#nc-bal-hasta").dispatch_event("change")
    pagina.wait_for_function("document.querySelectorAll('.nc-tarjeta .nc-tabla')[0]?.tBodies[0].rows.length === 2")

    pagina.locator("[data-accion=ver-mes-caja]").first.click()
    pagina.wait_for_selector("#nc-vista-contabilidad-caja.activa")
    assert pagina.locator("#nc-mes").input_value() == f"{anio}-02"
    assert errores == []


# --------------------------- Novedades de nomina ---------------------------


def test_dias_de_una_novedad_en_el_mes() -> None:
    from gestor_guias.nomina import dias_novedad_en_mes as dias

    assert dias("2026-11-21", "2026-11-30", "2026-11") == 10
    assert dias("2026-12-20", "2026-12-31", "2026-12") == 11  # el 31 no cuenta
    assert dias("2026-12-01", "2027-01-10", "2026-12") == 30
    assert dias("2026-02-20", "2026-03-02", "2026-02") == 11  # febrero completa a 30
    assert dias("2026-11-01", "2026-11-30", "2026-12") == 0


def test_la_incapacidad_quita_el_auxilio_y_el_permiso_tambien_el_salario(panel) -> None:
    cookie = _entrar(panel)
    # Kevin, del ejemplo de noviembre: incapacidad del 21 al 30 -> auxilio por 20 dias.
    assert _post(panel, "/api/novedades/crear", {"empleado": "CARLOS", "tipo": "INCAPACIDAD",
                                                 "fecha_inicio": "2026-11-21", "fecha_fin": "2026-11-30"}, cookie)["ok"]
    assert _post(panel, "/api/novedades/crear", {"empleado": "CARLOS", "tipo": "PERMISO_NO_REMUNERADO",
                                                 "fecha_inicio": "2026-11-02", "fecha_fin": "2026-11-04"}, cookie)["ok"]
    # Se cruza con la incapacidad: no se registra.
    cruce = _post(panel, "/api/novedades/crear", {"empleado": "CARLOS", "tipo": "SUSPENSION",
                                                  "fecha_inicio": "2026-11-25", "fecha_fin": "2026-11-26"}, cookie)
    assert not cruce["ok"] and "se cruza" in cruce["output"]
    # Un contratista no tiene novedades de nomina.
    assert not _post(panel, "/api/novedades/crear", {"empleado": "PIPE", "tipo": "SUSPENSION",
                                                     "fecha_inicio": "2026-11-25", "fecha_fin": "2026-11-26"}, cookie)["ok"]

    fila = next(e for e in _post(panel, "/api/nomina", {"mes": "2026-11"}, cookie)["empleados"] if e["nombre"] == "CARLOS")
    assert (fila["dias_trabajados"], fila["dias_incapacidad"], fila["dias_sin_salario"]) == (27, 10, 3)
    assert [n["tipo"] for n in fila["novedades"]] == ["PERMISO_NO_REMUNERADO", "INCAPACIDAD"]

    liquidado = _post(panel, "/api/nomina/liquidar", {
        "mes": "2026-11", "empleado": "CARLOS", "salario_base": "1423500", "dias_trabajados": "27",
        "auxilio_transporte": "200000", "descuento_prestamos": "0",
    }, cookie)["liquidacion"]
    assert liquidado["salario_devengado"] == round(1_423_500 * 27 / 30)
    assert liquidado["auxilio_transporte"] == round(200_000 * 17 / 30)  # 27 pagados - 10 de incapacidad

    # Al reabrir el mes, el auxilio vuelve como mensual (no se prorratea dos veces).
    fila = next(e for e in _post(panel, "/api/nomina", {"mes": "2026-11"}, cookie)["empleados"] if e["nombre"] == "CARLOS")
    assert fila["auxilio_transporte"] == 200_000 and fila["dias_incapacidad_guardado"] == 10
    assert fila["detalle"]["dias_incapacidad"] == 10

    # Una novedad sobre un mes ya liquidado avisa que hay que actualizar.
    aviso = _post(panel, "/api/novedades/crear", {"empleado": "CARLOS", "tipo": "SUSPENSION",
                                                  "fecha_inicio": "2026-11-10", "fecha_fin": "2026-11-10"}, cookie)
    assert aviso["ok"] and "ya estaba liquidada" in aviso["output"]

    lista = _post(panel, "/api/novedades", {"mes": "2026-11"}, cookie)["novedades"]
    assert sorted(n["dias_mes"] for n in lista) == [1, 3, 10]
    assert _post(panel, "/api/novedades/eliminar", {"id": lista[0]["id"]}, cookie)["ok"]
    assert len(_post(panel, "/api/novedades", {"mes": "2026-11"}, cookie)["novedades"]) == 2


def test_editar_una_novedad(panel) -> None:
    cookie = _entrar(panel)
    creada = _post(panel, "/api/novedades/crear", {"empleado": "CARLOS", "tipo": "INCAPACIDAD",
                                                   "fecha_inicio": "2026-10-05", "fecha_fin": "2026-10-07"}, cookie)
    otra = _post(panel, "/api/novedades/crear", {"empleado": "CARLOS", "tipo": "SUSPENSION",
                                                 "fecha_inicio": "2026-10-20", "fecha_fin": "2026-10-20"}, cookie)
    assert creada["ok"] and otra["ok"]

    # Cambiar tipo, fechas y observacion; no se cruza consigo misma.
    editada = _post(panel, "/api/novedades/editar", {
        "id": creada["id"], "empleado": "CARLOS", "tipo": "PERMISO_NO_REMUNERADO",
        "fecha_inicio": "2026-10-04", "fecha_fin": "2026-10-08", "observaciones": "corregida",
    }, cookie)
    assert editada["ok"], editada
    fila = next(n for n in _post(panel, "/api/novedades", {"mes": "2026-10"}, cookie)["novedades"] if n["id"] == creada["id"])
    assert (fila["tipo"], fila["fecha_inicio"], fila["fecha_fin"], fila["dias_mes"], fila["observaciones"]) == \
        ("PERMISO_NO_REMUNERADO", "2026-10-04", "2026-10-08", 5, "corregida")
    nomina = next(e for e in _post(panel, "/api/nomina", {"mes": "2026-10"}, cookie)["empleados"] if e["nombre"] == "CARLOS")
    assert (nomina["dias_sin_salario"], nomina["dias_incapacidad"]) == (6, 0)

    # Si la nueva fecha choca con otra novedad, no se guarda nada.
    cruce = _post(panel, "/api/novedades/editar", {
        "id": creada["id"], "empleado": "CARLOS", "tipo": "INCAPACIDAD",
        "fecha_inicio": "2026-10-18", "fecha_fin": "2026-10-21",
    }, cookie)
    assert not cruce["ok"] and "se cruza" in cruce["output"]
    assert not _post(panel, "/api/novedades/editar", {"id": 9999, "empleado": "CARLOS", "tipo": "INCAPACIDAD",
                                                      "fecha_inicio": "2026-10-01", "fecha_fin": "2026-10-01"}, cookie)["ok"]

    # Mover la novedad fuera de un mes ya liquidado tambien avisa que hay que actualizarlo.
    assert _post(panel, "/api/nomina/liquidar", {
        "mes": "2026-10", "empleado": "CARLOS", "salario_base": "1423500", "dias_trabajados": "24",
        "auxilio_transporte": "200000", "descuento_prestamos": "0",
    }, cookie)["ok"]
    movida = _post(panel, "/api/novedades/editar", {
        "id": creada["id"], "empleado": "CARLOS", "tipo": "PERMISO_NO_REMUNERADO",
        "fecha_inicio": "2026-09-04", "fecha_fin": "2026-09-08",
    }, cookie)
    assert movida["ok"] and "2026-10 ya estaba liquidada" in movida["output"]


def test_registrar_una_novedad_y_verla_en_la_nomina(navegador, panel) -> None:
    from datetime import date

    hoy = date.today()
    mes = hoy.isoformat()[:7]
    pagina = _abrir(navegador, panel)
    pagina.goto(f"{panel}/nomina-contabilidad#empleados/novedades")
    _esperar(pagina)
    pagina.click("[data-accion=nueva-novedad]")
    pagina.select_option("#m-nov-empleado", "CARLOS")
    pagina.select_option("#m-nov-tipo", "SUSPENSION")
    pagina.fill("#m-nov-inicio", f"{mes}-05")
    pagina.fill("#m-nov-fin", f"{mes}-06")
    assert "2 día(s)" in pagina.locator("#m-nov-resumen").inner_text()
    pagina.click("[data-accion=guardar-novedad]")
    pagina.wait_for_selector(".nc-tabla tr:has-text('CARLOS')", timeout=10_000)

    pagina.click("#nc-vista-empleados-nomina")
    pagina.wait_for_selector(".nc-chip-novedad")
    assert "Suspensión 2 d" in pagina.locator("tr", has_text="CARLOS").locator(".nc-chip-novedad").inner_text()
    assert pagina.locator("tr", has_text="CARLOS").locator("input[data-campo=dias]").input_value() == "28"

    # Editarla desde su listado: la ventana llega llena y guarda los cambios.
    pagina.click("#nc-vista-empleados-novedades")
    pagina.click(".nc-tabla tr:has-text('CARLOS') [data-accion=editar-novedad]")
    assert pagina.input_value("#m-nov-tipo") == "SUSPENSION"
    assert pagina.input_value("#m-nov-inicio") == f"{mes}-05"
    pagina.fill("#m-nov-fin", f"{mes}-08")
    pagina.click("[data-accion=guardar-novedad]")
    pagina.wait_for_selector(".nc-tabla tr:has-text('CARLOS') td.num:has-text('4')", timeout=10_000)


def test_prestaciones_por_mes_no_modifica_caja(panel):
    from gestor_guias.liquidaciones import calcular_liquidacion_laboral
    cookie = _entrar(panel)
    registro = calcular_liquidacion_laboral(1_500_001, 200_000, "2026-02-01", "2026-11-30", tipo_liquidacion="ANUAL")
    registro["empleado"] = "EJEMPLO"
    id_registro = ls.REPOSITORY.guardar_liquidacion_laboral(registro)
    antes = _post(panel, "/api/movimientos/balance", {"desde": "2026-01", "hasta": "2026-12"}, cookie)
    datos = _post(panel, "/api/movimientos/prestaciones", {"anio": 2026}, cookie)
    assert datos["ok"]
    assert len(datos["filas"]) == 10
    assert all(f["dias"] == 30 and f["id"] == id_registro for f in datos["filas"])
    assert all(sum(f[c] for f in datos["filas"]) == registro[c] for c in ("cesantias", "intereses_cesantias", "prima"))
    assert sum(f["vacaciones_estimadas"] for f in datos["filas"]) == 625_000
    assert sum(f["vacaciones_compensadas"] for f in datos["filas"]) == 0
    assert sum(f["total_documento"] for f in datos["filas"]) == registro["total_pagar"]
    assert datos["meses"][0]["total"] == datos["meses"][-1]["total"] == 0
    assert datos["alertas"]
    despues = _post(panel, "/api/movimientos/balance", {"desde": "2026-01", "hasta": "2026-12"}, cookie)
    assert antes == despues
    assert len(ls.REPOSITORY.listar_liquidaciones_laborales()) == 1
    ls.REPOSITORY.guardar_liquidacion_laboral(registro)
    repetido = _post(panel, "/api/movimientos/prestaciones", {"anio": 2026}, cookie)
    assert not repetido["filas"]
    assert len(repetido["alertas"]) == 2
    assert not _post(panel, "/api/movimientos/prestaciones", {"anio": "mal"}, cookie)["ok"]


def test_prestaciones_parciales_y_anios_separados(panel):
    from gestor_guias.liquidaciones import calcular_liquidacion_laboral
    cookie = _entrar(panel)
    registro = calcular_liquidacion_laboral(1_500_003, 200_001, "2025-12-15", "2026-02-14",
                                            tipo_liquidacion="RETIRO_FORZOSO", indemnizacion=123_456,
                                            otros_descuentos=500_000)
    registro["empleado"] = "EJEMPLO"
    ls.REPOSITORY.guardar_liquidacion_laboral(registro)
    filas = []
    for anio in (2025, 2026):
        datos = _post(panel, "/api/movimientos/prestaciones", {"anio": anio}, cookie)
        assert datos["ok"]
        filas.extend(datos["filas"])
    assert [f["dias"] for f in filas] == [16, 30, 14]
    assert [f["indemnizacion"] for f in filas] == [0, 0, 123_456]
    for c in ("prima", "cesantias", "intereses_cesantias"):
        assert sum(f[c] for f in filas) == registro[c]
    assert sum(f["vacaciones_estimadas"] for f in filas) == registro["vacaciones"]
    assert sum(f["total"] for f in filas) == registro["total_pagar"] + 500_000
    assert sum(f["total_documento"] for f in filas) == registro["total_pagar"]
