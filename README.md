# Gestor de Guias Envia

Aplicacion local en Python para la oficina de Envia (Colvanes) que importa las planillas diarias de guias, las consolida en una base local, permite editar y hacer seguimiento de cada guia (operador, estado, causal), gestiona la operacion de los repartidores y genera los informes y relaciones de cada dia.

Esta version agrega un **panel web local (launcher)** con dos zonas:

- **Zona del administrador**: importar planillas, exportar el consolidado, generar informes y abrir la Zona de Trabajo.
- **Zona de operadores**: cada repartidor inicia sesion, registra las guias que saca a reparto, reporta novedades y hace el cierre de recaudo del dia.

## Que hace

Automatiza el proceso diario de la oficina:

1. Descargar manualmente las planillas desde el sistema o el correo.
2. Importarlas al programa (uno o varios archivos `.xls` / `.xlsx`).
3. Leer las planillas y extraer solo las columnas necesarias.
4. Consolidar y conservar la informacion en una base local SQLite.
5. Actualizar guias repetidas por `GUIA` sin perder datos anteriores.
6. Mantener lo ya editado de `OPERADOR`, `ESTADO` y `CAUSAL`.
7. Dejar en el consolidado solo las guias con estado de movimiento `N`.
8. Exportar aparte los movimientos con estados distintos de `N`.
9. Generar el Excel final de trabajo (por ejemplo `09 junio.xlsx`).
10. Editar operador, estado y causal por guia o de forma masiva.
11. Operar el reparto: salidas, novedades y cierre de recaudo por operador.
12. Generar informes (general, por operador, recaudo) y la relacion CE/RR.
13. Borrar la informacion solo cuando el usuario lo confirma.

## Como ejecutarlo (Windows)

La forma recomendada es con los `.bat` incluidos:

| Archivo | Para que sirve |
| --- | --- |
| `INICIAR_GESTOR.bat` | Crea el entorno `.venv`, instala el programa y abre el **menu de consola** (importar, editar, exportar, informes, borrar). Ejecutalo la primera vez. |
| `PANEL.bat` | Abre el **panel web** (administrador + operadores) en el navegador. |
| `ABRIR_EDITOR.bat` | Abre directamente la **Zona de Trabajo** (editor de guias). |

El primer inicio crea `config/settings.toml` a partir de `config/settings.example.toml` e instala las dependencias si hace falta.

### Panel web

`PANEL.bat` levanta un servidor local (`http://127.0.0.1:8765/`) y abre el navegador:

- **Administrador** (`/`): importar, exportar, generar informes y abrir la Zona de Trabajo.
- **Operadores** (`/operadores`): login por usuario y contrasena; salidas, novedades y cierre de recaudo.
- **Usuarios** (`/usuarios`): gestion de usuarios (solo administradores). El primer usuario que se crea debe ser `admin`.
- **Nómina y Contabilidad** (`/nomina-contabilidad`, solo administradores): módulos separados de **Empleados** (listado, nómina mensual con colillas de pago y liquidaciones laborales) y **Contratistas** (listado y pago por encomienda entregada, diario o semanal), más préstamos y adelantos y libro de caja (exportable a Excel). Las direcciones anteriores (`/nomina`, `/prestamos`, `/liquidaciones`, `/ingresos-egresos`) abren la pestaña correspondiente.

## Preparacion manual (opcional)

Si prefieres no usar los `.bat`:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy config\settings.example.toml config\settings.toml
```

## Linea de comandos

Todo el programa se maneja con `python -m gestor_guias.app <comando>`. El panel web simplemente llama a estos mismos comandos.

| Comando | Que hace |
| --- | --- |
| `importar <archivos...> [--fecha YYYY-MM-DD]` | Importa planillas descargadas y conserva lo existente. |
| `procesar-archivos <archivos...>` | Alias de `importar` (compatibilidad). |
| `consolidar [--fecha]` | Descarga adjuntos desde Gmail y genera el Excel (flujo automatico). |
| `exportar [--fecha]` | Reexporta el Excel desde la base local. |
| `editar` | Abre la Zona de Trabajo (editor Tkinter de operador/estado/causal). |
| `informes <archivo.xlsx> [--fecha]` | Genera informes desde un consolidado en Excel. |
| `informe-operador [--fecha]` | Informe por operador (Excel + PDF) desde la base. |
| `informe-dia [--fecha]` | Informe del dia desde la base. |
| `informe-recaudo [--fecha]` | Informe de recaudo diario. |
| `informe-relacion-ce-rr [--fecha]` | Relacion en PDF de guias CE y RR por operador. |
| `operador-crear --usuario --password --nombre [--rol operador\|admin]` | Crea o actualiza un usuario del panel. |
| `operador-listar` | Lista los usuarios registrados. |
| `operador-eliminar --usuario` | Elimina un usuario. |
| `borrar-datos --confirmar` | Borra toda la informacion guardada. |

Ejemplos:

```bash
python -m gestor_guias.app importar "ruta\planilla1.xls" "ruta\planilla2.xls" --fecha 2026-06-09
python -m gestor_guias.app editar
python -m gestor_guias.app informe-recaudo --fecha 2026-06-09
python -m gestor_guias.app operador-crear --usuario johan --password 1234 --nombre "JOHAN A. ORTIZ" --rol admin
```

En el editor puedes seleccionar varias guias con `Ctrl` o `Shift`, escribir `OPERADOR`, `ESTADO` y `CAUSAL`, aplicar a las seleccionadas, o pegar una lista de guias y aplicar a la lista.

## Arquitectura

```text
EXPRESANGIL/
├── config/
│   ├── settings.example.toml      # Plantilla de configuracion (settings.toml se ignora)
│   └── credentials.example.json   # Plantilla de credenciales de Gmail
├── data/                          # Ignorado por git (solo .gitkeep)
│   ├── attachments/               # Adjuntos descargados por fecha
│   ├── database/guias.db          # Base local SQLite
│   └── output/                    # Excel e informes generados
├── launcher/                      # Frontend del panel web (HTML/CSS/JS estatico)
│   ├── index.html / app.js / style.css            # Zona administrador
│   ├── operadores.html / .js / .css               # Zona operadores
│   └── usuarios.html / .js / .css                 # Gestion de usuarios
├── src/gestor_guias/
│   ├── app.py              # CLI (punto de entrada de todos los comandos)
│   ├── launcher_server.py  # Servidor HTTP del panel web (stdlib http.server)
│   ├── config.py           # Carga settings.toml (dataclasses)
│   ├── gmail_client.py     # Descarga de adjuntos desde Gmail (flujo consolidar)
│   ├── excel_processor.py  # Lectura/normalizacion/union de planillas
│   ├── repository.py       # Acceso a SQLite (guias, operadores, cierres)
│   ├── exporter.py         # Exportacion a Excel del consolidado
│   ├── reports.py          # Informes general, por operador y del dia
│   ├── recaudo.py          # Informe de recaudo diario
│   ├── relacion_ce_rr.py   # Relacion PDF de guias CE y RR
│   ├── operadores.py       # Logica de operadores: hash, salidas, novedades, cierre
│   └── editor_gui.py       # Editor Tkinter (Zona de Trabajo)
├── tests/                  # Pruebas con pytest
├── INICIAR_GESTOR.bat / PANEL.bat / ABRIR_EDITOR.bat
├── pyproject.toml
└── README.md
```

## Tecnologias

- **Python 3.12+** (usa `tomllib` y `zoneinfo` de la stdlib).
- **pandas** + **openpyxl** + **xlrd**: lectura y union de planillas y exportacion a Excel.
- **SQLite** (stdlib): base local de guias, operadores y cierres.
- **reportlab**: informes y relaciones en PDF.
- **http.server** (stdlib): servidor del panel web, sin frameworks.
- **Tkinter** (stdlib): editor de la Zona de Trabajo.
- **google-api-python-client** / **google-auth**: descarga de adjuntos desde Gmail (comando `consolidar`).
- **pytest**: pruebas.

## Modelo de datos (SQLite)

- **`guias`**: una fila por `GUIA` (clave primaria). Columnas del consolidado mas seguimiento (`operador`, `estado`, `causal`).
- **`operadores`**: `usuario` (PK), `password_hash` (PBKDF2-SHA256), `nombre`, `rol` (`operador` / `admin`).
- **`cierres_operador`**: cierre de recaudo por `(fecha, operador)`: gestionadas, conteos de estados, recaudado, bancos, nequi, envia y efectivo.

## Flujo de la operacion (operadores)

1. **Salidas**: el operador inicia sesion y registra (escaneando o pegando) las guias que saca a reparto. Pasan a estado `R`.
2. **Novedades**: durante el dia reporta guias `RO`, `N` o `D`.
3. **Cierre**: al final registra recaudo por banco, Nequi y Envia; el sistema calcula el efectivo y guarda el cierre del dia.

## Cierre diario (administrador)

Cada dia, al cerrar la oficina, el administrador debe verificar que el efectivo de todos los operadores cuadre antes de dar el dia por terminado:

1. Entrar a Inicio -> **"5. Cierre del dia general"**.
2. Escribir la **fecha del dia que se esta cerrando** (el campo se precarga con la fecha de hoy; corregirla si se cierra un dia distinto, por ejemplo el dia anterior).
3. Contar el efectivo fisico por denominacion y pulsar **"Verificar cierre general"**.
4. Revisar el desglose que muestra: total recaudado, total en bancos, total en Nequi, total en link Envia, total gastos, total prestamos/adelantos de salario, efectivo esperado, efectivo contado y la diferencia.
5. Si algun operador tiene datos incorrectos (por ejemplo porque le asignaron mas guias despues de haber cerrado, o se equivoco al escribir bancos/Nequi/gastos), usar **"6. Recalcular cierre de operador"** para corregirlo y volver a verificar el cierre general.

> El campo de fecha vacio se interpreta como "hoy": si se deja en blanco al revisar un dia anterior, el cierre general mostrara todo en cero.

## Estructura del consolidado diario

El archivo diario conserva exactamente estas columnas:

```text
PLANILLA  SERVICIO  GUIA  UNID  TIPO DE SERVICIO  DESTINATARIO
DIRECCION  MUNICIPIO  VALOR  OPERADOR  ESTADO  CAUSAL  F_INGRESO  F_ENTREGA
```

Reglas aplicadas desde los reportes descargados:

- `SERVICIO`: toma la marca `TG` (por ejemplo `RR`) cuando existe.
- `TIPO DE SERVICIO`: toma el tipo `PT`, `MT`, `DE`, etc.
- `GUIA`: se guarda sin guiones y sin cero inicial.
- `VALOR`: si es cero, se muestra como `$ -`.
- `F_INGRESO`: fecha en que se importa la planilla (se toma de `--fecha`, o la fecha de hoy por defecto). Es la fecha con la que se agrupan las guias y los informes.
- `F_ENTREGA`: queda vacia al consolidar; se diligencia a mano con la fecha de entrega.
- `OPERADOR`, `ESTADO` y `CAUSAL`: quedan vacios al consolidar.
- Solo se consolidan las filas con estado de movimiento `N`; las demas se guardan en `movimientos otros estado DD mes.xlsx`.

## Configuracion

`config/settings.toml` (creado a partir de `settings.example.toml`) define remitentes de Gmail, zona horaria, rutas de datos, columnas del consolidado, columnas editables y datos de la oficina (`nombre`, `admin_name`).

## Versionamiento y publicacion de artefactos

El programa se distribuye a las oficinas como un **instalador offline** (`GestorGuiasEnvia_Instalador.zip`): incluye el codigo, Python embebido y las librerias. Para versionarlo se usa **SemVer** (`MAYOR.MENOR.PARCHE`) y **GitHub Releases**; el zip **no** se sube al repositorio (queda en `dist/`, ignorado por git).

### Fuente unica de la version

La version vive solo en `pyproject.toml` (`[project].version`). Para una nueva entrega se sube ahi:

- **PARCHE** (`1.0.0 -> 1.0.1`): correcciones, sin cambios de uso.
- **MENOR** (`1.0.0 -> 1.1.0`): funciones nuevas compatibles.
- **MAYOR** (`1.0.0 -> 2.0.0`): cambios que rompen el flujo o el formato de datos.

### Pasos para publicar una version

1. Subir la version en `pyproject.toml` y commitear.
2. **Correr las pruebas y confirmar que estan en verde** (obligatorio antes de publicar):
   ```powershell
   .venv\Scripts\python.exe -m pytest
   ```
3. Construir el instalador (lee la version, estampa `VERSION`/`LEEME.txt` y nombra el zip):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
   # La primera vez o al cambiar dependencias, regenera las wheels offline:
   powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1 -RefreshWheels
   ```
   Genera `dist\GestorGuiasEnvia_Instalador_v<version>.zip`.
4. Etiquetar el commit con la version y subir el tag:
   ```powershell
   git tag -a v1.0.0 -m "Version 1.0.0"
   git push origin v1.0.0
   ```
5. Publicar la Release adjuntando el zip (requiere el [GitHub CLI](https://cli.github.com/) `gh`, instalado y autenticado con `gh auth login`):
   ```powershell
   gh release create v1.0.0 "dist\GestorGuiasEnvia_Instalador_v1.0.0.zip" --title "v1.0.0" --notes "Notas de la version"
   ```
   Alternativa sin CLI: crear la Release desde la web de GitHub y arrastrar el zip.

> Requisito del build: `dist\GestorGuiasEnvia_Instalador\herramientas\` debe tener el instalador offline de Python (`python-*-amd64.exe`, se descarga una vez a mano) y la carpeta `wheels\` (la genera `-RefreshWheels`).

## Seguridad y control de versiones

- La base de datos local (`data/database/guias.db`) no se borra al importar; solo con `borrar-datos --confirmar`.
- Quedan **fuera del control de versiones**: `config/settings.toml`, `config/credentials.json`, `config/token.json`, todo `data/`, `*.egg-info/` y artefactos de Python (`.venv/`, `__pycache__/`, `*.pyc`).
- En un clon nuevo hay que copiar `config/settings.example.toml` a `config/settings.toml` antes de ejecutar.
