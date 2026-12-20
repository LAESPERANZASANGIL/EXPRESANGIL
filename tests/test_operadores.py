import pytest

from datetime import date
from gestor_guias.excel_processor import hoy_colombia
from pathlib import Path

import pandas as pd

from gestor_guias.operadores import (
    CONCEPTOS_GASTO,
    calcular_diferencia_caja,
    cerrar_dia,
    documentos_vencidos,
    hash_password,
    parse_guides,
    recalcular_cierre,
    registrar_novedades,
    registrar_salidas,
    revertir_cierre,
    tablero_del_dia,
    verify_password,
)
from gestor_guias.repository import GuiaRepository


def build_dataframe(guia: str, valor: str, fecha: str = "2026-06-09 00:00:00") -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "PLANILLA": "1",
                "SERVICIO": "",
                "GUIA": guia,
                "UNID": "1",
                "TIPO DE SERVICIO": "PT",
                "DESTINATARIO": "Persona",
                "MUNICIPIO": "SAN GIL",
                "VALOR": valor,
                "OPERADOR": "",
                "ESTADO": "",
                "CAUSAL": "",
                "F_INGRESO": fecha,
                "F_ENTREGA": "",
            }
        ]
    )


def test_hash_and_verify_password() -> None:
    stored = hash_password("clave123")

    assert verify_password("clave123", stored)
    assert not verify_password("otra-clave", stored)


def test_documentos_vencidos_detecta_fechas_pasadas() -> None:
    operador = {
        "licencia_vencimiento": "2000-01-01",
        "soat_vencimiento": "2999-01-01",
        "tecnomecanica_vencimiento": "",
    }

    assert documentos_vencidos(operador) == ["Licencia de conduccion"]


def test_documentos_vencidos_sin_fechas_no_bloquea() -> None:
    operador = {
        "licencia_vencimiento": "",
        "soat_vencimiento": "",
        "tecnomecanica_vencimiento": "",
    }

    assert documentos_vencidos(operador) == []


def test_parse_guides_extracts_long_numbers() -> None:
    texto = "100000000000, 100000000001\n100000000002 - texto 12"

    assert parse_guides(texto) == ["100000000000", "100000000001", "100000000002"]


def test_parse_guides_rellena_con_cero_para_completar_12_digitos() -> None:
    # Toda guia tiene 12 digitos; si llega mas corta se completa con ceros
    # a la izquierda en vez de descartar el cero inicial.
    assert parse_guides("64108678163\n014160044927") == ["064108678163", "014160044927"]


def test_registrar_salidas_acepta_guias_con_cero_inicial(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("064108678163", "$ 10.000"))

    resultado = registrar_salidas(repository, "OMAR", "064108678163")

    assert resultado == {"ok": True, "recibidas": 1, "actualizadas": 1, "no_encontradas": [], "duplicadas": []}
    dataframe = repository.to_dataframe()
    assert list(dataframe["OPERADOR"]) == ["OMAR"]


def test_registrar_salidas_marca_operador_y_estado(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))

    resultado = registrar_salidas(repository, "KEVIN", "100000000000\n100000000001\n100000000099")

    assert resultado == {"ok": True, "recibidas": 3, "actualizadas": 3, "no_encontradas": ["100000000099"], "duplicadas": []}
    dataframe = repository.to_dataframe()
    assert list(dataframe["OPERADOR"]) == ["KEVIN", "KEVIN", "KEVIN"]
    assert list(dataframe["ESTADO"]) == ["R", "R", "R"]
    assert dataframe.loc[dataframe["GUIA"] == "100000000099", "PLANILLA"].iloc[0] == "Sin planilla"


def test_registrar_salidas_con_planillada_deja_estado_en_blanco(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))

    resultado = registrar_salidas(repository, "planillada", "100000000000")

    assert resultado == {"ok": True, "recibidas": 1, "actualizadas": 1, "no_encontradas": [], "duplicadas": []}
    dataframe = repository.to_dataframe()
    assert dataframe.loc[0, "OPERADOR"] == "planillada"
    assert dataframe.loc[0, "ESTADO"] == ""


def test_registrar_salidas_con_bodega_deja_estado_en_blanco(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))

    resultado = registrar_salidas(repository, "bodega", "100000000000")

    assert resultado == {"ok": True, "recibidas": 1, "actualizadas": 1, "no_encontradas": [], "duplicadas": []}
    dataframe = repository.to_dataframe()
    assert dataframe.loc[0, "OPERADOR"] == "bodega"
    assert dataframe.loc[0, "ESTADO"] == ""


def test_registrar_novedades_solo_afecta_guias_en_r(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    repository.save_consolidated(build_dataframe("100000000002", "$ 30.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001\n100000000002")

    resultado = registrar_novedades(
        repository,
        "KEVIN",
        hoy_colombia().isoformat(),
        ro_texto="100000000000",
        n_texto="100000000001",
        d_texto="",
    )

    assert resultado["ro"] == {"recibidas": 1, "actualizadas": 1}
    assert resultado["n"] == {"recibidas": 1, "actualizadas": 1}
    assert resultado["d"] == {"recibidas": 0, "actualizadas": 0, "errores": []}

    dataframe = repository.to_dataframe().set_index("GUIA")
    assert dataframe.loc["100000000000", "ESTADO"] == "RO"
    assert dataframe.loc["100000000001", "ESTADO"] == "N"
    assert dataframe.loc["100000000002", "ESTADO"] == "R"


def test_registrar_novedades_devolucion_guarda_causal(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001")

    resultado = registrar_novedades(
        repository,
        "KEVIN",
        hoy_colombia().isoformat(),
        ro_texto="",
        n_texto="",
        d_texto="100000000000 10\nguia-sin-causal\n100000000001,25",
    )

    assert resultado["d"]["recibidas"] == 2
    assert resultado["d"]["actualizadas"] == 2
    assert resultado["d"]["errores"] == ["guia-sin-causal"]

    dataframe = repository.to_dataframe().set_index("GUIA")
    assert dataframe.loc["100000000000", "ESTADO"] == "D"
    assert dataframe.loc["100000000000", "CAUSAL"] == "10"
    assert dataframe.loc["100000000001", "ESTADO"] == "D"
    assert dataframe.loc["100000000001", "CAUSAL"] == "25"


def test_registrar_novedades_pasa_a_d_sin_importar_el_estado_actual(tmp_path: Path) -> None:
    # Una devolucion debe poder registrarse sin importar en que estado haya
    # quedado la guia (RO, N, sin estado...), no solo si esta en R o E.
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.update_tracking_fields("100000000000", "ALEJANDRO", "RO", "")

    resultado = registrar_novedades(
        repository,
        "ALEJANDRO",
        hoy_colombia().isoformat(),
        ro_texto="",
        n_texto="",
        d_texto="100000000000 10",
    )

    assert resultado["d"]["actualizadas"] == 1
    dataframe = repository.to_dataframe().set_index("GUIA")
    assert dataframe.loc["100000000000", "ESTADO"] == "D"
    assert dataframe.loc["100000000000", "CAUSAL"] == "10"


def test_registrar_novedades_corrige_causal_de_guia_ya_en_devolucion(tmp_path: Path) -> None:
    # Si una guia ya quedo en D sin causal (por ejemplo editada a mano en
    # Zona de Trabajo), el operador debe poder corregir la causal volviendo
    # a registrar la devolucion, aunque ya no este en estado R.
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.update_tracking_fields("100000000000", "KEVIN", "D", "")

    resultado = registrar_novedades(
        repository,
        "KEVIN",
        "2026-06-09",
        ro_texto="",
        n_texto="",
        d_texto="100000000000 10",
    )

    assert resultado["d"]["actualizadas"] == 1

    dataframe = repository.to_dataframe().set_index("GUIA")
    assert dataframe.loc["100000000000", "ESTADO"] == "D"
    assert dataframe.loc["100000000000", "CAUSAL"] == "10"


def test_registrar_novedades_funciona_despues_de_cerrar_el_dia(tmp_path: Path) -> None:
    # Al cerrar el dia, cerrar_dia_operador mueve las guias que quedaron en R
    # a E (recaudada). El operador debe poder seguir gestionando novedades
    # sobre esas guias sin reabrir su cierre individual ya guardado.
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001")
    fecha = hoy_colombia().isoformat()

    cerrar_dia(repository, "KEVIN", fecha, bancos=0, nequi=0, envia=0)
    cierre_previo = repository.obtener_cierre(fecha, "KEVIN")

    resultado = registrar_novedades(
        repository,
        "KEVIN",
        fecha,
        ro_texto="100000000000",
        n_texto="",
        d_texto="100000000001 10",
    )

    assert resultado["ro"] == {"recibidas": 1, "actualizadas": 1}
    assert resultado["d"]["actualizadas"] == 1

    dataframe = repository.to_dataframe().set_index("GUIA")
    assert dataframe.loc["100000000000", "ESTADO"] == "RO"
    assert dataframe.loc["100000000001", "ESTADO"] == "D"
    assert dataframe.loc["100000000001", "CAUSAL"] == "10"

    # El cierre individual ya guardado no se altera por las novedades posteriores.
    assert repository.obtener_cierre(fecha, "KEVIN") == cierre_previo


def test_revertir_cierre_restaura_guias_y_elimina_registro(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001")
    fecha = hoy_colombia().isoformat()
    cerrar_dia(repository, "KEVIN", fecha, bancos=0, nequi=0, envia=0)

    resultado = revertir_cierre(repository, "KEVIN", fecha)

    assert resultado["guias_revertidas"] == 2
    assert resultado["cierre_eliminado"] is True
    assert repository.obtener_cierre(fecha, "KEVIN") is None
    dataframe = repository.to_dataframe()
    assert set(dataframe["ESTADO"].tolist()) == {"R"}


def test_cerrar_dia_calcula_resumen_y_persiste(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    repository.save_consolidated(build_dataframe("100000000002", "$ 30.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001\n100000000002")
    fecha = hoy_colombia().isoformat()
    registrar_novedades(repository, "KEVIN", fecha, ro_texto="100000000000", n_texto="", d_texto="")

    resumen = cerrar_dia(repository, "KEVIN", fecha, bancos=10_000, nequi=5_000, envia=0)

    assert resumen["gestionadas"] == 3
    assert resumen["ro"] == 1
    assert resumen["n"] == 0
    assert resumen["d"] == 0
    assert resumen["e"] == 2
    assert resumen["recaudado"] == 50_000
    assert resumen["efectivo"] == 35_000

    cierre = repository.obtener_cierre(fecha, "KEVIN")
    assert cierre["recaudado"] == 50_000
    assert cierre["efectivo"] == 35_000


def test_cerrar_dia_simular_no_persiste_ni_modifica_guias(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001")
    fecha = hoy_colombia().isoformat()

    resumen = cerrar_dia(repository, "KEVIN", fecha, bancos=0, nequi=0, envia=0, simular=True)

    assert resumen["gestionadas"] == 2
    assert resumen["e"] == 2
    assert resumen["recaudado"] == 30_000

    assert repository.obtener_cierre(fecha, "KEVIN") is None
    dataframe = repository.to_dataframe().set_index("GUIA")
    assert dataframe.loc["100000000000", "ESTADO"] == "R"
    assert dataframe.loc["100000000001", "ESTADO"] == "R"

    resumen_real = cerrar_dia(repository, "KEVIN", fecha, bancos=0, nequi=0, envia=0)
    assert resumen_real["recaudado"] == 30_000
    assert repository.obtener_cierre(fecha, "KEVIN") is not None


def test_recalcular_cierre_incluye_guias_asignadas_despues_del_cierre(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    registrar_salidas(repository, "MARGARITA", "100000000000")
    fecha = hoy_colombia().isoformat()

    resumen_inicial = cerrar_dia(repository, "MARGARITA", fecha, bancos=0, nequi=0, envia=0)
    assert resumen_inicial["gestionadas"] == 1
    assert resumen_inicial["e"] == 1
    assert resumen_inicial["recaudado"] == 10_000

    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    registrar_salidas(repository, "MARGARITA", "100000000001")
    repository.update_tracking_fields("100000000001", "MARGARITA", "E", "")

    resumen = recalcular_cierre(repository, "MARGARITA", fecha)

    assert resumen["gestionadas"] == 2
    assert resumen["e"] == 2
    assert resumen["recaudado"] == 30_000

    cierre = repository.obtener_cierre(fecha, "MARGARITA")
    assert cierre["recaudado"] == 30_000


def test_calcular_diferencia_caja() -> None:
    pendiente = calcular_diferencia_caja(50_000, {20_000: 1, 10_000: 1})
    assert pendiente["efectivo_contado"] == 30_000
    assert pendiente["diferencia"] == 20_000
    assert "Pendiente por entregar" in pendiente["nota"]

    sobrante = calcular_diferencia_caja(10_000, {10_000: 2})
    assert sobrante["diferencia"] == -10_000
    assert "Sobrante en caja" in sobrante["nota"]

    exacto = calcular_diferencia_caja(10_000, {10_000: 1})
    assert exacto["diferencia"] == 0
    assert exacto["nota"] == ""

    sin_denominaciones = calcular_diferencia_caja(5_000, None)
    assert sin_denominaciones["efectivo_contado"] == 0
    assert sin_denominaciones["diferencia"] == 5_000


def test_cerrar_dia_anota_diferencia_de_efectivo_contado(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001")
    fecha = hoy_colombia().isoformat()

    resumen_faltante = cerrar_dia(
        repository, "KEVIN", fecha, bancos=0, nequi=0, envia=0,
        denominaciones={50_000: 0, 10_000: 1},
    )
    assert resumen_faltante["efectivo"] == 30_000
    assert resumen_faltante["efectivo_contado"] == 10_000
    assert resumen_faltante["diferencia"] == 20_000
    assert "Pendiente por entregar" in resumen_faltante["nota"]

    resumen_exacto = cerrar_dia(
        repository, "KEVIN", fecha, bancos=0, nequi=0, envia=0,
        denominaciones={10_000: 1, 20_000: 1},
    )
    assert resumen_exacto["diferencia"] == 0
    assert resumen_exacto["nota"] == ""


def test_cerrar_dia_descuenta_gastos_y_adelanto_salario(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 20.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001")
    fecha = hoy_colombia().isoformat()

    resumen = cerrar_dia(
        repository, "KEVIN", fecha, bancos=0, nequi=0, envia=0,
        gastos=5_000, adelanto_salario=8_000,
    )

    assert resumen["recaudado"] == 30_000
    assert resumen["gastos"] == 5_000
    assert resumen["adelanto_salario"] == 8_000
    assert resumen["efectivo"] == 17_000

    cierre = repository.obtener_cierre(fecha, "KEVIN")
    assert cierre["gastos"] == 5_000
    assert cierre["adelanto_salario"] == 8_000


def test_guias_duplicadas_detecta_las_repetidas() -> None:
    from gestor_guias.operadores import guias_duplicadas

    assert guias_duplicadas(["100", "200", "100", "300", "200", "100"]) == ["100", "200"]


def test_guias_duplicadas_sin_repetidas_devuelve_vacio() -> None:
    from gestor_guias.operadores import guias_duplicadas

    assert guias_duplicadas(["100", "200", "300"]) == []


def test_registrar_salidas_no_registra_nada_si_hay_repetidas(tmp_path: Path) -> None:
    """Escanear dos veces el mismo paquete cuadraria el conteo pero no la carga."""
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000001", "Persona A"))

    resultado = registrar_salidas(repository, "PIPE", "100000000001\n100000000001")

    assert resultado["ok"] is False
    assert resultado["duplicadas"] == ["100000000001"]
    assert resultado["actualizadas"] == 0
    # La guia sigue como estaba: no se toco la base.
    assert repository.obtener_guia("100000000001")["operador"] != "PIPE"


def test_el_cero_inicial_no_disimula_una_repetida(tmp_path: Path) -> None:
    """`064108001` y `64108001` son la misma guia una vez normalizada a 12 digitos."""
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("64108001", "Persona A"))

    resultado = registrar_salidas(repository, "PIPE", "064108001\n64108001")

    assert resultado["duplicadas"] == ["000064108001"]


# ------------------------- Gastos con concepto ----------------------------

def test_normalizar_gastos_descarta_las_lineas_vacias() -> None:
    """El formulario manda siempre cinco filas, casi todas en blanco."""
    from gestor_guias.operadores import normalizar_gastos

    detalle = normalizar_gastos([
        {"concepto": "COMBUSTIBLE VAN", "valor": 50000},
        {"concepto": "", "valor": 0},
        {"concepto": "", "valor": ""},
    ])

    assert detalle == [{"concepto": "COMBUSTIBLE VAN", "valor": 50000}]


def test_normalizar_gastos_sube_el_concepto_a_mayusculas() -> None:
    from gestor_guias.operadores import normalizar_gastos

    detalle = normalizar_gastos([{"concepto": "cambio de aceite", "valor": "20000"}])

    assert detalle == [{"concepto": "CAMBIO DE ACEITE", "valor": 20000}]


def test_un_concepto_inventado_se_rechaza() -> None:
    """Si no, entraria basura a la contabilidad."""
    from gestor_guias.operadores import normalizar_gastos

    with pytest.raises(ValueError, match="no valido"):
        normalizar_gastos([{"concepto": "LO QUE SEA", "valor": 1000}])


def test_un_gasto_en_cero_o_negativo_se_rechaza() -> None:
    from gestor_guias.operadores import normalizar_gastos

    for valor in (0, -1000):
        with pytest.raises(ValueError, match="mayor que cero"):
            normalizar_gastos([{"concepto": "COMBUSTIBLE VAN", "valor": valor}])


def test_no_caben_mas_de_cinco_gastos() -> None:
    from gestor_guias.operadores import MAX_GASTOS, normalizar_gastos

    demasiados = [{"concepto": "COMBUSTIBLE VAN", "valor": 1000}] * (MAX_GASTOS + 1)

    with pytest.raises(ValueError, match="5 gastos"):
        normalizar_gastos(demasiados)


def test_el_total_de_gastos_sale_del_detalle(tmp_path: Path) -> None:
    """El total y el detalle no pueden discrepar, o el efectivo descuadra."""
    from gestor_guias.operadores import cerrar_dia

    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")

    resumen = cerrar_dia(
        repository, "PIPE", "2026-09-10", 0, 0, 0,
        gastos=999999,  # valor equivocado que debe ser ignorado
        gastos_detalle=[
            {"concepto": "COMBUSTIBLE VAN", "valor": 50000},
            {"concepto": "CAMBIO DE ACEITE", "valor": 20000},
        ],
    )

    assert resumen["gastos"] == 70000


def test_regenerar_el_cierre_no_borra_el_detalle(tmp_path: Path) -> None:
    """El admin regenera sin mandar detalle; no debe perderse en que se gasto."""
    from gestor_guias.operadores import cerrar_dia

    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")
    cerrar_dia(
        repository, "PIPE", "2026-09-10", 0, 0, 0,
        gastos_detalle=[{"concepto": "COMBUSTIBLE VAN", "valor": 50000}],
    )

    cerrar_dia(repository, "PIPE", "2026-09-10", 0, 0, 0, gastos=50000)

    guardado = repository.obtener_cierre("2026-09-10", "PIPE")
    assert guardado["gastos_detalle"] == [{"concepto": "COMBUSTIBLE VAN", "valor": 50000}]


def test_el_gasto_se_descuenta_del_efectivo_del_operador(tmp_path: Path) -> None:
    """Para que al repartidor no le salga descuadrada la caja."""
    from gestor_guias.operadores import cerrar_dia

    repository = GuiaRepository(tmp_path / "guias.db")
    repository.crear_operador("pipe", "hash", "PIPE")

    resumen = cerrar_dia(
        repository, "PIPE", "2026-09-10", bancos=0, nequi=0, envia=0,
        adelanto_salario=100000,
        gastos_detalle=[{"concepto": "COMBUSTIBLE VAN", "valor": 50000}],
    )

    assert resumen["efectivo"] == resumen["recaudado"] - 50000 - 100000


def test_los_conceptos_del_javascript_son_los_mismos_del_servidor() -> None:
    """El servidor rechaza un concepto que no este en su lista.

    Si alguien agrega uno solo en el frontend, el operador lo elige y el
    cierre falla al guardarse. Aqui se comprueba que las dos listas digan
    lo mismo.
    """
    import re

    fuente = (
        Path(__file__).resolve().parents[1] / "launcher" / "operadores.js"
    ).read_text(encoding="utf-8")
    bloque = re.search(r"const CONCEPTOS_GASTO = \[(.*?)\];", fuente, re.S)
    assert bloque, "no se encontro CONCEPTOS_GASTO en operadores.js"
    del_js = tuple(re.findall(r'"([^"]+)"', bloque.group(1)))

    assert del_js == CONCEPTOS_GASTO


def _repartidor_con_tres_guias(tmp_path: Path) -> GuiaRepository:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    repository.save_consolidated(build_dataframe("100000000001", "$ 0"))
    repository.save_consolidated(build_dataframe("100000000002", "$ 30.000"))
    registrar_salidas(repository, "KEVIN", "100000000000\n100000000001\n100000000002")
    registrar_novedades(repository, "KEVIN", "2026-06-09", "", "100000000002", "")
    return repository


def test_tablero_antes_del_cierre_muestra_reparto_y_novedades(tmp_path: Path) -> None:
    repository = _repartidor_con_tres_guias(tmp_path)

    tablero = tablero_del_dia(repository, "KEVIN", "2026-06-09")

    # Antes del cierre las entregadas van en cero: la guia pasa a E al cerrar.
    assert tablero["en_reparto"] == 2
    assert tablero["por_recaudar"] == 10_000
    assert tablero["con_cobro_en_reparto"] == 1
    assert tablero["entregadas"] == 0
    assert tablero["recaudado"] == 0
    assert (tablero["novedades"], tablero["ro"], tablero["n"], tablero["d"]) == (1, 0, 1, 0)
    assert tablero["cerrado"] is False
    assert tablero["cierre"] is None


def test_tablero_despues_del_cierre_cuadra_con_el_cierre(tmp_path: Path) -> None:
    repository = _repartidor_con_tres_guias(tmp_path)
    resumen = cerrar_dia(repository, "KEVIN", "2026-06-09", bancos=4_000, nequi=0, envia=0)

    tablero = tablero_del_dia(repository, "KEVIN", "2026-06-09")

    assert tablero["en_reparto"] == 0
    assert tablero["entregadas"] == resumen["e"] == 2
    assert tablero["recaudado"] == resumen["recaudado"] == 10_000
    assert tablero["con_cobro_entregadas"] == 1
    assert tablero["novedades"] == 1
    assert tablero["cerrado"] is True
    assert tablero["cierre"]["bancos"] == 4_000
    assert tablero["cierre"]["efectivo"] == resumen["efectivo"] == 6_000


def test_tablero_sigue_contando_las_entregadas_archivadas(tmp_path: Path) -> None:
    repository = _repartidor_con_tres_guias(tmp_path)
    cerrar_dia(repository, "KEVIN", "2026-06-09", bancos=0, nequi=0, envia=0)
    repository.archivar_entregadas()

    tablero = tablero_del_dia(repository, "KEVIN", "2026-06-09")

    assert tablero["entregadas"] == 2
    assert tablero["recaudado"] == 10_000


def test_tablero_no_cambia_ninguna_guia(tmp_path: Path) -> None:
    repository = _repartidor_con_tres_guias(tmp_path)
    antes = repository.list_all()

    tablero_del_dia(repository, "KEVIN", "2026-06-09")

    assert repository.list_all() == antes
    assert repository.obtener_cierre("2026-06-09", "KEVIN") is None


def test_tablero_solo_cuenta_las_guias_del_operador(tmp_path: Path) -> None:
    repository = _repartidor_con_tres_guias(tmp_path)
    repository.save_consolidated(build_dataframe("100000000003", "$ 50.000"))
    registrar_salidas(repository, "PIPE", "100000000003")

    tablero = tablero_del_dia(repository, "KEVIN", "2026-06-09")

    assert tablero["en_reparto"] == 2
    assert tablero["por_recaudar"] == 10_000
# --- Novedades sobre guias de cualquier repartidor --------------------------
#
# Pedido del usuario: el repartidor reporta una novedad sobre una guia que no
# esta en su salida (p. ej. de bodega), queda registrado quien la gestiono, y
# el informe de salida y el cierre del dia NO cambian.

from gestor_guias.operadores import parse_novedades_libres, registrar_novedades_libres


def test_parse_novedades_libres_entiende_guia_novedad_causal_y_observacion() -> None:
    items, errores = parse_novedades_libres(
        "064108123 ro\n64108456, N cliente pide devolverla\n\n064108789 D 10 ya no la recibe"
    )

    assert errores == []
    assert items == [
        {"guia": "000064108123", "estado": "RO", "causal": "", "observacion": ""},
        {"guia": "000064108456", "estado": "N", "causal": "", "observacion": "cliente pide devolverla"},
        {"guia": "000064108789", "estado": "D", "causal": "10", "observacion": "ya no la recibe"},
    ]


def test_parse_novedades_libres_rechaza_lineas_mal_escritas() -> None:
    texto = "064108123\n064108124 X\n064108125 D\n064108125 D x1\n064108127 N\n64108127 RO"

    items, errores = parse_novedades_libres(texto)

    assert [item["guia"] for item in items] == ["000064108127"]
    # La ultima es la misma guia (sin el cero) con otra novedad: repetida.
    assert errores == ["064108123", "064108124 X", "064108125 D", "064108125 D x1", "64108127 RO"]


def _foto_del_dia(repository: GuiaRepository, operador: str, fecha: str) -> tuple:
    """Lo que leen el informe de salida y el cierre del dia de un repartidor."""
    salida = [g["guia"] for g in repository.guias_en_salida(operador, "R")]
    del_dia = sorted(
        (g["guia"], g["estado"], g["causal"], g["ingreso"])
        for g in repository.guias_de_operador(operador, fecha)
    )
    return salida, del_dia


def test_novedad_libre_no_cambia_la_guia_ni_el_informe_de_salida(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    for guia in ("100000000000", "100000000001", "100000000002", "100000000003"):
        repository.save_consolidated(build_dataframe(guia, "$ 10.000"))
    fecha = "2026-06-10"
    registrar_salidas(repository, "BODEGA", "100000000000")
    registrar_salidas(repository, "KEVIN", "100000000001\n100000000002")
    registrar_novedades(repository, "KEVIN", fecha, "", "", "100000000002 25")
    registrar_salidas(repository, "PIPE", "100000000003")
    antes_guias = repository.to_dataframe().to_dict(orient="records")
    antes_kevin = _foto_del_dia(repository, "KEVIN", fecha)
    antes_pipe = _foto_del_dia(repository, "PIPE", fecha)

    resultado = registrar_novedades_libres(
        repository, "PIPE", fecha,
        "100000000000 D 10 ya no la recibe\n100000000001 N\n100000000002 RO",
        usuario="pipe",
    )

    assert resultado["ok"]
    assert resultado["actualizadas"] == 3
    assert resultado["no_encontradas"] == []
    # La guia no cambia: ni operador, ni estado, ni causal, ni fecha de gestion.
    assert repository.to_dataframe().to_dict(orient="records") == antes_guias
    # Ni el informe de salida ni el dia de ningun repartidor cambian.
    assert _foto_del_dia(repository, "KEVIN", fecha) == antes_kevin
    assert _foto_del_dia(repository, "PIPE", fecha) == antes_pipe
    # Queda registrado quien la gestiono, con lo que tenia la guia.
    historial = repository.historial_novedades_guia("100000000000")
    assert len(historial) == 1
    assert historial[0]["operador"] == "PIPE"
    assert (historial[0]["novedad"], historial[0]["causal"]) == ("D", "10")
    assert historial[0]["observacion"] == "ya no la recibe"
    assert historial[0]["operador_asignado"] == "BODEGA"
    assert historial[0]["fecha_trabajo"] == fecha
    assert len(repository.novedades_guias_del_dia(fecha, "PIPE")) == 3


def test_el_historial_muestra_primero_al_ultimo_que_la_gestiono(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))

    registrar_novedades_libres(repository, "KEVIN", "2026-06-10", "100000000000 RO")
    registrar_novedades_libres(repository, "PIPE", "2026-06-11", "100000000000 N llamar al cliente")

    historial = repository.historial_novedades_guia("100000000000")
    assert [fila["operador"] for fila in historial] == ["PIPE", "KEVIN"]


def test_novedad_libre_acepta_archivadas_y_rechaza_inexistentes(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    hoy = hoy_colombia().isoformat()
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))
    registrar_salidas(repository, "KEVIN", "100000000000")
    cerrar_dia(repository, "KEVIN", hoy, 0, 0, 0)

    resultado = registrar_novedades_libres(
        repository, "PIPE", hoy, "100000000000 N cliente reclama\n999999999999 N"
    )

    assert resultado["ok"]
    assert resultado["actualizadas"] == 1
    assert resultado["no_encontradas"] == ["999999999999"]
    fila = repository.to_dataframe().set_index("GUIA").loc["100000000000"]
    # La entregada sigue entregada por KEVIN.
    assert (fila["OPERADOR"], fila["ESTADO"]) == ("KEVIN", "E")
    assert repository.historial_novedades_guia("100000000000")[0]["estado_guia"] == "E"
    assert repository.historial_novedades_guia("999999999999") == []


def test_novedad_libre_con_una_linea_mala_no_registra_nada(tmp_path: Path) -> None:
    repository = GuiaRepository(tmp_path / "guias.db")
    repository.save_consolidated(build_dataframe("100000000000", "$ 10.000"))

    resultado = registrar_novedades_libres(
        repository, "PIPE", "2026-06-10", "100000000000 RO\n100000000001 D"
    )

    assert not resultado["ok"]
    assert resultado["errores"] == ["100000000001 D"]
    assert repository.historial_novedades_guia("100000000000") == []


def test_la_zona_de_trabajo_muestra_la_ultima_novedad_sin_cambiar_la_guia(tmp_path: Path) -> None:
    """El administrador ve la novedad junto a la guia, que sigue igual."""
    import gestor_guias.launcher_server as ls

    repository = GuiaRepository(tmp_path / "guias.db")
    for guia in ("100000000000", "100000000001"):
        repository.save_consolidated(build_dataframe(guia, "$ 10.000"))
    registrar_salidas(repository, "BODEGA", "100000000000")
    antes = repository.list_all()
    registrar_novedades_libres(repository, "KEVIN", "2026-06-10", "100000000000 RO")
    registrar_novedades_libres(
        repository, "PIPE", "2026-06-11", "100000000000 D 10 ya no la recibe"
    )

    ls.REPOSITORY = repository
    filas = {fila["guia"]: fila for fila in ls.guias_con_novedad_registrada()}

    con_novedad = filas["100000000000"]
    assert con_novedad["novedad_registrada"] == "D 10"
    assert con_novedad["novedad_por"] == "PIPE"
    assert con_novedad["novedad_fecha"] == "2026-06-11"
    assert con_novedad["novedad_observacion"] == "ya no la recibe"
    assert con_novedad["operador"] == "BODEGA"
    assert filas["100000000001"]["novedad_registrada"] == ""
    # La guia en la base no cambia.
    assert repository.list_all() == antes
