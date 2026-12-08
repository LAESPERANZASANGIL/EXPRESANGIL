"""Importar las fichas de los empleados (cedula, nombre completo, cargo, salario).

Sirve para cargar de una vez los datos que ya estan en una nomina hecha por
fuera (por ejemplo la de Excel o PDF del contador) sin digitarlos uno por uno.

Se hace en dos pasos y nada se escribe en el primero:

1. `vista_previa()` lee el archivo y propone a quien corresponde cada fila
   (por cedula, o por nombre si la cedula aun no esta en el sistema) y que
   campos cambiarian.
2. `aplicar()` guarda solo las filas que el administrador confirmo.

**El nombre del sistema no se toca**: es la clave con la que la persona
aparece en la columna OPERADOR de las planillas de Envia y en su historial.
Lo que falta del nombre completo se guarda en `apellidos`, que es lo que la
pantalla muestra a continuacion del nombre.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from pathlib import Path

import pandas as pd

from .liquidaciones import CONTRATO_NOMINA, CONTRATOS_VALIDOS
from .operadores import hash_password
from .repository import GuiaRepository

# Encabezados aceptados para cada dato (sin tildes y en mayuscula).
COLUMNAS = {
    "documento": ("DOCUMENTO", "CEDULA", "C.C.", "CC", "IDENTIFICACION", "NUMERO DE DOCUMENTO"),
    "nombre_completo": ("NOMBRE COMPLETO", "EMPLEADO", "NOMBRE", "NOMBRES Y APELLIDOS"),
    "cargo": ("CARGO",),
    "salario_base": ("SALARIO BASICO", "SALARIO BASE", "SALARIO"),
    "auxilio_transporte": ("AUXILIO DE TRANSPORTE", "AUX. TRANSP.", "AUX TRANSP", "AUXILIO TRANSPORTE", "AUXILIO"),
    "tipo_contrato": ("TIPO DE CONTRATO", "TIPO CONTRATO", "CONTRATO"),
    "celular": ("CELULAR", "TELEFONO"),
    "fecha_ingreso": ("FECHA DE INGRESO", "FECHA INGRESO", "INGRESO"),
}

CAMPOS_FICHA = ("cedula", "apellidos", "cargo", "salario_base", "auxilio_transporte", "tipo_contrato", "celular", "fecha_ingreso")


def sin_tildes(texto: object) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in texto if not unicodedata.combining(c)).upper().strip()


def palabras(texto: object) -> list[str]:
    return [p for p in re.split(r"\s+", sin_tildes(texto)) if p]


def normalizar_documento(valor: object) -> str:
    """'91.073.153' -> '91073153'; 'PPT-5999563' -> 'PPT5999563'."""
    texto = str(valor or "").strip()
    if re.fullmatch(r"\d+\.0", texto):  # Excel lo leyo como numero
        texto = texto[:-2]
    return re.sub(r"[^0-9A-Za-z]", "", texto).upper()


def _pesos(valor: object) -> int | None:
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    if isinstance(valor, (int, float)):
        return int(round(valor))
    digitos = re.sub(r"[^\d]", "", str(valor).split(",")[0])
    return int(digitos) if digitos else None


def leer_fichas(ruta: Path) -> list[dict]:
    """Lee un .xlsx, .xls o .csv con una fila por empleado."""
    ruta = Path(ruta)
    if ruta.suffix.lower() == ".csv":
        tabla = pd.read_csv(ruta, dtype=str, sep=None, engine="python")
    else:
        tabla = pd.read_excel(ruta, dtype=object)
    encabezados = {sin_tildes(c): c for c in tabla.columns}
    ubicadas = {}
    for campo, opciones in COLUMNAS.items():
        for opcion in opciones:
            if opcion in encabezados:
                ubicadas[campo] = encabezados[opcion]
                break
    if "nombre_completo" not in ubicadas:
        raise ValueError("El archivo necesita una columna NOMBRE COMPLETO (o EMPLEADO).")

    fichas = []
    for _, fila in tabla.iterrows():
        nombre = str(fila[ubicadas["nombre_completo"]] or "").strip()
        if not nombre or nombre.lower() == "nan" or sin_tildes(nombre).startswith("TOTAL"):
            continue
        ficha = {"nombre_completo": re.sub(r"\s+", " ", nombre).upper()}
        for campo, columna in ubicadas.items():
            if campo == "nombre_completo":
                continue
            valor = fila[columna]
            if valor is None or (isinstance(valor, float) and pd.isna(valor)) or str(valor).strip() in ("", "nan"):
                continue
            if campo in ("salario_base", "auxilio_transporte"):
                numero = _pesos(valor)
                if numero is not None:
                    ficha[campo] = numero
            elif campo == "documento":
                ficha["documento"] = str(valor).strip().removesuffix(".0")
            elif campo == "fecha_ingreso":
                ficha[campo] = pd.to_datetime(valor, dayfirst=True).date().isoformat()
            elif campo == "tipo_contrato":
                tipo = sin_tildes(valor).replace("NÓMINA", "NOMINA")
                ficha[campo] = "SERVICIOS" if "SERVICIO" in tipo else CONTRATO_NOMINA
            else:
                ficha[campo] = str(valor).strip().upper() if campo == "cargo" else str(valor).strip()
        fichas.append(ficha)
    return fichas


def _nombre_completo(empleado: dict) -> str:
    return " ".join(p for p in (empleado.get("nombre"), empleado.get("apellidos")) if p)


def sugerir_empleado(ficha: dict, empleados: list[dict]) -> tuple[dict | None, str]:
    """A quien del sistema corresponde la fila, y por que."""
    documento = normalizar_documento(ficha.get("documento"))
    if documento:
        for e in empleados:
            if normalizar_documento(e.get("cedula")) == documento:
                return e, "misma cédula"
    del_archivo = palabras(ficha["nombre_completo"])
    # Todo lo que el sistema sabe del nombre esta dentro del nombre del archivo.
    candidatos = [e for e in empleados if palabras(_nombre_completo(e))
                  and set(palabras(_nombre_completo(e))) <= set(del_archivo)]
    if len(candidatos) > 1:
        # Gana el que coincide en mas palabras; si empatan, no se adivina.
        candidatos.sort(key=lambda e: len(palabras(_nombre_completo(e))), reverse=True)
        if len(palabras(_nombre_completo(candidatos[0]))) == len(palabras(_nombre_completo(candidatos[1]))):
            return None, "varios empleados con un nombre parecido: elija a mano"
    if candidatos:
        return candidatos[0], "mismo nombre"
    return None, "no se encontró en el sistema"


def apellidos_para(empleado: dict, ficha: dict) -> str | None:
    """Lo que falta del nombre completo, si el nombre del sistema es su comienzo.

    'ALEJANDRO' + 'ALEJANDRO ACUÑA SÁNCHEZ' -> 'ACUÑA SÁNCHEZ'. Si el nombre del
    sistema no es el comienzo del archivo no se adivina: devuelve None.
    """
    base = palabras(empleado.get("nombre"))
    originales = ficha["nombre_completo"].split()
    if [sin_tildes(p) for p in originales[: len(base)]] != base:
        return None
    return " ".join(originales[len(base):])


def ficha_resultante(empleado: dict, ficha: dict) -> dict:
    """Los datos laborales que quedarian: lo del archivo sobre lo que ya habia."""
    nueva = {campo: empleado.get(campo) for campo in CAMPOS_FICHA}
    if ficha.get("documento"):
        nueva["cedula"] = ficha["documento"]
    apellidos = apellidos_para(empleado, ficha)
    if apellidos is not None:
        nueva["apellidos"] = apellidos
    for campo in ("cargo", "salario_base", "auxilio_transporte", "tipo_contrato", "celular", "fecha_ingreso"):
        if campo in ficha:
            nueva[campo] = ficha[campo]
    return nueva


ETIQUETAS = {
    "cedula": "Cédula", "apellidos": "Apellidos", "cargo": "Cargo", "salario_base": "Salario",
    "auxilio_transporte": "Auxilio", "tipo_contrato": "Contrato", "celular": "Celular", "fecha_ingreso": "Ingreso",
}


def cambios(empleado: dict, ficha: dict) -> list[dict]:
    nueva = ficha_resultante(empleado, ficha)
    return [
        {"campo": ETIQUETAS[c], "antes": empleado.get(c) if empleado.get(c) not in (None, "") else "", "despues": nueva[c]}
        for c in CAMPOS_FICHA
        if str(nueva[c] if nueva[c] is not None else "") != str(empleado.get(c) if empleado.get(c) is not None else "")
    ]


def vista_previa(repository: GuiaRepository, ruta: Path) -> list[dict]:
    empleados = repository.listar_empleados_nomina()
    filas = []
    for indice, ficha in enumerate(leer_fichas(ruta)):
        empleado, motivo = sugerir_empleado(ficha, empleados)
        aviso = ""
        if empleado and apellidos_para(empleado, ficha) is None:
            aviso = (f"En el sistema se llama «{empleado['nombre']}», que no es el comienzo del nombre del archivo: "
                     "el nombre no se cambia (edítelo a mano si hace falta).")
        filas.append({
            "indice": indice,
            "ficha": ficha,
            "usuario": empleado["usuario"] if empleado else "",
            "motivo": motivo,
            "aviso": aviso,
            "cambios": cambios(empleado, ficha) if empleado else [],
        })
    return filas


def usuario_libre(repository: GuiaRepository, nombre_completo: str) -> str:
    partes = [re.sub(r"[^a-z]", "", sin_tildes(p).lower()) for p in nombre_completo.split()]
    partes = [p for p in partes if p]
    base = (partes[0][:1] + (partes[2] if len(partes) > 2 else partes[-1]))[:20] if partes else "empleado"
    usuario, n = base, 1
    while repository.obtener_operador(usuario):
        n += 1
        usuario = f"{base}{n}"
    return usuario


def aplicar(repository: GuiaRepository, filas: list[dict]) -> dict:
    """Guarda las filas confirmadas. `usuario` vacio crea a la persona.

    Devuelve cuantos se actualizaron y los usuarios creados (con una clave
    al azar que el administrador cambia en el Modulo Usuarios).
    """
    por_usuario = {e["usuario"]: e for e in repository.listar_empleados_nomina()}
    # Primero se revisa todo: un error en la fila 7 no debe dejar guardadas las 6 primeras.
    usados, nombres_nuevos = set(), set()
    for fila in filas:
        ficha = fila["ficha"]
        if not str(ficha.get("nombre_completo") or "").strip():
            raise ValueError("Hay una ficha sin nombre.")
        if ficha.get("tipo_contrato") and ficha["tipo_contrato"] not in CONTRATOS_VALIDOS:
            raise ValueError(f"Contrato no valido en {ficha['nombre_completo']}.")
        for campo in ("salario_base", "auxilio_transporte"):
            if campo in ficha:
                int(ficha[campo] or 0)  # ValueError si no es un entero
        usuario = str(fila.get("usuario") or "").strip()
        if usuario:
            if usuario not in por_usuario:
                raise ValueError(f"No existe el usuario '{usuario}'.")
            if usuario in usados:
                raise ValueError(f"Dos fichas apuntan a la misma persona ({por_usuario[usuario]['nombre']}).")
            usados.add(usuario)
            continue
        nombre = ficha["nombre_completo"].upper()
        if repository.obtener_operador_por_nombre(nombre) or nombre in nombres_nuevos:
            raise ValueError(f"Ya hay una persona llamada '{nombre}': elíjala en la lista en lugar de crearla.")
        nombres_nuevos.add(nombre)

    actualizados, creados = 0, []
    for fila in filas:
        ficha = fila["ficha"]
        usuario = str(fila.get("usuario") or "").strip()
        if usuario:
            repository.actualizar_datos_empleado(usuario, ficha_resultante(por_usuario[usuario], ficha))
            actualizados += 1
            continue
        nombre = ficha["nombre_completo"].upper()
        usuario = usuario_libre(repository, nombre)
        datos = {
            "cedula": ficha.get("documento", ""),
            "cargo": ficha.get("cargo", ""),
            "salario_base": ficha.get("salario_base", 0),
            "auxilio_transporte": ficha.get("auxilio_transporte", 0),
            "tipo_contrato": ficha.get("tipo_contrato", CONTRATO_NOMINA),
            "celular": ficha.get("celular", ""),
            "fecha_ingreso": ficha.get("fecha_ingreso", ""),
        }
        repository.crear_empleado(usuario, hash_password(secrets.token_urlsafe(12)), nombre, datos)
        creados.append({"usuario": usuario, "nombre": nombre})
    return {"actualizados": actualizados, "creados": creados}
