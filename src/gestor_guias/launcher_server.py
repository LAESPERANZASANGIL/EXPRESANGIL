from __future__ import annotations

from datetime import date, datetime, timedelta
from contextlib import redirect_stderr, redirect_stdout
from http.cookies import SimpleCookie
import calendar
import hashlib
import io
import json
import os
import re
import secrets
import ssl
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import load_settings
from .consulta_publica import describir_estado
from .operadores import (
    ESTADO_SALIDA,
    calcular_diferencia_caja,
    cerrar_dia,
    documentos_vencidos,
    hash_password,
    recalcular_cierre,
    registrar_novedades,
    registrar_novedades_libres,
    registrar_salidas,
    revertir_cierre,
    tablero_del_dia,
    verify_password,
)
from .excel_processor import hoy_colombia, normalize_guide
from . import rutas
from .liquidaciones import (
    CONTRATO_NOMINA,
    ETIQUETAS_LIQUIDACION,
    TIPOS_LIQUIDACION,
    CONTRATO_SERVICIOS,
    CONTRATOS_VALIDOS,
    es_pagable,
    esta_activo,
    calcular_liquidacion_laboral,
    calcular_liquidacion_semanal,
    generate_liquidacion_semanal_excel,
    generate_liquidaciones_laborales_excel,
    CONTRATO_SERVICIOS,
    calcular_liquidacion_contratista,
    generate_liquidacion_diaria_excel,
    inicio_de_semana,
    preparar_dia,
    preparar_semana,
    resumen_contratistas_mes,
    semana_ya_liquidada,
)
from . import fichas_empleados
from .balances import balance_con_comparacion, generate_balance_excel
from .prestaciones import reporte_prestaciones
from .libro_caja import generate_libro_caja_excel
from .nomina import (
    TIPOS_NOVEDAD,
    TIPOS_VALIDOS,
    auxilio_base_liquidado,
    dias_novedad_en_mes,
    resumen_novedades_mes,
    calcular_nomina_empleado,
    descuento_nomina_empleado,
    detalle_nomina_guardada,
    estados_prestamos,
    generate_informe_prestamos_excel,
    generate_nomina_excel,
    generate_nomina_pdf,
)
from .exporter import export_marked_dataframe
from .reports import (
    build_entregadas_mes_resumen,
    entregadas_mes_dataframe,
    generate_cierre_mensual_entregadas_excel,
    generate_cierre_mensual_entregadas_pdf,
    generate_entregadas_operador_excel,
    generate_rendimiento_mensual_operador_pdf,
    generate_rendimiento_mensual_pdf,
    generate_salidas_operador_excel,
    normalize_dataframe,
    value_to_number,
)
from .repository import GuiaRepository


BASE_DIR = Path(__file__).resolve().parents[2]
LAUNCHER_DIR = BASE_DIR / "launcher"
HOST = os.environ.get("GESTOR_GUIAS_HOST", "127.0.0.1")
PORT = int(os.environ.get("GESTOR_GUIAS_PORT", "8765"))

SETTINGS = load_settings()
REPOSITORY = GuiaRepository(SETTINGS.paths.database_file)

# Las sesiones viven en la base (tabla `sesiones`), no en memoria: asi un
# despliegue o un reinicio inesperado del VPS no expulsa a todo el mundo a
# mitad de la jornada. De la cookie solo se guarda el **hash**, porque los
# respaldos salen del servidor y una copia no debe entregar sesiones vivas.


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _vencimiento() -> str:
    return (datetime.now() + timedelta(seconds=SESSION_MAX_EDAD_SEGUNDOS)).isoformat(
        timespec="seconds"
    )

ROLES_VALIDOS = {"operador", "admin"}

# Rutas que exigen sesion de administrador. Antes cada una repetia el mismo
# control a mano (49 copias): bastaba olvidarlo en una para abrirla. Ahora se
# comprueba una sola vez, al entrar, y la lista queda a la vista.
RUTAS_ADMIN = {
    "GET": frozenset({
        "/api/dashboard",
        "/api/descargar",
        "/api/guias",
        "/api/respaldo/descargar",
    }),
    "POST": frozenset({
        "/api/admin/archivar-entregadas",
        "/api/admin/cierre-dia/simular",
        "/api/admin/cierre/regenerar",
        "/api/admin/cierre/revertir",
        "/api/admin/cierre/revertir-dia",
        "/api/admin/deshacer",
        "/api/admin/entregas-mes",
        "/api/admin/entregas-mes/devolver",
        "/api/admin/entregas-mes/eliminar",
        "/api/admin/entregas-mes/informe",
        "/api/admin/rendimiento-mensual",
        "/api/cierre-general",
        "/api/cierre-recalcular",
        "/api/empleados",
        "/api/empleados/crear",
        "/api/empleados/estado",
        "/api/empleados/guardar",
        "/api/empleados/importar/aplicar",
        "/api/empleados/importar/vista-previa",
        "/api/exportar",
        "/api/guias/eliminar",
        "/api/guias/eliminar-estado",
        "/api/guias/eliminar-fecha",
        "/api/guias/eliminar-operador",
        "/api/guias/exportar-marcadas",
        "/api/guias/guardar",
        "/api/guias/guardar-muchas",
        "/api/importar",
        "/api/informe",
        "/api/liquidaciones/laboral",
        "/api/liquidaciones/laboral/calcular",
        "/api/liquidaciones/laboral/guardar",
        "/api/liquidaciones/laboral/informe",
        "/api/liquidaciones/laboral/reversar",
        "/api/liquidaciones/semana",
        "/api/liquidaciones/semana/guardar",
        "/api/liquidaciones/semana/informe",
        "/api/liquidaciones/dia",
        "/api/liquidaciones/dia/guardar",
        "/api/liquidaciones/dia/informe",
        "/api/liquidaciones/contratistas/mes",
        "/api/movimientos",
        "/api/movimientos/crear",
        "/api/movimientos/editar",
        "/api/movimientos/eliminar",
        "/api/movimientos/informe",
        "/api/movimientos/balance",
        "/api/movimientos/prestaciones",
        "/api/movimientos/balance/informe",
        "/api/nomina",
        "/api/nomina/empleado",
        "/api/nomina/informe",
        "/api/nomina/liquidar",
        "/api/novedades",
        "/api/novedades/crear",
        "/api/novedades/editar",
        "/api/novedades/eliminar",
        "/api/prestamos",
        "/api/prestamos/abonar",
        "/api/prestamos/anular",
        "/api/prestamos/crear",
        "/api/prestamos/detalle",
        "/api/prestamos/informe",
        "/api/subir-archivo",
    }),
}

INFORME_COMANDOS = {
    "operador": "informe-operador",
    "salidas": "informe-salidas",
    "dia": "informe-dia",
    "relacion": "informe-relacion-ce-rr",
    "devoluciones": "informe-devoluciones",
    "mensual": "informe-mensual",
}

UPLOADS_DIR = SETTINGS.paths.attachments_dir / "subidos"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
SESSION_MAX_EDAD_SEGUNDOS = 12 * 60 * 60
# Se activa en main() si se configuro un certificado HTTPS valido.
COOKIE_SECURE = False


def _cookie_atributos() -> str:
    return "; Secure" if COOKIE_SECURE else ""

STATIC_FILES = {
    "/logo.png": ("logo.png", "image/png"),
    # La raiz del dominio es publica: pagina de consulta para el cliente final.
    "/": ("consulta.html", "text/html; charset=utf-8"),
    "/consultar": ("consulta.html", "text/html; charset=utf-8"),
    "/consultar.html": ("consulta.html", "text/html; charset=utf-8"),
    "/consulta.css": ("consulta.css", "text/css; charset=utf-8"),
    "/consulta.js": ("consulta.js", "application/javascript; charset=utf-8"),
    # El panel interno de la empresa vive en /panel, no se enlaza desde la pagina publica.
    "/panel": ("index.html", "text/html; charset=utf-8"),
    "/panel.html": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    # Avisos y descargas compartidos por todas las pantallas del panel.
    "/avisos.js": ("avisos.js", "application/javascript; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/operadores": ("operadores.html", "text/html; charset=utf-8"),
    "/operadores.html": ("operadores.html", "text/html; charset=utf-8"),
    "/operadores.css": ("operadores.css", "text/css; charset=utf-8"),
    "/operadores.js": ("operadores.js", "application/javascript; charset=utf-8"),
    "/usuarios": ("usuarios.html", "text/html; charset=utf-8"),
    "/usuarios.html": ("usuarios.html", "text/html; charset=utf-8"),
    "/usuarios.css": ("usuarios.css", "text/css; charset=utf-8"),
    "/usuarios.js": ("usuarios.js", "application/javascript; charset=utf-8"),
    "/zona-trabajo": ("zona-trabajo.html", "text/html; charset=utf-8"),
    "/zona-trabajo.html": ("zona-trabajo.html", "text/html; charset=utf-8"),
    "/zona-trabajo.css": ("zona-trabajo.css", "text/css; charset=utf-8"),
    "/zona-trabajo.js": ("zona-trabajo.js", "application/javascript; charset=utf-8"),
    "/entregas-mes": ("entregas-mes.html", "text/html; charset=utf-8"),
    "/entregas-mes.html": ("entregas-mes.html", "text/html; charset=utf-8"),
    "/entregas-mes.js": ("entregas-mes.js", "application/javascript; charset=utf-8"),
    "/entregas-mes.css": ("entregas-mes.css", "text/css; charset=utf-8"),
    # Nomina y Contabilidad: un solo modulo con pestanas (empleados, nomina,
    # prestamos, pago semanal, liquidaciones y libro de caja). Las rutas de
    # las cuatro pantallas que reemplazo siguen vivas y abren la pestana que
    # les corresponde (la elige nomina-contabilidad.js por la ruta), para no
    # romper los marcadores de nadie. Los .html/.js viejos quedan en disco,
    # sin registrar, por si hay que volver atras.
    "/nomina-contabilidad": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/nomina-contabilidad.html": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/nomina-contabilidad.js": ("nomina-contabilidad.js", "application/javascript; charset=utf-8"),
    "/nomina-contabilidad.css": ("nomina-contabilidad.css", "text/css; charset=utf-8"),
    "/ingresos-egresos": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/ingresos-egresos.html": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/prestamos": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/prestamos.html": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/nomina": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/nomina.html": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/liquidaciones": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    "/liquidaciones.html": ("nomina-contabilidad.html", "text/html; charset=utf-8"),
    # Mi ruta: las guias en reparto del operador en el mapa. Leaflet va
    # copiado en launcher/vendor (licencia BSD) para no depender de un CDN.
    "/ruta": ("ruta.html", "text/html; charset=utf-8"),
    "/ruta.html": ("ruta.html", "text/html; charset=utf-8"),
    "/ruta.css": ("ruta.css", "text/css; charset=utf-8"),
    "/ruta.js": ("ruta.js", "application/javascript; charset=utf-8"),
    "/vendor/leaflet/leaflet.js": ("vendor/leaflet/leaflet.js", "application/javascript; charset=utf-8"),
    "/vendor/leaflet/leaflet.css": ("vendor/leaflet/leaflet.css", "text/css; charset=utf-8"),
    "/dashboard": ("dashboard.html", "text/html; charset=utf-8"),
    "/dashboard.html": ("dashboard.html", "text/html; charset=utf-8"),
    "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/dashboard.js": ("dashboard.js", "application/javascript; charset=utf-8"),
}

# Campos de cada guia que necesita la Zona de Trabajo web.
GUIA_FIELDS = (
    "planilla",
    "guia",
    "destinatario",
    "direccion",
    "municipio",
    "valor",
    "operador",
    "estado",
    "causal",
)


AUDITORIA_FILE = SETTINGS.paths.database_file.parent / "auditoria.log"

# Snapshot en memoria de la ultima modificacion hecha desde la Zona de
# Trabajo, para poder deshacerla. Solo guarda un nivel y se pierde al
# reiniciar el servidor.
ULTIMA_MODIFICACION: dict | None = None


def guardar_undo(descripcion: str, rows: list[dict]) -> None:
    global ULTIMA_MODIFICACION
    if rows:
        ULTIMA_MODIFICACION = {"descripcion": descripcion, "rows": rows}


def _argumentos_balance(data: dict) -> tuple[str, str, str, str]:
    """desde, hasta, modo de comparacion y mes inicial de la comparacion."""
    return (
        str(data.get("desde", "")),
        str(data.get("hasta", "")),
        str(data.get("comparar", "")),
        str(data.get("comparar_desde", "")),
    )


def _parse_mes(texto: str) -> tuple[int | None, int | None]:
    """Convierte 'AAAA-MM' (valor de un input type=month) en (anio, mes)."""
    try:
        anio, mes = texto.strip().split("-")
        anio_num, mes_num = int(anio), int(mes)
        if not 1 <= mes_num <= 12:
            return None, None
        return anio_num, mes_num
    except (ValueError, AttributeError):
        return None, None


def _aviso_nomina_liquidada(*rangos: tuple[str, str, str]) -> str:
    """Si la novedad toca un mes ya liquidado, la nomina guardada no cambia sola.

    Cada rango es (empleado, inicio, fin). Al editar se pasan el de antes y el de ahora,
    porque los dos meses pueden haber quedado mal liquidados.
    """
    meses: list[str] = []
    for empleado, inicio, fin in rangos:
        actual = date.fromisoformat(inicio[:10]).replace(day=1)
        final = date.fromisoformat(fin[:10])
        while actual <= final:
            periodo = actual.strftime("%Y-%m")
            if periodo not in meses and any(r["empleado"] == empleado for r in REPOSITORY.listar_nomina(periodo)):
                meses.append(periodo)
            actual = (actual + timedelta(days=32)).replace(day=1)
    meses.sort()
    if not meses:
        return ""
    return (f" Ojo: la nomina de {', '.join(meses)} ya estaba liquidada; vuelva a liquidarla "
            "(boton Actualizar) para que tome la novedad.")


def _validar_fecha_opcional(valor: object) -> str:
    texto = str(valor or "").strip()
    if not texto:
        return ""
    date.fromisoformat(texto)
    return texto


def _consignar_cesantias(data: dict) -> bool:
    """Si las cesantias del corte anual van al fondo; sin el dato, si (Ley 50 de 1990)."""
    return str(data.get("consignar_cesantias", "1")).strip().lower() not in ("0", "false", "no")


def registrar_auditoria(usuario: str, accion: str, detalle: str) -> None:
    AUDITORIA_FILE.parent.mkdir(parents=True, exist_ok=True)
    linea = f"{datetime.now().isoformat(timespec='seconds')}\t{usuario}\t{accion}\t{detalle}\n"
    with AUDITORIA_FILE.open("a", encoding="utf-8") as archivo:
        archivo.write(linea)


# Solo una orden de la CLI a la vez: `main()` escribe en la salida estandar,
# que es del proceso entero, y dos informes simultaneos se mezclarian el texto.
_CANDADO_COMANDOS = threading.Lock()


def run_command(args: list[str]) -> dict:
    """Ejecuta una orden de la CLI dentro de este mismo proceso.

    Antes se lanzaba `python -m gestor_guias.app`, que costaba ~1,6 s de
    arranque e importaciones antes de calcular nada, y volvia a leer la
    configuracion y a abrir la base. Se sigue llamando a `app.main()` con los
    mismos argumentos, para que el panel y la CLI recorran exactamente el
    mismo camino y una no se adelante a la otra.
    """
    from . import app as cli

    salida = io.StringIO()
    ok = True
    with _CANDADO_COMANDOS:
        try:
            with redirect_stdout(salida), redirect_stderr(salida):
                cli.main(args)
        except SystemExit as salida_argparse:
            # argparse termina el proceso cuando los argumentos no sirven.
            ok = not salida_argparse.code
        except Exception as error:
            ok = False
            salida.write(f"\n{type(error).__name__}: {error}")
            print(f"Aviso: fallo la orden {' '.join(args)}: {error}")

    output = salida.getvalue().strip() or "Listo."
    archivos = re.findall(r"^.+generado:\s*(.+)$", output, re.MULTILINE)
    descargas = [Path(ruta.strip()).name for ruta in archivos if Path(ruta.strip()).suffix in {".xlsx", ".pdf"}]
    return {"ok": ok, "output": output, "descargas": descargas}


class LauncherHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: dict, status: int = 200, headers: dict | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _session_token(self) -> str | None:
        cookie_header = self.headers.get("Cookie")
        if not cookie_header:
            return None
        cookie = SimpleCookie()
        cookie.load(cookie_header)
        morsel = cookie.get("session")
        return morsel.value if morsel else None

    def _get_session(self) -> dict | None:
        """Sesion vigente segun la cookie, o None.

        El vencimiento se compara contra la hora del reloj, no contra
        `time.monotonic()`, que se reinicia con el proceso: ese era uno de
        los motivos por los que la sesion no podia sobrevivir a un reinicio.
        """
        token = self._session_token()
        if not token:
            return None
        try:
            return REPOSITORY.obtener_sesion(_hash_token(token), _ahora())
        except Exception as error:  # noqa: BLE001 - la base puede fallar
            print(f"Aviso: no se pudo leer la sesion: {error}")
            return None

    def _require_admin(self) -> bool:
        """Responde 401 y devuelve False si la sesion actual no es de administrador."""
        session = self._get_session()
        if session is None or session.get("rol") != "admin":
            self._send_json(
                {"ok": False, "output": "Requiere sesion de administrador."}, status=401
            )
            return False
        return True

    def _send_file(self, filename: str, content_type: str) -> None:
        path = LAUNCHER_DIR / filename
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return {}

    def _read_multipart_files(self) -> dict[str, bytes]:
        content_type = self.headers.get("Content-Type", "")
        match = re.search(r"boundary=(.+)$", content_type)
        if not match:
            return {}
        boundary = match.group(1).strip('"').encode()
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b""

        archivos: dict[str, bytes] = {}
        for part in body.split(b"--" + boundary):
            part = part.strip(b"\r\n")
            if not part or part == b"--":
                continue
            header_blob, _, content = part.partition(b"\r\n\r\n")
            header_text = header_blob.decode("utf-8", "ignore")
            filename_match = re.search(r'filename="([^"]*)"', header_text)
            if not filename_match or not filename_match.group(1):
                continue
            nombre = Path(filename_match.group(1)).name
            archivos[nombre] = content.rstrip(b"\r\n")
        return archivos

    def do_GET(self) -> None:
        try:
            self._do_GET()
        except Exception as error:
            self._send_json({"ok": False, "output": f"Error interno: {error}"}, status=500)

    def _do_GET(self) -> None:
        route = self.path.split("?")[0]
        if route in RUTAS_ADMIN["GET"] and not self._require_admin():
            return

        if route == "/api/operador/sesion":
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False}, status=401)
            else:
                self._send_json(
                    {
                        "ok": True,
                        "usuario": session["usuario"],
                        "nombre": session["nombre"],
                        "rol": session.get("rol", "operador"),
                    }
                )
            return

        if route == "/api/operador/tablero":
            # Tablero del dia del repartidor: solo lectura. Cada operador ve lo
            # suyo; el administrador puede pedir el de cualquiera con ?operador=.
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False, "output": "Inicia sesion."}, status=401)
                return
            from urllib.parse import parse_qs, urlsplit

            query = parse_qs(urlsplit(self.path).query)
            fecha_texto = (query.get("fecha") or [""])[0].strip()
            try:
                fecha = date.fromisoformat(fecha_texto) if fecha_texto else hoy_colombia()
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."}, status=400)
                return
            operador = session["nombre"]
            pedido = (query.get("operador") or [""])[0].strip()
            if pedido and session.get("rol") == "admin":
                operador = pedido
            self._send_json({"ok": True, **tablero_del_dia(REPOSITORY, operador, fecha.isoformat())})
            return

        if route == "/api/usuarios/estado":
            self._send_json({"ok": True, "hay_admin": REPOSITORY.contar_admins() > 0})
            return

        if route == "/api/guias":
            self._send_json({"ok": True, "guias": REPOSITORY.list_all()})
            return

        if route == "/api/dashboard":

            from urllib.parse import parse_qs, urlsplit

            query = parse_qs(urlsplit(self.path).query)
            fecha_texto = (query.get("fecha") or [""])[0].strip()
            try:
                fecha = date.fromisoformat(fecha_texto) if fecha_texto else hoy_colombia()
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return

            dataframe = normalize_dataframe(REPOSITORY.to_dataframe())

            estados = [
                {"estado": fila["ESTADO"], "cantidad": int(fila["count"])}
                for fila in dataframe["ESTADO"].value_counts().reset_index(name="count").to_dict(orient="records")
            ]

            en_reparto = dataframe[dataframe["ESTADO"].str.upper() == ESTADO_SALIDA]
            operadores_en_reparto = [
                {"operador": fila["OPERADOR"], "cantidad": int(fila["count"])}
                for fila in en_reparto["OPERADOR"].value_counts().reset_index(name="count").to_dict(orient="records")
            ]
            valor_en_reparto = int(en_reparto["VALOR_NUMERICO"].sum())

            totales_panel = REPOSITORY.sumar_totales_cierres_dia(fecha.isoformat())
            recaudado_total = totales_panel["recaudado"]
            bancos_total = totales_panel["bancos"]
            nequi_total = totales_panel["nequi"]
            envia_total = totales_panel["envia"]
            gastos_total = totales_panel["gastos"]
            adelanto_total = totales_panel["adelanto_salario"]
            efectivo_total = totales_panel["efectivo"]

            # El efectivo esperado del dia incluye lo ya recaudado mas lo que
            # todavia esta en la calle (estado R), para que se vea el total
            # que deberia entrar y se actualice solo a medida que el operador
            # entrega y recauda las guias que tiene en reparto.
            efectivo_esperado_total = efectivo_total + valor_en_reparto

            self._send_json(
                {
                    "ok": True,
                    "fecha": fecha.isoformat(),
                    "total_guias": len(dataframe),
                    "estados": estados,
                    "operadores_en_reparto": operadores_en_reparto,
                    "resumen_financiero": {
                        "recaudado": recaudado_total,
                        "bancos": bancos_total,
                        "nequi": nequi_total,
                        "envia": envia_total,
                        "gastos": gastos_total,
                        "adelanto_salario": adelanto_total,
                        "efectivo": efectivo_total,
                        "valor_en_reparto": valor_en_reparto,
                        "efectivo_esperado": efectivo_esperado_total,
                    },
                }
            )
            return

        if route == "/api/consultar-guia":
            from urllib.parse import parse_qs, urlsplit

            query = parse_qs(urlsplit(self.path).query)
            guia_texto = (query.get("guia") or [""])[0].strip()
            guia = normalize_guide(guia_texto)
            if not guia:
                self._send_json({"ok": False, "output": "Escribe el numero de guia."})
                return

            registro = REPOSITORY.obtener_guia(guia)
            if registro is None:
                self._send_json(
                    {
                        "ok": True,
                        "encontrada": False,
                        "mensaje": "Esta guia no ha llegado a nuestras oficinas.",
                    }
                )
                return

            # Si la guia salio a reparto, se le dice al cliente quien la
            # lleva y a que celular ubicarlo.
            operador = None
            if str(registro.get("estado") or "").strip().upper() == ESTADO_SALIDA:
                operador = REPOSITORY.obtener_operador_por_nombre(registro.get("operador", ""))

            self._send_json(
                {
                    "ok": True,
                    "encontrada": True,
                    "guia": registro["guia"],
                    "mensaje": describir_estado(
                        registro,
                        operador=operador,
                        oficina={
                            "nombre": SETTINGS.oficina.nombre,
                            "direccion": SETTINGS.oficina.direccion,
                            "telefono": SETTINGS.oficina.telefono,
                        },
                    ),
                }
            )
            return

        if route == "/api/usuarios":
            session = self._get_session()
            if session is None or session.get("rol") != "admin":
                self._send_json(
                    {"ok": False, "output": "Requiere sesion de administrador."}, status=401
                )
                return
            self._send_json({"ok": True, "usuarios": REPOSITORY.listar_operadores()})
            return

        if route == "/api/operadores-guias":
            session = self._get_session()
            if session is None or session.get("rol") != "admin":
                self._send_json(
                    {"ok": False, "output": "Requiere sesion de administrador."}, status=401
                )
                return
            self._send_json({"ok": True, "operadores": REPOSITORY.listar_operadores_en_guias()})
            return

        if route == "/api/operador/descargar":
            session = self._get_session()
            if session is None:
                self.send_error(401)
                return
            from urllib.parse import parse_qs, urlsplit

            query = parse_qs(urlsplit(self.path).query)
            nombre = (query.get("archivo") or [""])[0]
            nombre = Path(nombre).name
            # Cada operador solo puede descargar sus propios informes de salidas o entregas.
            prefijos_permitidos = (f"salidas {session['nombre']} ", f"entregas {session['nombre']} ")
            if not nombre.startswith(prefijos_permitidos):
                self.send_error(403)
                return
            ruta = SETTINGS.paths.output_dir / nombre
            if not ruta.is_file():
                self.send_error(404)
                return
            self.send_response(200)
            content_type = (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                if ruta.suffix == ".xlsx"
                else "application/pdf"
            )
            self.send_header("Content-Type", content_type)
            data_bytes = ruta.read_bytes()
            self.send_header("Content-Length", str(len(data_bytes)))
            self.send_header("Content-Disposition", f'attachment; filename="{nombre}"')
            self.end_headers()
            self.wfile.write(data_bytes)
            return

        if route == "/api/descargar":
            from urllib.parse import parse_qs, urlsplit

            query = parse_qs(urlsplit(self.path).query)
            nombre = (query.get("archivo") or [""])[0]
            nombre = Path(nombre).name
            ruta = SETTINGS.paths.output_dir / nombre
            if not nombre or not ruta.is_file():
                self.send_error(404)
                return
            content_type = "application/pdf" if ruta.suffix == ".pdf" else (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            data = ruta.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{nombre}"')
            self.end_headers()
            self.wfile.write(data)
            return

        if route == "/api/respaldo/descargar":

            # Se genera en el momento, no se entrega una copia vieja: lo que
            # el administrador se lleva es el estado actual de la base.
            marca = datetime.now().strftime("%Y-%m-%d %H%M")
            nombre = f"respaldo expresangil {marca}.db"
            with tempfile.TemporaryDirectory() as carpeta:
                destino = Path(carpeta) / nombre
                try:
                    REPOSITORY.copia_para_descarga(destino)
                except Exception as error:
                    self._send_json({"ok": False, "output": f"No se pudo generar el respaldo: {error}"})
                    return
                datos = destino.read_bytes()

            registrar_auditoria(
                self._get_session()["usuario"],
                "descargar-respaldo",
                f"{nombre} ({len(datos)} bytes)",
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Content-Disposition", f'attachment; filename="{nombre}"')
            self.end_headers()
            self.wfile.write(datos)
            return

        if route in STATIC_FILES:
            filename, content_type = STATIC_FILES[route]
            self._send_file(filename, content_type)
            return

        self.send_error(404)

    def do_POST(self) -> None:
        try:
            self._do_POST()
        except Exception as error:
            self._send_json({"ok": False, "output": f"Error interno: {error}"}, status=500)

    def _do_POST(self) -> None:
        if self.path in RUTAS_ADMIN["POST"] and not self._require_admin():
            return

        if self.path == "/api/subir-archivo":
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length > MAX_UPLOAD_BYTES:
                self._send_json(
                    {"ok": False, "output": "El archivo supera el tamano maximo permitido."},
                    status=413,
                )
                return
            archivos = self._read_multipart_files()
            if not archivos:
                self._send_json({"ok": False, "output": "No se recibio ningun archivo."})
                return
            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            rutas = []
            for nombre, contenido in archivos.items():
                destino = UPLOADS_DIR / nombre
                if destino.exists():
                    sufijo = datetime.now().strftime("%Y%m%d%H%M%S")
                    destino = UPLOADS_DIR / f"{destino.stem}_{sufijo}{destino.suffix}"
                destino.write_bytes(contenido)
                rutas.append(str(destino))
            self._send_json({"ok": True, "rutas": rutas})
            return

        data = self._read_json()

        # El metodo tenia 1.400 lineas con 53 rutas en una sola cadena de
        # `if`. Se parte por temas; cada parte devuelve True si la ruta era
        # suya. El orden se conserva, asi que el comportamiento tampoco cambia.
        for parte in (
            self._post_trabajo_e_informes,
            self._post_sesion_y_operacion,
            self._post_admin_cierres,
            self._post_prestamos_y_caja,
            self._post_nomina_y_liquidaciones,
            self._post_informes_mensuales,
            self._post_ruta_de_reparto,
        ):
            if parte(data):
                return

        self.send_error(404)

    def _post_trabajo_e_informes(self, data: dict) -> bool:
        """Zona de Trabajo, importacion, exportacion e informes."""
        if self.path == "/api/guias/guardar":
            guia = normalize_guide(str(data.get("guia", "")).strip())
            if not guia:
                self._send_json({"ok": False, "output": "Indica la guia a guardar."})
                return True
            fecha = str(data.get("fecha", "")).strip()
            entrega = str(data.get("entrega", "")).strip()
            servicio = str(data.get("servicio", "")).strip()
            guardar_undo(f"edicion de la guia {guia}", REPOSITORY.snapshot_por_guias([guia]))
            REPOSITORY.update_guide_details(
                guia=guia,
                planilla=str(data.get("planilla", "")).strip(),
                destinatario=str(data.get("destinatario", "")).strip(),
                direccion=str(data.get("direccion", "")).strip(),
                municipio=str(data.get("municipio", "")).strip(),
                valor=str(data.get("valor", "")).strip(),
                operador=str(data.get("operador", "")).strip(),
                estado=str(data.get("estado", "")).strip(),
                causal=str(data.get("causal", "")).strip(),
                fecha=fecha or None,
                entrega=entrega or None,
                servicio=servicio or None,
            )
            self._send_json({"ok": True, "output": f"Se actualizo la guia {guia}."})
            return True

        if self.path == "/api/guias/guardar-muchas":
            guias = [normalize_guide(str(g)) for g in data.get("guias", []) if str(g).strip()]
            if not guias:
                self._send_json({"ok": False, "output": "Indica una o varias guias."})
                return True
            guardar_undo(f"edicion masiva de {len(guias)} guia(s)", REPOSITORY.snapshot_por_guias(guias))
            actualizadas = REPOSITORY.update_many_tracking_fields(
                guias=guias,
                operador=str(data.get("operador", "")).strip(),
                estado=str(data.get("estado", "")).strip(),
                causal=str(data.get("causal", "")).strip(),
            )
            self._send_json({"ok": True, "output": f"Se actualizaron {actualizadas} guia(s)."})
            return True

        if self.path == "/api/guias/exportar-marcadas":
            guias = [normalize_guide(str(g)) for g in data.get("guias", []) if str(g).strip()]
            if not guias:
                self._send_json({"ok": False, "output": "Marca una o varias guias para descargar."})
                return True
            dataframe = normalize_dataframe(REPOSITORY.to_dataframe())
            seleccion = dataframe[dataframe["GUIA"].isin(guias)]
            if seleccion.empty:
                self._send_json({"ok": False, "output": "No se encontraron guias para exportar."})
                return True
            archivo = export_marked_dataframe(seleccion, SETTINGS.paths.output_dir, hoy_colombia())
            self._send_json(
                {"ok": True, "output": f"Se exportaron {len(seleccion)} guia(s).", "archivo": archivo.name}
            )
            return True

        if self.path == "/api/guias/eliminar":
            guias = [normalize_guide(str(g)) for g in data.get("guias", []) if str(g).strip()]
            if not guias:
                self._send_json({"ok": False, "output": "Indica una o varias guias."})
                return True
            guardar_undo(f"eliminacion de {len(guias)} guia(s)", REPOSITORY.snapshot_por_guias(guias))
            eliminadas = REPOSITORY.delete_many(guias)
            registrar_auditoria(
                self._get_session()["usuario"], "eliminar-guias", f"{eliminadas} guia(s): {guias}"
            )
            self._send_json({"ok": True, "output": f"Se eliminaron {eliminadas} guia(s)."})
            return True

        if self.path == "/api/guias/eliminar-fecha":
            fecha = str(data.get("fecha", "")).strip()
            if not fecha:
                self._send_json({"ok": False, "output": "Escribe una fecha en formato YYYY-MM-DD."})
                return True
            guardar_undo(
                f"eliminacion por fecha {fecha}",
                REPOSITORY.snapshot_guias("fecha LIKE ?", (f"{fecha}%",)),
            )
            eliminadas = REPOSITORY.delete_by_fecha(fecha)
            registrar_auditoria(
                self._get_session()["usuario"], "eliminar-guias-por-fecha", f"{eliminadas} guia(s), fecha={fecha}"
            )
            self._send_json({"ok": True, "output": f"Se eliminaron {eliminadas} guia(s) con fecha {fecha}."})
            return True

        if self.path == "/api/guias/eliminar-estado":
            estado = str(data.get("estado", "")).strip()
            if not estado:
                self._send_json({"ok": False, "output": "Escribe un estado."})
                return True
            guardar_undo(
                f"eliminacion por estado {estado}",
                REPOSITORY.snapshot_guias("estado = ?", (estado,)),
            )
            eliminadas = REPOSITORY.delete_by_estado(estado)
            registrar_auditoria(
                self._get_session()["usuario"], "eliminar-guias-por-estado", f"{eliminadas} guia(s), estado={estado}"
            )
            self._send_json({"ok": True, "output": f"Se eliminaron {eliminadas} guia(s) con estado '{estado}'."})
            return True

        if self.path == "/api/guias/eliminar-operador":
            operador = str(data.get("operador", "")).strip()
            if not operador:
                self._send_json({"ok": False, "output": "Escribe un operador."})
                return True
            guardar_undo(
                f"eliminacion por operador {operador}",
                REPOSITORY.snapshot_guias("UPPER(TRIM(operador)) = UPPER(?)", (operador,)),
            )
            eliminadas = REPOSITORY.delete_by_operador(operador)
            registrar_auditoria(
                self._get_session()["usuario"], "eliminar-guias-por-operador", f"{eliminadas} guia(s), operador={operador}"
            )
            self._send_json(
                {"ok": True, "output": f"Se eliminaron {eliminadas} guia(s) del operador '{operador}'."}
            )
            return True

        if self.path == "/api/importar":
            archivos = data.get("archivos")
            if not isinstance(archivos, list):
                archivos = str(data.get("archivo", "")).split(";")
            archivos = [ruta for ruta in (str(parte).strip() for parte in archivos) if ruta]
            fecha = str(data.get("fecha", "")).strip()
            if not archivos:
                self._send_json({"ok": False, "output": "Indica la ruta del archivo."})
                return True
            args = ["importar", *archivos]
            if fecha:
                args += ["--fecha", fecha]
            self._send_json(run_command(args))
            return True

        if self.path == "/api/exportar":
            fecha = str(data.get("fecha", "")).strip()
            estado = str(data.get("estado", "")).strip()
            args = ["exportar"]
            if fecha:
                args += ["--fecha", fecha]
            if estado:
                args += ["--estado", estado]
            self._send_json(run_command(args))
            return True

        if self.path == "/api/informe":
            tipo = str(data.get("tipo", ""))
            fecha = str(data.get("fecha", "")).strip()
            comando = INFORME_COMANDOS.get(tipo)
            if not comando:
                self._send_json({"ok": False, "output": "Tipo de informe no valido."})
                return True
            args = [comando]
            if tipo == "salidas":
                operador = str(data.get("operador", "")).strip()
                if not operador:
                    self._send_json({"ok": False, "output": "Indica el operador del informe de salidas."})
                    return True
                args += ["--operador", operador]
            elif tipo == "operador":
                operador = str(data.get("operador", "")).strip()
                if operador:
                    args += ["--operador", operador]
            elif tipo == "mensual":
                mes = str(data.get("mes", "")).strip()
                if not mes:
                    self._send_json({"ok": False, "output": "Indica el mes del informe mensual."})
                    return True
                args += ["--mes", mes]
                self._send_json(run_command(args))
                return True
            if fecha:
                args += ["--fecha", fecha]
            self._send_json(run_command(args))
            return True

        if self.path == "/api/cierre-general":

            fecha_texto = str(data.get("fecha", "")).strip()
            try:
                fecha = date.fromisoformat(fecha_texto) if fecha_texto else hoy_colombia()
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True

            denominaciones_raw = data.get("denominaciones") or {}
            denominaciones = {
                int(denominacion): value_to_number(cantidad)
                for denominacion, cantidad in denominaciones_raw.items()
            }

            dataframe = normalize_dataframe(REPOSITORY.to_dataframe())
            # Las guias en reparto todavia no tienen F_ENTREGA y pudieron entrar
            # cualquier dia, asi que el aviso cuenta todas las que siguen en R.
            en_reparto = int((dataframe["ESTADO"].astype(str).str.strip().str.upper() == ESTADO_SALIDA).sum())

            totales = REPOSITORY.sumar_totales_cierres_dia(fecha.isoformat())
            recaudado_total = totales["recaudado"]
            bancos_total = totales["bancos"]
            nequi_total = totales["nequi"]
            envia_total = totales["envia"]
            gastos_total = totales["gastos"]
            adelanto_total = totales["adelanto_salario"]
            efectivo_esperado = totales["efectivo"]

            caja = calcular_diferencia_caja(efectivo_esperado, denominaciones)
            # El conteo queda guardado para que el informe diario lo incluya.
            REPOSITORY.guardar_cierre_general(
                fecha.isoformat(), denominaciones, caja["efectivo_contado"]
            )
            aviso = (
                f"Advertencia: hay {en_reparto} guia(s) en estado R aun sin cerrar para esta fecha."
                if en_reparto else ""
            )
            self._send_json(
                {
                    "ok": True,
                    "output": aviso or "Cierre general calculado.",
                    "resumen": {
                        "recaudado": recaudado_total,
                        "bancos": bancos_total,
                        "nequi": nequi_total,
                        "envia": envia_total,
                        "gastos": gastos_total,
                        "adelanto_salario": adelanto_total,
                        "efectivo_esperado": efectivo_esperado,
                        "efectivo_contado": caja["efectivo_contado"],
                        "diferencia": caja["diferencia"],
                        "nota": caja["nota"],
                        "en_reparto": en_reparto,
                    },
                }
            )
            return True

        if self.path == "/api/cierre-recalcular":

            operador = str(data.get("operador", "")).strip()
            fecha_texto = str(data.get("fecha", "")).strip()
            if not operador or not fecha_texto:
                self._send_json({"ok": False, "output": "Falta operador o fecha."})
                return True
            try:
                date.fromisoformat(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True

            resumen = recalcular_cierre(REPOSITORY, operador, fecha_texto)
            self._send_json(
                {
                    "ok": True,
                    "output": "Cierre recalculado.",
                    "resumen": resumen,
                }
            )
            return True

        return False

    def _post_sesion_y_operacion(self, data: dict) -> bool:
        """Ingreso, usuarios y la operacion del repartidor (salidas, novedades, cierre)."""
        if self.path == "/api/operador/login":
            usuario = str(data.get("usuario", "")).strip()
            password = str(data.get("password", ""))
            operador = REPOSITORY.obtener_operador(usuario)
            if not operador or not verify_password(password, operador["password_hash"]):
                self._send_json({"ok": False, "output": "Usuario o contrasena incorrectos."}, status=401)
                return True
            if not esta_activo(operador):
                self._send_json(
                    {"ok": False, "output": "Este usuario esta desactivado. Pida al administrador que lo active."},
                    status=403,
                )
                return True

            vencidos = documentos_vencidos(operador)
            if vencidos:
                self._send_json(
                    {
                        "ok": False,
                        "output": "No puedes ingresar: tienes vencido(s) " + ", ".join(vencidos) + ".",
                    },
                    status=403,
                )
                return True

            # `crear_sesion` cierra por su cuenta las sesiones anteriores de
            # ese usuario, en la misma transaccion.
            token = secrets.token_hex(32)
            rol = operador.get("rol", "operador")
            REPOSITORY.crear_sesion(
                _hash_token(token), usuario, operador["nombre"], rol, _vencimiento()
            )
            self._send_json(
                {
                    "ok": True,
                    "output": "Sesion iniciada.",
                    "nombre": operador["nombre"],
                    "rol": rol,
                },
                headers={"Set-Cookie": f"session={token}; Path=/; HttpOnly; SameSite=Lax{_cookie_atributos()}"},
            )
            return True

        if self.path == "/api/usuarios/crear":
            session = self._get_session()
            es_admin = session is not None and session.get("rol") == "admin"
            # Bootstrap: si todavia no existe ningun admin, se permite crear el primero sin sesion.
            primer_admin = REPOSITORY.contar_admins() == 0

            usuario = str(data.get("usuario", "")).strip()
            password = str(data.get("password", ""))
            nombre = str(data.get("nombre", "")).strip().upper()
            rol = str(data.get("rol", "operador")).strip().lower()
            existente = REPOSITORY.obtener_operador(usuario) if usuario else None

            try:
                licencia_vencimiento = _validar_fecha_opcional(data.get("licencia_vencimiento", ""))
                soat_vencimiento = _validar_fecha_opcional(data.get("soat_vencimiento", ""))
                tecnomecanica_vencimiento = _validar_fecha_opcional(data.get("tecnomecanica_vencimiento", ""))
            except ValueError:
                self._send_json({"ok": False, "output": "Las fechas deben tener formato YYYY-MM-DD."})
                return True

            if not es_admin and not primer_admin:
                self._send_json(
                    {"ok": False, "output": "Requiere sesion de administrador."}, status=401
                )
                return True
            if not es_admin and primer_admin and rol != "admin":
                self._send_json(
                    {"ok": False, "output": "Primero debes crear un usuario administrador."}
                )
                return True
            if not usuario or not nombre:
                self._send_json({"ok": False, "output": "Usuario y nombre son obligatorios."})
                return True
            if not password and not existente:
                self._send_json({"ok": False, "output": "La contrasena es obligatoria para usuarios nuevos."})
                return True
            if rol not in ROLES_VALIDOS:
                self._send_json({"ok": False, "output": "Rol no valido (operador o admin)."})
                return True

            password_hash = hash_password(password) if password else existente["password_hash"]

            # Renombrar es un caso aparte: las guias, los cierres, los prestamos
            # y la nomina guardan el nombre del empleado, asi que hay que
            # arrastrarlos o el historial se le desprende.
            aviso_rename = ""
            if existente and str(existente["nombre"] or "").strip().upper() != nombre:
                try:
                    resultado = REPOSITORY.renombrar_operador(usuario, nombre)
                except ValueError as error:
                    self._send_json({"ok": False, "output": str(error)})
                    return True
                arrastradas = sum(resultado["cambios"].values())
                registrar_auditoria(
                    session["usuario"] if session else "bootstrap",
                    "renombrar-usuario",
                    f"{usuario}: '{resultado['nombre_anterior']}' -> '{nombre}' "
                    f"({arrastradas} registro(s) reasignados)",
                )
                if arrastradas:
                    aviso_rename = (
                        f" Se reasignaron {arrastradas} registro(s) de "
                        f"'{resultado['nombre_anterior']}' a '{nombre}'."
                    )

            REPOSITORY.crear_operador(
                usuario,
                password_hash,
                nombre,
                rol,
                licencia_vencimiento,
                soat_vencimiento,
                tecnomecanica_vencimiento,
            )
            registrar_auditoria(
                session["usuario"] if session else "bootstrap",
                "actualizar-usuario" if existente else "crear-usuario",
                f"usuario={usuario}, rol={rol}",
            )
            self._send_json(
                {
                    "ok": True,
                    "output": f"Usuario '{usuario}' guardado con rol '{rol}'." + aviso_rename,
                }
            )
            return True

        if self.path == "/api/usuarios/eliminar":
            session = self._get_session()
            if session is None or session.get("rol") != "admin":
                self._send_json(
                    {"ok": False, "output": "Requiere sesion de administrador."}, status=401
                )
                return True

            usuario = str(data.get("usuario", "")).strip()
            if usuario == session["usuario"]:
                self._send_json({"ok": False, "output": "No puedes eliminar tu propio usuario."})
                return True

            eliminado = REPOSITORY.eliminar_operador(usuario)
            if eliminado:
                registrar_auditoria(session["usuario"], "eliminar-usuario", f"usuario={usuario}")
                self._send_json({"ok": True, "output": f"Usuario '{usuario}' eliminado."})
            else:
                self._send_json({"ok": False, "output": "Usuario no encontrado."})
            return True

        if self.path == "/api/operador/logout":
            token = self._session_token()
            if token:
                REPOSITORY.eliminar_sesion(_hash_token(token))
            self._send_json(
                {"ok": True, "output": "Sesion cerrada."},
                headers={
                    "Set-Cookie": f"session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{_cookie_atributos()}"
                },
            )
            return True

        if self.path == "/api/operador/salidas":
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False, "output": "Debes iniciar sesion."}, status=401)
                return True

            resultado = registrar_salidas(REPOSITORY, session["nombre"], str(data.get("guias", "")))

            # Un numero que no tiene 12 digitos no se completa ni se adivina.
            if resultado["invalidas"]:
                self._send_json({
                    "ok": False,
                    "output": (
                        "No se registro nada: toda guia debe tener 12 digitos. Revisa -> "
                        + ", ".join(resultado["invalidas"])
                        + ". Corrige y vuelve a intentar."
                    ),
                    "invalidas": resultado["invalidas"],
                    "duplicadas": resultado["duplicadas"],
                })
                return True

            # Una guia escaneada dos veces no se registra: el conteo cuadraria
            # con lo escaneado pero no con lo que el repartidor lleva encima.
            if resultado["duplicadas"]:
                self._send_json({
                    "ok": False,
                    "output": (
                        "No se registro nada: hay guia(s) repetida(s) -> "
                        + ", ".join(resultado["duplicadas"])
                        + ". Corrigelas y vuelve a intentar."
                    ),
                    "duplicadas": resultado["duplicadas"],
                })
                return True

            salida = (
                f"Guias recibidas: {resultado['recibidas']}. "
                f"Asignadas a {session['nombre']}: {resultado['actualizadas']}."
            )
            creadas = resultado["no_encontradas"]
            if creadas:
                salida += " Creadas sin planilla: " + ", ".join(creadas) + "."
            self._send_json({
                "ok": True,
                "output": salida,
                "no_encontradas": creadas,
                "duplicadas": [],
            })
            return True

        if self.path == "/api/operador/novedades":
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False, "output": "Debes iniciar sesion."}, status=401)
                return True

            fecha = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            resultado = registrar_novedades(
                REPOSITORY,
                session["nombre"],
                fecha,
                str(data.get("ro", "")),
                str(data.get("n", "")),
                str(data.get("d", "")),
            )
            resumen = ", ".join(
                f"{clave.upper()}: {info['actualizadas']}/{info['recibidas']}"
                for clave, info in resultado.items()
            )
            errores_d = resultado.get("d", {}).get("errores", [])
            if errores_d:
                resumen += (
                    f". No se entendieron {len(errores_d)} linea(s) de devoluciones "
                    "(formato esperado: guia y causal de 2 digitos, ej. '064108123 10')"
                )
            self._send_json(
                {"ok": True, "output": f"Novedades registradas -> {resumen}", "errores_d": errores_d}
            )
            return True

        if self.path == "/api/operador/novedades-libres":
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False, "output": "Debes iniciar sesion."}, status=401)
                return True

            fecha = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            resultado = registrar_novedades_libres(
                REPOSITORY, session["nombre"], fecha, str(data.get("texto", "")),
                usuario=session["usuario"],
            )
            if not resultado["ok"]:
                self._send_json({
                    "ok": False,
                    "output": (
                        "No se registro nada: no se entendieron estas linea(s) -> "
                        + " | ".join(resultado["errores"])
                        + ". Va una guia por linea, sin repetirla en otro cuadro; en "
                        "Devoluciones (D) la guia lleva su causal de 2 digitos."
                    ),
                    "errores": resultado["errores"],
                })
                return True

            salida = (
                f"Novedades registradas a tu nombre: {resultado['actualizadas']} de "
                f"{resultado['recibidas']}."
            )
            if resultado["reasignadas"]:
                salida += " Pasaron a tu nombre: " + ", ".join(
                    f"{item['guia']} (era de {item['operador'] or 'sin operador'})"
                    for item in resultado["reasignadas"]
                ) + "."
            if resultado["entregadas"]:
                salida += " No se cambiaron porque ya estan entregadas: " + ", ".join(
                    f"{item['guia']} ({item['operador']})" for item in resultado["entregadas"]
                ) + "."
            if resultado["no_encontradas"]:
                salida += " No estan en el sistema: " + ", ".join(resultado["no_encontradas"]) + "."
            # Si algo no se registro, el aviso se queda para poder leerlo.
            pendientes = resultado["no_encontradas"] + [item["guia"] for item in resultado["entregadas"]]
            self._send_json({
                "ok": True,
                "completo": not pendientes,
                "output": salida,
                "no_encontradas": pendientes,
                "registradas": resultado["registradas"],
            })
            return True

        if self.path == "/api/operador/novedades-libres/consultar":
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False, "output": "Debes iniciar sesion."}, status=401)
                return True
            guia = normalize_guide(str(data.get("guia", "")).strip())
            if not guia:
                self._send_json({"ok": False, "output": "Escribe el numero de la guia."})
                return True
            historial = REPOSITORY.historial_novedades_guia(guia)
            if not historial:
                self._send_json({
                    "ok": True,
                    "guia": guia,
                    "historial": [],
                    "output": f"La guia {guia} no tiene novedades registradas en este apartado.",
                })
                return True
            ultima = historial[0]
            self._send_json({
                "ok": True,
                "guia": guia,
                "historial": historial,
                "ultimo_operador": ultima["operador"],
                "output": (
                    f"Guia {guia}: la gestiono de ultimo {ultima['operador']} "
                    f"({ultima['novedad']}, {ultima['fecha_trabajo']})."
                ),
            })
            return True

        if self.path == "/api/operador/informe-salidas":
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False, "output": "Debes iniciar sesion."}, status=401)
                return True

            fecha_texto = str(data.get("fecha", "")).strip()
            try:
                fecha = date.fromisoformat(fecha_texto) if fecha_texto else hoy_colombia()
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True

            ruta = generate_salidas_operador_excel(
                REPOSITORY, SETTINGS.paths.output_dir, session["nombre"], fecha
            )
            self._send_json(
                {"ok": True, "output": "Informe de salidas generado.", "archivo": ruta.name}
            )
            return True

        if self.path == "/api/operador/cierre":
            session = self._get_session()
            if session is None:
                self._send_json({"ok": False, "output": "Debes iniciar sesion."}, status=401)
                return True

            fecha = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            bancos = value_to_number(data.get("bancos", 0))
            nequi = value_to_number(data.get("nequi", 0))
            envia = value_to_number(data.get("envia", 0))
            gastos = value_to_number(data.get("gastos", 0))
            adelanto_salario = value_to_number(data.get("adelanto_salario", 0))
            denominaciones_raw = data.get("denominaciones") or {}
            denominaciones = {
                int(denominacion): value_to_number(cantidad)
                for denominacion, cantidad in denominaciones_raw.items()
            }
            simular = bool(data.get("simular"))

            try:
                resumen = cerrar_dia(
                    REPOSITORY, session["nombre"], fecha, bancos, nequi, envia,
                    denominaciones, gastos, adelanto_salario, simular=simular,
                    gastos_detalle=data.get("gastos_detalle"),
                )
            except ValueError as error:
                # Concepto desconocido o valor invalido: se avisa en vez de
                # guardar un cierre con la plata mal explicada.
                self._send_json({"ok": False, "output": str(error)})
                return True

            if simular:
                self._send_json(
                    {
                        "ok": True,
                        "output": "Simulacion de cierre generada. Nada se ha guardado todavia.",
                        "resumen": resumen,
                        "simulado": True,
                    }
                )
                return True

            ruta_entregas = generate_entregadas_operador_excel(
                REPOSITORY,
                SETTINGS.paths.output_dir,
                session["nombre"],
                date.fromisoformat(fecha),
                resumen=resumen,
                denominaciones=denominaciones,
            )
            self._send_json(
                {
                    "ok": True,
                    "output": "Cierre del dia generado.",
                    "resumen": resumen,
                    "archivo_entregas": ruta_entregas.name,
                }
            )
            return True

        return False

    def _post_admin_cierres(self, data: dict) -> bool:
        """Acciones de administrador sobre los cierres y el archivo mensual."""
        if self.path == "/api/admin/cierre/revertir-dia":
            fecha_texto = str(data.get("fecha", "")).strip()
            if not fecha_texto:
                self._send_json({"ok": False, "output": "Falta la fecha."})
                return True
            try:
                date.fromisoformat(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            resultado = REPOSITORY.revertir_cierres_dia(fecha_texto)
            self._send_json({
                "ok": True,
                "output": (
                    f"Cierres del {fecha_texto} revertidos: "
                    f"{resultado['guias_revertidas']} guia(s) volvieron a R, "
                    f"{resultado['cierres_eliminados']} registro(s) de cierre eliminados."
                ),
                "resultado": resultado,
            })
            return True

        if self.path == "/api/admin/cierre/revertir":
            operador = str(data.get("operador", "")).strip()
            fecha_texto = str(data.get("fecha", "")).strip()
            if not operador or not fecha_texto:
                self._send_json({"ok": False, "output": "Faltan operador o fecha."})
                return True
            try:
                date.fromisoformat(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            resultado = revertir_cierre(REPOSITORY, operador, fecha_texto)
            self._send_json({
                "ok": True,
                "output": (
                    f"Cierre revertido: {resultado['guias_revertidas']} guia(s) volvieron a estado R. "
                    f"Registro de cierre {'eliminado' if resultado['cierre_eliminado'] else 'no encontrado'}."
                ),
                "resultado": resultado,
            })
            return True

        if self.path == "/api/admin/cierre/regenerar":
            operador = str(data.get("operador", "")).strip()
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            try:
                fecha_date = date.fromisoformat(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            if not operador:
                self._send_json({"ok": False, "output": "Falta el operador."})
                return True
            bancos = value_to_number(data.get("bancos", 0))
            nequi = value_to_number(data.get("nequi", 0))
            envia = value_to_number(data.get("envia", 0))
            gastos = value_to_number(data.get("gastos", 0))
            adelanto_salario = value_to_number(data.get("adelanto_salario", 0))
            denominaciones_raw = data.get("denominaciones") or {}
            denominaciones = {
                int(d): value_to_number(c) for d, c in denominaciones_raw.items()
            }
            resumen = cerrar_dia(
                REPOSITORY, operador, fecha_texto, bancos, nequi, envia,
                denominaciones, gastos, adelanto_salario,
            )
            ruta_entregas = generate_entregadas_operador_excel(
                REPOSITORY, SETTINGS.paths.output_dir, operador, fecha_date,
                resumen=resumen, denominaciones=denominaciones,
            )
            self._send_json({
                "ok": True,
                "output": f"Cierre regenerado para {operador} ({fecha_texto}).",
                "resumen": resumen,
                "archivo_entregas": ruta_entregas.name,
            })
            return True

        if self.path == "/api/admin/deshacer":
            global ULTIMA_MODIFICACION
            if not ULTIMA_MODIFICACION:
                self._send_json({"ok": False, "output": "No hay ninguna modificacion para deshacer."})
                return True
            restauradas = REPOSITORY.restaurar_guias(ULTIMA_MODIFICACION["rows"])
            descripcion = ULTIMA_MODIFICACION["descripcion"]
            ULTIMA_MODIFICACION = None
            registrar_auditoria(
                self._get_session()["usuario"], "deshacer", f"{descripcion}: {restauradas} guia(s) restauradas"
            )
            self._send_json({
                "ok": True,
                "output": f"Se deshizo la {descripcion}: {restauradas} guia(s) restauradas.",
            })
            return True

        if self.path == "/api/admin/cierre-dia/simular":
            dataframe = normalize_dataframe(REPOSITORY.to_dataframe())
            entregadas = dataframe[dataframe["ESTADO"].str.strip().str.upper() == "E"]
            if entregadas.empty:
                self._send_json({
                    "ok": True,
                    "output": "Simulacion: no hay guias en estado E; el cierre del dia no moveria nada.",
                })
                return True
            por_operador = ", ".join(
                f"{operador}: {int(cantidad)}"
                for operador, cantidad in entregadas["OPERADOR"].value_counts().items()
            )
            valor_texto = f"{int(entregadas['VALOR_NUMERICO'].sum()):,}".replace(",", ".")
            self._send_json({
                "ok": True,
                "output": (
                    f"Simulacion del cierre del dia (no se movio nada): {len(entregadas)} guia(s) en "
                    f"estado E pasarian al archivo del mes, valor total $ {valor_texto}. "
                    f"Por operador: {por_operador}."
                ),
            })
            return True

        if self.path == "/api/admin/archivar-entregadas":
            archivadas = REPOSITORY.archivar_entregadas()
            if not archivadas:
                self._send_json({
                    "ok": False,
                    "output": "No hay guias en estado E para mover al archivo.",
                })
                return True
            session = self._get_session() or {}
            registrar_auditoria(
                str(session.get("usuario", "")),
                "archivar-entregadas",
                f"{archivadas} guia(s) movidas al archivo al cerrar el dia",
            )
            self._send_json({
                "ok": True,
                "output": (
                    f"Dia cerrado: {archivadas} guia(s) entregadas salieron de la zona de "
                    "trabajo hacia el archivo del mes. Consultalas en Entregas del Mes."
                ),
            })
            return True

        if self.path == "/api/admin/entregas-mes":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            entregadas = entregadas_mes_dataframe(REPOSITORY, anio, mes)
            resumen = build_entregadas_mes_resumen(entregadas)
            detalle = (
                entregadas.sort_values(["OPERADOR", "F_ENTREGA", "GUIA"]).to_dict(orient="records")
                if not entregadas.empty
                else []
            )
            # Solo las del archivo se pueden devolver a la zona: las entregadas
            # de hoy aun estan en ella y se corrigen alli mismo.
            archivadas = REPOSITORY.guias_archivadas([fila["GUIA"] for fila in detalle])
            self._send_json({
                "ok": True,
                "output": f"{len(detalle)} guia(s) entregadas en {mes:02d}/{anio}.",
                "guias": [
                    {
                        "planilla": fila["PLANILLA"],
                        "servicio": fila["SERVICIO"],
                        "guia": fila["GUIA"],
                        "unid": int(fila["UNID_NUMERICA"]),
                        "destinatario": fila["DESTINATARIO"],
                        "direccion": fila["DIRECCION"],
                        "municipio": fila["MUNICIPIO"],
                        "valor": int(fila["VALOR_NUMERICO"]),
                        "operador": fila["OPERADOR"],
                        "entrega": fila["F_ENTREGA"],
                        "archivada": fila["GUIA"] in archivadas,
                    }
                    for fila in detalle
                ],
                "resumen": resumen.to_dict(orient="records"),
            })
            return True

        if self.path == "/api/admin/entregas-mes/devolver":
            # Corrige una guia despues de "Cerrar el dia": vuelve del archivo a
            # la zona de trabajo tal cual (estado, operador y F_ENTREGA), para
            # editarla alli como cualquier otra.
            guias = data.get("guias")
            if not isinstance(guias, list) or not guias:
                self._send_json({"ok": False, "output": "Indica la guia a devolver a la zona de trabajo."})
                return True
            resultado = REPOSITORY.devolver_a_zona([normalize_guide(str(g)) for g in guias])
            devueltas = resultado["devueltas"]
            avisos = []
            if resultado["ya_en_zona"]:
                avisos.append("ya estaban en la zona de trabajo: " + ", ".join(resultado["ya_en_zona"]))
            if resultado["no_archivadas"]:
                avisos.append("no estan en el archivo: " + ", ".join(resultado["no_archivadas"]))
            if devueltas:
                registrar_auditoria(
                    self._get_session()["usuario"],
                    "devolver-a-zona",
                    f"{len(devueltas)} guia(s) del archivo a la zona de trabajo: {', '.join(devueltas)}",
                )
            texto = (
                f"{len(devueltas)} guia(s) devueltas a la zona de trabajo ({', '.join(devueltas)}). "
                "Quedan con el mismo estado y operador: corrigelas en la Zona de Trabajo y, si cambia "
                "el dinero, regenera el cierre del repartidor."
                if devueltas
                else "No se devolvio ninguna guia."
            )
            if avisos:
                texto += " " + "; ".join(avisos).capitalize() + "."
            self._send_json({"ok": bool(devueltas), "output": texto, **resultado})
            return True

        if self.path == "/api/admin/entregas-mes/eliminar":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            resultado = REPOSITORY.eliminar_entregadas_mes(anio, mes)
            total = resultado["archivo"] + resultado["zona"]
            registrar_auditoria(
                self._get_session()["usuario"],
                "eliminar-entregadas-mes",
                f"{mes:02d}/{anio}: {resultado['archivo']} del archivo + {resultado['zona']} de la zona",
            )
            self._send_json({
                "ok": True,
                "output": (
                    f"Se eliminaron {total} guia(s) entregadas de {mes:02d}/{anio} "
                    f"({resultado['archivo']} del archivo y {resultado['zona']} de la zona de trabajo)."
                ),
            })
            return True

        # ---------------- Prestamos y adelantos de nomina ----------------

        return False

    def _post_prestamos_y_caja(self, data: dict) -> bool:
        """Prestamos, adelantos y el libro de caja de la oficina."""
        if self.path == "/api/prestamos":
            mes = str(data.get("mes", "")).strip()
            anio, numero_mes = _parse_mes(mes) if mes else (None, None)
            hasta = f"{anio:04d}-{numero_mes:02d}" if anio else ""
            estados = estados_prestamos(
                REPOSITORY,
                empleado=str(data.get("empleado", "")).strip(),
                hasta=hasta,
            )
            self._send_json({
                "ok": True,
                "output": f"{len(estados)} registro(s).",
                "prestamos": estados,
                "empleados": [
                    {"nombre": e["nombre"], "usuario": e["usuario"]}
                    for e in REPOSITORY.listar_empleados_nomina()
                ],
            })
            return True

        # ----------------------- Ingresos y egresos -----------------------

        if self.path == "/api/movimientos":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            resumen = REPOSITORY.resumen_ingresos_egresos(anio, mes)
            self._send_json({
                "ok": True,
                "output": f"{len(resumen['movimientos'])} movimiento(s).",
                **resumen,
            })
            return True

        if self.path == "/api/movimientos/crear":
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            try:
                _validar_fecha_opcional(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            try:
                movimiento_id = REPOSITORY.crear_movimiento({
                    "fecha": fecha_texto,
                    "tipo": data.get("tipo", ""),
                    "categoria": data.get("categoria", ""),
                    "descripcion": data.get("descripcion", ""),
                    "valor": value_to_number(data.get("valor", 0)),
                    "forma_pago": data.get("forma_pago", ""),
                    "registrado_por": self._get_session()["usuario"],
                })
            except ValueError as error:
                self._send_json({"ok": False, "output": str(error)})
                return True
            self._send_json({"ok": True, "output": f"Movimiento #{movimiento_id} registrado."})
            return True

        if self.path == "/api/movimientos/editar":
            movimiento_id = int(value_to_number(data.get("id", 0)))
            anterior = REPOSITORY.obtener_movimiento(movimiento_id)
            if not anterior:
                self._send_json({"ok": False, "output": "No se encontro el movimiento."})
                return True
            fecha_texto = str(data.get("fecha", "")).strip()
            try:
                _validar_fecha_opcional(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            try:
                REPOSITORY.actualizar_movimiento(movimiento_id, {
                    "fecha": fecha_texto,
                    "tipo": data.get("tipo", anterior["tipo"]),
                    "categoria": data.get("categoria", ""),
                    "descripcion": data.get("descripcion", ""),
                    "valor": value_to_number(data.get("valor", 0)),
                    "forma_pago": data.get("forma_pago", ""),
                })
            except ValueError as error:
                self._send_json({"ok": False, "output": str(error)})
                return True
            registrar_auditoria(
                self._get_session()["usuario"], "editar-movimiento",
                f"#{movimiento_id} antes {anterior['tipo']} {anterior['fecha']} {anterior['categoria']} {anterior['valor']}",
            )
            self._send_json({"ok": True, "output": f"Movimiento #{movimiento_id} actualizado."})
            return True

        if self.path == "/api/movimientos/informe":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            ruta = generate_libro_caja_excel(REPOSITORY, SETTINGS.paths.output_dir, anio, mes)
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        if self.path == "/api/movimientos/prestaciones":
            try:
                anio = int(str(data.get("anio", "")))
                if not 1900 <= anio <= 9999:
                    raise ValueError()
            except ValueError:
                self._send_json({"ok": False, "output": "Indica un año válido."})
                return True
            self._send_json({"ok": True, **reporte_prestaciones(REPOSITORY.listar_liquidaciones_laborales(), anio)})
            return True

        if self.path == "/api/movimientos/balance":
            # Varios meses seguidos (un anio o un rango) y, si se pide, el
            # periodo con que se comparan, del mismo largo.
            try:
                datos = balance_con_comparacion(REPOSITORY, *_argumentos_balance(data))
            except ValueError as error:
                self._send_json({"ok": False, "output": str(error)})
                return True
            self._send_json({
                "ok": True,
                "output": f"{len(datos['actual']['meses'])} mes(es).",
                **datos,
            })
            return True

        if self.path == "/api/movimientos/balance/informe":
            try:
                ruta = generate_balance_excel(
                    REPOSITORY, SETTINGS.paths.output_dir, *_argumentos_balance(data)
                )
            except ValueError as error:
                self._send_json({"ok": False, "output": str(error)})
                return True
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        if self.path == "/api/movimientos/eliminar":
            movimiento_id = int(value_to_number(data.get("id", 0)))
            if not REPOSITORY.eliminar_movimiento(movimiento_id):
                self._send_json({"ok": False, "output": "No se encontro el movimiento."})
                return True
            registrar_auditoria(
                self._get_session()["usuario"], "eliminar-movimiento", f"#{movimiento_id}"
            )
            self._send_json({"ok": True, "output": f"Movimiento #{movimiento_id} eliminado."})
            return True

        if self.path == "/api/prestamos/crear":
            empleado = str(data.get("empleado", "")).strip()
            tipo = str(data.get("tipo", "")).strip().upper()
            monto = value_to_number(data.get("monto", 0))
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            if not empleado:
                self._send_json({"ok": False, "output": "Indica el empleado."})
                return True
            if tipo not in TIPOS_VALIDOS:
                self._send_json({"ok": False, "output": "El tipo debe ser PRESTAMO o ADELANTO."})
                return True
            if monto <= 0:
                self._send_json({"ok": False, "output": "El monto debe ser mayor a cero."})
                return True
            try:
                _validar_fecha_opcional(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            prestamo_id = REPOSITORY.crear_prestamo(
                empleado=empleado,
                tipo=tipo,
                monto=monto,
                fecha=fecha_texto,
                forma_pago=str(data.get("forma_pago", "")).strip(),
                cuotas=int(value_to_number(data.get("cuotas", 1)) or 1),
                observaciones=str(data.get("observaciones", "")).strip(),
            )
            registrar_auditoria(
                self._get_session()["usuario"],
                "crear-prestamo",
                f"#{prestamo_id} {tipo} {empleado} por {monto}",
            )
            etiqueta = "Prestamo" if tipo == "PRESTAMO" else "Adelanto"
            self._send_json({
                "ok": True,
                "output": f"{etiqueta} registrado para {empleado}.",
                "id": prestamo_id,
            })
            return True

        if self.path == "/api/prestamos/abonar":
            prestamo_id = int(value_to_number(data.get("prestamo_id", 0)))
            monto = value_to_number(data.get("monto", 0))
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            if not REPOSITORY.obtener_prestamo(prestamo_id):
                self._send_json({"ok": False, "output": "No se encontro el prestamo."})
                return True
            if monto <= 0:
                self._send_json({"ok": False, "output": "El abono debe ser mayor a cero."})
                return True
            REPOSITORY.registrar_abono(
                prestamo_id, fecha_texto, monto, str(data.get("concepto", "")).strip()
            )
            registrar_auditoria(
                self._get_session()["usuario"], "abonar-prestamo", f"#{prestamo_id} por {monto}"
            )
            self._send_json({"ok": True, "output": f"Abono registrado por $ {monto:,}".replace(",", ".")})
            return True

        if self.path == "/api/prestamos/detalle":
            prestamo_id = int(value_to_number(data.get("prestamo_id", 0)))
            prestamo = REPOSITORY.obtener_prestamo(prestamo_id)
            if not prestamo:
                self._send_json({"ok": False, "output": "No se encontro el prestamo."})
                return True
            self._send_json({
                "ok": True,
                "output": "Detalle cargado.",
                "abonos": REPOSITORY.listar_abonos(prestamo_id),
            })
            return True

        if self.path == "/api/prestamos/anular":
            prestamo_id = int(value_to_number(data.get("prestamo_id", 0)))
            if not REPOSITORY.anular_prestamo(prestamo_id):
                self._send_json({"ok": False, "output": "No se encontro el prestamo."})
                return True
            registrar_auditoria(self._get_session()["usuario"], "anular-prestamo", f"#{prestamo_id}")
            self._send_json({"ok": True, "output": "Registro anulado."})
            return True

        if self.path == "/api/prestamos/informe":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            ruta = generate_informe_prestamos_excel(REPOSITORY, SETTINGS.paths.output_dir, anio, mes)
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        # ---------------------------- Nomina ----------------------------

        return False

    def _guardar_novedad(self, data: dict, editar: bool) -> bool:
        """Crea una novedad de nomina o corrige una existente (con su id)."""
        previa = None
        if editar:
            previa = REPOSITORY.obtener_novedad_nomina(int(value_to_number(data.get("id", 0))))
            if not previa:
                self._send_json({"ok": False, "output": "No se encontro la novedad."})
                return True
        empleado = str(data.get("empleado", "")).strip()
        tipo = str(data.get("tipo", "")).strip().upper()
        inicio = str(data.get("fecha_inicio", "")).strip()
        fin = str(data.get("fecha_fin", "")).strip() or inicio
        nomina_de = {e["nombre"]: e for e in REPOSITORY.listar_empleados_nomina(CONTRATO_NOMINA)}
        if empleado not in nomina_de:
            self._send_json({"ok": False, "output": "Elija un empleado de nomina."})
            return True
        if tipo not in TIPOS_NOVEDAD:
            self._send_json({"ok": False, "output": "Tipo de novedad no valido."})
            return True
        try:
            if not inicio:
                raise ValueError
            _validar_fecha_opcional(inicio)
            _validar_fecha_opcional(fin)
        except ValueError:
            self._send_json({"ok": False, "output": "Indique fechas validas de inicio y fin."})
            return True
        if fin < inicio:
            self._send_json({"ok": False, "output": "La fecha final no puede ser anterior a la inicial."})
            return True
        # Dos novedades en los mismos dias descontarian dos veces.
        cruce = [n for n in REPOSITORY.listar_novedades_nomina(inicio, fin, empleado)
                 if not previa or n["id"] != previa["id"]]
        if cruce:
            otra = cruce[0]
            self._send_json({"ok": False, "output": (
                f"{empleado} ya tiene {TIPOS_NOVEDAD.get(otra['tipo'], otra['tipo']).lower()} del "
                f"{otra['fecha_inicio']} al {otra['fecha_fin']}, que se cruza con estas fechas."
            )})
            return True
        datos = {
            "empleado": empleado, "tipo": tipo, "fecha_inicio": inicio, "fecha_fin": fin,
            "observaciones": data.get("observaciones", ""),
            "registrado_por": self._get_session()["usuario"],
        }
        if previa:
            REPOSITORY.actualizar_novedad_nomina(previa["id"], datos)
            registrar_auditoria(
                self._get_session()["usuario"], "editar-novedad-nomina",
                f"#{previa['id']} antes: {previa['empleado']} {previa['tipo']} "
                f"{previa['fecha_inicio']} a {previa['fecha_fin']}; ahora: {empleado} {tipo} {inicio} a {fin}",
            )
            self._send_json({
                "ok": True,
                "output": f"{TIPOS_NOVEDAD[tipo]} de {empleado} actualizada."
                          + _aviso_nomina_liquidada(
                              (previa["empleado"], previa["fecha_inicio"], previa["fecha_fin"]),
                              (empleado, inicio, fin)),
                "id": previa["id"],
            })
            return True
        novedad_id = REPOSITORY.crear_novedad_nomina(datos)
        registrar_auditoria(
            self._get_session()["usuario"], "crear-novedad-nomina",
            f"#{novedad_id} {empleado} {tipo} {inicio} a {fin}",
        )
        self._send_json({
            "ok": True,
            "output": f"{TIPOS_NOVEDAD[tipo]} de {empleado} registrada."
                      + _aviso_nomina_liquidada((empleado, inicio, fin)),
            "id": novedad_id,
        })
        return True

    def _post_nomina_y_liquidaciones(self, data: dict) -> bool:
        """Nomina, liquidaciones y datos laborales del empleado."""
        if self.path == "/api/nomina":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            periodo = f"{anio:04d}-{mes:02d}"
            liquidados = {r["empleado"]: r for r in REPOSITORY.listar_nomina(periodo)}
            empleados = []
            for empleado in REPOSITORY.listar_empleados_nomina(CONTRATO_NOMINA):
                nombre = empleado["nombre"]
                registro = liquidados.get(nombre)
                # Un desactivado no se ofrece para liquidar, salvo que ya este liquidado ese mes.
                if not esta_activo(empleado) and not registro:
                    continue
                novedades = resumen_novedades_mes(REPOSITORY, nombre, periodo)
                incapacidad_guardada = int(registro.get("dias_incapacidad", 0) or 0) if registro else 0
                empleados.append({
                    "usuario": empleado["usuario"],
                    # `nombre` es la clave con la que se liquida y se guarda en
                    # la tabla `nomina`; los apellidos van aparte, solo para
                    # mostrarlos en pantalla.
                    "nombre": nombre,
                    "apellidos": empleado["apellidos"],
                    "cargo": empleado["cargo"],
                    "cedula": empleado["cedula"],
                    # Para no ofrecer a quien ya se retiro (o aun no entraba) ese mes.
                    "fecha_ingreso": empleado["fecha_ingreso"],
                    "fecha_retiro": empleado["fecha_retiro"],
                    "salario_base": registro["salario_base"] if registro else empleado["salario_base"],
                    # La tabla guarda el auxilio ya prorrateado: al formulario
                    # va el mensual, o "Actualizar" lo volveria a partir.
                    "auxilio_transporte": (
                        auxilio_base_liquidado(
                            registro["auxilio_transporte"],
                            # El auxilio se prorrateo sin los dias de incapacidad.
                            max(0, registro["dias_trabajados"] - incapacidad_guardada),
                            empleado["auxilio_transporte"],
                        )
                        if registro else empleado["auxilio_transporte"]
                    ),
                    # Sin liquidar se proponen los 30 dias menos los no pagados
                    # (permiso no remunerado, suspension) de las novedades.
                    "dias_trabajados": (
                        registro["dias_trabajados"] if registro
                        else 30 - novedades["dias_sin_salario"]
                    ),
                    # La incapacidad siempre sale de las novedades: si se registra
                    # una despues de liquidar, la fila queda "sin guardar".
                    "dias_incapacidad": novedades["dias_incapacidad"],
                    "dias_incapacidad_guardado": incapacidad_guardada,
                    "dias_sin_salario": novedades["dias_sin_salario"],
                    "novedades": novedades["detalle"],
                    "bonificaciones": registro["bonificaciones"] if registro else 0,
                    "otros_descuentos": registro["otros_descuentos"] if registro else 0,
                    "observaciones": registro["observaciones"] if registro else "",
                    "descuento_prestamos": (
                        registro["descuento_prestamos"] if registro
                        else descuento_nomina_empleado(REPOSITORY, nombre, periodo)
                    ),
                    "total_pagar": registro["total_pagar"] if registro else 0,
                    "liquidado": registro is not None,
                    # Desglose de lo guardado, para la colilla de pago.
                    "detalle": detalle_nomina_guardada(registro) if registro else None,
                })
            self._send_json({
                "ok": True,
                "output": f"{len(empleados)} empleado(s).",
                "empleados": empleados,
                # Encabezado de las colillas y del certificado laboral.
                "oficina": {
                    "nombre": SETTINGS.oficina.nombre,
                    "admin_name": SETTINGS.oficina.admin_name,
                    "direccion": SETTINGS.oficina.direccion,
                    "telefono": SETTINGS.oficina.telefono,
                },
            })
            return True

        if self.path == "/api/nomina/liquidar":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            periodo = f"{anio:04d}-{mes:02d}"
            empleado = str(data.get("empleado", "")).strip()
            if not empleado:
                self._send_json({"ok": False, "output": "Indica el empleado."})
                return True

            descuento = data.get("descuento_prestamos")
            if descuento is None or str(descuento).strip() == "":
                descuento = descuento_nomina_empleado(REPOSITORY, empleado, periodo)
            dias_incapacidad = data.get("dias_incapacidad")
            if dias_incapacidad is None or str(dias_incapacidad).strip() == "":
                dias_incapacidad = resumen_novedades_mes(REPOSITORY, empleado, periodo)["dias_incapacidad"]
            liquidacion = calcular_nomina_empleado(
                salario_base=value_to_number(data.get("salario_base", 0)),
                dias_trabajados=int(value_to_number(data.get("dias_trabajados", 30))),
                dias_incapacidad=int(value_to_number(dias_incapacidad)),
                auxilio_transporte=value_to_number(data.get("auxilio_transporte", 0)),
                bonificaciones=value_to_number(data.get("bonificaciones", 0)),
                descuento_prestamos=value_to_number(descuento),
                otros_descuentos=value_to_number(data.get("otros_descuentos", 0)),
            )
            liquidacion["observaciones"] = str(data.get("observaciones", "")).strip()
            REPOSITORY.guardar_nomina(periodo, empleado, liquidacion)
            registrar_auditoria(
                self._get_session()["usuario"],
                "liquidar-nomina",
                f"{periodo} {empleado}: neto {liquidacion['total_pagar']}",
            )
            self._send_json({
                "ok": True,
                "output": f"Nomina de {empleado} liquidada para {periodo}.",
                "liquidacion": liquidacion,
            })
            return True

        # ------------------------ Novedades de nomina ------------------------

        if self.path == "/api/novedades":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            periodo = f"{anio:04d}-{mes:02d}"
            desde = f"{periodo}-01"
            hasta = f"{periodo}-{calendar.monthrange(anio, mes)[1]:02d}"
            novedades = REPOSITORY.listar_novedades_nomina(desde, hasta)
            for novedad in novedades:
                novedad["dias_mes"] = dias_novedad_en_mes(novedad["fecha_inicio"], novedad["fecha_fin"], periodo)
                novedad["etiqueta"] = TIPOS_NOVEDAD.get(novedad["tipo"], novedad["tipo"])
            liquidados = {r["empleado"] for r in REPOSITORY.listar_nomina(periodo)}
            self._send_json({
                "ok": True,
                "output": f"{len(novedades)} novedad(es).",
                "novedades": novedades,
                "liquidados": sorted(liquidados),
                "tipos": [{"valor": v, "etiqueta": e} for v, e in TIPOS_NOVEDAD.items()],
                "empleados": [
                    {"nombre": e["nombre"], "apellidos": e["apellidos"], "cargo": e["cargo"],
                     "activo": e["activo"], "fecha_retiro": e["fecha_retiro"]}
                    for e in REPOSITORY.listar_empleados_nomina(CONTRATO_NOMINA)
                ],
            })
            return True

        if self.path == "/api/novedades/crear":
            return self._guardar_novedad(data, editar=False)

        if self.path == "/api/novedades/editar":
            return self._guardar_novedad(data, editar=True)

        if self.path == "/api/novedades/eliminar":
            novedad = REPOSITORY.eliminar_novedad_nomina(int(value_to_number(data.get("id", 0))))
            if not novedad:
                self._send_json({"ok": False, "output": "No se encontro la novedad."})
                return True
            registrar_auditoria(
                self._get_session()["usuario"], "eliminar-novedad-nomina",
                f"#{novedad['id']} {novedad['empleado']} {novedad['tipo']} {novedad['fecha_inicio']} a {novedad['fecha_fin']}",
            )
            self._send_json({
                "ok": True,
                "output": "Novedad eliminada."
                          + _aviso_nomina_liquidada((novedad["empleado"], novedad["fecha_inicio"], novedad["fecha_fin"])),
            })
            return True

        if self.path == "/api/nomina/informe":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            if str(data.get("formato", "excel")).strip().lower() == "pdf":
                ruta = generate_nomina_pdf(REPOSITORY, SETTINGS.paths.output_dir, anio, mes)
            else:
                ruta = generate_nomina_excel(REPOSITORY, SETTINGS.paths.output_dir, anio, mes)
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        # ------------------- Liquidaciones (semanal) --------------------

        if self.path == "/api/liquidaciones/semana":
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            try:
                _validar_fecha_opcional(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            semana = preparar_semana(REPOSITORY, fecha_texto)
            self._send_json({
                "ok": True,
                "output": (
                    f"Semana del {semana['semana_inicio']} al {semana['semana_fin']}: "
                    f"{len(semana['empleados'])} contratista(s) de servicios."
                ),
                **semana,
            })
            return True

        if self.path == "/api/liquidaciones/semana/guardar":
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            empleado = str(data.get("empleado", "")).strip()
            if not empleado:
                self._send_json({"ok": False, "output": "Indica el empleado."})
                return True
            try:
                semana_inicio = inicio_de_semana(fecha_texto).isoformat()
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            ficha = {e["nombre"]: e for e in REPOSITORY.listar_empleados_nomina(CONTRATO_SERVICIOS)}.get(empleado)
            if ficha and not es_pagable(ficha):
                self._send_json({"ok": False, "output": f"{empleado} es solo de registro: no se le paga por entrega."})
                return True
            calculo = calcular_liquidacion_semanal(
                entregas=int(value_to_number(data.get("entregas", 0))),
                valor_encomienda=value_to_number(data.get("valor_encomienda", 0)),
                descuento_prestamos=value_to_number(data.get("descuento_prestamos", 0)),
                otros_descuentos=value_to_number(data.get("otros_descuentos", 0)),
            )
            calculo["forma_pago"] = str(data.get("forma_pago", "")).strip()
            calculo["observaciones"] = str(data.get("observaciones", "")).strip()
            REPOSITORY.guardar_liquidacion_semanal(semana_inicio, empleado, calculo)
            registrar_auditoria(
                self._get_session()["usuario"],
                "liquidar-semana",
                f"{semana_inicio} {empleado}: {calculo['entregas']} entregas, neto {calculo['total_pagar']}",
            )
            self._send_json({
                "ok": True,
                "output": f"Liquidacion de {empleado} guardada para la semana del {semana_inicio}.",
                "liquidacion": calculo,
            })
            return True

        if self.path == "/api/liquidaciones/semana/informe":
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            try:
                _validar_fecha_opcional(fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            ruta = generate_liquidacion_semanal_excel(
                REPOSITORY, SETTINGS.paths.output_dir, fecha_texto
            )
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        # --------------- Liquidacion diaria de contratistas ---------------
        # Misma cuenta que la semanal, por un solo dia. Una semana ya
        # liquidada no admite pagos diarios: esas entregas ya se pagaron.

        if self.path == "/api/liquidaciones/dia":
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            try:
                dia = preparar_dia(REPOSITORY, fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            self._send_json({
                "ok": True,
                "output": f"Dia {dia['fecha']}: {len(dia['empleados'])} contratista(s).",
                **dia,
            })
            return True

        if self.path == "/api/liquidaciones/dia/guardar":
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            empleado = str(data.get("empleado", "")).strip()
            try:
                fecha_texto = date.fromisoformat(fecha_texto[:10]).isoformat()
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            contratistas = {e["nombre"]: e for e in REPOSITORY.listar_empleados_nomina(CONTRATO_SERVICIOS)}
            if empleado not in contratistas:
                self._send_json({
                    "ok": False,
                    "output": f"{empleado or 'El empleado'} no es contratista de servicios.",
                })
                return True
            if not es_pagable(contratistas[empleado]):
                self._send_json({"ok": False, "output": f"{empleado} es solo de registro: no se le paga por entrega."})
                return True
            if semana_ya_liquidada(REPOSITORY, fecha_texto, empleado):
                self._send_json({
                    "ok": False,
                    "output": (
                        f"La semana del {inicio_de_semana(fecha_texto).isoformat()} ya se le liquido a "
                        f"{empleado}: ese dia ya esta pagado. Corrija la liquidacion semanal."
                    ),
                })
                return True
            calculo = calcular_liquidacion_contratista(
                entregas=int(value_to_number(data.get("entregas", 0))),
                valor_encomienda=value_to_number(data.get("valor_encomienda", 0)),
                descuento_prestamos=value_to_number(data.get("descuento_prestamos", 0)),
                otros_descuentos=value_to_number(data.get("otros_descuentos", 0)),
            )
            calculo["forma_pago"] = str(data.get("forma_pago", "")).strip()
            calculo["observaciones"] = str(data.get("observaciones", "")).strip()
            REPOSITORY.guardar_liquidacion_diaria(fecha_texto, empleado, calculo)
            registrar_auditoria(
                self._get_session()["usuario"],
                "liquidar-dia",
                f"{fecha_texto} {empleado}: {calculo['entregas']} entregas, neto {calculo['total_pagar']}",
            )
            self._send_json({
                "ok": True,
                "output": f"Liquidacion de {empleado} guardada para el {fecha_texto}.",
                "liquidacion": calculo,
            })
            return True

        if self.path == "/api/liquidaciones/dia/informe":
            fecha_texto = str(data.get("fecha", "")).strip() or hoy_colombia().isoformat()
            try:
                ruta = generate_liquidacion_diaria_excel(REPOSITORY, SETTINGS.paths.output_dir, fecha_texto)
            except ValueError:
                self._send_json({"ok": False, "output": "Fecha invalida."})
                return True
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        if self.path == "/api/liquidaciones/contratistas/mes":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            resumen = resumen_contratistas_mes(REPOSITORY, f"{anio:04d}-{mes:02d}")
            self._send_json({
                "ok": True,
                "output": f"Pagado a contratistas en {resumen['periodo']}: $ {resumen['total_pagado']:,}".replace(",", "."),
                **resumen,
            })
            return True

        # ---------------- Liquidacion laboral definitiva ----------------

        if self.path == "/api/liquidaciones/laboral/calcular":
            fecha_ingreso = str(data.get("fecha_ingreso", "")).strip()
            fecha_retiro = str(data.get("fecha_retiro", "")).strip()
            try:
                _validar_fecha_opcional(fecha_ingreso)
                _validar_fecha_opcional(fecha_retiro)
            except ValueError:
                self._send_json({"ok": False, "output": "Fechas invalidas."})
                return True
            if not fecha_ingreso or not fecha_retiro:
                self._send_json({"ok": False, "output": "Indica la fecha de ingreso y la de retiro."})
                return True
            tipo_liquidacion = str(data.get("tipo_liquidacion", "")).strip().upper()
            if tipo_liquidacion and tipo_liquidacion not in TIPOS_LIQUIDACION:
                self._send_json({"ok": False, "output": "Clase de liquidacion invalida."})
                return True
            dias_prima = data.get("dias_prima")
            dias_vacaciones = data.get("dias_vacaciones")
            indemnizacion = data.get("indemnizacion")
            calculo = calcular_liquidacion_laboral(
                salario_base=value_to_number(data.get("salario_base", 0)),
                auxilio_transporte=value_to_number(data.get("auxilio_transporte", 0)),
                fecha_ingreso=fecha_ingreso,
                fecha_retiro=fecha_retiro,
                tipo_liquidacion=str(data.get("tipo_liquidacion", "")).strip().upper(),
                dias_prima=int(value_to_number(dias_prima)) if str(dias_prima or "").strip() else None,
                dias_vacaciones=(
                    int(value_to_number(dias_vacaciones)) if str(dias_vacaciones or "").strip() else None
                ),
                indemnizacion=(
                    value_to_number(indemnizacion) if str(indemnizacion or "").strip() else None
                ),
                otros_descuentos=value_to_number(data.get("otros_descuentos", 0)),
                consignar_cesantias=_consignar_cesantias(data),
                pago_vacaciones=str(data.get("pago_vacaciones", "")).strip().upper(),
            )
            self._send_json({"ok": True, "output": "Liquidacion calculada.", "liquidacion": calculo})
            return True

        if self.path == "/api/liquidaciones/laboral/guardar":
            empleado = str(data.get("empleado", "")).strip()
            fecha_ingreso = str(data.get("fecha_ingreso", "")).strip()
            fecha_retiro = str(data.get("fecha_retiro", "")).strip()
            if not empleado or not fecha_ingreso or not fecha_retiro:
                self._send_json({"ok": False, "output": "Indica empleado, fecha de ingreso y de retiro."})
                return True
            try:
                _validar_fecha_opcional(fecha_ingreso)
                _validar_fecha_opcional(fecha_retiro)
            except ValueError:
                self._send_json({"ok": False, "output": "Fechas invalidas."})
                return True
            dias_prima = data.get("dias_prima")
            dias_vacaciones = data.get("dias_vacaciones")
            indemnizacion = data.get("indemnizacion")
            calculo = calcular_liquidacion_laboral(
                salario_base=value_to_number(data.get("salario_base", 0)),
                auxilio_transporte=value_to_number(data.get("auxilio_transporte", 0)),
                fecha_ingreso=fecha_ingreso,
                fecha_retiro=fecha_retiro,
                tipo_liquidacion=str(data.get("tipo_liquidacion", "")).strip().upper(),
                dias_prima=int(value_to_number(dias_prima)) if str(dias_prima or "").strip() else None,
                dias_vacaciones=(
                    int(value_to_number(dias_vacaciones)) if str(dias_vacaciones or "").strip() else None
                ),
                indemnizacion=(
                    value_to_number(indemnizacion) if str(indemnizacion or "").strip() else None
                ),
                otros_descuentos=value_to_number(data.get("otros_descuentos", 0)),
                consignar_cesantias=_consignar_cesantias(data),
                pago_vacaciones=str(data.get("pago_vacaciones", "")).strip().upper(),
            )
            calculo["empleado"] = empleado
            if calculo["cesantias_consignadas"]:
                ficha = next(
                    (e for e in REPOSITORY.listar_empleados_nomina() if e["nombre"] == empleado), {}
                )
                calculo["fondo_cesantias"] = ficha.get("fondo_cesantias", "")
            calculo["observaciones"] = str(data.get("observaciones", "")).strip()
            liquidacion_id = REPOSITORY.guardar_liquidacion_laboral(calculo)
            registrar_auditoria(
                self._get_session()["usuario"],
                "liquidacion-laboral",
                f"#{liquidacion_id} {empleado} {calculo['tipo_liquidacion']} "
                f"{fecha_retiro}: total {calculo['total_pagar']}",
            )
            self._send_json({
                "ok": True,
                "output": f"Liquidacion definitiva de {empleado} guardada.",
                "id": liquidacion_id,
                "liquidacion": calculo,
            })
            return True

        if self.path == "/api/liquidaciones/laboral/reversar":
            ids = data.get("ids")
            if not isinstance(ids, list) or not ids:
                self._send_json({"ok": False, "output": "Marque al menos una liquidacion."})
                return True
            try:
                reversadas = REPOSITORY.reversar_liquidaciones_laborales(ids)
            except TypeError:
                self._send_json({"ok": False, "output": "Liquidacion invalida."})
                return True
            except ValueError as error:
                self._send_json({"ok": False, "output": str(error)})
                return True
            # La liquidacion completa queda en la auditoria: era un soporte de
            # pago y con esto se puede reconstruir.
            for fila in reversadas:
                registrar_auditoria(
                    self._get_session()["usuario"],
                    "reversar-liquidacion-laboral",
                    json.dumps(fila, ensure_ascii=False),
                )
            nombres = ", ".join(fila["empleado"] for fila in reversadas)
            self._send_json({
                "ok": True,
                "output": f"Se reversaron {len(reversadas)} liquidacion(es): {nombres}.",
            })
            return True

        if self.path == "/api/liquidaciones/laboral":
            self._send_json({
                "ok": True,
                "output": "Historico cargado.",
                "liquidaciones": REPOSITORY.listar_liquidaciones_laborales(
                    str(data.get("empleado", "")).strip()
                ),
                "empleados": REPOSITORY.listar_empleados_nomina(),
                "clases": [
                    {"valor": valor, "etiqueta": etiqueta}
                    for valor, etiqueta in ETIQUETAS_LIQUIDACION.items()
                ],
            })
            return True

        if self.path == "/api/liquidaciones/laboral/informe":
            ruta = generate_liquidaciones_laborales_excel(
                REPOSITORY, SETTINGS.paths.output_dir, str(data.get("empleado", "")).strip()
            )
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        # ------------------- Datos laborales del empleado ----------------

        if self.path == "/api/empleados":
            self._send_json({
                "ok": True,
                "output": "Empleados cargados.",
                "empleados": REPOSITORY.listar_empleados_nomina(),
            })
            return True

        if self.path == "/api/empleados/crear":
            # Alta de un empleado o contratista desde Nomina y Contabilidad:
            # crea el usuario del panel (rol operador) y sus datos laborales
            # en un solo paso. Todo se valida antes de escribir nada.
            usuario = str(data.get("usuario", "")).strip().lower()
            password = str(data.get("password", ""))
            nombre = str(data.get("nombre", "")).strip().upper()
            tipo_contrato = str(data.get("tipo_contrato", "")).strip().upper() or CONTRATO_NOMINA
            if not usuario or not nombre:
                self._send_json({"ok": False, "output": "Usuario y nombre son obligatorios."})
                return True
            if not re.fullmatch(r"[a-z0-9._-]{3,30}", usuario):
                self._send_json({"ok": False, "output": "El usuario debe tener de 3 a 30 letras o numeros, sin espacios."})
                return True
            if len(password) < 4:
                self._send_json({"ok": False, "output": "La contrasena debe tener al menos 4 caracteres."})
                return True
            if tipo_contrato not in CONTRATOS_VALIDOS:
                self._send_json({"ok": False, "output": "El contrato debe ser NOMINA o SERVICIOS."})
                return True
            for campo in ("fecha_ingreso", "fecha_retiro"):
                try:
                    _validar_fecha_opcional(data.get(campo, ""))
                except ValueError:
                    self._send_json({"ok": False, "output": f"La {campo.replace('_', ' ')} es invalida."})
                    return True
            if REPOSITORY.obtener_operador(usuario):
                self._send_json({"ok": False, "output": f"Ya existe el usuario '{usuario}'. Elija otro."})
                return True
            # El nombre es la clave del historial (guias, nomina, prestamos):
            # dos personas con el mismo nombre se mezclarian.
            if REPOSITORY.obtener_operador_por_nombre(nombre):
                self._send_json({"ok": False, "output": f"Ya hay una persona llamada '{nombre}'. Agregue un segundo nombre o apellido."})
                return True
            try:
                REPOSITORY.crear_empleado(
                    usuario, hash_password(password), nombre, {**data, "tipo_contrato": tipo_contrato}
                )
            except ValueError:
                self._send_json({"ok": False, "output": "Salario, auxilio y valor por encomienda deben ser valores enteros en pesos."})
                return True
            registrar_auditoria(
                self._get_session()["usuario"], "crear-empleado", f"{usuario} ({tipo_contrato})"
            )
            grupo = "Contratista" if tipo_contrato == CONTRATO_SERVICIOS else "Empleado"
            self._send_json({"ok": True, "output": f"{grupo} {nombre} creado con el usuario '{usuario}'."})
            return True

        if self.path == "/api/empleados/importar/vista-previa":
            # El archivo ya se subio con /api/subir-archivo; solo se lee de esa carpeta.
            ruta = Path(str(data.get("ruta", ""))).resolve()
            if UPLOADS_DIR.resolve() not in ruta.parents or not ruta.is_file():
                self._send_json({"ok": False, "output": "Suba primero el archivo de fichas."})
                return True
            if ruta.suffix.lower() not in (".xlsx", ".xls", ".csv"):
                self._send_json({"ok": False, "output": "El archivo debe ser Excel (.xlsx) o CSV."})
                return True
            try:
                filas = fichas_empleados.vista_previa(REPOSITORY, ruta)
            except Exception as error:  # un archivo mal armado no debe tumbar el panel
                self._send_json({"ok": False, "output": f"No se pudo leer el archivo: {error}"})
                return True
            self._send_json({
                "ok": True,
                "output": f"{len(filas)} ficha(s) leidas. Revise y confirme.",
                "filas": filas,
                "empleados": [
                    {"usuario": e["usuario"], "nombre": e["nombre"], "apellidos": e["apellidos"],
                     "tipo_contrato": e["tipo_contrato"]}
                    for e in REPOSITORY.listar_empleados_nomina()
                ],
            })
            return True

        if self.path == "/api/empleados/importar/aplicar":
            filas = data.get("filas")
            if not isinstance(filas, list) or not filas:
                self._send_json({"ok": False, "output": "No hay fichas seleccionadas."})
                return True
            try:
                resultado = fichas_empleados.aplicar(REPOSITORY, filas)
            except (ValueError, KeyError, TypeError) as error:
                self._send_json({"ok": False, "output": f"No se guardo: {error}"})
                return True
            registrar_auditoria(
                self._get_session()["usuario"], "importar-fichas",
                f"{resultado['actualizados']} actualizadas, {len(resultado['creados'])} creadas",
            )
            creados = ", ".join(f"{c['nombre']} (usuario {c['usuario']})" for c in resultado["creados"])
            self._send_json({
                "ok": True,
                "output": f"Fichas guardadas: {resultado['actualizados']} actualizada(s)"
                          + (f" y {len(resultado['creados'])} creada(s): {creados}." if creados else "."),
                **resultado,
            })
            return True

        if self.path == "/api/empleados/estado":
            usuario = str(data.get("usuario", "")).strip()
            activo = str(data.get("activo", "")).strip().lower() in ("1", "true", "si")
            sesion = self._get_session()
            if not activo and usuario == sesion["usuario"]:
                self._send_json({"ok": False, "output": "No puede desactivar su propio usuario."})
                return True
            existente = REPOSITORY.obtener_operador(usuario)
            if not existente:
                self._send_json({"ok": False, "output": "No se encontro el empleado."})
                return True
            if not activo and existente.get("rol") == "admin" and REPOSITORY.contar_admins() <= 1:
                self._send_json({"ok": False, "output": "Es el unico administrador: no se puede desactivar."})
                return True
            REPOSITORY.cambiar_estado_empleado(usuario, activo)
            registrar_auditoria(
                sesion["usuario"], "activar-empleado" if activo else "desactivar-empleado", usuario
            )
            self._send_json({
                "ok": True,
                "output": f"{existente['nombre']} quedo {'activo' if activo else 'desactivado'}.",
            })
            return True

        if self.path == "/api/empleados/guardar":
            usuario = str(data.get("usuario", "")).strip()
            tipo_contrato = str(data.get("tipo_contrato", "")).strip().upper() or CONTRATO_NOMINA
            if tipo_contrato not in CONTRATOS_VALIDOS:
                self._send_json({"ok": False, "output": "El contrato debe ser NOMINA o SERVICIOS."})
                return True
            for campo in ("fecha_ingreso", "fecha_retiro"):
                try:
                    _validar_fecha_opcional(data.get(campo, ""))
                except ValueError:
                    self._send_json({"ok": False, "output": f"La {campo.replace('_', ' ')} es invalida."})
                    return True
            # El nombre viaja aparte: al cambiarlo hay que arrastrar las guias,
            # los cierres, los prestamos y la nomina, que lo guardan como texto.
            aviso_rename = ""
            nombre = str(data.get("nombre", "")).strip().upper()
            if nombre:
                try:
                    resultado = REPOSITORY.renombrar_operador(usuario, nombre)
                except ValueError as error:
                    self._send_json({"ok": False, "output": str(error)})
                    return True
                arrastradas = sum(resultado["cambios"].values())
                if resultado["cambios"] or resultado["nombre_anterior"].upper() != nombre:
                    registrar_auditoria(
                        self._get_session()["usuario"],
                        "renombrar-usuario",
                        f"{usuario}: '{resultado['nombre_anterior']}' -> '{nombre}' "
                        f"({arrastradas} registro(s) reasignados)",
                    )
                if arrastradas:
                    aviso_rename = (
                        f" Se reasignaron {arrastradas} registro(s) de "
                        f"'{resultado['nombre_anterior']}' a '{nombre}'."
                    )

            if not REPOSITORY.actualizar_datos_empleado(usuario, {**data, "tipo_contrato": tipo_contrato}):
                self._send_json({"ok": False, "output": "No se encontro el empleado."})
                return True
            registrar_auditoria(
                self._get_session()["usuario"], "editar-empleado", f"{usuario} ({tipo_contrato})"
            )
            self._send_json(
                {"ok": True, "output": f"Datos de {usuario} actualizados." + aviso_rename}
            )
            return True

        if self.path == "/api/nomina/empleado":
            usuario = str(data.get("usuario", "")).strip()
            if not REPOSITORY.actualizar_datos_nomina_operador(
                usuario=usuario,
                salario_base=value_to_number(data.get("salario_base", 0)),
                auxilio_transporte=value_to_number(data.get("auxilio_transporte", 0)),
                cedula=str(data.get("cedula", "")).strip(),
                cargo=str(data.get("cargo", "")).strip(),
            ):
                self._send_json({"ok": False, "output": "No se encontro el empleado."})
                return True
            self._send_json({"ok": True, "output": f"Datos de nomina de {usuario} actualizados."})
            return True

        return False

    def _post_ruta_de_reparto(self, data: dict) -> bool:
        """Mi ruta: las guias en reparto en el mapa y la entrega confirmada en la calle.

        El repartidor solo ve y toca lo suyo. El administrador puede ver la
        ruta de otro (`operador`), pero no entregar por el: la entrega queda
        a nombre de quien la confirma.
        """
        if not self.path.startswith("/api/operador/ruta"):
            return False
        session = self._get_session()
        if session is None:
            self._send_json({"ok": False, "output": "Debes iniciar sesion."}, status=401)
            return True
        operador = session["nombre"]
        fecha_texto = str(data.get("fecha", "")).strip()
        try:
            fecha = date.fromisoformat(fecha_texto).isoformat() if fecha_texto else hoy_colombia().isoformat()
        except ValueError:
            self._send_json({"ok": False, "output": "Fecha invalida."}, status=400)
            return True

        def punto(lat_clave: str = "lat", lon_clave: str = "lon") -> tuple[float, float] | None:
            try:
                lat, lon = float(data.get(lat_clave)), float(data.get(lon_clave))
            except (TypeError, ValueError):
                return None
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return None
            return lat, lon

        if self.path == "/api/operador/ruta":
            pedido = str(data.get("operador", "")).strip()
            if pedido and session.get("rol") == "admin":
                operador = pedido
            gps = punto()
            origen = gps
            if origen is None and SETTINGS.oficina.latitud is not None and SETTINGS.oficina.longitud is not None:
                origen = (SETTINGS.oficina.latitud, SETTINGS.oficina.longitud)
            ruta = rutas.armar_ruta(REPOSITORY, operador, fecha, origen)
            ruta["origen"]["es_gps"] = gps is not None
            ruta["cerrado"] = REPOSITORY.obtener_cierre(fecha, operador) is not None
            self._send_json({"ok": True, **ruta})
            return True

        if self.path == "/api/operador/ruta/ubicar":
            # Una tanda de direcciones nuevas al mapa; el navegador repite
            # hasta que no falte ninguna.
            pedido = str(data.get("operador", "")).strip()
            if pedido and session.get("rol") == "admin":
                operador = pedido
            self._send_json({"ok": True, **rutas.ubicar_pendientes(REPOSITORY, operador)})
            return True

        guia = normalize_guide(str(data.get("guia", "")).strip())
        if not guia:
            self._send_json({"ok": False, "output": "Falta el numero de la guia."})
            return True
        fila = REPOSITORY.obtener_guia(guia)

        if self.path == "/api/operador/ruta/fijar":
            # El repartidor pone la parada en su sitio: manda sobre lo calculado.
            posicion = punto()
            if posicion is None:
                self._send_json({"ok": False, "output": "Ubicacion invalida."})
                return True
            if fila is None or ((fila.get("operador") or "").strip() != operador and session.get("rol") != "admin"):
                self._send_json({"ok": False, "output": f"La guia {guia} no esta a tu nombre."})
                return True
            direccion = (fila.get("direccion") or "").strip()
            if not direccion:
                self._send_json({"ok": False, "output": f"La guia {guia} no tiene direccion."})
                return True
            REPOSITORY.guardar_geocodificacion(
                rutas.clave_direccion(direccion, fila.get("municipio") or ""), direccion,
                fila.get("municipio") or "", posicion[0], posicion[1], rutas.PRECISION_MANUAL,
                pisar_humanas=True,
            )
            self._send_json({"ok": True, "output": f"Ubicacion de {direccion} guardada."})
            return True

        if self.path == "/api/operador/ruta/entregar":
            if REPOSITORY.obtener_cierre(fecha, operador) is not None:
                self._send_json({
                    "ok": False,
                    "output": "Ya generaste el cierre de este dia: una entrega nueva lo descuadraria. "
                              "Pidele al administrador que regenere tu cierre.",
                })
                return True
            resultado = REPOSITORY.registrar_entrega(guia, operador, fecha)
            mensajes = {
                "no_encontrada": f"La guia {guia} no esta en el sistema.",
                "de_otro": f"La guia {guia} no esta en reparto a tu nombre.",
                "ya_entregada": f"La guia {guia} ya estaba entregada.",
            }
            if resultado != "ok":
                self._send_json({"ok": False, "output": mensajes[resultado]})
                return True
            # Donde estaba el celular al entregar es la mejor ubicacion de esa
            # direccion, si el GPS es preciso y no contradice una puesta a mano.
            posicion = punto()
            try:
                exactitud_gps = float(data.get("exactitud_gps"))
            except (TypeError, ValueError):
                exactitud_gps = None
            direccion = ((fila or {}).get("direccion") or "").strip()
            if posicion and direccion and exactitud_gps is not None and exactitud_gps <= rutas.MAX_METROS_GPS_ENTREGA:
                rutas.aprender_de_la_entrega(REPOSITORY, direccion, (fila or {}).get("municipio") or "", posicion)
            self._send_json({"ok": True, "output": f"Guia {guia} entregada por {operador}."})
            return True

        if self.path == "/api/operador/ruta/novedad":
            # La misma novedad de "Novedad a cualquier guia" (queda a su nombre,
            # con historial), pero con estado y causal en campos separados: en
            # la calle se elige de una lista en vez de escribir la linea.
            item, error = rutas.novedad_desde_campos(
                guia, data.get("estado"), data.get("causal"), data.get("observacion")
            )
            if error:
                self._send_json({"ok": False, "output": error})
                return True
            resultado = REPOSITORY.registrar_novedades_libres([item], operador, fecha, session["usuario"])
            if resultado["actualizadas"]:
                self._send_json({"ok": True, "output": f"Novedad {item['estado']} registrada en la guia {guia}."})
            elif resultado["entregadas"]:
                self._send_json({"ok": False, "output": f"La guia {guia} ya esta entregada por "
                                 f"{resultado['entregadas'][0]['operador']}: no se cambio."})
            else:
                self._send_json({"ok": False, "output": f"La guia {guia} no esta en el sistema."})
            return True

        if self.path == "/api/operador/ruta/deshacer":
            if REPOSITORY.obtener_cierre(fecha, operador) is not None:
                self._send_json({
                    "ok": False,
                    "output": "Ya generaste el cierre de este dia: pidele al administrador que lo reverse.",
                })
                return True
            if REPOSITORY.deshacer_entrega(guia, operador, fecha):
                self._send_json({"ok": True, "output": f"La guia {guia} volvio a reparto."})
            else:
                self._send_json({"ok": False, "output": f"La guia {guia} no tiene una entrega tuya de este dia."})
            return True

        return False

    def _post_informes_mensuales(self, data: dict) -> bool:
        """Informes mensuales de administrador."""
        if self.path == "/api/admin/rendimiento-mensual":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            operador = str(data.get("operador", "")).strip()
            if operador:
                ruta = generate_rendimiento_mensual_operador_pdf(
                    REPOSITORY, SETTINGS.paths.output_dir, operador, anio, mes
                )
            else:
                ruta = generate_rendimiento_mensual_pdf(
                    REPOSITORY, SETTINGS.paths.output_dir, anio, mes
                )
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        if self.path == "/api/admin/entregas-mes/informe":
            anio, mes = _parse_mes(str(data.get("mes", "")))
            if anio is None:
                self._send_json({"ok": False, "output": "Indica el mes en formato AAAA-MM."})
                return True
            formato = str(data.get("formato", "excel")).strip().lower()
            if formato == "pdf":
                ruta = generate_cierre_mensual_entregadas_pdf(
                    REPOSITORY, SETTINGS.paths.output_dir, anio, mes
                )
            else:
                ruta = generate_cierre_mensual_entregadas_excel(
                    REPOSITORY, SETTINGS.paths.output_dir, anio, mes
                )
            self._send_json({
                "ok": True,
                "output": f"Informe generado: {ruta.name}",
                "descargas": [ruta.name],
            })
            return True

        return False


    def log_message(self, format_: str, *args: object) -> None:
        pass


# Respaldo automatico de la base cada 2 horas, ademas del que se hace
# antes de cada borrado, para poder volver a un punto cercano si la base
# se dana o se pierde trabajo.
INTERVALO_RESPALDO_SEGUNDOS = 2 * 60 * 60

# Momento de la ultima copia fuera del servidor (reloj monotono). None =
# todavia ninguna en esta ejecucion, asi que al arrancar se envia enseguida.
ULTIMA_COPIA_EXTERNA: float | None = None


def _copiar_respaldo_fuera() -> None:
    """Manda el respaldo fuera del servidor, si esta configurado.

    Los respaldos locales no protegen contra una falla del disco del VPS.
    Cualquier error aqui solo se avisa: el respaldo local ya se hizo y el
    panel debe seguir funcionando aunque el destino no responda.
    """
    config = SETTINGS.respaldo_externo
    if not config.activo:
        return

    global ULTIMA_COPIA_EXTERNA
    ahora = time.monotonic()
    if ULTIMA_COPIA_EXTERNA is not None and ahora - ULTIMA_COPIA_EXTERNA < config.horas * 3600:
        return

    try:
        from .respaldo_externo import copiar_fuera

        resultado = copiar_fuera(REPOSITORY, config.comando)
        ULTIMA_COPIA_EXTERNA = ahora
        print(
            f"Respaldo copiado fuera del servidor: {resultado['nombre']} "
            f"({resultado['tamano'] / (1024 * 1024):.2f} MB)."
        )
    except Exception as error:  # noqa: BLE001 - no debe tumbar el panel
        print(f"AVISO: no se pudo copiar el respaldo fuera del servidor: {error}")


def _bucle_respaldo_periodico() -> None:
    while True:
        try:
            REPOSITORY.respaldo_periodico()
        except Exception as error:  # noqa: BLE001 - no debe tumbar el panel
            print(f"Aviso: fallo el respaldo periodico: {error}")
        _copiar_respaldo_fuera()
        # Las sesiones vencidas ya no sirven a nadie y la tabla no debe
        # crecer sola: se barren aprovechando este mismo hilo.
        try:
            REPOSITORY.limpiar_sesiones_vencidas(_ahora())
        except Exception as error:  # noqa: BLE001 - no debe tumbar el panel
            print(f"Aviso: fallo la limpieza de sesiones: {error}")
        time.sleep(INTERVALO_RESPALDO_SEGUNDOS)


def main() -> None:
    global COOKIE_SECURE

    estado_base = REPOSITORY.verificar_integridad()
    if estado_base != "ok":
        print(
            "AVISO: la base de datos presenta danos y el panel puede fallar.\n"
            f"  Detalle: {estado_base}\n"
            f"  Restaura el respaldo mas reciente de {SETTINGS.paths.database_file.parent / 'backups'}."
        )

    threading.Thread(target=_bucle_respaldo_periodico, daemon=True).start()

    server = ThreadingHTTPServer((HOST, PORT), LauncherHandler)
    esquema = "http"

    cert_file = SETTINGS.servidor.cert_file
    key_file = SETTINGS.servidor.key_file
    if cert_file and key_file:
        if not cert_file.is_file() or not key_file.is_file():
            print(
                f"Aviso: no se encontro el certificado o la llave configurados "
                f"({cert_file}, {key_file}); el panel seguira por HTTP plano."
            )
        else:
            contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            contexto.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
            server.socket = contexto.wrap_socket(server.socket, server_side=True)
            esquema = "https"
            COOKIE_SECURE = True

    url = f"{esquema}://{HOST}:{PORT}/"
    if os.environ.get("GESTOR_GUIAS_NO_BROWSER") != "1":
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    print(f"Panel disponible en {url} (Ctrl+C para salir)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
