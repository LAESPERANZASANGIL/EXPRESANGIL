"""El resaltado de guias repetidas, probado en un navegador de verdad.

Es logica de interfaz: que el JavaScript "parezca" correcto no basta. Aqui
se levanta el panel, se abre Chromium y se comprueba lo que ve el operador.

Se saltan si no hay Playwright o navegador instalado, para que la suite siga
corriendo en el equipo de desarrollo (Windows) sin dependencias extra.
"""

from http.server import ThreadingHTTPServer
from pathlib import Path
import threading

import pytest

from gestor_guias.operadores import hash_password
from gestor_guias.repository import GuiaRepository

import gestor_guias.launcher_server as ls

CHROMIUM = Path("/opt/pw-browsers/chromium-1194/chrome-linux/chrome")

sync_playwright = pytest.importorskip(
    "playwright.sync_api", reason="Playwright no esta instalado"
).sync_playwright

sin_navegador = pytest.mark.skipif(
    not CHROMIUM.is_file(), reason="no hay Chromium instalado"
)


@pytest.fixture
def panel(tmp_path: Path):
    """Panel sirviendo en un puerto propio, con un operador listo."""
    ls.REPOSITORY = GuiaRepository(tmp_path / "guias.db")
    ls.REPOSITORY.crear_operador("pipe", hash_password("clave"), "PIPE")
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), ls.LauncherHandler)
    puerto = servidor.server_address[1]
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{puerto}"
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.fixture
def pagina(panel):
    with sync_playwright() as playwright:
        navegador = playwright.chromium.launch(executable_path=str(CHROMIUM))
        pagina = navegador.new_page()
        pagina.goto(f"{panel}/operadores")
        pagina.fill("#login-usuario", "pipe")
        pagina.fill("#login-password", "clave")
        pagina.click("#btn-login")
        pagina.wait_for_selector("#pantalla-operador:not(.oculto)")
        try:
            yield pagina
        finally:
            navegador.close()


def _escribir(pagina, texto: str) -> None:
    pagina.fill("#salidas-guias", texto)
    pagina.wait_for_timeout(150)


@sin_navegador
def test_sin_repetidas_no_hay_marcas_ni_bloqueo(pagina) -> None:
    _escribir(pagina, "064108000001\n064108000002\n064108000003")

    assert pagina.locator("#salidas-resaltado mark").count() == 0
    assert pagina.is_disabled("#btn-salidas") is False
    assert pagina.is_visible("#salidas-duplicadas") is False


@sin_navegador
def test_siempre_dice_cuantas_encomiendas_saca(pagina) -> None:
    _escribir(pagina, "064108000001\n064108000002\n064108000003")
    assert pagina.inner_text("#salidas-contador") == "3"

    _escribir(pagina, "064108000001")
    assert pagina.inner_text("#salidas-contador") == "1"


@sin_navegador
def test_una_repetida_se_marca_y_bloquea_el_registro(pagina) -> None:
    _escribir(pagina, "064108000001\n064108000002\n064108000001")

    # Se marcan las DOS apariciones: el operador tiene que ver donde estan.
    assert pagina.locator("#salidas-resaltado mark").count() == 2
    assert pagina.is_disabled("#btn-salidas") is True
    assert "064108000001" in pagina.inner_text("#salidas-duplicadas")


@sin_navegador
@pytest.mark.parametrize(
    "escrito, motivo",
    [
        ("01414598866", "tiene 11, falta 1"),
        ("0141459886601", "tiene 13, sobra 1"),
        ("12345", "tiene 5, faltan 7"),
        ("01414598866O", "solo se admiten numeros"),
    ],
)
def test_sin_doce_digitos_se_marca_avisa_y_bloquea(pagina, escrito, motivo) -> None:
    _escribir(pagina, f"014145988660\n{escrito}")

    assert pagina.locator("#salidas-resaltado mark").all_text_contents() == [escrito]
    assert pagina.is_disabled("#btn-salidas") is True
    aviso = pagina.inner_text("#salidas-invalidas")
    assert "12 digitos" in aviso and f"{escrito} ({motivo})" in aviso
    # La incompleta no cuenta como encomienda que sale.
    assert pagina.inner_text("#salidas-contador") == "1"

    _escribir(pagina, "014145988660\n014145988661")
    assert pagina.is_disabled("#btn-salidas") is False
    assert pagina.is_visible("#salidas-invalidas") is False


@sin_navegador
def test_al_corregir_se_libera_el_boton(pagina) -> None:
    _escribir(pagina, "064108000001\n064108000001")
    assert pagina.is_disabled("#btn-salidas") is True

    _escribir(pagina, "064108000001\n064108000002")

    assert pagina.locator("#salidas-resaltado mark").count() == 0
    assert pagina.is_disabled("#btn-salidas") is False
    assert pagina.is_visible("#salidas-duplicadas") is False


@sin_navegador
def test_el_resaltado_cae_justo_sobre_el_campo(pagina) -> None:
    """Si las capas se desalinean, la marca roja señala el numero equivocado."""
    _escribir(pagina, "064108000001\n064108000001")

    medidas = pagina.evaluate(
        """() => {
            const campo = document.getElementById('salidas-guias');
            const capa = document.getElementById('salidas-resaltado');
            const a = campo.getBoundingClientRect();
            const b = capa.getBoundingClientRect();
            const ea = getComputedStyle(campo), eb = getComputedStyle(capa);
            return {
                dx: Math.round(b.x - a.x), dy: Math.round(b.y - a.y),
                dw: Math.round(b.width - a.width), dh: Math.round(b.height - a.height),
                mismaFuente: ea.fontFamily === eb.fontFamily
                    && ea.fontSize === eb.fontSize
                    && ea.lineHeight === eb.lineHeight
                    && ea.padding === eb.padding,
            };
        }"""
    )

    assert (medidas["dx"], medidas["dy"], medidas["dw"], medidas["dh"]) == (0, 0, 0, 0)
    assert medidas["mismaFuente"] is True


@sin_navegador
def test_el_servidor_tambien_rechaza_las_que_no_tienen_doce(panel, pagina) -> None:
    """Un panel viejo en la memoria del navegador no puede saltarse la regla."""
    respuesta = pagina.request.post(
        f"{panel}/api/operador/salidas", data={"guias": "014145988660\n01414598866"}
    ).json()

    assert respuesta["ok"] is False
    assert respuesta["invalidas"] == ["01414598866"]
    assert "12 digitos" in respuesta["output"]
    assert ls.REPOSITORY.to_dataframe().empty


# --------------------- Gastos: las lineas se agregan a pedido ---------------


@sin_navegador
def test_el_cierre_arranca_con_una_sola_linea_de_gasto(pagina) -> None:
    """Cinco casillas vacias parecian de llenado obligatorio."""
    assert pagina.locator("#tabla-gastos-body tr").count() == 1
    # Con una sola linea no hay nada que quitar.
    assert pagina.locator("#tabla-gastos-body .quitar-gasto:visible").count() == 0


@sin_navegador
def test_se_agregan_lineas_hasta_el_maximo_de_cinco(pagina) -> None:
    for _ in range(10):
        if pagina.locator("#agregar-gasto").is_disabled():
            break
        pagina.click("#agregar-gasto")
    assert pagina.locator("#tabla-gastos-body tr").count() == 5
    assert pagina.locator("#agregar-gasto").is_disabled() is True


@sin_navegador
def test_quitar_una_linea_la_borra_y_recalcula_el_total(pagina) -> None:
    pagina.click("#agregar-gasto")
    filas = pagina.locator("#tabla-gastos-body tr")
    filas.nth(0).locator(".gasto-concepto").select_option("COMBUSTIBLE VAN")
    filas.nth(0).locator(".gasto-valor").fill("50000")
    filas.nth(1).locator(".gasto-concepto").select_option("CAMBIO DE ACEITE")
    filas.nth(1).locator(".gasto-valor").fill("20000")
    assert pagina.text_content("#cierre-gastos-total").strip() == "$ 70.000"

    filas.nth(1).locator(".quitar-gasto").click()
    assert pagina.locator("#tabla-gastos-body tr").count() == 1
    assert pagina.text_content("#cierre-gastos-total").strip() == "$ 50.000"


@sin_navegador
def test_novedad_a_guia_de_otro_la_pasa_a_su_nombre_y_deja_solo_lo_pendiente(pagina) -> None:
    """La guia de otro queda a nombre de quien reporta la novedad, con ese estado."""
    import pandas as pd

    ls.REPOSITORY.save_consolidated(pd.DataFrame([{
        "PLANILLA": "1", "SERVICIO": "", "GUIA": "064108000001", "UNID": "1",
        "TIPO DE SERVICIO": "PT", "DESTINATARIO": "Persona", "MUNICIPIO": "SAN GIL",
        "VALOR": "$ 10.000", "OPERADOR": "KEVIN", "ESTADO": "R", "CAUSAL": "",
        "F_INGRESO": "2026-06-09 00:00:00", "F_ENTREGA": "",
    }]))

    # Sin el cero inicial, como lo deja a veces el escaner.
    pagina.fill("#novedad-libre-d", "64108000001 10 ya no la recibe")
    pagina.fill("#novedad-libre-ro", "064108999999")
    pagina.click("#btn-novedad-libre")
    pagina.wait_for_function(
        "document.getElementById('novedad-libre-d').value === ''"
    )
    assert pagina.input_value("#novedad-libre-ro") == "064108999999"

    fila = ls.REPOSITORY.to_dataframe().set_index("GUIA").loc["064108000001"]
    assert (fila["OPERADOR"], fila["ESTADO"], fila["CAUSAL"]) == ("PIPE", "D", "10")
    assert fila["F_ENTREGA"]
    historial = ls.REPOSITORY.historial_novedades_guia("064108000001")
    assert historial[0]["operador"] == "PIPE"
    assert historial[0]["observacion"] == "ya no la recibe"
    assert historial[0]["operador_asignado"] == "KEVIN"
    # Un clic, un registro: si el boton tuviera dos escuchadores (paso al
    # unir #77 y #78) la novedad quedaba dos veces.
    assert len(historial) == 1
    # Lo que no se registro se avisa, y ese aviso no se va solo.
    assert "064108999999" in pagina.inner_text(".aviso.error")

    # La consulta muestra quien la gestiono de ultimo.
    pagina.fill("#consulta-novedad-guia", "64108000001")
    pagina.click("#btn-consulta-novedad-guia")
    pagina.wait_for_selector("#historial-novedad-guia table")
    assert "PIPE" in pagina.inner_text("#historial-novedad-guia")


@sin_navegador
def test_los_cuadros_de_novedad_libre_arman_la_linea_de_cada_guia(pagina) -> None:
    lineas = pagina.evaluate(
        """() => [
            ["RO", "064108001 064108002\\n064108003 llamar al 3001234567"],
            ["N", "064108004 N"],
            ["D", "064108005 10\\n064108006 D 25 no la recibe\\n064108007"],
        ].flatMap(([n, t]) => leerCuadroNovedadLibre(n, t).entradas.map((e) => e.linea))"""
    )
    assert lineas == [
        "064108001 RO", "064108002 RO", "064108003 RO llamar al 3001234567",
        "064108004 N",
        "064108005 D 10", "064108006 D 25 no la recibe", "064108007 D",
    ]


@sin_navegador
@pytest.mark.parametrize(
    "cuadro, texto",
    [("ro", "064108001 D 10"), ("d", "064108001 10 064108002 25"), ("d", "064108001"), ("n", "hola")],
)
def test_novedad_libre_mal_escrita_avisa_y_conserva_lo_escrito(pagina, cuadro, texto) -> None:
    pagina.fill(f"#novedad-libre-{cuadro}", texto)
    pagina.click("#btn-novedad-libre")
    pagina.wait_for_selector(".aviso.error")
    assert "No se registro nada" in pagina.inner_text(".aviso.error")
    assert pagina.input_value(f"#novedad-libre-{cuadro}") == texto
