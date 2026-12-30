# CLAUDE.md

Guia para trabajar en este repositorio. El proyecto esta en espanol; se desarrolla en Windows y corre en produccion en un VPS Linux.

## Que es

Gestor diario de guias de la oficina de Envia (Colvanes) en San Gil. Importa planillas Excel descargadas a mano, las consolida en SQLite, permite editar/seguir cada guia, gestiona la operacion de los repartidores (salidas, novedades, cierre de recaudo) y genera informes en Excel/PDF. Incluye un panel web servido desde la stdlib.

**Produccion**: VPS en `https://expresangil.cloud`, servicio systemd `gestor-guias.service` desde `/root/gestor_guias`.

## Como correr y probar

- **Entorno local**: Windows + PowerShell. El interprete vive en `.venv\Scripts\python.exe`.
- **Setup inicial**: doble clic en `INICIAR_GESTOR.bat` (crea `.venv`, instala con `pip install -e .`, copia `settings.toml`). Manual: `pip install -e ".[dev]"`.
- **Tests**: `.venv\Scripts\python.exe -m pytest` (config en `pyproject.toml`: `pythonpath=["src"]`, `testpaths=["tests"]`). Hoy son 574 tests (18 se saltan sin Postgres; 43 mas sin navegador).
- **CLI**: `python -m gestor_guias.app <comando>` — la fachada de negocio. Comandos: `consolidar`, `importar`, `procesar-archivos`, `exportar`, `informes`, `borrar-datos`, `informe-operador`, `informe-salidas`, `informe-entregas`, `informe-dia`, `informe-relacion-ce-rr`, `informe-devoluciones`, `informe-mensual`, `operador-crear`, `operador-listar`, `operador-eliminar`, `respaldo-externo`, `migrar-a-supabase`.
- **Panel web**: `PANEL.bat` -> `python -m gestor_guias.launcher_server` -> `http://127.0.0.1:8765/`.

### Despliegue en el VPS (manual, por SSH)

```bash
cd /root/gestor_guias
git fetch origin main
git reset --hard origin/main
systemctl restart gestor-guias.service
```

Las **sesiones sobreviven al reinicio** desde que viven en la tabla `sesiones`, asi que desplegar ya no expulsa a nadie. Aun asi conviene hacerlo fuera del horario de operacion: el servicio queda unos segundos abajo y una peticion en curso (un informe, un cierre) se corta.

Tras un cambio de frontend hay que recargar con **Ctrl+F5**: el navegador conserva el `.js` y el `.css` viejos y la pagina parece no haber cambiado.

## Arquitectura (importante para no romper nada)

- **`app.py`** es la CLI con `argparse`. Toda accion (importar, exportar, informes, operadores) es un subcomando aqui.
- **`launcher_server.py`** es el panel web: handler HTTP (`http.server`, sin frameworks). `run_command` ejecuta la orden de la CLI **dentro del mismo proceso** (`app.main(args)`), no por `subprocess`: arrancar un Python nuevo costaba ~0,8 s de importaciones antes de calcular nada (0,84 s -> 0,09 s por informe, medido). Un **candado** serializa esas ordenes, porque `main()` escribe en la salida estandar, que es del proceso entero y dos informes a la vez se mezclarian el texto; se capturan `SystemExit` (argparse) y cualquier excepcion, para que un fallo llegue legible al panel en vez de tumbar el hilo. Las rutas de administrador estan en **`RUTAS_ADMIN`** y se comprueban **una sola vez** al entrar, no en cada bloque (antes el mismo control se repetia 49 veces, y bastaba olvidarlo en una ruta para abrirla). `_do_POST` reparte entre siete metodos por tema (`_post_trabajo_e_informes`, `_post_sesion_y_operacion`, `_post_admin_cierres`, `_post_prestamos_y_caja`, `_post_nomina_y_liquidaciones`, `_post_informes_mensuales`, `_post_ruta_de_reparto`); cada uno devuelve `True` si la ruta era suya, y el orden se conserva. `tests/test_rutas_panel.py` recorre **las 90 rutas** (11 GET y 79 POST): que existan, que las 67 de administrador rechacen al operador y que solo tres sean publicas a proposito. Invoca directamente `operadores.py` + `repository.py` para login, salidas, novedades, cierres y acciones de admin. Las sesiones viven en la tabla `sesiones` (cookie `session`) y **sobreviven a un reinicio**: de la cookie se guarda solo el hash SHA-256, porque los respaldos salen del servidor y una copia no debe entregar sesiones vivas. Vencen a las 12 horas (`SESSION_MAX_EDAD_SEGUNDOS`), medidas contra el reloj y no con `time.monotonic()`, que se reinicia con el proceso. El hilo de respaldo barre las vencidas. Tambien arranca el hilo de respaldo periodico.
- **`launcher/`** es frontend estatico (HTML/CSS/JS plano, sin build). Se sirve desde `STATIC_FILES` en `launcher_server.py`; **si agregas un archivo nuevo hay que registrarlo en ese diccionario** o devuelve 404.
- **`launcher/avisos.js`** lo cargan **todas** las pantallas del panel, antes de su propio `.js`: trae `mostrarAviso`, `mostrarLog` y `mostrarDescargas`, que antes estaban copiadas en cada archivo. **No volver a definirlas en una pagina**: se duplicarian y la ultima ganaria.
  - No hay recuadro de resultados: el mensaje sale como **aviso flotante**. Los de exito e info se van solos a los 4 segundos; los de **error se quedan** con un boton de cerrar, porque hay que poder leerlos con calma (antes ese era el papel del recuadro).
  - `mostrarDescargas` **dispara la descarga sola**, sin boton: crea un `<a download>` oculto, lo pulsa y lo quita. Varios archivos salen separados 400 ms, porque el navegador bloquea descargas simultaneas.
  - Hay pruebas en Chromium (`test_avisos_navegador.py`) que recorren las once pantallas: ninguna conserva el recuadro y en todas existen las tres funciones.
- **`config.py`** carga `config/settings.toml` con `tomllib` a dataclasses congeladas (`Settings`). Rutas relativas se resuelven contra la raiz del repo (`BASE_DIR`).
- **`repository.py`** es el unico acceso a SQLite. `initialize()` hace migracion ligera (crea tablas y agrega columnas faltantes).
- **`excel_processor.py`** lee/normaliza/une planillas. `normalize_guide` quita guiones y cero inicial — es la forma canonica de la guia en toda la app.
- **`reports.py`** centraliza constantes y utilidades compartidas: `ESTADO_RECAUDO = "E"`, `DENOMINACIONES`, `value_to_number`, `normalize_dataframe`, `filter_by_date`, `apply_report_format`. `recaudo.py`, `relacion_ce_rr.py`, `devoluciones.py` y `operadores.py` importan de aqui — no dupliques esas utilidades.
- **`operadores.py`**: hashing PBKDF2-SHA256, parseo de guias pegadas (`parse_guides`) y la maquina de estados de la operacion. Importa de `reports.py`, nunca al reves (evitar import circular; por eso `DENOMINACIONES` esta duplicada con comentario).
- **`consulta_publica.py`**: la raiz `/` del dominio es publica para que el cliente final consulte su guia. El panel interno vive en `/panel`. `describir_estado(guia, operador, oficina)` arma el mensaje: si la guia esta en reparto (`R`) informa el nombre y el celular del repartidor; si sigue en la oficina da la direccion y el telefono de `[oficina]` en `settings.toml` (`direccion`, `telefono`). El celular sale de la columna `celular` de `operadores`, que se llena en Modulo Usuarios -> Datos laborales del empleado.

### Tablas SQLite

| Tabla | PK | Para que |
|---|---|---|
| `guias` | `guia` | Zona de trabajo: guias vivas del dia |
| `guias_archivo` | `guia` | Historico de entregadas archivadas al cerrar el dia |
| `operadores` | `usuario` | Usuarios/empleados: `rol`, documentos, `celular` (se le muestra al cliente) y datos laborales (`apellidos`, `fecha_ingreso`, `fecha_retiro`, `tipo_contrato`, `salario_base`, `auxilio_transporte`, `valor_encomienda`) |
| `cierres_operador` | `fecha, operador` | Cierre diario por repartidor (incluye `denominaciones` y `gastos_detalle` en JSON) |
| `cierres_generales` | `fecha` | Conteo de billetes del cierre general de la oficina |
| `prestamos` | `id` | Prestamos (2% mensual) y adelantos de nomina |
| `prestamo_abonos` | `id` | Abonos aplicados a cada prestamo o adelanto |
| `nomina` | `periodo, empleado` | Liquidacion mensual por empleado |
| `liquidaciones_semanales` | `semana_inicio, empleado` | Pago semanal de contratistas por encomienda |
| `liquidaciones_diarias` | `fecha, empleado` | Pago diario de contratistas por encomienda |
| `liquidaciones_laborales` | `id` | Liquidacion definitiva al retirar a un empleado |
| `sesiones` | `token_hash` | Sesiones del panel, para que sobrevivan a un reinicio |
| `movimientos` | `id` | Ingresos y egresos digitados (libro de caja de la oficina) |
| `novedades_nomina` | `id` | Incapacidades, permisos no remunerados y suspensiones de los empleados de NOMINA |
| `geocodificacion` | `clave` | Donde queda cada direccion en el mapa (`exactitud`: manual, entrega, google, cruce, aproximada, sin_ubicar) |
| `geocodificacion_vias` | `clave` | Trazo de cada via segun OpenStreetMap, para calcular cruces sin volver a consultarlo |

**Renombrar a un empleado**: `guias`, `guias_archivo`, `cierres_operador`, `prestamos`, `nomina`, `liquidaciones_semanales`, `liquidaciones_diarias`, `liquidaciones_laborales` y `novedades_nomina` guardan el **nombre** del empleado como texto, no su `usuario`. Por eso el cambio de nombre pasa siempre por `repository.renombrar_operador()`, que arrastra esas nueve tablas en la misma transaccion y rechaza un nombre ya usado por otro. Nunca actualizar `operadores.nombre` a secas.

## Soporte de Supabase (listo, pero NO activo)

**La aplicacion corre sobre SQLite y esa es la decision vigente.** El soporte de Postgres/Supabase esta completo y probado, y conmutar toma diez minutos, pero no se usa. Conviene entender por que antes de reactivarlo.

**Por que se hizo**: las corrupciones repetidas de la base (`database disk image is malformed`). **Por que no se conmuto**: esa causa ya estaba resuelta. Eran 43 conexiones SQLite que no se cerraban, agotaban los descriptores del sistema y producian el `disk I/O error` que terminaba en corrupcion; se corrigio con `contextlib.closing`. Sumado a los respaldos fuera del servidor, el seguro que daba Supabase ya se tenia por otra via.

**El costo medido** (300 guias, contra Postgres local, extrapolando ~100 ms de ida y vuelta a Oregon):

| | SQLite | Supabase | Supabase reutilizando conexion |
|---|---|---|---|
| Abrir conexion | 0 ms | ~300 ms (TLS son 3 viajes) | 0 ms |
| Consultar | 0,4 ms | ~100 ms | ~100 ms |
| **Por cada clic** | **~5 ms** | **~400 ms** | **~100 ms** |

Cada operacion del panel abre **una sola** conexion y hace 1-2 consultas, asi que el costo no se multiplica por guia; pero esos 400 ms se pagan en cada clic. A eso se suma que sin internet la oficina no podria trabajar.

**Que hay listo, si algun dia se reactiva**:

- `supabase/migrations/0001_esquema_inicial.sql`: esquema espejo del de SQLite, **ya aplicado** al proyecto `EXPRESANGIL` (plan Pro). `0002_liquidaciones_diarias.sql` (tabla del pago diario de contratistas) `0003_operadores_activo.sql` (columna `activo`) y `0004_novedades_nomina.sql` (tabla de novedades y `nomina.dias_incapacidad`), `0005_novedades_guias.sql` `0006_geocodificacion.sql` (ruta de reparto) y `0007_fondo_cesantias.sql` **todavia no estan aplicadas**: aplicarlas antes de conmutar. Toda tabla nueva va en `TABLAS` (`supabase_db.py`) y en una migracion; `test_el_esquema_cubre_todas_las_tablas` lee todas las migraciones. Fechas como `TEXT` ISO porque toda la app las compara como texto; importes en `BIGINT`.
- **RLS activo y sin politicas en todas las tablas**: hay salarios, cedulas y prestamos, y Supabase publica las tablas por PostgREST con la clave anonima, que es publica por diseño. La app entra por conexion directa, que no pasa por RLS. **No desactivar RLS** para "que funcione algo": agregar politicas explicitas.
- `migrar-a-supabase` copia todas las tablas de `TABLAS` en una transaccion, sin tocar el origen, y muestra el cuadre. Conserva los ids con `OVERRIDING SYSTEM VALUE` y reajusta la secuencia con `setval`: sin eso los abonos colgarian de otro prestamo y el siguiente registro chocaria por id repetido.
- **La cadena de conexion va en `EXPRESANGIL_DB_DSN`, nunca en `settings.toml`**, que se versiona en GitHub y publicaria la contraseña.
- Desde el VPS hay que entrar por el **pooler** (`...pooler.supabase.com`): la conexion directa solo responde por IPv6. Por eso `abrir_postgres()` pasa `prepare_threshold=None`, porque el pooler en modo transaccion no admite sentencias preparadas.
- `psycopg` es una dependencia **opcional** (`pip install -e ".[supabase]"`) y se importa de forma diferida: sin el, todo lo demas funciona igual.

**`repository.py` habla los dos motores** y eso hay que respetarlo al tocarlo, aunque hoy solo se use SQLite:

- Nada de `rowid` ni de `PRAGMA` fuera de `initialize()` y los respaldos: no existen en Postgres. `initialize()` no hace nada en Postgres, porque alli el esquema lo gobierna `supabase/migrations/`.
- Para leer filas, `connection.consultar()` / `consultar_una()`, que devuelven diccionarios en ambos. `execute().fetchall()` entrega tuplas en psycopg y `fila["columna"]` revienta.
- Para el id recien insertado, `connection.insertar_devolviendo_id()`: `lastrowid` no existe en Postgres.
- **`Conexion` no soporta `with` a proposito**: en sqlite3 eso confirma pero **no cierra**, que es lo que corrompio la base. Se usa siempre `transaccion()`, que ademas cierra.

## Estados de guia (no inventar nuevos sin confirmar)

- `N`: movimiento normal — unico estado que entra al consolidado al importar.
- `R`: en reparto (salio con el operador). Constante `ESTADO_SALIDA` en `operadores.py`.
- `RO`, `N`, `D`: novedades capturadas en el dia (`D` lleva causal de 2 digitos).
- `E`: entregada/recaudada. Constante `ESTADO_RECAUDO` en `reports.py`.
- Operadores especiales sin estado asignado: `PLANILLADA` (aun sin repartidor) y `BODEGA` (no sale a reparto).
- **Las guias en `E` estan protegidas contra borrado**: no las elimina ninguna herramienta de la Zona de Trabajo. Solo salen con "Cerrar el dia" (pasan a `guias_archivo`) o con el boton explicito "Borrar guias del mes" en Entregas del Mes.

### Fechas: F_INGRESO vs F_ENTREGA

Distincion critica y fuente de varios bugs pasados:

- **`fecha` (F_INGRESO)**: dia en que la guia entro por planilla.
- **`ingreso` (F_ENTREGA)**: dia en que se gestiono (entrega o novedad). La sella `fecha_entrega()` solo para estados de `ESTADOS_GESTION`.

La operacion del repartidor, los cierres **y todos los informes del dia y del mes** se filtran por **F_ENTREGA**, no por fecha de planilla: una guia puede llegar un dia y entregarse otro. La utilidad compartida es `filter_by_gestion()` / `filter_by_gestion_mes()` en `reports.py` — **no** existe ya un filtro por F_INGRESO, a proposito: filtrar por planilla dejaba el informe del dia en que el repartidor trabajo en cero y le atribuia sus entregas al dia de la importacion, sin cuadrar contra el cierre.

Una guia en reparto (`R`) **todavia no se gestiono**: no tiene F_ENTREGA y no cuenta como gestionada en ningun informe, igual que en el cierre del repartidor (`gestionadas = len(guias_de_operador())`, que ya filtraba por F_ENTREGA).

**Los informes leen `guias` + `guias_archivo`**, con `repository.to_dataframe_con_archivo()`. Al "Cerrar el dia" las entregadas pasan al archivo y salen de `guias`: un informe que mire solo `guias` pierde justamente las entregas y deja el cierre con efectivo recaudado pero con `E` y `RECAUDADO` en cero. `to_dataframe()` (solo las vivas) se queda para la Zona de Trabajo, la exportacion y la simulacion del cierre del dia, que si deben ver nada mas lo vivo.

## Modulos del panel web

- **Inicio** (`/panel`): importar planillas, exportar, informes y cierre general del dia.
- **Zona de Trabajo** (`/zona-trabajo`, solo admin): tabla editable con busqueda, filtros estilo Excel, orden por VALOR, edicion individual y masiva, eliminacion, deshacer la ultima modificacion, reversar/regenerar cierres de operador, simular y ejecutar el cierre del dia.
- **Entregas del Mes** (`/entregas-mes`, solo admin): consulta de entregadas del mes (archivo + zona), buscador de guia, informes finales en Excel y PDF, informes de rendimiento mensual (por operador y de todos), y borrado de las guias del mes.

  **Devolver a la Zona de Trabajo** (pedido del usuario, 22-dic-2026): es la forma de corregir una guia de un dia **ya cerrado**. Cada fila que viene del archivo trae el boton *Devolver* (columna CORREGIR; el listado marca `archivada`), con doble confirmacion. `/api/admin/entregas-mes/devolver` -> `repository.devolver_a_zona()`, con respaldo antes y auditoria (`devolver-a-zona`): la guia sale de `guias_archivo` y vuelve a `guias` **tal cual** (estado `E`, operador y F_ENTREGA intactos), asi que los informes y el cierre no cambian hasta que el admin la edite en la Zona de Trabajo; si cambia el dinero, se regenera el cierre del repartidor. No pisa una guia que ya este viva en la zona (reimportada): esa se informa y queda en el archivo. Las entregadas de hoy dicen *En la zona*, porque se corrigen alli mismo.
- **Modulo Operadores** (`/operadores`): salidas, novedades y cierre del dia del repartidor.

  **Tablero "Mi dia"** (arriba del modulo, pedido del usuario): guias en reparto, entregadas y en novedad (RO/N/D) del repartidor, y un mensaje con el dinero del dia. **Solo lee** (`GET /api/operador/tablero?fecha=`, `tablero_del_dia()` en `operadores.py`): no cambia guias ni cierres. Usa las mismas consultas que el cierre para que cuadre con el: en reparto = `guias_en_salida(operador, R)`; entregadas y novedades = gestionadas ese dia por F_ENTREGA, **incluidas las archivadas** (`guias_gestionadas_con_archivo`), para que "Cerrar el dia" no las deje en cero; recaudado = suma de VALOR de las `E`. **Las entregadas se cuentan al cierre** (decision del usuario, 19-dic-2026: si el destinatario no recibe, la guia debe quedar en novedad sin dañar el cierre), asi que antes del cierre el mensaje dice cuanto **lleva por recaudar** (VALOR de lo que tiene en `R`) y despues, cuanto **recaudo** y como lo entrego (efectivo contado, bancos, Nequi, link Envia, gastos, adelanto). Las novedades a cualquier guia cuentan porque la guia queda a su nombre con F_ENTREGA de ese dia; el historial `novedades_guias` no se suma aparte. El operador ve solo lo suyo; el admin puede pedir otro con `?operador=`. Se refresca al entrar, al cambiar la fecha, tras salidas, novedades y cierre, y cada dos minutos.
  **Novedad a cualquier guia del sistema** (pedido del usuario): una caja aparte de las novedades del dia, para guias que **no** estan en la salida del repartidor (de bodega, planilladas o de otro). Desde el 29-dic-2026 (pedido del usuario) **solo ofrece Devoluciones (D)**, con un cuadro igual al de "2. Novedades del dia": una guia por linea con su causal de 2 digitos y observacion opcional (`064108789 10 ya no la recibe`). `leerDevolucionesLibres()` (`operadores.js`) arma con el la linea `guia D causal [observacion]` que lee el servidor (`parse_novedades_libres`, que sigue entendiendo RO y N). Escribir RO o N en el cuadro se rechaza. La consulta de quien gestiono una guia va en su propia tarjeta. **La guia queda a nombre de quien reporta la novedad** (decision del usuario, 20-dic-2026, que reemplaza la del registro aparte): OPERADOR, ESTADO, CAUSAL y F_ENTREGA = la fecha de trabajo, igual que si se editara en la Zona de Trabajo; si era de otro repartidor sale de su informe de salida y cuenta en el dia de quien la reporto. Ademas queda una fila en `novedades_guias` (guia, novedad, causal, observacion, operador que la gestiono, usuario, fecha de trabajo, operador y estado que tenia la guia, hora) como historial. **No se tocan** las entregadas (`E`) por otro ni las ya archivadas, porque su dinero ya esta en un cierre; ni las que no existen. Esas quedan en el campo. Si una linea no se entiende o se repite, **no se registra nada**. Rutas: `/api/operador/novedades-libres` (registrar) y `/api/operador/novedades-libres/consultar` (historial de una guia; la primera fila es el ultimo que la gestiono).

  **Gastos del cierre**: **ninguno es obligatorio**. El formulario arranca con **una sola linea vacia** y el operador agrega las que necesite con "+ Agregar gasto", hasta `MAX_GASTOS = 5` (el boton se deshabilita ahi); cada linea de mas se puede quitar, y la ultima que queda no, porque es el espacio en blanco del dia sin gastos. Cada linea lleva un concepto de la lista cerrada `CONCEPTOS_GASTO` (`operadores.py`: COMBUSTIBLE VAN, COMBUSTIBLE TURBO, CAMBIO DE ACEITE, MANTENIMIENTO MOTO, OTROS MANTENIMIENTOS, RESTAURANTE, OTROS GASTOS DE OFICINA, PAGO A TERCEROS) y su valor. La lista esta **duplicada en `launcher/operadores.js`**, y un test compara las dos: agregar un concepto solo en el frontend haria fallar el cierre al guardarlo, porque el servidor lo rechaza. Se guardan en `cierres_operador.gastos_detalle` (JSON) y su suma es `gastos`, que **se resta del efectivo** que el repartidor entrega, para que el cierre no quede descuadrado. El servidor valida concepto, valor y cantidad (`normalizar_gastos`), no solo el frontend. Al **regenerar** un cierre sin mandar detalle se conserva el que ya tenia.

  **Guias repetidas en Salidas**: escanear dos veces el mismo paquete cuadra el conteo con lo escaneado pero no con lo que el repartidor lleva encima. Por eso las repetidas se resaltan en rojo **dentro del campo** y el boton queda deshabilitado hasta corregirlas, y el servidor ademas **no registra nada** si llegan duplicadas (`guias_duplicadas()`), por si alguien salta el frontend. El campo siempre dice cuantas encomiendas va a sacar.

  Un `textarea` no puede pintar texto de colores, asi que el resaltado es una **capa espejo** detras del campo con el mismo texto y las repetidas marcadas. Las dos capas comparten tipografia, tamaño, interlineado, borde y relleno: **si se cambia uno hay que cambiar el otro**, o la marca roja señala el numero equivocado. Hay un test que lo comprueba en el navegador.

  **Guias de 12 digitos en Salidas** (pedido del usuario, 28-dic-2026): todo lo que se escriba en el campo debe ser una guia de **exactamente 12 digitos** (los guiones de la planilla se aceptan). **No se rellena con ceros ni se ignora lo que sobra**: lo que no cumple se marca en rojo, un mensaje dice cuantos digitos faltan o sobran, el boton queda deshabilitado y el servidor no registra **nada** del envio (`parse_guias_salida()`, clave `invalidas`). `revisarSalidas()` en `operadores.js` debe seguir el mismo criterio. Aplica solo a Salidas: las novedades siguen con `parse_guides`, que si completa el cero inicial.
- **Mi ruta** (`/ruta`, pedido del usuario, 20-dic-2026): las guias en `R` del repartidor en el mapa de San Gil, numeradas en el orden de visita **saliendo de la ubicacion del celular** (si no la da, de `[oficina] latitud/longitud` en `settings.toml` o del centro de San Gil). Se abre desde el boton *Ver mi ruta* del Modulo Operadores, con su fecha de trabajo. Archivos `ruta.html/.js/.css` (prefijo `rt-`), logica en **`rutas.py`**, rutas `/api/operador/ruta`, `/ruta/ubicar`, `/ruta/fijar`, `/ruta/entregar`, `/ruta/novedad` y `/ruta/deshacer`. Leaflet 1.9.4 va **copiado** en `launcher/vendor/leaflet/` (BSD) y los mosaicos son de OpenStreetMap.
  - **Ubicar direcciones**: Google si existe la variable `EXPRESANGIL_GOOGLE_MAPS_KEY` (opcional, de pago); si no, el **cruce de las dos vias** de la direccion ("CRA 9 # 17-22" = Carrera 9 con Calle 17) con los trazos de Nominatim; si no, el texto en Nominatim (aproximada). Nunca se acepta como ubicacion el municipio entero. Nominatim exige maximo 1 consulta/s y guardar lo consultado: `_consultar_nominatim` espera entre consultas y todo queda en `geocodificacion`/`geocodificacion_vias`. El navegador pide tandas de `MAX_POR_TANDA` direcciones hasta terminar. Una "sin ubicar" se reintenta a los 7 dias.
  - **Lo que pone una persona manda**: *Ubicar* (tocar el mapa o "estoy en la puerta") guarda `manual`, y al **entregar** con GPS preciso (<= 60 m) se guarda `entrega`, salvo que contradiga un `manual` o un cruce a mas de 800 m. Asi la base se corrige sola con el trabajo diario.
  - **Orden**: vecino mas cercano + 2-opt + or-opt desde varias primeras paradas (`ordenar_paradas`), recorrido abierto, distancia en linea recta. Varias guias a la misma direccion son una parada. La navegacion calle por calle la da Google Maps (boton *Ir* por parada y *Abrir las proximas paradas*, hasta 10).
  - **Entregada**: la guia queda en `E` a nombre de quien confirma, sin causal, con F_ENTREGA = la fecha (`registrar_entrega`); solo sus guias en `R`, `RO`, `N` o `D` (segundo intento). El cierre la cuenta como siempre y solo pasa a `E` lo que sigue en `R`. Con el cierre del dia ya generado se rechaza (lo descuadraria). *Deshacer entrega* la devuelve a `R` ese mismo dia.
  - **Novedad**: estado RO/N/D de una lista y causal de 2 digitos (obligatoria en D, opcional en RO y N), por `registrar_novedades_libres` (queda a su nombre y en `novedades_guias`).
- **Nomina y Contabilidad** (`/nomina-contabilidad`, solo admin): **un solo modulo con pestanas** que reemplazo a las cuatro pantallas sueltas (Nomina, Prestamos, Liquidaciones, Ingresos y Egresos), al estilo del de la plataforma de La Esperanza: encabezado con el **periodo** (mes), seis tarjetas de resumen (nomina del mes, pagado a contratistas en el mes, prestamos por cobrar, ingresos, egresos y saldo de caja) y cuatro pestanas, dos de ellas con sus vistas:
  - **Empleados** (contrato de NOMINA: salario y auxilio de transporte): *Listado*, *Novedades de nomina*, *Nomina mensual* y *Liquidaciones laborales*.
  - **Contratistas** (SERVICIOS: pago por encomienda entregada): *Listado* (valor por encomienda, entregas de hoy, pagado en el mes), *Pago diario* y *Pago semanal*.
  - **Prestamos y adelantos** y **Contabilidad** (*Libro de caja*, *Ingresos* y *Egresos*), de toda la oficina.

  El tipo de contrato decide en que grupo aparece cada persona (se cambia en *Editar*). La direccion es `#pestana/vista` (`#contratistas/diaria`); las de antes (`#nomina`, `#semanal`, `#laborales`) siguen funcionando por `HASH_ANTERIOR`. Archivos: `nomina-contabilidad.html/.js/.css` (todo con prefijo `nc-` para no chocar con `style.css`). Cada vista pinta con `pintarVista()` dentro de `#nc-vista`, debajo de las sub-pestanas; si agregas una vista, registrala en `PESTANAS` y en `PINTORES`.
  - **Usa los mismos `/api/*`** de las pantallas viejas: la logica sigue en el servidor. Lo nuevo del lado del servidor: `/api/movimientos/informe` (libro de caja en Excel, `libro_caja.py`), el pago diario de contratistas (`/api/liquidaciones/dia`, `/dia/guardar`, `/dia/informe`), el resumen del mes de contratistas (`/api/liquidaciones/contratistas/mes`) y que `/api/nomina` trae `detalle` (para la colilla), `oficina` y las fechas de ingreso/retiro.
  - **Las rutas viejas siguen vivas** (`/nomina`, `/prestamos`, `/liquidaciones`, `/ingresos-egresos` y sus `.html`) y sirven esta pagina; `RUTA_A_PESTANA` en el JS abre la pestana que les toca, para no romper marcadores. Tambien se puede entrar directo con `#pestana`. Los `.html/.js` viejos quedan en disco **sin registrar** en `STATIC_FILES`, por si hay que volver atras.
  - Los botones no llevan `onclick`: declaran `data-accion` y un solo escuchador por contenedor reparte el clic (`ACCIONES`). Si agregas un boton, agrega su accion ahi.
  - **Nomina**: no muestra a quien no trabajo ese mes (se retiro antes o aun no entraba), salvo que ya este liquidado; lo dice en una nota. "Liquidar todos" omite a quien no tiene salario. **Colillas de pago** (dos por hoja) y **certificado laboral** se arman en el navegador y se imprimen o guardan en PDF desde una ventana nueva, que se abre **dentro del mismo clic** para que no la bloquee el navegador.
  - **Novedades de nomina** (*Empleados → Novedades de nomina*, `#empleados/novedades`, pedido del usuario): incapacidad, permiso no remunerado y suspension por empleado de NOMINA, con fecha inicial y final (`/api/novedades`, `/crear`, `/editar`, `/eliminar`, tabla `novedades_nomina`, `TIPOS_NOVEDAD` en `nomina.py`). La **incapacidad** se paga de salario pero **no de auxilio**; el **permiso no remunerado** y la **suspension** no pagan **ni salario ni auxilio**. `dias_novedad_en_mes()` cuenta los dias del mes con la convencion de 30 (el 31 no cuenta; febrero completa a 30) y `resumen_novedades_mes()` da `dias_sin_salario` y `dias_incapacidad`. En la nomina, un mes sin liquidar propone `30 - dias_sin_salario` dias, y la incapacidad viaja aparte (`dias_incapacidad`, guardada en `nomina.dias_incapacidad`): el auxilio se prorratea sobre `dias - dias_incapacidad`, y `auxilio_base_liquidado` deshace ese mismo prorrateo al reabrir. Si se registra una incapacidad despues de liquidar, la fila queda *Sin guardar*; si es un permiso o suspension, la fila avisa que revise los dias, y crear o borrar la novedad avisa que esa nomina ya estaba liquidada. No se admiten dos novedades que se crucen para la misma persona (descontarian dos veces). **Editar** (pedido del usuario) abre la misma ventana llena y corrige empleado, tipo, fechas u observacion; el cruce se revisa sin contar la propia novedad, la auditoria guarda el antes y el despues, y el aviso de nomina liquidada mira el mes de antes y el de ahora (mover una novedad fuera de un mes liquidado tambien lo deja mal). La colilla dice cuantos dias de incapacidad no llevaron auxilio.
  - **Vista Nomina mensual**: cinco tarjetas propias (liquidados con barra de avance, devengado, deducciones, neto de la tabla y neto ya liquidado), encabezado en dos niveles (*Devengado* / *Deducciones*), columna del empleado y encabezados fijos al desplazar (`.nc-tabla-nomina` tiene su propio scroll), campos con el signo `$` dentro y los ceros en gris, y una franja de color por fila segun su estado. La caja de tarjetas conserva el id `nc-nomina-estado` y el pie conserva `nc-tot-neto` y `nc-tot-aportes`, que usan las pruebas.
  - **Listados de Empleados y Contratistas**: **➕ Nuevo empleado/contratista** da de alta a la persona en un solo paso (`/api/empleados/crear`: crea su usuario del panel con rol operador y sus datos laborales; rechaza un usuario repetido y un **nombre** repetido, porque el nombre es la clave del historial). **Desactivar/Activar** (`/api/empleados/estado`, columna `operadores.activo`, 0 = desactivado) no borra nada: el desactivado no puede entrar al panel (403 al ingresar, y se le cierran las sesiones), no se ofrece en la nomina ni en el pago diario o semanal **salvo que ya este liquidado** en ese periodo, y sigue en el listado con el filtro *Desactivados*. No se puede desactivar a si mismo ni al unico administrador. Es distinto de la **fecha de retiro** (filtro *Retirados*), que es el dato laboral. La migracion de Supabase es `0003_operadores_activo.sql` (sin aplicar), que tambien trae `pagable`.
  - **📥 Importar fichas** (listado de Empleados, `fichas_empleados.py`): carga cedula, nombre completo, cargo, salario y auxilio desde un Excel o CSV (encabezados flexibles: DOCUMENTO/CEDULA, NOMBRE COMPLETO/EMPLEADO...). Dos pasos: `/api/empleados/importar/vista-previa` (solo lee archivos subidos a `UPLOADS_DIR`) propone a quien corresponde cada fila, por cedula y si no por nombre (todas las palabras del nombre del sistema dentro del nombre del archivo, sin tildes; si dos empatan no adivina), y `/importar/aplicar` guarda solo las filas marcadas. **El `nombre` nunca se cambia** (es la clave de las planillas): lo que falta del nombre completo va a `apellidos`, y si el nombre del sistema no es el comienzo del nombre del archivo (JESUS frente a DENNY JESUS MENDOZA PEREZ) se avisa y no se toca. Una fila sin persona elegida crea un empleado de NOMINA con clave al azar. `aplicar` valida todas las filas antes de escribir la primera. Los prestamos de la nomina de origen no se importan: los calcula el sistema.
  - **Contratista de solo registro** (`operadores.pagable` = 0, casilla *Solo registro, no se le paga* en Editar): es el caso de **OFICINA**, un puesto de trabajo que existe para llevar la estadistica y el registro de quien entrego cada encomienda, **nunca para pagarle** (decision del usuario). Sus entregas se cuentan igual, pero no aparece en el pago diario ni en el semanal, y el servidor rechaza guardarle un pago (`es_pagable`). `pagable` solo se modifica si viene en la peticion: el Modulo Usuarios guarda sin el y no debe volverlo pagable.
  - **Historial de pagos** (*Contratistas → Historial de pagos*, `#contratistas/historial`): cada pago diario o semanal guardado, uno por fila, con forma de pago y fecha de registro (`registrada_en`), filtrable por contratista. Sale de `resumen_contratistas_mes()["pagos"]` con el mismo criterio que el libro de caja (dia por su fecha, semana por su lunes), asi que su total **es** el egreso `PAGO A CONTRATISTAS` del mes; hay un test que lo cuadra. Volver a liquidar un pago lo reemplaza en el historial y en la contabilidad a la vez.
  - **Prestamos**: el empleado se **elige de una lista**, ya no se escribe (el texto es la clave del registro y un error de tipeo creaba un empleado fantasma).
  - **Liquidaciones laborales**: el formulario solo ofrece empleados de NOMINA; los contratistas no tienen prestaciones sociales. Se liquida **uno a uno** (*+ Liquidar uno*) o **varios con la misma condicion** (*👥 Liquidar varios*, pedido del usuario): se elige clase y fecha de corte (y el inicio del periodo en `ANUAL`), y `condicionLote()` dice quien cumple y por que no los demas (desactivado, sin salario o sin fecha de ingreso, ingreso despues del corte, retirado antes del corte en un corte anual, o ya liquidado: corte anual que se cruza con el periodo, o ya tiene una de retiro). Cada uno se calcula con sus propias fechas (en `ANUAL`, desde su ingreso si entro a mitad de periodo) y el salario de su ficha, por los mismos `/calcular` y `/guardar` de la individual; el lote se arma completo antes de la primera peticion.
    **Reversar** (pedido del usuario, 23-dic-2026): una con el boton de la fila o varias con las casillas (*↩️ Reversar seleccionadas*), con doble confirmacion. `/api/liquidaciones/laboral/reversar` -> `reversar_liquidaciones_laborales()`: todas o ninguna, con respaldo antes y la fila completa en la auditoria. La borra, asi que la persona vuelve a cumplir la condicion para liquidarla. No toca la ficha, la nomina ni el libro de caja, porque guardar la liquidacion tampoco los toca.
  - **Pago a contratistas**: una sola vista (`MODOS_PAGO`) sirve por dia y por semana. En el pago diario, la fila de un contratista cuya **semana ya se liquido** queda bloqueada (y "Liquidar todos" la salta).
  - Los campos de dinero se muestran con punto de miles y se leen con `numero()`, que quita todo lo que no sea digito; al servidor siempre viajan los digitos limpios.
  - **"Liquidar todos" (nomina y semana) arma el lote completo antes de la primera peticion**, periodo incluido. Si leyera la tabla fila por fila entre peticiones y el usuario cambiara de pestana o de mes mientras corre, los campos ya no existirian y se guardarian salario y dias en cero. Hay un test que retiene la primera peticion y cambia de pestana.
  - El tope del abono contra el saldo solo aplica si el abono es del mismo mes que se esta viendo: el saldo de la tabla esta calculado a ese periodo y el interes cambia mes a mes.
  - Hay pruebas en `tests/test_nomina_contabilidad.py` (servidor y Chromium), incluida la de que en el celular ninguna pestana se sale de la pantalla.
- **Contabilidad** tiene tres vistas sobre los mismos datos del mes (`/api/movimientos`): **Libro de caja** (`#contabilidad/caja`, el resumen de abajo), y **Ingresos** y **Egresos** (`#contabilidad/ingresos`, `#contabilidad/egresos`, pedido del usuario), un registro por tipo con total del mes, digitado contra automatico, variacion frente al mes anterior, filtros por texto, categoria, forma de pago y origen, barras por categoria que filtran la tabla al pulsarlas, y **Editar**/Eliminar de lo digitado (`/api/movimientos/editar`, que conserva quien lo registro y deja auditoria con el valor anterior). Lo automatico solo se consulta: se corrige en su origen. `repintarCaja()` elige el pintor segun la vista.
- **Balances** (`#contabilidad/balances`, pedido del usuario, 21-dic-2026): el balance de **varios meses** a la vez, un anio completo o un rango de meses (hasta `MAX_MESES_BALANCE = 36`), una fila por mes con ingresos, egresos abiertos por origen (nomina, contratistas, gastos del cierre, prestamos y adelantos, otros egresos digitados), saldo y saldo acumulado; tocar un mes abre su libro de caja. Se **compara** con el mismo periodo del anio anterior, con el inmediatamente anterior o con otro que empiece en el mes que se elija, siempre del mismo largo, con variacion porcentual (sin base si el otro era cero) y comparativo por categoria. Logica en **`balances.py`**, que arma cada mes con `resumen_ingresos_egresos`, asi que cuadra con el libro de caja. Rutas `/api/movimientos/balance` y `/balance/informe` (Excel `balance {desde} a {hasta}[ vs ...].xlsx`: hojas `BALANCE`, `CATEGORIAS` y, si se compara, `COMPARATIVO`). En pantalla se ocultan las columnas de egreso que en todo el periodo dieron cero; el Excel las lleva todas.
- **Libro de caja** (pestana Contabilidad): **Todo se digita**, salvo los egresos que se traen solos de donde ya viven, para no teclearlos dos veces:
  - la **nomina** liquidada del mes (`nomina.total_pagar`),
  - los **gastos** del cierre de cada repartidor, **una linea por concepto** (`cierres_operador.gastos_detalle`; los cierres viejos sin detalle caen en `GASTOS SIN DETALLE`),
  - los **adelantos de salario** entregados en el cierre (`ADELANTOS DEL CIERRE`),
  - los **desembolsos** de `prestamos` del mes, agrupados por tipo (`PRESTAMOS ENTREGADOS`, `ADELANTOS ENTREGADOS`), sin contar los `ANULADO`,
  - el **pago a contratistas** (`PAGO A CONTRATISTAS`, una linea para los pagos diarios y otra para las semanas), neto de sus descuentos, por `sumar_pagos_contratistas_mes`. La semana cuenta en el mes de su **lunes**, igual que en el resumen de contratistas. Decision del usuario: antes se digitaba a mano; si en meses viejos se digito, ahora quedaria dos veces y hay que borrar la linea digitada.

  Llegan marcados como `automatico` y **no se guardan** en `movimientos`: su fuente de verdad sigue siendo la nomina, el cierre y el prestamo, y por eso no se pueden borrar desde esta pantalla.

  Es un **libro de caja**, no contabilidad de causacion: entregar un prestamo o un adelanto **es** salida de dinero y por eso entra. No hay doble conteo, porque la nomina que entra ya llega **neta** del descuento.

  **Lo que a proposito NO entra solo**: el **recaudo** no es ingreso de la oficina, es plata del cliente que se le entrega a Envia — el ingreso real es la comision, y se digita.

  Se exporta a Excel (`libro de caja {mes} {anio}.xlsx`: hojas `MOVIMIENTOS`, con el origen DIGITADO/AUTOMATICO, y `RESUMEN` por categoria), y la pantalla compara los ultimos seis meses. El Excel sale de `resumen_ingresos_egresos`, lo mismo que la pantalla: no pueden contradecirse.
- **Prestamos y adelantos**, **Nomina mensual** y **Liquidaciones** (pestanas del mismo modulo): registro de prestamos y adelantos con abonos e informe mensual; liquidacion mensual de los de contrato **NOMINA** con descuento automatico de prestamos e informes Excel/PDF; pago semanal de los de **SERVICIOS** y liquidacion laboral en sus cuatro clases.
- **Modulo Usuarios** (`/usuarios`, solo admin): usuarios del sistema y **datos laborales del empleado** (nombre, contrato, fechas, cedula, celular, salario o valor por encomienda). El boton **Editar** de la tabla apunta tambien la seccion de datos laborales a esa persona. El selector arranca en "Elija a quien quiere editar" y, **al guardar, el formulario se limpia** (pedido del usuario): no queda la ficha de nadie a la vista para modificarla por error. **Dashboard** (`/dashboard`, solo admin).
- **Consulta publica** (`/`): el cliente final consulta el estado de su guia. Es la unica pagina pensada para gente de fuera, y no reusa los estilos del panel (`consulta.html` + `consulta.css`): barra de marca, buscador destacado que acompaña el desplazamiento y en el celular va de primero, datos de contacto accionables (la direccion abre el mapa, los telefonos marcan) e instructivo del formato de la guia. El acceso del personal es un boton delineado debajo del buscador.

  **Cuidado al tocarla**: `style.css` estiliza todo `header` como columna centrada para el panel, y esa regla alcanza a la barra de marca — `.barra-marca` la neutraliza a proposito. Los IDs del HTML son el contrato con `consulta.js`: si se renombra uno hay que ajustar el JS.

## Informes

- **`informe diario dd mes.xlsx`**: **solo dos hojas** (pedido del usuario): `RECAUDO` (por operador, con la tabla del cierre general y el resumen de verificacion) y `DETALLE`, que **no** se limita al dia: trae **todas las guias vivas** de la Zona de Trabajo (entregadas y no entregadas) **mas las entregadas de esa fecha que ya se archivaron** (`guias_del_detalle()`), para que de lo mismo generarlo antes o despues de "Cerrar el dia"; las archivadas de otros dias no salen. En `DETALLE`, `VALOR` y `UNID` van como numeros (formato contable de pesos) y las fechas como fechas de Excel, para que se pueda sumar y filtrar; las columnas siguen el orden del informe de la oficina (F_ENTREGA antes de F_INGRESO). Lo genera `informe-dia`; antes habia dos subcomandos (`informe-dia` e `informe-recaudo`) que producian exactamente el mismo archivo.
- **`entregas {operador} dd mes.xlsx`**: hojas `ENTREGAS`, `NOVEDADES` (RO/N/D con causal) y `CIERRE`. En los detalles de los informes del operador (`ENTREGAS`, `NOVEDADES`, `SALIDAS`, `GUIAS ENTREGADAS`) y en el `DETALLE` del informe diario, `aplicar_formatos_numericos()` (`reports.py`) deja `VALOR`/`RECAUDADO` en pesos con formato contable, `UNID` como numero y `F_ENTREGA`/`F_INGRESO` como fechas (pedido del usuario: que se pueda sumar en Excel).
- **El cierre guardado contra las guias de hoy**: `cierres_operador` guarda los contadores del cierre que firmo el repartidor, pero los informes **vuelven a contar** las guias. Si despues de cerrar alguien corrige una guia en la Zona de Trabajo, la fila se contradice sola: el recaudado baja y el **efectivo no**, porque ese si sale del cierre guardado. **No se elige cual manda** — el dinero entregado es un hecho y la correccion tambien —: `desfase_con_el_cierre()` detecta la diferencia y se avisa, que es lo que faltaba. La hoja `CIERRE` muestra un bloque rojo con lo que decia el cierre y lo que dicen las guias hoy; el informe diario marca al operador en rojo con una nota al pie. El remedio es **regenerar el cierre** desde la Zona de Trabajo (`recalcular_cierre`), y hay un test que comprueba que eso apaga el aviso.
- **Hoja `CIERRE`** (la comparten `informe por operador` y `entregas {operador}`, por `build_cierre_vertical`): va **en vertical**, una etiqueta por fila, como el papel con el que se cuadra la caja; en horizontal tocaba desplazarse para ver el final. Secciones: cabecera con fecha y operador, **MOVIMIENTO DEL DIA** (gestionadas, RO, N, D, E, unidades, recaudado), **FORMAS DE PAGO Y DESCUENTOS** (bancos, Nequi, link Envia, gastos **con su desglose por concepto** en cursiva, adelanto, efectivo a entregar) y **CONTEO DE EFECTIVO EN CAJA** (las once denominaciones, total contado y **diferencia**, en verde si cuadra y en rojo si falta o sobra). En el informe por operador se escribe un bloque por operador, uno debajo del otro.
- **`informe mensual entregadas {mes} {anio}`** (Excel y PDF) e **informes de rendimiento mensual** (PDF por operador tipo ficha, y PDF horizontal de todos).
- **`relacion guias ce y rr dd mes.xlsx`**: solo servicios CE/RR entregados con valor > 1; resta el link de Envia. **Es el unico informe que no lleva unidades** (decision del usuario).

## Prestamos, adelantos y nomina (`nomina.py`)

- **Prestamo**: causa **2% mensual sobre el saldo de capital** (`TASA_INTERES_MENSUAL`). El mes del desembolso no causa interes; cada mes posterior si, sobre el capital vigente. Los abonos se aplican **primero a intereses** y el remanente a capital.
- **Adelanto de nomina**: sin interes; se descuenta de la nomina del mes.
- **Inicio de la nomina en el sistema** (`INICIO_DESCUENTOS_NOMINA = "2026-12-01"`, decision del usuario): la nomina se empezo a llevar aqui en diciembre de 2026, asi que `detalle_descuento_nomina()` **solo descuenta prestamos y adelantos entregados desde esa fecha**, tanto en la nomina como en el pago de contratistas. Los anteriores no se borran ni se anulan: siguen en la pestana de Prestamos para cuando se suban las nominas de los meses anteriores. Las pruebas que usan prestamos viejos quitan el corte con un fixture.
- **Adelanto de salario del cierre**: el que el repartidor recibe al cerrar el dia (`cierres_operador.adelanto_salario`) tambien se descuenta de la nomina del mes. `nomina.detalle_descuento_nomina()` devuelve `cuotas_prestamos`, `adelantos_cierre` y `total`; `descuento_nomina_empleado()` es su total y es lo que usa la liquidacion.
- `estado_prestamo()` recorre mes a mes hasta la fecha de corte y devuelve saldo de capital, intereses causados/pendientes y la cuota sugerida del mes (capital/cuotas + interes).
- **Nomina mensual**: salario prorrateado sobre `DIAS_MES_NOMINA = 30`, mas auxilio de transporte (tambien prorrateado) y bonificaciones; menos salud 4%, pension 4%, cuotas de prestamos, adelantos de salario del cierre y otros descuentos. **Salud y pension se calculan solo sobre el salario**, no sobre el auxilio.
- **La tabla `nomina` guarda el auxilio ya prorrateado.** Al reabrir un mes liquidado, `/api/nomina` devuelve el **mensual** con `auxilio_base_liquidado()`: antes devolvia lo guardado y cada "Actualizar" lo volvia a prorratear (200.000 a 15 dias quedaba en 100.000 y despues en 50.000). `detalle_nomina_guardada()` reconstruye el desglose para la colilla y cuadra con el `total_pagar` guardado.
- Los empleados salen de la tabla `operadores` (columnas `salario_base`, `auxilio_transporte`, `cedula`, `cargo`).
- Informes: `prestamos y adelantos {mes} {anio}.xlsx` y `nomina {mes} {anio}` (Excel y PDF).

## Tipos de contrato y liquidaciones (`liquidaciones.py`)

Cada empleado tiene un `tipo_contrato` que define como se le paga:

- **NOMINA**: salario mensual. Aparece en el modulo de Nomina.
- **SERVICIOS**: se le paga un valor fijo por cada encomienda entregada (`valor_encomienda`). Aparece en la liquidacion semanal.

**Pago de contratistas (SERVICIOS), diario o semanal**: entregas en estado `E` por **F_ENTREGA** en `guias` **y** `guias_archivo` (`contar_entregas_periodo`), por `valor_encomienda`, menos prestamos y otros descuentos. Se cuentan las archivadas para que una liquidacion vieja siga dando el mismo resultado despues de archivar. La semana va de **lunes a domingo** (`inicio_de_semana`). Reglas para **no pagar dos veces** lo mismo:

- `preparar_semana` **no cuenta los dias que el contratista ya cobro por dia** (`dias_pagados_por_dia`).
- Una **semana ya liquidada bloquea el pago diario** de sus dias: `semana_ya_liquidada()`, comprobado en el servidor (`/api/liquidaciones/dia/guardar` lo rechaza) y no solo en la pantalla.
- El **descuento del mes se propone una sola vez**: `descuento_pendiente_contratista()` es el descuento del mes (`descuento_nomina_empleado`) menos lo ya descontado en otras liquidaciones diarias y semanales de ese mes. Antes la semana proponia la cuota completa del mes **cada semana**. Una semana cuenta en el mes de su lunes.
- El descuento propuesto **no pasa de lo ganado** en ese pago (`descuento_propuesto()`): un adelanto de 100.000 contra un dia de 7.500 dejaba el neto en negativo. Lo que falta sigue pendiente para los pagos siguientes. Lo que el admin digite a mano manda; la pantalla marca en rojo un neto negativo.
- Soportes: `liquidacion semanal {lunes}.xlsx` y `liquidacion diaria contratistas dd mes.xlsx`.

**Liquidacion laboral**: usa la convencion de **360 dias** (`dias_laborales_360`, meses de 30; **el ultimo dia cuenta**: del 1 de enero al 31 de diciembre son 360):
- Cesantias = (salario + auxilio) x dias / 360
- Intereses de cesantias = cesantias x dias x 12% / 360
- Prima = (salario + auxilio) x dias de prima / 360
- Vacaciones = salario x dias / 720 (solo salario, sin auxilio)
- Mas indemnizacion, menos otros descuentos.

Los dias de prima y de vacaciones se pueden ajustar; por defecto toman todo el tiempo trabajado. **En el corte `ANUAL` las vacaciones se disfrutan y no se pagan** (pedido del usuario, 23-dic-2026), salvo a quien lo solicite: `pago_vacaciones` por empleado es `DISFRUTA` (por defecto), `MITAD` o `TODAS`, y los dias escritos a mano mandan. El art. 189 del CST permite en dinero hasta la mitad, por solicitud del trabajador y con acuerdo escrito; la pantalla lo avisa, no lo bloquea. En los retiros se pagan siempre.

**Clases de liquidacion** (`TIPOS_LIQUIDACION`). **Todas** liquidan cesantias, intereses, prima y vacaciones de ley sobre el periodo indicado; lo que cambia es el motivo y la indemnizacion:

| Clase | Cesantias, intereses, prima y vacaciones | Indemnizacion |
|---|---|---|
| `ANUAL` (corte de fin de anio, el contrato sigue) | si | no |
| `RETIRO_VOLUNTARIO` (renuncia) | si | no |
| `RETIRO_FORZOSO` (despido sin justa causa) | si | **si** |
| `PENSION` (se pensiona) | si | no |

En `ANUAL` **se elige, empleado por empleado, a quien se le consignan las cesantias** (pedido del usuario, 23-dic-2026; antes se repartian 50/50 para todos). Con `consignar_cesantias` se le **retienen completas** para su fondo; sin el, se le entregan completas. Por defecto van al fondo, que es lo que manda el art. 99 de la Ley 50 de 1990 (antes del 15 de febrero del anio siguiente). En las clases de retiro siempre se le pagan al empleado. El fondo esta en la ficha (`operadores.fondo_cesantias`, solo se modifica si viene en la peticion) y se copia en la liquidacion; el informe de Excel trae la hoja `CONSIGNACION CESANTIAS` con el valor por empleado y fondo. El calculo devuelve `cesantias_pagadas`, `cesantias_consignadas`, `total_pagar` (lo liquidado) y `total_al_empleado` (lo que recibe en mano). Las liquidaciones guardadas con el 50/50 no se recalculan.

En `ANUAL` las dos fechas delimitan **el anio a liquidar**, no el ingreso y retiro del empleado (el frontend renombra los campos a "DESDE/HASTA" y propone el anio en curso, o desde la fecha de ingreso si entro a mitad de anio).

La indemnizacion solo existe en `RETIRO_FORZOSO`. `calcular_indemnizacion()` sugiere la del **art. 64 del CST** para contrato indefinido con salario inferior a 10 SMMLV: **30 dias de salario por el primer anio y 20 por cada anio siguiente**, proporcional por fraccion. El admin puede escribir otro valor; si deja el campo vacio se usa el sugerido.

**Ambas quedan almacenadas** (`liquidaciones_semanales`, `liquidaciones_laborales`) con su fecha de registro, como soporte de los pagos realizados.

## Respaldos e integridad de la base

Historial: la base se ha corrompido varias veces en produccion (`database disk image is malformed`, `disk I/O error`), por reinicios inesperados del VPS y por conexiones SQLite que no se cerraban. Protecciones actuales:

- `PRAGMA synchronous=FULL` y `journal_mode=WAL` en cada conexion.
- **Todas las conexiones se cierran** con `contextlib.closing` (`with closing(self._connect()) as connection, connection:`). `with` a secas sobre una conexion sqlite3 **no la cierra** — nunca volver a ese patron.
- Respaldo antes de cada borrado (`_backup_antes_de_borrar`, 10 copias rotadas) y respaldo periodico cada 2 horas (`respaldo_periodico`, 24 copias). Los periodicos **no se generan si la base esta danada**, para no desplazar por rotacion a las copias sanas.
- `verificar_integridad()` corre al arrancar el panel y avisa en el log.
- Todo vive en `data/database/backups/`.
- **Copia fuera del servidor**, por dos vias, ambas sobre `copia_para_descarga()` (copia verificada; si la base esta danada falla en vez de entregar un respaldo inutil):
  - **Manual**: boton "Descargar respaldo" en Inicio (`/api/respaldo/descargar`, solo admin). Queda en auditoria.
  - **Automatica, por comando** (`respaldo_externo.py`): el hilo de respaldo periodico ejecuta cada `[respaldo_externo].horas` el comando configurado, con `{archivo}` reemplazado por la ruta del respaldo. Se dejo como comando y no como integracion con un proveedor **para no tener que registrar la aplicacion en Google Cloud ni en Azure** (decision del usuario) y para poder cambiar de destino sin tocar codigo: con `rclone` cubre OneDrive de Office 365, Drive o S3; con `scp`, otro servidor. Se parte con `shlex` y se corre sin `shell=True`, porque el nombre del respaldo lleva espacios. Un fallo del destino solo se avisa por log, nunca tumba el panel, y el modulo se importa de forma diferida.

Para recuperar una base danada: elegir el respaldo sano mas reciente (`PRAGMA quick_check`) o rescatar lo legible copiando tabla por tabla a una base nueva.

## Convenciones del codigo

- Comentarios y mensajes al usuario en **espanol**; identificadores en su mayoria en espanol (`registrar_salidas`, `cerrar_dia`). Mantener el estilo del archivo que tocas.
- `from __future__ import annotations` al inicio de cada modulo; type hints en firmas.
- Solo stdlib + las deps de `pyproject.toml` (pandas, openpyxl, xlrd, reportlab, google-*). No metas frameworks web ni ORMs.
- Nombres de archivos de salida en espanol con dia y mes (ej. `informe diario 09 junio.xlsx`); el mes sale de `MONTHS_ES` en `exporter.py`.
- Moneda colombiana: separador de miles con punto (`format_currency_co`).
- Endpoints de admin: proteger siempre con `self._require_admin()`. Acciones destructivas: `registrar_auditoria(...)` y doble confirmacion en el frontend.
- Los campos de un `.opcion` comparten una caja en `style.css` que lista los `type` uno por uno. Si usas un `type` nuevo, agregalo a ese bloque y al `:focus`, o queda con el estilo por defecto del navegador.
- `.tabla-guias` trae `width: 100%`, que aprieta las columnas en vez de desbordar: una tabla ancha que deba tener scroll horizontal necesita `width: auto; min-width: 100%` (ver `.tabla-nomina`/`.tabla-prestamos`).

## Git y archivos ignorados

- **Antes de cualquier push, correr la suite completa y confirmar que esta en verde**: `.venv\Scripts\python.exe -m pytest`. Si algun test falla, NO hacer push: arreglar la causa primero. Aplica siempre, sin importar cuan pequeno parezca el cambio.
- **No versionar**: `config/credentials.json`, `config/token.json`, todo `data/`, `*.egg-info/`, `.venv/`, `__pycache__/`, `*.pyc`. Ya estan en `.gitignore`.
- `config/settings.toml` SI se versiona (decision del usuario). `settings.example.toml` es la plantilla; si cambias uno, sincroniza el otro.
- Rama principal: `main`. Remoto: `origin` (GitHub `LAESPERANZASANGIL/EXPRESANGIL`).
- No hacer commit/push salvo que el usuario lo pida.

## Al hacer cambios

- Si tocas un subcomando de la CLI, revisa si el panel lo usa (`INFORME_COMANDOS`, rutas `/api/*` en `launcher_server.py`).
- Si cambias columnas del consolidado, sincroniza `settings.example.toml` (`[excel].columns`), `repository.py` (esquema y `save_consolidated`) y el frontend.
- Si agregas un informe: modulo propio que reusa utilidades de `reports.py`, subcomando en `app.py`, entrada en `INFORME_COMANDOS` y frontend.
- Si agregas un archivo a `launcher/`, registralo en `STATIC_FILES`.
- Si agregas una tabla o columna, hazlo dentro de `initialize()` con migracion tolerante (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE` condicionado a `PRAGMA table_info`).

---

# Estado actual

## Lo que funciona

- Importacion de planillas Excel, consolidacion en SQLite y exportacion.
- Operacion completa del repartidor: salidas, novedades (RO/N/D con causal), cierre con conteo de billetes y calculo de efectivo, con simulacion previa.
- Cierre general de la oficina, con conteo persistido y reflejado en el informe diario.
- Zona de Trabajo: busqueda multi-campo, filtros estilo Excel, orden por valor, edicion individual y masiva, marcar/desmarcar, deshacer la ultima modificacion, reversar/regenerar cierres.
- Archivo historico mensual y modulo Entregas del Mes con informes Excel/PDF y estadistica por operador.
- Prestamos con interes del 2% mensual sobre saldo, adelantos de nomina, abonos e informe mensual.
- Nomina mensual con descuento automatico de las cuotas del mes e informes en Excel y PDF.
- Datos laborales por empleado (contrato de nomina o servicios, fechas, salario o valor por encomienda).
- Liquidacion semanal de contratistas por encomiendas entregadas y liquidacion laboral en sus cuatro clases (corte anual, retiro voluntario, retiro forzoso con indemnizacion de ley, y pension), todas con prima y vacaciones de ley y almacenadas como soporte de pago.
- Gestion de usuarios con roles y auditoria de acciones destructivas, y cambio de nombre del empleado que arrastra todo su historial.
- Aviso de guias repetidas al registrar salidas, resaltadas en el campo y bloqueadas tambien en el servidor.
- Devoluciones (D con causal y observacion) sobre cualquier guia de la Zona de Trabajo desde el Modulo Operadores: la guia queda a nombre de quien la reporta, con historial de quien la tenia.
- Balances de varios meses (un anio o un rango) comparables con otro periodo, en pantalla y en Excel.
- Libro de caja de la oficina: ingresos y egresos digitados, con la nomina, el pago a contratistas, los gastos del cierre desglosados por concepto, los adelantos de salario y los desembolsos de prestamos sumados automaticamente.
- Gastos del cierre con concepto de una lista cerrada de ocho (hasta 5 lineas por cierre, agregadas a pedido y ninguna obligatoria), descontados del efectivo del repartidor y llevados a contabilidad por concepto.
- Adelantos de salario del cierre y cuotas de prestamos descontados automaticamente de la nomina del mes.
- Novedades de nomina (incapacidad sin auxilio; permiso no remunerado y suspension sin salario ni auxilio) aplicadas solas a la nomina del mes.
- Sesiones persistentes: un despliegue o un reinicio del VPS ya no expulsa a los usuarios a mitad de la jornada.
- Consulta publica de guias para el cliente final, con el repartidor y su celular cuando la guia va en reparto, o la direccion de la oficina cuando sigue alli. Pagina rediseñada para el publico, legible en celular.
- Modulo unico de Nomina y Contabilidad con pestanas y tarjetas de resumen, colillas de pago, certificado laboral, impresion de la liquidacion laboral, libro de caja en Excel y comparacion de los ultimos seis meses.
- Alta, edicion, activacion y desactivacion de empleados y contratistas desde sus listados.
- Empleados y contratistas en modulos separados; contratistas con pago diario o semanal sin doble pago y con el descuento del mes propuesto una sola vez.
- Ruta de reparto en el mapa por operador, con entrega y novedad confirmadas desde la calle.
- Suite de 574 tests en verde (513 corren siempre; 18 con un Postgres de pruebas y 43 con Chromium).

## Que se puede mejorar

**Robustez / operacion**
- Despliegue manual por SSH. Un timer de systemd que haga `fetch`/`reset`/`restart` automatizaria el paso mas repetitivo.
- Los reinicios inesperados del VPS siguen siendo un tema de infraestructura con el proveedor. La causa de codigo (conexiones sin cerrar) ya esta corregida, y por eso se decidio **no** conmutar a Supabase: ver "Soporte de Supabase".
- La copia externa automatica avisa sus fallos solo por el log del servicio: si lleva dias sin salir, nadie se entera desde el panel.

**Calidad de codigo**
- Los tests del servidor HTTP cubren las sesiones (`test_sesiones_persistentes.py`) y el resaltado de salidas en Chromium (`test_salidas_navegador.py`); ambos levantan el panel de verdad. El resto de endpoints se prueba a mano; las regresiones del panel (403 al descargar, cierre general en cero) se habrian detectado extendiendo ese patron.

**Funcionalidad**
- El "deshacer" es de un solo nivel y en memoria: se pierde al reiniciar y no cubre acciones de operadores.
- Las fechas de trabajo se refrescan por reloj del navegador; un desfase de zona horaria en el equipo del operador aun podria guardar un cierre con fecha equivocada. Validarlo contra la hora del servidor seria mas seguro.
- No hay paginacion en la Zona de Trabajo: con miles de guias el navegador renderiza toda la tabla.
- Las novedades de nomina cubren incapacidad, permiso no remunerado y suspension; vacaciones y licencias remuneradas no tienen registro propio, y la liquidacion laboral no descuenta los dias no remunerados del tiempo de servicio.
- `MAX_GASTOS` sigue en 5 aunque los conceptos ya son 8: un dia con mas de cinco gastos distintos no cabe. Subirlo es cambiar la constante en `operadores.py` y en `launcher/operadores.js` (queda a decision del usuario).
- Los abonos a prestamos se registran a mano: la nomina descuenta la cuota del mes, pero no crea el abono que baja el saldo del prestamo.
- Prestamos guarda el **nombre** del empleado como clave, no su `usuario`. El modulo nuevo ya obliga a elegirlo de una lista (no hay empleados fantasma por tipeo), pero la tabla sigue dependiendo del nombre.
- Las pantallas viejas (`nomina.*`, `prestamos.*`, `liquidaciones.*`, `ingresos-egresos.*`) siguen en disco sin uso: se pueden borrar cuando el modulo nuevo lleve un tiempo en produccion.
- `renombrar_operador()` arrastra el historial de la base, pero **no** los informes de Excel y PDF ya generados en `data/`, que conservan el nombre viejo.
- El nombre del empleado debe coincidir letra por letra con la columna OPERADOR de las planillas de Envia; no hay validacion que avise cuando deja de coincidir.
