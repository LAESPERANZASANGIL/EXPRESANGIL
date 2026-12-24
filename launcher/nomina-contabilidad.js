// Nomina y Contabilidad: un solo modulo con pestanas para todo lo de personal
// y caja de la oficina (empleados, nomina mensual, prestamos y adelantos, pago
// semanal de servicios, liquidaciones laborales y libro de caja).
//
// Reemplaza a las cuatro pantallas sueltas que habia (Nomina, Prestamos,
// Liquidaciones, Ingresos y Egresos) y usa exactamente sus mismos /api/*: la
// logica de negocio sigue en el servidor. Las rutas viejas siguen abriendo
// esta pagina y aqui se elige la pestana que les corresponde.
//
// Los botones de cada pestana no llevan onclick: declaran `data-accion` y un
// solo escuchador por contenedor reparte el clic. Asi un repintado no deja
// manejadores colgando.

"use strict";

// Empleados y Contratistas son dos modulos aparte, cada uno con sus vistas:
// los empleados (contrato de NOMINA) ganan salario y auxilio de transporte;
// los contratistas (SERVICIOS) cobran por encomienda entregada, por dia o
// por semana. Prestamos y Contabilidad son de toda la oficina.
const PESTANAS = [
  {
    id: "empleados", icono: "👤", titulo: "Empleados",
    vistas: [["lista", "👥 Listado"], ["novedades", "🩺 Novedades de nómina"], ["nomina", "💵 Nómina mensual"], ["laborales", "🧾 Liquidaciones laborales"]],
  },
  {
    id: "contratistas", icono: "🚚", titulo: "Contratistas",
    vistas: [["lista", "👥 Listado"], ["diaria", "📅 Pago diario"], ["semanal", "🗓️ Pago semanal"], ["historial", "🧾 Historial de pagos"]],
  },
  { id: "prestamos", icono: "💳", titulo: "Préstamos y adelantos", vistas: [] },
  {
    id: "contabilidad", icono: "📒", titulo: "Contabilidad",
    vistas: [["caja", "📒 Libro de caja"], ["ingresos", "💰 Ingresos"], ["egresos", "💸 Egresos"], ["balances", "📊 Balances"], ["prestaciones", "📅 Prestaciones por mes"]],
  },
];

// Las pantallas viejas siguen respondiendo en su ruta: abren su vista.
const RUTA_A_PESTANA = {
  "/nomina": ["empleados", "nomina"],
  "/nomina.html": ["empleados", "nomina"],
  "/prestamos": ["prestamos", ""],
  "/prestamos.html": ["prestamos", ""],
  "/liquidaciones": ["contratistas", "semanal"],
  "/liquidaciones.html": ["contratistas", "semanal"],
  "/ingresos-egresos": ["contabilidad", "caja"],
  "/ingresos-egresos.html": ["contabilidad", "caja"],
};

// Direcciones con #pestana de antes de separar empleados y contratistas.
const HASH_ANTERIOR = {
  nomina: ["empleados", "nomina"],
  laborales: ["empleados", "laborales"],
  semanal: ["contratistas", "semanal"],
};

const MESES = [
  "enero", "febrero", "marzo", "abril", "mayo", "junio",
  "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
];
const MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

const FORMAS_PAGO = ["EFECTIVO", "TRANSFERENCIA", "NEQUI"];
const CATEGORIAS_SUGERIDAS = {
  INGRESO: ["COMISION ENVIA", "OTROS INGRESOS"],
  EGRESO: [
    "ARRIENDO", "SERVICIOS PUBLICOS", "INTERNET Y TELEFONIA", "PAPELERIA",
    "ASEO Y CAFETERIA", "IMPUESTOS", "OTROS GASTOS",
  ],
};

const estado = {
  pestana: "empleados",
  vista: "nomina",
  // La ultima vista abierta de cada pestana, para volver a ella.
  vistas: { empleados: "nomina", contratistas: "diaria" },
  turno: 0,
  empleados: [],
  oficina: null,
  nomina: [],
  prestamos: { prestamos: [], empleados: [] },
  filtrosPrestamos: { empleado: "", tipo: "", estado: "pendientes" },
  filtrosPersonal: { NOMINA: { texto: "", estado: "activos" }, SERVICIOS: { texto: "", estado: "activos" } },
  contratistasDia: null,
  contratistasMes: null,
  pagoFecha: { diaria: "", semanal: "" },
  pago: null,
  laborales: { liquidaciones: [], empleados: [], clases: [] },
  filtroLaborales: "",
  caja: null,
  historialCaja: [],
  // Balances de varios meses: un anio o un rango, y con que se compara.
  balance: { modo: "anio", anio: "", desde: "", hasta: "", comparar: "", compararDesde: "" },
  datosBalance: null,
  filtrosCaja: { tipo: "", texto: "", origen: "" },
  filtrosRegistro: {
    INGRESO: { texto: "", categoria: "", forma: "", origen: "" },
    EGRESO: { texto: "", categoria: "", forma: "", origen: "" },
  },
};

const campoMes = document.getElementById("nc-mes");
const contenido = document.getElementById("nc-contenido");
const zonaModal = document.getElementById("nc-modal");

// ------------------------------- Utilidades -------------------------------

function esc(texto) {
  return String(texto == null ? "" : texto)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function pesos(valor) {
  const numeroValor = Math.round(Number(valor || 0));
  const texto = "$ " + Math.abs(numeroValor).toLocaleString("es-CO");
  return numeroValor < 0 ? "- " + texto : texto;
}

/** Pesos colombianos sin decimales: todo lo que no sea digito sobra. */
function numero(valor) {
  const texto = String(valor == null ? "" : valor).trim();
  const negativo = texto.startsWith("-");
  const digitos = texto.replace(/[^\d]/g, "");
  const resultado = digitos ? parseInt(digitos, 10) : 0;
  return negativo ? -resultado : resultado;
}

/** Para mostrar en un campo: 1423500 -> "1.423.500". */
function miles(valor) {
  return numero(valor).toLocaleString("es-CO");
}

function dosDigitos(n) {
  return String(n).padStart(2, "0");
}

function hoy() {
  const ahora = new Date();
  return `${ahora.getFullYear()}-${dosDigitos(ahora.getMonth() + 1)}-${dosDigitos(ahora.getDate())}`;
}

function mesDeHoy() {
  return hoy().slice(0, 7);
}

function mesSeleccionado() {
  return campoMes.value || mesDeHoy();
}

function nombreMes(periodo) {
  const [anio, mes] = String(periodo || "").split("-");
  const indice = parseInt(mes, 10) - 1;
  return MESES[indice] ? `${MESES[indice]} de ${anio}` : String(periodo || "");
}

function sumarMeses(periodo, cuantos) {
  const [anio, mes] = periodo.split("-").map((parte) => parseInt(parte, 10));
  const fecha = new Date(anio, mes - 1 + cuantos, 1);
  return `${fecha.getFullYear()}-${dosDigitos(fecha.getMonth() + 1)}`;
}

function fechaCorta(fecha) {
  const texto = String(fecha || "").slice(0, 10);
  if (texto.length === 7) return "Todo el mes";
  const [anio, mes, dia] = texto.split("-");
  return anio && mes && dia ? `${dia}/${mes}/${anio}` : texto;
}

function fechaLarga(fecha) {
  const [anio, mes, dia] = String(fecha || "").slice(0, 10).split("-");
  const indice = parseInt(mes, 10) - 1;
  return MESES[indice] ? `${parseInt(dia, 10)} de ${MESES[indice]} de ${anio}` : "";
}

function sumarDias(fecha, dias) {
  const [anio, mes, dia] = fecha.split("-").map((parte) => parseInt(parte, 10));
  const resultado = new Date(anio, mes - 1, dia + dias);
  return `${resultado.getFullYear()}-${dosDigitos(resultado.getMonth() + 1)}-${dosDigitos(resultado.getDate())}`;
}

function nombreCompleto(persona) {
  return `${persona.nombre || ""} ${persona.apellidos || ""}`.replace(/\s+/g, " ").trim();
}

/** Desactivado desde el listado: no entra al panel ni se ofrece para liquidar. */
function estaHabilitado(empleado) {
  return empleado.activo == null || Number(empleado.activo) !== 0;
}

function estaRetirado(empleado) {
  return Boolean(empleado.fecha_retiro) && String(empleado.fecha_retiro) < hoy();
}

function estaActivo(empleado) {
  return estaHabilitado(empleado) && !estaRetirado(empleado);
}

/** Trabajo al menos un dia del mes: ya habia entrado y no se habia retirado. */
function trabajoEnElMes(empleado, periodo) {
  const ingreso = String(empleado.fecha_ingreso || "");
  const retiro = String(empleado.fecha_retiro || "");
  return (!ingreso || ingreso <= periodo + "-31") && (!retiro || retiro >= periodo + "-01");
}

/** Contratista de solo registro (p. ej. OFICINA): cuenta entregas, nunca se le paga. */
function esPagable(empleado) {
  return empleado.pagable == null || Number(empleado.pagable) !== 0;
}

function tieneRemuneracion(empleado) {
  return Number(empleado.salario_base || 0) > 0 || Number(empleado.valor_encomienda || 0) > 0;
}

function contratoDe(empleado) {
  return String(empleado.tipo_contrato || "NOMINA").toUpperCase() === "SERVICIOS" ? "SERVICIOS" : "NOMINA";
}

function insignia(texto, tipo) {
  return `<span class="nc-insignia ${tipo ? "nc-insignia-" + tipo : ""}">${esc(texto)}</span>`;
}

function opciones(lista, seleccionado) {
  return lista
    .map(([valor, etiqueta]) => {
      const marcado = String(valor) === String(seleccionado) ? " selected" : "";
      return `<option value="${esc(valor)}"${marcado}>${esc(etiqueta)}</option>`;
    })
    .join("");
}

function vacio(icono, titulo, texto, botonHTML) {
  return `<div class="nc-vacio"><div class="nc-vacio-icono">${icono}</div><h3>${esc(titulo)}</h3>` +
    `<p>${esc(texto || "")}</p>${botonHTML || ""}</div>`;
}

function cargando(texto) {
  return `<div class="nc-cargando"><div class="nc-girador"></div>${esc(texto || "Cargando...")}</div>`;
}

function tabla(cabeceras, filas, pie) {
  const ths = cabeceras
    .map((cabecera) => {
      const [texto, clase] = Array.isArray(cabecera) ? cabecera : [cabecera, ""];
      return `<th${clase ? ` class="${clase}"` : ""}>${texto}</th>`;
    })
    .join("");
  return `<div class="nc-tabla-envoltura"><table class="nc-tabla"><thead><tr>${ths}</tr></thead>` +
    `<tbody>${filas.join("")}</tbody>${pie ? `<tfoot>${pie}</tfoot>` : ""}</table></div>`;
}

// -------------------------------- Servidor --------------------------------

let sesionPerdida = false;

/**
 * POST a un /api/* del panel. Con `silencioso` no muestra aviso: se usa para
 * cargar datos; las acciones del usuario si avisan el resultado.
 */
async function api(ruta, datos, silencioso) {
  try {
    const respuesta = await fetch(ruta, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(datos || {}),
      credentials: "same-origin",
    });
    if (respuesta.status === 401 || respuesta.status === 403) {
      mostrarSesionRequerida();
      return { ok: false, sesion: false };
    }
    const resultado = await respuesta.json();
    if (!silencioso || !resultado.ok) {
      mostrarLog(resultado.output || (resultado.ok ? "Listo." : "Ocurrió un error."), resultado.ok ? "exito" : "error");
    }
    if (!silencioso) mostrarDescargas(resultado.descargas);
    return resultado;
  } catch (error) {
    mostrarLog("No se pudo conectar con el panel: " + error, "error");
    return { ok: false };
  }
}

function mostrarSesionRequerida() {
  if (sesionPerdida) return;
  sesionPerdida = true;
  document.querySelector(".nc-app").innerHTML =
    `<div class="nc-sesion"><div class="nc-vacio-icono">🔒</div><h2>Acceso solo para administradores</h2>` +
    `<p>Inicia sesión en el panel con un usuario administrador para ver la nómina y la contabilidad.</p>` +
    `<a class="nc-btn nc-btn-primario" href="/panel">Ir al panel</a></div>`;
  cerrarModal();
}

async function verificarSesion() {
  try {
    const respuesta = await fetch("/api/operador/sesion", { credentials: "same-origin" });
    if (!respuesta.ok) return false;
    const sesion = await respuesta.json();
    return sesion.ok && sesion.rol === "admin";
  } catch (error) {
    return false;
  }
}

// -------------------------------- Modales ---------------------------------

function abrirModal({ titulo, cuerpo, pie, ancho }) {
  zonaModal.innerHTML =
    `<div class="nc-modal-fondo" data-accion="cerrar-fondo">` +
    `<div class="nc-modal${ancho ? " nc-modal-ancho" : ""}" role="dialog" aria-modal="true" aria-label="${esc(titulo)}">` +
    `<div class="nc-modal-cabecera"><h3>${esc(titulo)}</h3>` +
    `<button type="button" class="nc-modal-cerrar" data-accion="cerrar-modal" title="Cerrar">×</button></div>` +
    `<div class="nc-modal-cuerpo">${cuerpo}</div>` +
    `<div class="nc-modal-pie">${pie || ""}` +
    `<button type="button" class="nc-btn nc-btn-contorno" data-accion="cerrar-modal">Cancelar</button></div>` +
    `</div></div>`;
  const primero = zonaModal.querySelector("input:not([type=hidden]), select, textarea");
  if (primero) primero.focus();
}

function cerrarModal() {
  zonaModal.innerHTML = "";
}

function confirmar(titulo, mensajeHTML, textoBoton, accion, id) {
  const dato = id == null ? "" : ` data-id="${esc(id)}"`;
  abrirModal({
    titulo,
    cuerpo: `<p class="nc-modal-ayuda">${mensajeHTML}</p>`,
    pie: `<button type="button" class="nc-btn nc-btn-primario" data-accion="${esc(accion)}"${dato}>${esc(textoBoton)}</button>`,
  });
}

function valorModal(id) {
  const campo = document.getElementById(id);
  return campo ? campo.value.trim() : "";
}

// ------------------------------- Resumen ----------------------------------

async function actualizarResumen() {
  const mes = mesSeleccionado();
  const [empleados, nomina, prestamos, caja, contratistas] = await Promise.all([
    api("/api/empleados", {}, true),
    api("/api/nomina", { mes }, true),
    api("/api/prestamos", { mes }, true),
    api("/api/movimientos", { mes }, true),
    api("/api/liquidaciones/contratistas/mes", { mes }, true),
  ]);
  if (sesionPerdida || mes !== mesSeleccionado()) return;

  const lista = empleados.ok ? empleados.empleados || [] : [];
  const activos = lista.filter((e) => estaActivo(e) && tieneRemuneracion(e));
  const enNomina = activos.filter((e) => contratoDe(e) === "NOMINA").length;
  const enServicios = activos.length - enNomina;

  const filasNomina = (nomina.ok ? nomina.empleados || [] : []).filter((e) => e.liquidado || trabajoEnElMes(e, mes));
  const liquidados = filasNomina.filter((e) => e.liquidado);
  const netoNomina = liquidados.reduce((total, e) => total + Number(e.total_pagar || 0), 0);

  const vigentes = (prestamos.ok ? prestamos.prestamos || [] : []).filter((p) => Number(p.saldo_total) > 0);
  const saldoPrestamos = vigentes.reduce((total, p) => total + Number(p.saldo_total || 0), 0);

  const ingresos = caja.ok ? Number(caja.ingresos || 0) : 0;
  const egresos = caja.ok ? Number(caja.egresos || 0) : 0;
  const saldo = ingresos - egresos;

  const nombreDelMes = MESES[parseInt(mes.slice(5), 10) - 1];
  const pagadoContratistas = contratistas.ok ? Number(contratistas.total_pagado || 0) : 0;
  const entregasPagadas = contratistas.ok ? Number(contratistas.entregas_pagadas || 0) : 0;
  const tarjetas = [
    ["👤", `Nómina de ${nombreDelMes}`, pesos(netoNomina),
      `${enNomina} empleado(s) · ${liquidados.length} de ${filasNomina.length} liquidados`, "azul"],
    ["🚚", `Contratistas en ${nombreDelMes}`, pesos(pagadoContratistas),
      `${enServicios} contratista(s) · ${entregasPagadas} entregas pagadas`, ""],
    ["💳", "Préstamos por cobrar", pesos(saldoPrestamos), `${vigentes.length} registro(s) con saldo`, "ambar"],
    ["📥", "Ingresos del mes", pesos(ingresos), "Libro de caja", "verde"],
    ["📤", "Egresos del mes", pesos(egresos), "Incluye nómina, contratistas y gastos del cierre", "rojo"],
    ["⚖️", "Saldo de caja", pesos(saldo), saldo < 0 ? "Salió más de lo que entró" : "Ingresos menos egresos", saldo < 0 ? "rojo" : "verde"],
  ];
  document.getElementById("nc-resumen").innerHTML = tarjetas
    .map(([icono, etiqueta, valor, sub, color]) =>
      `<div class="nc-kpi${color ? " nc-kpi-" + color : ""}"><span class="nc-kpi-icono">${icono}</span>` +
      `<span class="nc-kpi-valor">${esc(valor)}</span><div class="nc-kpi-etiqueta">${esc(etiqueta)}</div>` +
      `<div class="nc-kpi-sub">${esc(sub)}</div></div>`)
    .join("");
}

function pintarResumenCargando() {
  document.getElementById("nc-resumen").innerHTML = Array.from({ length: 6 })
    .map(() => `<div class="nc-kpi"><span class="nc-kpi-valor nc-kpi-cargando">$ 0.000.000</span>` +
      `<div class="nc-kpi-etiqueta nc-kpi-cargando">cargando</div></div>`)
    .join("");
}

// ------------------------------- Pestanas ---------------------------------

function pintarPestanas() {
  document.getElementById("nc-pestanas").innerHTML = PESTANAS
    .map((p) => `<button type="button" role="tab" class="nc-pestana${p.id === estado.pestana ? " activa" : ""}" ` +
      `id="nc-tab-${p.id}" data-pestana="${p.id}" aria-selected="${p.id === estado.pestana}">${p.icono} ${esc(p.titulo)}</button>`)
    .join("");
  const activa = document.getElementById("nc-tab-" + estado.pestana);
  if (activa && activa.scrollIntoView) activa.scrollIntoView({ block: "nearest", inline: "nearest" });
}

/** Contenedor donde pinta cada vista (debajo de las sub-pestanas). */
function zonaVista() {
  return document.getElementById("nc-vista") || contenido;
}

function pintarVista(html) {
  zonaVista().innerHTML = html;
}

/** La vista valida para una pestana: la pedida, la ultima abierta o la primera. */
function vistaDe(pestana, pedida) {
  const vistas = pestana.vistas.map(([id]) => id);
  if (!vistas.length) return "";
  if (vistas.includes(pedida)) return pedida;
  return vistas.includes(estado.vistas[pestana.id]) ? estado.vistas[pestana.id] : vistas[0];
}

const PINTORES = {
  "empleados/lista": (turno) => cargarPersonal(turno, "NOMINA"),
  "empleados/nomina": (turno) => cargarNomina(turno),
  "empleados/novedades": (turno) => cargarNovedades(turno),
  "empleados/laborales": (turno) => cargarLaborales(turno),
  "contratistas/lista": (turno) => cargarPersonal(turno, "SERVICIOS"),
  "contratistas/diaria": (turno) => cargarPago(turno, "diaria"),
  "contratistas/semanal": (turno) => cargarPago(turno, "semanal"),
  "contratistas/historial": (turno) => cargarHistorialPagos(turno),
  prestamos: (turno) => cargarPrestamos(turno),
  "contabilidad/caja": (turno) => cargarContabilidad(turno),
  "contabilidad/ingresos": (turno) => cargarContabilidad(turno),
  "contabilidad/egresos": (turno) => cargarContabilidad(turno),
  "contabilidad/balances": (turno) => cargarBalances(turno),
  "contabilidad/prestaciones": (turno) => cargarPrestaciones(turno),
};

async function cambiarPestana(id, vistaPedida, sinHistorial) {
  const pestana = PESTANAS.find((p) => p.id === id) || PESTANAS[0];
  const vista = vistaDe(pestana, vistaPedida);
  estado.pestana = pestana.id;
  estado.vista = vista;
  if (vista) estado.vistas[pestana.id] = vista;
  pintarPestanas();
  const clave = vista ? `${pestana.id}/${vista}` : pestana.id;
  if (!sinHistorial) history.replaceState(null, "", "#" + clave);
  const turno = ++estado.turno;
  const pildoras = pestana.vistas.length
    ? `<div class="nc-subpestanas nc-vistas" role="tablist">${pestana.vistas
      .map(([idVista, etiqueta]) => `<button type="button" role="tab" id="nc-vista-${pestana.id}-${idVista}" ` +
        `class="nc-subpestana${idVista === vista ? " activa" : ""}" data-pestana="${pestana.id}" data-vista="${idVista}" ` +
        `aria-selected="${idVista === vista}">${etiqueta}</button>`).join("")}</div>`
    : "";
  contenido.innerHTML = `${pildoras}<div id="nc-vista">${cargando()}</div>`;
  try {
    await PINTORES[clave](turno);
  } catch (error) {
    if (turno === estado.turno) {
      pintarVista(vacio("⚠️", "No se pudo cargar esta pestaña", String(error)));
    }
  }
}

function sigueVigente(turno) {
  return turno === estado.turno && !sesionPerdida;
}

async function refrescar() {
  await cambiarPestana(estado.pestana, estado.vista, true);
  actualizarResumen();
}

// ------------------- Listados: empleados y contratistas -------------------
//
// Dos listados aparte con la misma ficha: los EMPLEADOS (contrato de
// NOMINA) con salario y auxilio de transporte, y los CONTRATISTAS
// (SERVICIOS) con su valor por encomienda entregada. Para pasar a alguien de
// un grupo al otro se cambia el tipo de contrato en "Editar".

const TEXTOS_PERSONAL = {
  NOMINA: {
    titulo: "Empleados de la empresa",
    sub: "Personal con contrato laboral: salario mensual y auxilio de transporte.",
    singular: "empleado",
    plural: "empleados",
    icono: "👤",
  },
  SERVICIOS: {
    titulo: "Contratistas",
    sub: "Personal por prestación de servicios: se le paga por cada encomienda entregada (E).",
    singular: "contratista",
    plural: "contratistas",
    icono: "🚚",
  },
};

async function cargarPersonal(turno, contrato) {
  const pedidos = [api("/api/empleados", {}, true)];
  if (contrato === "SERVICIOS") {
    pedidos.push(api("/api/liquidaciones/dia", { fecha: hoy() }, true));
    pedidos.push(api("/api/liquidaciones/contratistas/mes", { mes: mesSeleccionado() }, true));
  }
  const [resultado, dia, mes] = await Promise.all(pedidos);
  if (!sigueVigente(turno) || !resultado.ok) return;
  estado.empleados = resultado.empleados || [];
  if (contrato === "SERVICIOS") {
    estado.contratistasDia = dia && dia.ok ? dia : null;
    estado.contratistasMes = mes && mes.ok ? mes : null;
  }
  pintarPersonal(contrato);
}

function personalFiltrado(contrato) {
  const { texto, estado: situacion } = estado.filtrosPersonal[contrato];
  const buscado = texto.trim().toLowerCase();
  return estado.empleados.filter((e) => {
    if (contratoDe(e) !== contrato) return false;
    if (situacion === "activos" && !estaActivo(e)) return false;
    if (situacion === "desactivados" && estaHabilitado(e)) return false;
    if (situacion === "retirados" && !(estaHabilitado(e) && estaRetirado(e))) return false;
    if (!buscado) return true;
    return [nombreCompleto(e), e.usuario, e.cedula, e.cargo].join(" ").toLowerCase().includes(buscado);
  });
}

function pintarPersonal(contrato) {
  const textos = TEXTOS_PERSONAL[contrato];
  const filtros = estado.filtrosPersonal[contrato];
  const esEmpleado = contrato === "NOMINA";
  const hoyPorNombre = {};
  ((estado.contratistasDia && estado.contratistasDia.empleados) || []).forEach((c) => {
    hoyPorNombre[c.nombre] = c.entregas_reales;
  });
  const mesPorNombre = (estado.contratistasMes && estado.contratistasMes.por_contratista) || {};

  const filas = personalFiltrado(contrato).map((e) => {
    const habilitado = estaHabilitado(e);
    const situacion = !habilitado
      ? `<small>${insignia("Desactivado", "peligro")}</small>`
      : estaRetirado(e) ? `<small>${insignia("Retirado " + fechaCorta(e.fecha_retiro), "pendiente")}</small>` : "";
    const pagadoMes = mesPorNombre[e.nombre] || { total_pagado: 0, entregas: 0 };
    const columnas = esEmpleado
      ? `<td class="num">${pesos(e.salario_base)}</td>
         <td class="num">${pesos(e.auxilio_transporte)}</td>`
      : `<td class="num">${esPagable(e) ? pesos(e.valor_encomienda) : insignia("Solo registro", "azul")}</td>
         <td class="num">${hoyPorNombre[e.nombre] == null ? "—" : esc(hoyPorNombre[e.nombre])}</td>
         <td class="num">${pesos(pagadoMes.total_pagado)}<small>${esc(pagadoMes.entregas)} entregas</small></td>`;
    return `<tr${habilitado ? "" : ' class="nc-fila-inactiva"'}>
      <td><strong>${esc(nombreCompleto(e))}</strong><small>${esc(e.usuario)} · ${esc(e.rol || "operador")}</small>${situacion}</td>
      <td>${esc(e.cedula || "—")}</td>
      <td>${esc(e.cargo || "—")}</td>
      <td>${e.fecha_ingreso ? fechaCorta(e.fecha_ingreso) : "—"}</td>
      ${columnas}
      <td>${esc(e.celular || "—")}</td>
      <td class="nc-celda-acciones">
        <button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="editar-empleado" data-usuario="${esc(e.usuario)}">✏️ Editar</button>
        ${habilitado
          ? `<button type="button" class="nc-btn nc-btn-contorno nc-btn-mini nc-btn-apagar" data-accion="estado-empleado" data-activo="0" data-usuario="${esc(e.usuario)}">⏸️ Desactivar</button>`
          : `<button type="button" class="nc-btn nc-btn-primario nc-btn-mini" data-accion="estado-empleado" data-activo="1" data-usuario="${esc(e.usuario)}">▶️ Activar</button>`}
        ${esEmpleado ? `<button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="certificado" data-usuario="${esc(e.usuario)}">📜 Certificado</button>` : ""}
      </td>
    </tr>`;
  });

  const total = estado.empleados.filter((e) => contratoDe(e) === contrato).length;
  const cabeceras = esEmpleado
    ? ["Empleado", "Cédula", "Cargo", "Ingreso",
      ["Salario base", "num"], ["Aux. transporte", "num"], "Celular", "Acciones"]
    : ["Contratista", "Cédula", "Cargo", "Ingreso", ["Valor por encomienda", "num"], ["Entregas hoy", "num"],
      [`Pagado en ${MESES[parseInt(mesSeleccionado().slice(5), 10) - 1]}`, "num"], "Celular", "Acciones"];
  const otroGrupo = esEmpleado
    ? `<button type="button" class="nc-btn nc-btn-contorno" data-pestana="contratistas" data-vista="lista">🚚 Ver contratistas</button>`
    : `<button type="button" class="nc-btn nc-btn-contorno" data-pestana="empleados" data-vista="lista">👤 Ver empleados</button>`;
  const importar = esEmpleado
    ? `<button type="button" class="nc-btn nc-btn-contorno" data-accion="importar-fichas">📥 Importar fichas</button>`
    : "";
  const pago = esEmpleado
    ? `<button type="button" class="nc-btn nc-btn-primario" data-pestana="empleados" data-vista="nomina">💵 Ir a la nómina</button>`
    : `<button type="button" class="nc-btn nc-btn-primario" data-pestana="contratistas" data-vista="diaria">📅 Pagar entregas</button>`;

  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>${esc(textos.titulo)}</h2><small>${esc(textos.sub)}</small></div>
      <div class="nc-acciones"><button type="button" class="nc-btn nc-btn-primario" data-accion="nuevo-empleado" data-contrato="${contrato}">➕ Nuevo ${esc(textos.singular)}</button>${importar}${otroGrupo}${pago}</div>
    </div>
    <div class="nc-aviso nc-aviso-info">${esEmpleado
      ? "Aquí solo aparecen los <strong>empleados</strong> (contrato de nómina). Se liquidan cada mes con salario proporcional, auxilio de transporte, salud y pensión, y tienen derecho a prestaciones sociales."
      : "Aquí solo aparecen los <strong>contratistas</strong> (prestación de servicios). No tienen salario ni prestaciones: se les paga por cada encomienda entregada (estado E, por fecha de entrega), por día o por semana."}
      Agregue personas con <strong>➕ Nuevo ${esc(textos.singular)}</strong>. <strong>Desactivar</strong> no borra su historial: deja de entrar al panel y de aparecer para liquidar, y se puede activar de nuevo. Para pasar a alguien al otro grupo, cambie su tipo de contrato en <em>Editar</em>.</div>
    <div class="nc-filtros nc-filtros-dos">
      <div><label for="nc-per-texto">Buscar</label><input id="nc-per-texto" data-filtro="personal" data-contrato="${contrato}" placeholder="Nombre, usuario, cédula o cargo" value="${esc(filtros.texto)}"></div>
      <div><label for="nc-per-estado">Estado</label><select id="nc-per-estado" data-filtro="personal" data-contrato="${contrato}">
        ${opciones([["activos", "Activos"], ["desactivados", "Desactivados"], ["retirados", "Retirados"], ["", "Todos"]], filtros.estado)}</select></div>
    </div>
    <div class="nc-estado-linea"><span><b>${filas.length}</b> de ${total} ${esc(textos.plural)}</span>${!esEmpleado && estado.contratistasMes
      ? `<span>Pagado en ${esc(nombreMes(mesSeleccionado()))}: <b>${pesos(estado.contratistasMes.total_pagado)}</b></span>` : ""}</div>
    ${filas.length
      ? tabla(cabeceras, filas)
      : vacio(textos.icono, total ? `Ningún ${textos.singular} coincide con el filtro` : `Aún no hay ${textos.plural}`,
        total ? "Cambie el filtro para ver más." : `Agréguelo con el botón Nuevo ${textos.singular}.`,
        total ? "" : `<button type="button" class="nc-btn nc-btn-primario" data-accion="nuevo-empleado" data-contrato="${contrato}">➕ Nuevo ${esc(textos.singular)}</button>`)}`);
}

function leerFiltrosPersonal(contrato) {
  estado.filtrosPersonal[contrato] = {
    texto: document.getElementById("nc-per-texto").value,
    estado: document.getElementById("nc-per-estado").value,
  };
  const foco = document.activeElement && document.activeElement.id;
  const posicion = document.activeElement && document.activeElement.selectionStart;
  pintarPersonal(contrato);
  const campo = foco && document.getElementById(foco);
  if (campo) {
    campo.focus();
    if (typeof posicion === "number" && campo.setSelectionRange) campo.setSelectionRange(posicion, posicion);
  }
}

/** Con `usuario` edita a alguien; con `contratoNuevo` (NOMINA o SERVICIOS) da de alta a una persona. */
function modalEmpleado(usuario, contratoNuevo) {
  const nuevo = !usuario;
  const e = nuevo
    ? { usuario: "", nombre: "", tipo_contrato: contratoNuevo, fecha_ingreso: hoy(), salario_base: 0, auxilio_transporte: 0, valor_encomienda: 0 }
    : estado.empleados.find((x) => x.usuario === usuario);
  if (!e) return;
  const contrato = contratoDe(e);
  const singular = TEXTOS_PERSONAL[contrato].singular;
  abrirModal({
    titulo: nuevo ? "Nuevo " + singular : "Datos laborales de " + nombreCompleto(e),
    cuerpo: `
      <p class="nc-modal-ayuda">${nuevo
        ? `Se crea también su <strong>usuario del panel</strong> (rol operador), con el que registra salidas y cierres.
          El <strong>nombre</strong> debe ser igual al de la columna OPERADOR de las planillas de Envía.`
        : `Usuario <strong>${esc(e.usuario)}</strong>. Si cambia el nombre, el sistema reasigna su historial
          (guías, cierres, préstamos y nómina) al nombre nuevo.`}
        El <strong>tipo de contrato</strong> decide si aparece en Empleados (nómina) o en Contratistas (servicios).</p>
      <div class="nc-form">
        ${nuevo ? `<div class="nc-campo"><label for="m-usuario">Usuario para entrar *</label><input id="m-usuario" class="nc-control" autocomplete="off" placeholder="ej. jperez">
          <small>Sin espacios ni tildes.</small></div>
        <div class="nc-campo"><label for="m-clave">Contraseña *</label><input id="m-clave" type="password" class="nc-control" autocomplete="new-password">
          <small>Mínimo 4 caracteres.</small></div>` : ""}
        <div class="nc-campo"><label for="m-nombre">Nombre (como en las planillas)${nuevo ? " *" : ""}</label><input id="m-nombre" class="nc-control" value="${esc(e.nombre)}"></div>
        <div class="nc-campo"><label for="m-apellidos">Apellidos</label><input id="m-apellidos" class="nc-control" value="${esc(e.apellidos || "")}"></div>
        <div class="nc-campo"><label for="m-cedula">Cédula</label><input id="m-cedula" class="nc-control" inputmode="numeric" value="${esc(e.cedula || "")}"></div>
        <div class="nc-campo"><label for="m-cargo">Cargo</label><input id="m-cargo" class="nc-control" value="${esc(e.cargo || "")}"></div>
        <div class="nc-campo"><label for="m-celular">Celular</label><input id="m-celular" class="nc-control" inputmode="tel" value="${esc(e.celular || "")}">
          <small>Se le muestra al cliente cuando la guía va en reparto.</small></div>
        <div class="nc-campo"><label for="m-contrato">Tipo de contrato</label><select id="m-contrato" class="nc-control" data-cambio="contrato-modal">
          ${opciones([["NOMINA", "Nómina (salario mensual)"], ["SERVICIOS", "Servicios (pago por encomienda)"]], contrato)}</select></div>
        <div class="nc-campo"><label for="m-ingreso">Fecha de ingreso</label><input id="m-ingreso" type="date" class="nc-control" value="${esc(e.fecha_ingreso || "")}"></div>
        <div class="nc-campo"><label for="m-retiro">Fecha de retiro</label><input id="m-retiro" type="date" class="nc-control" value="${esc(e.fecha_retiro || "")}">
          <small>Vacía mientras siga trabajando.</small></div>
        <div class="nc-campo" data-contrato="NOMINA"><label for="m-salario">Salario base mensual</label><input id="m-salario" class="nc-control" inputmode="numeric" data-moneda value="${esc(miles(e.salario_base))}"></div>
        <div class="nc-campo" data-contrato="NOMINA"><label for="m-auxilio">Auxilio de transporte</label><input id="m-auxilio" class="nc-control" inputmode="numeric" data-moneda value="${esc(miles(e.auxilio_transporte))}"></div>
        <div class="nc-campo" data-contrato="NOMINA"><label for="m-fondo">Fondo de cesantías</label><input id="m-fondo" class="nc-control" list="m-fondos" autocomplete="off" value="${esc(e.fondo_cesantias || "")}">
          <datalist id="m-fondos">${FONDOS_CESANTIAS.map((f) => `<option value="${esc(f)}"></option>`).join("")}</datalist>
          <small>Donde se le consignan las cesantías cada año.</small></div>
        <div class="nc-campo" data-contrato="SERVICIOS"><label for="m-encomienda">Valor por encomienda entregada</label><input id="m-encomienda" class="nc-control" inputmode="numeric" data-moneda value="${esc(miles(e.valor_encomienda))}"></div>
        <div class="nc-campo" data-contrato="SERVICIOS"><label class="nc-check"><input id="m-solo-registro" type="checkbox"${esPagable(e) ? "" : " checked"}>
          <span><strong>Solo registro, no se le paga</strong><small>Para un puesto como OFICINA: sus entregas cuentan en las estadísticas, pero nunca aparece en el pago diario ni en el semanal.</small></span></label></div>
      </div>`,
    pie: nuevo
      ? `<button type="button" class="nc-btn nc-btn-primario" data-accion="crear-empleado">➕ Crear ${esc(singular)}</button>`
      : `<button type="button" class="nc-btn nc-btn-primario" data-accion="guardar-empleado" data-usuario="${esc(e.usuario)}">Guardar datos</button>`,
  });
  alternarCamposContrato();
}

// Sugerencias del campo; se puede escribir otro.
const FONDOS_CESANTIAS = ["PORVENIR", "PROTECCION", "COLFONDOS", "SKANDIA", "FONDO NACIONAL DEL AHORRO"];

function alternarCamposContrato() {
  const contrato = valorModal("m-contrato");
  zonaModal.querySelectorAll("[data-contrato]").forEach((campo) => {
    campo.classList.toggle("nc-oculto", campo.dataset.contrato !== contrato);
  });
}

function datosModalEmpleado() {
  return {
    nombre: valorModal("m-nombre"),
    apellidos: valorModal("m-apellidos"),
    cedula: valorModal("m-cedula"),
    cargo: valorModal("m-cargo"),
    celular: valorModal("m-celular"),
    fecha_ingreso: valorModal("m-ingreso"),
    fecha_retiro: valorModal("m-retiro"),
    tipo_contrato: valorModal("m-contrato"),
    salario_base: String(numero(valorModal("m-salario"))),
    auxilio_transporte: String(numero(valorModal("m-auxilio"))),
    valor_encomienda: String(numero(valorModal("m-encomienda"))),
    fondo_cesantias: valorModal("m-fondo"),
    pagable: document.getElementById("m-solo-registro") && document.getElementById("m-solo-registro").checked ? "0" : "1",
  };
}

async function guardarEmpleado(usuario) {
  const resultado = await api("/api/empleados/guardar", { usuario, ...datosModalEmpleado() });
  if (!resultado.ok) return;
  cerrarModal();
  await refrescar();
}

async function crearEmpleado() {
  const datos = { usuario: valorModal("m-usuario"), password: document.getElementById("m-clave").value, ...datosModalEmpleado() };
  if (!datos.usuario || !datos.nombre || !datos.password) {
    mostrarAviso("Usuario, contraseña y nombre son obligatorios.", "error");
    return;
  }
  const resultado = await api("/api/empleados/crear", datos);
  if (!resultado.ok) return;
  cerrarModal();
  // Que la persona nueva quede a la vista aunque el filtro dijera otra cosa.
  estado.filtrosPersonal[datos.tipo_contrato] = { texto: "", estado: "activos" };
  await refrescar();
}

// ------------------------- Importar fichas --------------------------------
// Cedula, nombre completo, cargo y salario desde un Excel. Dos pasos: el
// servidor propone a quien corresponde cada fila y nada se guarda hasta
// que el administrador confirma.

function modalImportarFichas() {
  abrirModal({
    titulo: "Importar fichas de empleados",
    cuerpo: `<p class="nc-modal-ayuda">Suba un Excel (.xlsx) o CSV con una fila por empleado. Columnas que se leen:
      <strong>DOCUMENTO</strong>, <strong>NOMBRE COMPLETO</strong>, CARGO, SALARIO BASICO, AUXILIO DE TRANSPORTE,
      TIPO CONTRATO, CELULAR y FECHA INGRESO (solo el nombre es obligatorio).</p>
      <p class="nc-modal-ayuda">Antes de guardar verá a quién corresponde cada fila y qué cambia. <strong>El nombre
      del sistema no se cambia</strong>, porque es el que aparece en las planillas de Envía: lo que falta del nombre
      completo queda en los apellidos.</p>
      <label for="m-fichas-archivo">Archivo</label>
      <input id="m-fichas-archivo" type="file" accept=".xlsx,.xls,.csv">`,
    pie: `<button type="button" class="nc-btn nc-btn-primario" data-accion="confirmar-leer-fichas">Ver vista previa</button>`,
  });
}

async function leerFichas() {
  const archivo = (document.getElementById("m-fichas-archivo").files || [])[0];
  if (!archivo) {
    mostrarAviso("Elija el archivo de fichas.", "error");
    return;
  }
  const formulario = new FormData();
  formulario.append("archivo", archivo, archivo.name);
  let subida;
  try {
    const respuesta = await fetch("/api/subir-archivo", { method: "POST", body: formulario, credentials: "same-origin" });
    if (respuesta.status === 401 || respuesta.status === 403) {
      mostrarSesionRequerida();
      return;
    }
    subida = await respuesta.json();
  } catch (error) {
    mostrarLog("No se pudo subir el archivo: " + error, "error");
    return;
  }
  if (!subida.ok || !(subida.rutas || []).length) {
    mostrarLog(subida.output || "No se pudo subir el archivo.", "error");
    return;
  }
  const previa = await api("/api/empleados/importar/vista-previa", { ruta: subida.rutas[0] }, true);
  if (!previa.ok) return;
  estado.importacion = { filas: previa.filas || [], empleados: previa.empleados || [] };
  pintarVistaPreviaFichas();
}

function pintarVistaPreviaFichas() {
  const { filas, empleados } = estado.importacion;
  const lista = [["", "➕ Crear como empleado nuevo"],
    ...empleados.map((e) => [e.usuario, `${nombreCompleto(e)} (${e.usuario})`])];
  const filasHTML = filas.map((f) => {
    const ficha = f.ficha;
    const marcada = !f.usuario || f.cambios.length > 0;
    const detalle = f.usuario
      ? (f.cambios.length
        ? `<ul class="nc-cambios">${f.cambios.map((c) =>
          `<li><b>${esc(c.campo)}:</b> ${c.antes === "" ? "<em>vacío</em>" : esc(c.antes)} → <strong>${esc(c.despues)}</strong></li>`).join("")}</ul>`
        : `<small>Ya tiene estos datos.</small>`)
      : `<small>Se creará con un usuario y una clave al azar (cámbiela en el Módulo Usuarios).</small>`;
    return `<tr>
      <td><input type="checkbox" class="nc-ficha-check" data-indice="${f.indice}"${marcada ? " checked" : ""} aria-label="Incluir ${esc(ficha.nombre_completo)}"></td>
      <td><strong>${esc(ficha.nombre_completo)}</strong><small>${esc(ficha.documento || "sin documento")} · ${esc(ficha.cargo || "sin cargo")}</small>
        ${ficha.salario_base ? `<small>Salario ${pesos(ficha.salario_base)} · Aux. ${pesos(ficha.auxilio_transporte || 0)}</small>` : ""}</td>
      <td><select class="nc-ficha-usuario" data-indice="${f.indice}" aria-label="Persona del sistema">${opciones(lista, f.usuario)}</select>
        <small>${esc(f.motivo)}</small></td>
      <td>${detalle}${f.aviso ? `<div class="nc-aviso nc-aviso-mini">${esc(f.aviso)}</div>` : ""}</td>
    </tr>`;
  });
  abrirModal({
    titulo: `Vista previa: ${filas.length} ficha(s)`,
    ancho: true,
    cuerpo: `<p class="nc-modal-ayuda">Revise a quién corresponde cada fila. Si el sistema no la reconoció, elija a la
      persona en la lista o déjela en <em>Crear como empleado nuevo</em>. Solo se guardan las filas marcadas.</p>
      ${tabla(["", "En el archivo", "Persona del sistema", "Qué cambia"], filasHTML)}`,
    pie: `<button type="button" class="nc-btn nc-btn-primario" data-accion="confirmar-aplicar-fichas">Guardar fichas marcadas</button>`,
  });
}

async function aplicarFichas() {
  const { filas } = estado.importacion || { filas: [] };
  const elegidas = [];
  zonaModal.querySelectorAll(".nc-ficha-check").forEach((casilla) => {
    if (!casilla.checked) return;
    const indice = Number(casilla.dataset.indice);
    const fila = filas.find((f) => f.indice === indice);
    const selector = zonaModal.querySelector(`.nc-ficha-usuario[data-indice="${indice}"]`);
    if (fila) elegidas.push({ ficha: fila.ficha, usuario: selector ? selector.value : fila.usuario });
  });
  if (!elegidas.length) {
    mostrarAviso("Marque al menos una ficha.", "error");
    return;
  }
  const resultado = await api("/api/empleados/importar/aplicar", { filas: elegidas });
  if (!resultado.ok) return;
  cerrarModal();
  estado.importacion = null;
  estado.filtrosPersonal.NOMINA = { texto: "", estado: "activos" };
  await refrescar();
}

function preguntarEstadoEmpleado(usuario, activo) {
  const e = estado.empleados.find((x) => x.usuario === usuario);
  if (!e) return;
  if (activo) {
    cambiarEstadoEmpleado(usuario, true);
    return;
  }
  confirmar(
    "Desactivar a " + nombreCompleto(e),
    `<strong>${esc(nombreCompleto(e))}</strong> ya no podrá entrar al panel ni aparecerá para liquidar
      (nómina o pago de entregas). Su historial, préstamos y pagos ya hechos se conservan, y puede activarlo de nuevo cuando quiera.`,
    "⏸️ Desactivar",
    "confirmar-desactivar-empleado",
    usuario,
  );
}

async function cambiarEstadoEmpleado(usuario, activo) {
  const resultado = await api("/api/empleados/estado", { usuario, activo: activo ? "1" : "0" });
  if (!resultado.ok) return;
  cerrarModal();
  await refrescar();
}

// -------------------------------- Nomina ----------------------------------

async function cargarNomina(turno) {
  const resultado = await api("/api/nomina", { mes: mesSeleccionado() }, true);
  if (!sigueVigente(turno) || !resultado.ok) return;
  estado.nomina = resultado.empleados || [];
  estado.oficina = resultado.oficina || estado.oficina;
  pintarNomina();
}

/** Mismo calculo que `calcular_nomina_empleado`, para ver el neto al escribir. */
function calcularFilaNomina(valores, diasIncapacidad) {
  const dias = Math.max(0, Math.min(numero(valores.dias), 30));
  // La incapacidad se paga de salario pero no de auxilio de transporte.
  const incapacidad = Math.max(0, Math.min(Number(diasIncapacidad || 0), dias));
  const salario = Math.round((numero(valores.salario) * dias) / 30);
  const auxilio = Math.round((numero(valores.auxilio) * (dias - incapacidad)) / 30);
  const salud = Math.round(salario * 0.04);
  const pension = Math.round(salario * 0.04);
  const devengado = salario + auxilio + numero(valores.bonificaciones);
  const descuentos = salud + pension + numero(valores.prestamos) + numero(valores.otros);
  return { salud, pension, devengado, descuentos, neto: devengado - descuentos };
}

const CAMPOS_NOMINA = [
  ["salario", "salario_base", "", true],
  ["dias", "dias_trabajados", "nc-entrada-corta", false],
  ["auxilio", "auxilio_transporte", "", true],
  ["bonificaciones", "bonificaciones", "", true],
  ["prestamos", "descuento_prestamos", "", true],
  ["otros", "otros_descuentos", "", true],
];

/** Filas que se muestran: quien trabajo ese mes, o ya quedo liquidado en el. */
function filasVisiblesNomina() {
  const mes = mesSeleccionado();
  return estado.nomina
    .map((e, indice) => indice)
    .filter((indice) => estado.nomina[indice].liquidado || trabajoEnElMes(estado.nomina[indice], mes));
}

/** Las novedades del mes, bajo el nombre del empleado en la nomina. */
function etiquetasNovedades(e) {
  const lista = e.novedades || [];
  if (!lista.length) return "";
  const efecto = (n) => n.tipo === "INCAPACIDAD" ? "sin auxilio" : "sin salario ni auxilio";
  const chips = lista.map((n) => `<span class="nc-chip-novedad nc-chip-${n.tipo === "INCAPACIDAD" ? "incapacidad" : "sin-pago"}" ` +
    `title="${esc(n.etiqueta)} del ${fechaCorta(n.fecha_inicio)} al ${fechaCorta(n.fecha_fin)}: ${efecto(n)}">` +
    `${n.tipo === "INCAPACIDAD" ? "🩺" : "⛔"} ${esc(n.etiqueta)} ${n.dias} d</span>`).join("");
  // Novedad sin salario registrada despues de liquidar con mas dias de los que corresponden.
  const desfase = e.liquidado && Number(e.dias_trabajados) > 30 - Number(e.dias_sin_salario || 0);
  return `<span class="nc-chips-novedad">${chips}</span>` +
    (desfase ? `<small class="nc-negativo">Revise los días: hay ${e.dias_sin_salario} sin pago y se liquidaron ${e.dias_trabajados}.</small>` : "");
}

/** "ALEJANDRO ACUÑA" -> "AA", para el circulo de la fila. */
function iniciales(texto) {
  const partes = String(texto || "").trim().split(/\s+/).filter(Boolean);
  return ((partes[0] || "?")[0] + (partes.length > 1 ? partes[1][0] : "")).toUpperCase();
}

/** Campo de dinero o de dias de una fila de la nomina. */
function entradaNomina(e, indice, [campo, clave, clase, moneda]) {
  const entrada = `<input class="nc-entrada ${clase}" inputmode="numeric" data-fila="${indice}" data-campo="${campo}"` +
    `${moneda ? " data-moneda" : ""} value="${esc(moneda ? miles(e[clave]) : e[clave])}" aria-label="${esc(campo)} de ${esc(e.nombre)}">`;
  return `<td class="num">${moneda ? `<span class="nc-moneda">${entrada}</span>` : entrada}</td>`;
}

function pintarNomina() {
  const mes = mesSeleccionado();
  const visibles = filasVisiblesNomina();
  const ocultos = estado.nomina.filter((_, indice) => !visibles.includes(indice));
  const [devengo, deduccion] = [CAMPOS_NOMINA.slice(0, 4), CAMPOS_NOMINA.slice(4)];
  const filas = visibles.map((indice) => {
    const e = estado.nomina[indice];
    const nombre = nombreCompleto(e);
    return `<tr data-fila="${indice}">
      <td class="nc-col-empleado"><div class="nc-persona">
        <span class="nc-avatar" aria-hidden="true">${esc(iniciales(nombre))}</span>
        <div><strong>${esc(nombre)}</strong><small>${esc(e.cargo || "Sin cargo")}${e.cedula ? " · C.C. " + esc(e.cedula) : ""}</small>${etiquetasNovedades(e)}</div>
      </div></td>
      ${devengo.map((c) => entradaNomina(e, indice, c)).join("")}
      ${deduccion.map((c) => entradaNomina(e, indice, c)).join("")}
      <td class="num nc-aportes" data-salida="aportes"></td>
      <td class="num nc-neto"><span data-salida="neto"></span><small data-salida="estado"></small></td>
      <td class="nc-celda-acciones">
        <button type="button" class="nc-btn nc-btn-primario nc-btn-mini" data-accion="liquidar" data-fila="${indice}">${e.liquidado ? "Actualizar" : "Liquidar"}</button>
        ${e.liquidado ? `<button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="colilla" data-fila="${indice}" title="Colilla de pago" aria-label="Colilla de pago de ${esc(e.nombre)}">🖨️ Colilla</button>` : ""}
      </td>
    </tr>`;
  });
  estado.nominaVisibles = visibles;

  const liquidados = estado.nomina.filter((e) => e.liquidado);
  const notaOcultos = ocultos.length
    ? `<div class="nc-aviso nc-aviso-info">No se muestran porque no trabajaron en ${esc(nombreMes(mes))}: ` +
      ocultos.map((e) => `<strong>${esc(nombreCompleto(e))}</strong> (${e.fecha_retiro && e.fecha_retiro < mes + "-01"
        ? "retiro " + fechaCorta(e.fecha_retiro) : "ingreso " + fechaCorta(e.fecha_ingreso)})`).join(", ") + ".</div>"
    : "";
  const tablaNomina = `<div class="nc-tabla-envoltura nc-tabla-nomina"><table class="nc-tabla">
    <thead>
      <tr class="nc-grupos">
        <th rowspan="2" class="nc-col-empleado">Empleado</th>
        <th colspan="4" class="nc-grupo nc-grupo-devengo">Devengado</th>
        <th colspan="3" class="nc-grupo nc-grupo-deduccion">Deducciones</th>
        <th rowspan="2" class="num nc-col-neto">Neto a pagar</th>
        <th rowspan="2">Acciones</th>
      </tr>
      <tr>
        <th class="num">Salario base</th><th class="num">Días</th><th class="num">Auxilio transp.</th><th class="num">Bonificación</th>
        <th class="num"><span title="Cuotas de préstamos y adelantos del mes">Préstamos</span></th><th class="num">Otros desc.</th>
        <th class="num"><span title="Salud 4 % + pensión 4 %, solo sobre el salario">Salud y pensión</span></th>
      </tr>
    </thead>
    <tbody>${filas.join("")}</tbody>
    <tfoot><tr>
      <td class="nc-col-empleado">TOTALES</td>
      <td colspan="4" class="num"><small>Devengado</small><span id="nc-tot-devengado"></span></td>
      <td colspan="2" class="num"><small>Préstamos y otros</small><span id="nc-tot-otros"></span></td>
      <td class="num"><small>Aportes</small><span id="nc-tot-aportes"></span></td>
      <td class="num nc-col-neto"><small>Neto</small><span id="nc-tot-neto"></span></td><td></td>
    </tr></tfoot>
  </table></div>`;

  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>Nómina de ${esc(nombreMes(mes))}</h2>
        <small>Empleados con contrato de NÓMINA. Salario proporcional sobre 30 días; salud y pensión del 4 % solo sobre el salario.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-nomina" data-formato="excel">📊 Excel</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-nomina" data-formato="pdf">📄 PDF</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="colillas" ${liquidados.length ? "" : "disabled"}>✍️ Colillas de pago</button>
        <button type="button" class="nc-btn nc-btn-primario" data-accion="liquidar-todos" ${estado.nomina.length ? "" : "disabled"}>✅ Liquidar todos</button>
      </div>
    </div>
    <div class="nc-nomina-kpis" id="nc-nomina-estado"></div>
    <details class="nc-aviso nc-ayuda-plegable"><summary><strong>Orden de trabajo</strong> y cómo se propone el descuento</summary><p>
      1. Revise salario y auxilio en <em>Empleados</em>. 2. Registre los préstamos y adelantos del mes.
      3. Ajuste días, bonificaciones y descuentos, y liquide (también con <kbd>Enter</kbd> en la fila).
      El descuento de préstamos se propone solo: la cuota del mes (capital más 2 % de interés) y los adelantos
      de salario tomados en el cierre. Lo liquidado entra solo a <strong>Contabilidad</strong> como egreso <strong>NÓMINA</strong>
      del mes, ya neto de descuentos.</p></details>
    ${visibles.length
      ? tablaNomina
      : vacio("💵", "No hay empleados con contrato de NÓMINA", "Asígnelo en la pestaña Empleados.",
        `<button type="button" class="nc-btn nc-btn-primario" data-pestana="empleados" data-vista="lista">Ir al listado de empleados</button>`)}
    ${notaOcultos}`);

  visibles.forEach((indice) => refrescarFilaNomina(indice));
  refrescarTotalesNomina();
}

function valoresFilaNomina(indice) {
  const valores = {};
  contenido.querySelectorAll(`input[data-fila="${indice}"]`).forEach((campo) => {
    valores[campo.dataset.campo] = campo.value;
  });
  return valores;
}

function filaNominaCambio(indice) {
  const e = estado.nomina[indice];
  const valores = valoresFilaNomina(indice);
  return CAMPOS_NOMINA.some(([campo, clave]) => numero(valores[campo]) !== numero(e[clave])) ||
    (e.liquidado && Number(e.dias_incapacidad || 0) !== Number(e.dias_incapacidad_guardado || 0));
}

function refrescarFilaNomina(indice) {
  const fila = contenido.querySelector(`tr[data-fila="${indice}"]`);
  if (!fila) return;
  const e = estado.nomina[indice];
  const valores = valoresFilaNomina(indice);
  const calculo = calcularFilaNomina(valores, e.dias_incapacidad);
  fila.querySelector('[data-salida="aportes"]').innerHTML =
    `${pesos(calculo.salud + calculo.pension)}<small>${pesos(calculo.salud)} + ${pesos(calculo.pension)}</small>`;
  const celdaNeto = fila.querySelector('[data-salida="neto"]');
  celdaNeto.textContent = pesos(calculo.neto);
  celdaNeto.classList.toggle("nc-negativo", calculo.neto < 0);
  celdaNeto.title = calculo.neto < 0 ? "Los descuentos superan lo devengado" : "";
  // Los ceros se ven en gris: asi resalta lo que si se digito.
  fila.querySelectorAll("input[data-moneda]").forEach((campo) => campo.classList.toggle("nc-cero", !numero(campo.value)));
  const cambio = filaNominaCambio(indice);
  const sinSalario = !numero(valores.salario);
  fila.classList.toggle("nc-fila-sucia", e.liquidado && cambio);
  fila.classList.toggle("nc-fila-liquidada", e.liquidado && !cambio);
  fila.classList.toggle("nc-fila-pendiente", !e.liquidado && !sinSalario);
  fila.classList.toggle("nc-fila-apagada", !e.liquidado && sinSalario);
  fila.querySelector('[data-salida="estado"]').innerHTML = !e.liquidado
    ? (sinSalario ? insignia("Sin salario", "peligro") : insignia("Pendiente", "pendiente"))
    : cambio ? insignia("Sin guardar", "peligro") : insignia("Liquidado", "ok");
}

function refrescarTotalesNomina() {
  const visibles = estado.nominaVisibles || [];
  let aportes = 0;
  let neto = 0;
  let devengado = 0;
  let otros = 0;
  visibles.forEach((indice) => {
    const valores = valoresFilaNomina(indice);
    const calculo = calcularFilaNomina(valores, estado.nomina[indice].dias_incapacidad);
    aportes += calculo.salud + calculo.pension;
    neto += calculo.neto;
    devengado += calculo.devengado;
    otros += numero(valores.prestamos) + numero(valores.otros);
  });
  const poner = (id, valor) => {
    const celda = document.getElementById(id);
    if (celda) celda.textContent = pesos(valor);
  };
  poner("nc-tot-aportes", aportes);
  poner("nc-tot-neto", neto);
  poner("nc-tot-devengado", devengado);
  poner("nc-tot-otros", otros);

  const liquidados = visibles.filter((indice) => estado.nomina[indice].liquidado);
  const netoLiquidado = liquidados.reduce((total, indice) => total + Number(estado.nomina[indice].total_pagar || 0), 0);
  const avance = visibles.length ? Math.round((liquidados.length * 100) / visibles.length) : 0;
  const caja = document.getElementById("nc-nomina-estado");
  if (!caja) return;
  const tarjeta = (tipo, etiqueta, valor, sub) =>
    `<div class="nc-nkpi nc-nkpi-${tipo}"><span class="nc-nkpi-etiqueta">${etiqueta}</span>` +
    `<strong class="nc-nkpi-valor">${valor}</strong>${sub ? `<span class="nc-nkpi-sub">${sub}</span>` : ""}</div>`;
  caja.innerHTML =
    tarjeta("avance", "Liquidados", `${liquidados.length} <small>de ${visibles.length}</small>`,
      `<span class="nc-barra" role="progressbar" aria-valuenow="${avance}" aria-valuemin="0" aria-valuemax="100">` +
      `<span style="width:${avance}%"></span></span>${visibles.length - liquidados.length} pendiente(s)`) +
    tarjeta("devengo", "Total devengado", pesos(devengado), "Salario, auxilio y bonificaciones") +
    tarjeta("deduccion", "Total deducciones", pesos(aportes + otros), `Aportes ${pesos(aportes)} · Préstamos y otros ${pesos(otros)}`) +
    tarjeta("neto", "Neto a pagar", pesos(neto), "Según lo digitado en la tabla") +
    tarjeta("ok", "Neto ya liquidado", pesos(netoLiquidado), `${liquidados.length} colilla(s) disponibles`);
}

function datosLiquidacionNomina(indice) {
  const e = estado.nomina[indice];
  const valores = valoresFilaNomina(indice);
  return {
    mes: mesSeleccionado(),
    empleado: e.nombre,
    salario_base: String(numero(valores.salario)),
    dias_trabajados: String(Math.max(0, Math.min(numero(valores.dias), 30))),
    dias_incapacidad: String(Number(e.dias_incapacidad || 0)),
    auxilio_transporte: String(numero(valores.auxilio)),
    bonificaciones: String(numero(valores.bonificaciones)),
    otros_descuentos: String(numero(valores.otros)),
    descuento_prestamos: String(numero(valores.prestamos)),
    observaciones: e.observaciones || "",
  };
}

async function liquidarFila(indice) {
  const resultado = await api("/api/nomina/liquidar", datosLiquidacionNomina(indice));
  if (resultado.ok) await refrescar();
}

/** "Liquidar todos" deja por fuera a quien no tiene salario: saldria en $ 0. */
function filasALiquidar() {
  return (estado.nominaVisibles || []).filter((indice) => numero(valoresFilaNomina(indice).salario) > 0);
}

function preguntarLiquidarTodos() {
  const filas = filasALiquidar();
  const omitidos = (estado.nominaVisibles || []).length - filas.length;
  if (!filas.length) {
    mostrarLog("Ningún empleado de la tabla tiene salario. Configúrelo en la pestaña Empleados.", "advertencia");
    return;
  }
  confirmar(
    "Liquidar toda la nómina",
    `Se liquidarán <strong>${filas.length}</strong> empleado(s) para <strong>${esc(nombreMes(mesSeleccionado()))}</strong>
     con los valores que se ven en la tabla. Los ya liquidados se actualizan.` +
     (omitidos ? ` Se omite(n) <strong>${omitidos}</strong> sin salario configurado.` : ""),
    "Sí, liquidar todos",
    "confirmar-liquidar-todos",
  );
}

async function liquidarTodos() {
  cerrarModal();
  // Todo se lee de la tabla ANTES de la primera peticion, periodo incluido. Si
  // se leyera fila por fila entre peticiones y el usuario cambiara de pestana
  // o de mes mientras corre, los campos ya no existirian y se guardarian
  // salario y dias en cero encima de la nomina buena.
  const mes = mesSeleccionado();
  const lote = filasALiquidar().map((indice) => datosLiquidacionNomina(indice));
  let procesados = 0;
  for (const datos of lote) {
    const resultado = await api("/api/nomina/liquidar", datos, true);
    if (resultado.ok) procesados += 1;
  }
  mostrarLog(`Se liquidaron ${procesados} de ${lote.length} empleado(s) para ${nombreMes(mes)}.`, "exito");
  await refrescar();
}

// ------------------------- Documentos para imprimir ------------------------

const ESTILO_DOCUMENTO = `
  * { box-sizing: border-box; }
  body { margin: 0; font-family: "Segoe UI", Arial, sans-serif; color: #1f2937; font-size: 12px; }
  .hoja { padding: 18mm 16mm; }
  .doc-cabecera { display: flex; align-items: center; gap: 14px; border-bottom: 3px solid #a31515; padding-bottom: 10px; margin-bottom: 14px; }
  .doc-cabecera img { width: 64px; border-radius: 8px; }
  .doc-cabecera h1 { margin: 0; font-size: 17px; color: #7a1010; letter-spacing: .3px; }
  .doc-cabecera p { margin: 2px 0 0; color: #4b5563; font-size: 11px; }
  .doc-cabecera .meta { margin-left: auto; text-align: right; font-size: 11px; color: #4b5563; }
  .doc-cabecera .meta b { display: block; font-size: 13px; color: #1f2937; }
  .colilla { border: 1px solid #c9ced6; border-radius: 8px; padding: 12px 14px; margin-bottom: 10mm; page-break-inside: avoid; }
  .colilla:nth-of-type(2n) { page-break-after: always; }
  .datos { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px 12px; margin: 0 0 10px; }
  .datos span { display: block; font-size: 9.5px; color: #6b7280; text-transform: uppercase; font-weight: 700; }
  .columnas { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  table { width: 100%; border-collapse: collapse; }
  th { background: #7a1010; color: #fff; text-align: left; padding: 5px 8px; font-size: 10.5px; }
  td { padding: 4px 8px; border-bottom: 1px solid #eceef1; }
  td.v { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
  tr.t td { font-weight: 700; background: #fdf3e0; }
  .neto { display: flex; justify-content: space-between; align-items: center; margin-top: 10px; padding: 8px 12px; background: #1f2937; color: #fff; border-radius: 6px; font-size: 14px; font-weight: 700; }
  .obs { margin-top: 6px; font-size: 10.5px; color: #4b5563; }
  .firmas { display: grid; grid-template-columns: 1fr 1fr; gap: 40px; margin-top: 26px; }
  .firma { border-top: 1px solid #1f2937; padding-top: 4px; text-align: center; font-size: 10.5px; }
  .firma b { display: block; font-size: 11px; }
  .certificado { font-size: 13.5px; line-height: 1.75; text-align: justify; margin-top: 26px; }
  .certificado h2 { text-align: center; font-size: 16px; letter-spacing: 1px; margin: 26px 0 22px; color: #1f2937; }
  .certificado .firmas { grid-template-columns: 1fr; width: 60%; margin: 70px auto 0; }
  .lema { margin-top: 30px; text-align: center; font-size: 10px; color: #6b7280; }
  .pie { margin-top: 14px; font-size: 9.5px; color: #6b7280; text-align: center; }
  @page { size: letter; margin: 0; }
  .barra { padding: 10px 16mm; background: #f3f4f6; border-bottom: 1px solid #e5e7eb; display: flex; gap: 8px; }
  @media print {
    .no-imprimir { display: none !important; }
    .liquidacion-documento + .liquidacion-documento { break-before: page; page-break-before: always; padding-top: 18mm; margin-top: 0 !important; }
  }
  .liquidacion-documento + .liquidacion-documento { margin-top: 10mm; }
  .barra button { padding: 8px 14px; border: 0; border-radius: 6px; background: #a31515; color: #fff; font-weight: 700; cursor: pointer; }
`;

function cabeceraDocumento(titulo, metaHTML) {
  const oficina = estado.oficina || {};
  const linea = [oficina.direccion, oficina.telefono ? "Tel. " + oficina.telefono : ""].filter(Boolean).join(" · ");
  return `<div class="doc-cabecera"><img src="${location.origin}/logo.png" alt="Expresangil">` +
    `<div><h1>EXPRESANGIL</h1><p>${esc(titulo)}${oficina.nombre ? " · Oficina " + esc(oficina.nombre) : ""}</p>` +
    `${linea ? `<p>${esc(linea)}</p>` : ""}</div><div class="meta">${metaHTML || ""}</div></div>`;
}

/** Se abre dentro del mismo clic: si se espera al servidor primero, el navegador la bloquea. */
function abrirVentanaImpresion() {
  const ventana = window.open("", "_blank");
  if (!ventana) {
    mostrarLog("El navegador bloqueó la ventana de impresión. Permita las ventanas emergentes para este sitio.", "error");
    return null;
  }
  ventana.document.write("<p style='font-family:sans-serif;padding:24px'>Preparando el documento...</p>");
  return ventana;
}

function imprimirDocumento(titulo, cuerpoHTML, ventanaPrevia) {
  const ventana = ventanaPrevia || abrirVentanaImpresion();
  if (!ventana) return;
  ventana.document.open();
  ventana.document.write(`<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8"><title>${esc(titulo)}</title>` +
    `<style>${ESTILO_DOCUMENTO}</style></head><body>` +
    `<div class="barra no-imprimir"><button onclick="window.print()">🖨️ Imprimir o guardar PDF</button></div>` +
    `<div class="hoja">${cuerpoHTML}</div></body></html>`);
  ventana.document.close();
  const lanzar = () => setTimeout(() => ventana.print(), 250);
  const logo = ventana.document.querySelector("img");
  if (logo && !logo.complete) logo.addEventListener("load", lanzar, { once: true });
  else lanzar();
}

function colillaHTML(e) {
  const d = e.detalle;
  const periodo = nombreMes(mesSeleccionado());
  const oficina = estado.oficina || {};
  return `<section class="colilla">
    ${cabeceraDocumento("Comprobante de pago de nómina", `<b>${esc(periodo.toUpperCase())}</b>Días liquidados: ${d.dias_trabajados}`)}
    <div class="datos">
      <div><span>Empleado</span>${esc(nombreCompleto(e))}</div>
      <div><span>Cédula</span>${esc(e.cedula || "[CÉDULA]")}</div>
      <div><span>Cargo</span>${esc(e.cargo || "[CARGO]")}</div>
      <div><span>Salario base</span>${pesos(d.salario_base)}</div>
    </div>
    <div class="columnas">
      <table><tr><th>DEVENGADOS</th><th style="text-align:right">VALOR</th></tr>
        <tr><td>Salario (${d.dias_trabajados} días)</td><td class="v">${pesos(d.salario_devengado)}</td></tr>
        <tr><td>Auxilio de transporte${Number(d.dias_incapacidad) ? ` (sin ${d.dias_incapacidad} días de incapacidad)` : ""}</td><td class="v">${pesos(d.auxilio_transporte)}</td></tr>
        <tr><td>Bonificaciones</td><td class="v">${pesos(d.bonificaciones)}</td></tr>
        <tr class="t"><td>Total devengado</td><td class="v">${pesos(d.total_devengado)}</td></tr></table>
      <table><tr><th>DEDUCCIONES</th><th style="text-align:right">VALOR</th></tr>
        <tr><td>Salud (4 %)</td><td class="v">${pesos(d.salud)}</td></tr>
        <tr><td>Pensión (4 %)</td><td class="v">${pesos(d.pension)}</td></tr>
        <tr><td>Préstamos y adelantos</td><td class="v">${pesos(d.descuento_prestamos)}</td></tr>
        <tr><td>Otros descuentos</td><td class="v">${pesos(d.otros_descuentos)}</td></tr>
        <tr class="t"><td>Total deducciones</td><td class="v">${pesos(d.total_descuentos)}</td></tr></table>
    </div>
    <div class="neto"><span>NETO A PAGAR</span><span>${pesos(d.total_pagar)}</span></div>
    ${d.observaciones ? `<div class="obs"><b>Observaciones:</b> ${esc(d.observaciones)}</div>` : ""}
    <div class="firmas">
      <div class="firma"><b>${esc(nombreCompleto(e))}</b>Recibí conforme · C.C. ${esc(e.cedula || "")}</div>
      <div class="firma"><b>${esc(oficina.admin_name || "")}</b>Administrador</div>
    </div>
  </section>`;
}

function imprimirColillas(indice) {
  const lista = indice == null
    ? estado.nomina.filter((e) => e.liquidado)
    : [estado.nomina[indice]].filter((e) => e && e.liquidado);
  if (!lista.length) {
    mostrarLog("No hay empleados liquidados en este mes.", "advertencia");
    return;
  }
  const conCambios = (indice == null ? estado.nominaVisibles || [] : [indice])
    .filter((i) => estado.nomina[i].liquidado && filaNominaCambio(i));
  if (conCambios.length) {
    mostrarLog("Hay cambios sin guardar: la colilla sale con lo liquidado. Pulse \"Actualizar\" primero si quiere los valores nuevos.", "advertencia");
  }
  imprimirDocumento(`Colillas de pago ${nombreMes(mesSeleccionado())}`, lista.map(colillaHTML).join(""));
}

async function asegurarOficina() {
  if (estado.oficina) return estado.oficina;
  const resultado = await api("/api/nomina", { mes: mesSeleccionado() }, true);
  estado.oficina = (resultado.ok && resultado.oficina) || {};
  return estado.oficina;
}

async function imprimirCertificado(usuario) {
  const e = estado.empleados.find((x) => x.usuario === usuario);
  if (!e) return;
  const ventana = abrirVentanaImpresion();
  if (!ventana) return;
  const oficina = await asegurarOficina();
  const contrato = contratoDe(e);
  // El certificado habla del vinculo laboral (fecha de retiro), no del acceso al panel.
  const activo = !estaRetirado(e);
  const ingreso = e.fecha_ingreso ? fechaLarga(e.fecha_ingreso) : "[FECHA DE INGRESO]";
  const periodo = activo
    ? `${contrato === "NOMINA" ? "labora" : "presta sus servicios"} en esta empresa desde el ${ingreso}`
    : `${contrato === "NOMINA" ? "laboró" : "prestó sus servicios"} en esta empresa desde el ${ingreso} hasta el ${fechaLarga(e.fecha_retiro)}`;
  const vinculo = contrato === "NOMINA"
    ? `mediante contrato laboral, desempeñando el cargo de <b>${esc(e.cargo || "[CARGO]")}</b>, con un salario básico mensual de ` +
      `<b>${pesos(e.salario_base)}</b>${Number(e.auxilio_transporte) ? ` y auxilio de transporte de <b>${pesos(e.auxilio_transporte)}</b>` : ""}.`
    : `mediante contrato de prestación de servicios, como <b>${esc(e.cargo || "[CARGO]")}</b>, con un pago de ` +
      `<b>${pesos(e.valor_encomienda)}</b> por cada encomienda entregada.`;
  const cuerpo = `${cabeceraDocumento(contrato === "NOMINA" ? "Certificación laboral" : "Certificación de prestación de servicios", `<b>${esc(fechaCorta(hoy()))}</b>`)}
    <div class="certificado">
      <h2>${contrato === "NOMINA" ? "CERTIFICACIÓN LABORAL" : "CERTIFICACIÓN DE PRESTACIÓN DE SERVICIOS"}</h2>
      <p>El suscrito administrador de <b>EXPRESANGIL</b>${oficina.nombre ? `, oficina ${esc(oficina.nombre)}` : ""}, certifica que
        el(la) señor(a) <b>${esc(nombreCompleto(e))}</b>, identificado(a) con cédula de ciudadanía n.º <b>${esc(e.cedula || "[CÉDULA]")}</b>,
        ${periodo}, ${vinculo}</p>
      <p>La presente certificación se expide a solicitud del interesado el ${fechaLarga(hoy())}.</p>
      <div class="firmas"><div class="firma"><b>${esc(oficina.admin_name || "[NOMBRE DEL ADMINISTRADOR]")}</b>Administrador · EXPRESANGIL</div></div>
    </div>`;
  imprimirDocumento("Certificado " + nombreCompleto(e), cuerpo, ventana);
}

// ------------------------- Prestamos y adelantos --------------------------

async function cargarPrestamos(turno) {
  const [resultado, empleados] = await Promise.all([
    api("/api/prestamos", { mes: mesSeleccionado() }, true),
    estado.empleados.length ? Promise.resolve({ ok: true, empleados: estado.empleados }) : api("/api/empleados", {}, true),
  ]);
  if (!sigueVigente(turno) || !resultado.ok) return;
  estado.prestamos = { prestamos: resultado.prestamos || [], empleados: resultado.empleados || [] };
  if (empleados.ok) estado.empleados = empleados.empleados || [];
  pintarPrestamos();
}

function prestamosFiltrados() {
  const { empleado, tipo, estado: situacion } = estado.filtrosPrestamos;
  return estado.prestamos.prestamos.filter((p) => {
    if (empleado && p.empleado !== empleado) return false;
    if (tipo && p.tipo !== tipo) return false;
    if (situacion === "pendientes" && Number(p.saldo_total) <= 0) return false;
    if (situacion === "pagados" && Number(p.saldo_total) > 0) return false;
    return true;
  });
}

function etiquetaEmpleado(nombre) {
  const ficha = estado.empleados.find((e) => e.nombre === nombre);
  return ficha ? nombreCompleto(ficha) : nombre;
}

function pintarPrestamos() {
  const filtros = estado.filtrosPrestamos;
  const lista = prestamosFiltrados();
  const nombres = [...new Set([
    ...estado.prestamos.empleados.map((e) => e.nombre),
    ...estado.prestamos.prestamos.map((p) => p.empleado),
  ])].sort();
  const saldo = lista.reduce((total, p) => total + Number(p.saldo_total || 0), 0);
  const cuotas = lista.reduce((total, p) => total + (Number(p.saldo_total) > 0 ? Number(p.cuota_sugerida || 0) : 0), 0);

  const filas = lista.map((p) => {
    const pagado = Number(p.saldo_total) <= 0;
    return `<tr>
      <td><strong>${esc(etiquetaEmpleado(p.empleado))}</strong>${p.observaciones ? `<small>${esc(p.observaciones)}</small>` : ""}</td>
      <td class="nc-sin-corte">${p.tipo === "PRESTAMO" ? insignia("Préstamo", "azul") : insignia("Adelanto", "pendiente")}
        <small>${fechaCorta(p.fecha)}${p.forma_pago ? " · " + esc(p.forma_pago) : ""}</small></td>
      <td class="num">${pesos(p.monto)}<small>${esc(p.cuotas)} cuota(s)</small></td>
      <td class="num">${pesos(p.abonado)}</td>
      <td class="num">${pesos(p.saldo_capital)}</td>
      <td class="num">${pesos(p.interes_del_mes)}</td>
      <td class="num nc-neto">${pesos(p.saldo_total)}<small>${pagado ? insignia("Pagado", "ok") : insignia("Activo", "pendiente")}</small></td>
      <td class="num">${pagado ? "—" : pesos(p.cuota_sugerida)}</td>
      <td class="nc-celda-acciones">
        ${pagado ? "" : `<button type="button" class="nc-btn nc-btn-primario nc-btn-mini" data-accion="abonar" data-id="${p.id}">Abonar</button>`}
        <button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="ver-abonos" data-id="${p.id}">Abonos</button>
        <button type="button" class="nc-btn nc-btn-peligro nc-btn-mini" data-accion="anular-prestamo" data-id="${p.id}">Anular</button>
      </td>
    </tr>`;
  });

  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>Préstamos y adelantos</h2><small>Saldos e intereses calculados a ${esc(nombreMes(mesSeleccionado()))}.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-prestamos">📊 Informe del mes</button>
        <button type="button" class="nc-btn nc-btn-primario" data-accion="nuevo-prestamo">+ Nuevo préstamo o adelanto</button>
      </div>
    </div>
    <div class="nc-aviso nc-aviso-info">El <strong>préstamo</strong> causa 2 % mensual sobre el saldo de capital desde el mes
      siguiente al desembolso, y los abonos se aplican primero a intereses. El <strong>adelanto</strong> no causa interés.
      Ambos se proponen como descuento en la nómina o en el pago semanal del mes.</div>
    <div class="nc-filtros">
      <div><label for="nc-pre-empleado">Empleado</label><select id="nc-pre-empleado" data-filtro="prestamos">
        ${opciones([["", "Todos"], ...nombres.map((n) => [n, etiquetaEmpleado(n)])], filtros.empleado)}</select></div>
      <div><label for="nc-pre-tipo">Tipo</label><select id="nc-pre-tipo" data-filtro="prestamos">
        ${opciones([["", "Todos"], ["PRESTAMO", "Préstamos"], ["ADELANTO", "Adelantos"]], filtros.tipo)}</select></div>
      <div><label for="nc-pre-estado">Estado</label><select id="nc-pre-estado" data-filtro="prestamos">
        ${opciones([["pendientes", "Con saldo"], ["pagados", "Pagados"], ["", "Todos"]], filtros.estado)}</select></div>
      <div class="nc-estado-linea" style="margin:0 0 10px"><span><b>${lista.length}</b> registro(s)</span></div>
    </div>
    <div class="nc-estado-linea"><span>Saldo pendiente: <b>${pesos(saldo)}</b></span><span>Cuotas del mes: <b>${pesos(cuotas)}</b></span></div>
    ${lista.length
      ? tabla(["Empleado", "Tipo y fecha", ["Monto", "num"], ["Abonado", "num"], ["Saldo capital", "num"],
        ["Interés del mes", "num"], ["Saldo total", "num"], ["Cuota del mes", "num"], "Acciones"], filas)
      : vacio("💳", "No hay registros para este filtro", "Registre un préstamo o adelanto con el botón de arriba.")}`);
}

function leerFiltrosPrestamos() {
  estado.filtrosPrestamos = {
    empleado: document.getElementById("nc-pre-empleado").value,
    tipo: document.getElementById("nc-pre-tipo").value,
    estado: document.getElementById("nc-pre-estado").value,
  };
  pintarPrestamos();
}

function modalNuevoPrestamo() {
  // El empleado se elige de la lista: el texto es la clave del registro y un
  // error de tipeo creaba un empleado fantasma.
  const nombres = estado.prestamos.empleados.map((e) => e.nombre).sort();
  if (!nombres.length) {
    mostrarLog("No hay empleados registrados. Créelos primero en el Módulo Usuarios.", "advertencia");
    return;
  }
  abrirModal({
    titulo: "Nuevo préstamo o adelanto",
    cuerpo: `
      <div class="nc-form">
        <div class="nc-campo nc-campo-ancho"><label for="m-pre-empleado">Empleado</label><select id="m-pre-empleado" class="nc-control">
          ${opciones(nombres.map((n) => [n, etiquetaEmpleado(n)]), estado.filtrosPrestamos.empleado || nombres[0])}</select></div>
        <div class="nc-campo"><label for="m-pre-tipo">Tipo</label><select id="m-pre-tipo" class="nc-control" data-cambio="simular-prestamo">
          ${opciones([["PRESTAMO", "Préstamo (2 % mensual)"], ["ADELANTO", "Adelanto de nómina (sin interés)"]], "PRESTAMO")}</select></div>
        <div class="nc-campo"><label for="m-pre-monto">Monto</label><input id="m-pre-monto" class="nc-control" inputmode="numeric" placeholder="0" data-moneda data-cambio="simular-prestamo"></div>
        <div class="nc-campo"><label for="m-pre-fecha">Fecha de entrega</label><input id="m-pre-fecha" type="date" class="nc-control" value="${hoy()}"></div>
        <div class="nc-campo"><label for="m-pre-cuotas">Cuotas</label><input id="m-pre-cuotas" type="number" min="1" class="nc-control" value="1" data-cambio="simular-prestamo"></div>
        <div class="nc-campo"><label for="m-pre-forma">Forma de entrega</label><select id="m-pre-forma" class="nc-control">
          ${opciones([["EFECTIVO", "Efectivo"], ["TRANSFERENCIA", "Transferencia"], ["NEQUI", "Nequi"], ["DESCUENTO NOMINA", "Descuento de nómina"]], "EFECTIVO")}</select></div>
        <div class="nc-campo"><label for="m-pre-obs">Observaciones</label><input id="m-pre-obs" class="nc-control"></div>
        <div class="nc-campo nc-campo-ancho"><div class="nc-aviso nc-aviso-info" id="m-pre-simulacion" style="margin:0">Escriba el monto para ver la cuota.</div></div>
      </div>`,
    pie: `<button type="button" class="nc-btn nc-btn-primario" data-accion="guardar-prestamo">Registrar</button>`,
  });
}

function simularPrestamo() {
  const caja = document.getElementById("m-pre-simulacion");
  if (!caja) return;
  const monto = numero(valorModal("m-pre-monto"));
  const cuotas = Math.max(1, numero(valorModal("m-pre-cuotas")) || 1);
  if (!monto) {
    caja.textContent = "Escriba el monto para ver la cuota.";
    return;
  }
  const capital = Math.round(monto / cuotas);
  if (valorModal("m-pre-tipo") === "PRESTAMO") {
    caja.innerHTML = `Cuota de capital: <b>${pesos(capital)}</b> × ${cuotas}. Desde el mes siguiente se suma el 2 % sobre el saldo; ` +
      `el primer mes con interés serían <b>${pesos(capital + Math.round(monto * 0.02))}</b>.`;
  } else {
    caja.innerHTML = `Se descuentan <b>${pesos(capital)}</b> por mes durante ${cuotas} mes(es), sin interés.`;
  }
}

async function guardarPrestamo() {
  const resultado = await api("/api/prestamos/crear", {
    empleado: valorModal("m-pre-empleado"),
    tipo: valorModal("m-pre-tipo"),
    monto: String(numero(valorModal("m-pre-monto"))),
    fecha: valorModal("m-pre-fecha"),
    forma_pago: valorModal("m-pre-forma"),
    cuotas: String(Math.max(1, numero(valorModal("m-pre-cuotas")) || 1)),
    observaciones: valorModal("m-pre-obs"),
  });
  if (!resultado.ok) return;
  cerrarModal();
  await refrescar();
}

function buscarPrestamo(id) {
  return estado.prestamos.prestamos.find((p) => String(p.id) === String(id));
}

function fichaPrestamo(p) {
  return `<div class="nc-ficha">
    <div><span>Empleado</span><b>${esc(etiquetaEmpleado(p.empleado))}</b></div>
    <div><span>${p.tipo === "PRESTAMO" ? "Préstamo" : "Adelanto"} del</span><b>${fechaCorta(p.fecha)}</b></div>
    <div><span>Monto</span><b>${pesos(p.monto)}</b></div>
    <div><span>Saldo de capital</span><b>${pesos(p.saldo_capital)}</b></div>
    <div><span>Intereses pendientes</span><b>${pesos(p.interes_pendiente)}</b></div>
    <div><span>Saldo total</span><b>${pesos(p.saldo_total)}</b></div>
  </div>`;
}

function modalAbono(id) {
  const p = buscarPrestamo(id);
  if (!p) return;
  abrirModal({
    titulo: "Registrar abono",
    cuerpo: `${fichaPrestamo(p)}
      <div class="nc-form">
        <div class="nc-campo"><label for="m-abo-monto">Monto del abono</label><input id="m-abo-monto" class="nc-control" inputmode="numeric" data-moneda value="${esc(p.cuota_sugerida ? miles(p.cuota_sugerida) : "")}">
          <small>Se aplica primero a intereses y el resto a capital.</small></div>
        <div class="nc-campo"><label for="m-abo-fecha">Fecha</label><input id="m-abo-fecha" type="date" class="nc-control" value="${hoy()}"></div>
        <div class="nc-campo nc-campo-ancho"><label for="m-abo-concepto">Concepto</label><input id="m-abo-concepto" class="nc-control" placeholder="Ej: descuento de nómina de ${esc(nombreMes(mesSeleccionado()))}"></div>
      </div>`,
    pie: `<button type="button" class="nc-btn nc-btn-primario" data-accion="guardar-abono" data-id="${p.id}">Registrar abono</button>`,
  });
}

async function guardarAbono(id) {
  const p = buscarPrestamo(id);
  const monto = numero(valorModal("m-abo-monto"));
  const fecha = valorModal("m-abo-fecha");
  // El saldo de la tabla esta calculado al periodo que se esta viendo, y el
  // interes cambia de un mes a otro: solo sirve de tope para un abono de ese
  // mismo mes. Un abono de otro mes no se frena aqui.
  if (p && fecha.slice(0, 7) === mesSeleccionado() && monto > Number(p.saldo_total)) {
    mostrarLog(`El abono (${pesos(monto)}) supera el saldo total de ${nombreMes(mesSeleccionado())} (${pesos(p.saldo_total)}).`, "error");
    return;
  }
  const resultado = await api("/api/prestamos/abonar", {
    prestamo_id: id,
    monto: String(monto),
    fecha,
    concepto: valorModal("m-abo-concepto"),
  });
  if (!resultado.ok) return;
  cerrarModal();
  await refrescar();
}

async function verAbonos(id) {
  const p = buscarPrestamo(id);
  if (!p) return;
  const resultado = await api("/api/prestamos/detalle", { prestamo_id: id }, true);
  if (!resultado.ok) return;
  const abonos = resultado.abonos || [];
  const filas = abonos.map((a) => `<tr><td>${fechaCorta(a.fecha)}</td><td>${esc(a.concepto || "—")}</td><td class="num">${pesos(a.monto)}</td></tr>`);
  const total = abonos.reduce((suma, a) => suma + Number(a.monto || 0), 0);
  abrirModal({
    titulo: "Abonos registrados",
    cuerpo: fichaPrestamo(p) + (abonos.length
      ? tabla(["Fecha", "Concepto", ["Monto", "num"]], filas, `<tr><td colspan="2">TOTAL ABONADO</td><td class="num">${pesos(total)}</td></tr>`)
      : vacio("🧾", "Todavía no tiene abonos", "")),
  });
}

function preguntarAnularPrestamo(id) {
  const p = buscarPrestamo(id);
  if (!p) return;
  confirmar(
    "Anular registro",
    `¿Anular el ${p.tipo === "PRESTAMO" ? "préstamo" : "adelanto"} de <strong>${esc(etiquetaEmpleado(p.empleado))}</strong> por
     <strong>${pesos(p.monto)}</strong> del ${fechaCorta(p.fecha)}? Deja de aparecer y de descontarse en la nómina. Queda en la auditoría.`,
    "Sí, anular",
    "confirmar-anular-prestamo",
    p.id,
  );
}

async function anularPrestamo(id) {
  const resultado = await api("/api/prestamos/anular", { prestamo_id: id });
  cerrarModal();
  if (resultado.ok) await refrescar();
}

// ------------------------- Pago a contratistas ----------------------------
//
// La misma tabla sirve por dia y por semana: entregas (E por fecha de
// entrega) por valor de la encomienda, menos prestamos y otros descuentos.
// El servidor cuida que nada se pague dos veces: un dia pagado por dia no
// cuenta en la semana, y una semana ya liquidada bloquea el pago diario.

const MODOS_PAGO = {
  diaria: {
    ruta: "/api/liquidaciones/dia",
    guardar: "/api/liquidaciones/dia/guardar",
    informe: "/api/liquidaciones/dia/informe",
    paso: 1,
    titulo: "Pago diario de contratistas",
    anterior: "◀ Día anterior",
    siguiente: "Día siguiente ▶",
    informeTexto: "📊 Soporte del día",
  },
  semanal: {
    ruta: "/api/liquidaciones/semana",
    guardar: "/api/liquidaciones/semana/guardar",
    informe: "/api/liquidaciones/semana/informe",
    paso: 7,
    titulo: "Pago semanal de contratistas",
    anterior: "◀ Semana anterior",
    siguiente: "Semana siguiente ▶",
    informeTexto: "📊 Soporte de la semana",
  },
};

const NOMBRES_DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

function nombreDia(fecha) {
  const [anio, mes, dia] = fecha.split("-").map((x) => parseInt(x, 10));
  return NOMBRES_DIAS[new Date(anio, mes - 1, dia).getDay()];
}

// --------------------- Historial de pagos a contratistas -------------------
// Cada pago diario o semanal guardado es un registro del historial, y la suma
// del mes es la misma linea PAGO A CONTRATISTAS que entra sola al libro de caja.

// --------------------------- Novedades de nomina ---------------------------
// Incapacidad: se paga el salario pero no el auxilio. Permiso no remunerado
// y suspension: ni salario ni auxilio. La nomina del mes las lee sola.

const EFECTO_NOVEDAD = {
  INCAPACIDAD: "Se paga el salario, no el auxilio de transporte",
  PERMISO_NO_REMUNERADO: "No se paga ni salario ni auxilio",
  SUSPENSION: "No se paga ni salario ni auxilio",
};

async function cargarNovedades(turno) {
  const resultado = await api("/api/novedades", { mes: mesSeleccionado() }, true);
  if (!sigueVigente(turno) || !resultado.ok) return;
  estado.novedades = resultado;
  pintarNovedades();
}

function pintarNovedades() {
  const { novedades, liquidados } = estado.novedades;
  const filtro = estado.filtroNovedades || "";
  const lista = novedades.filter((n) => !filtro || n.tipo === filtro);
  const suma = (tipo) => novedades.filter((n) => (tipo === "INCAPACIDAD" ? n.tipo === tipo : n.tipo !== "INCAPACIDAD"))
    .reduce((t, n) => t + Number(n.dias_mes || 0), 0);
  const personas = new Set(novedades.map((n) => n.empleado)).size;
  const filas = lista.map((n) => {
    const incapacidad = n.tipo === "INCAPACIDAD";
    return `<tr>
      <td><strong>${esc(etiquetaEmpleado(n.empleado))}</strong>${n.observaciones ? `<small>${esc(n.observaciones)}</small>` : ""}</td>
      <td>${insignia(n.etiqueta, incapacidad ? "azul" : "peligro")}<small>${esc(EFECTO_NOVEDAD[n.tipo] || "")}</small></td>
      <td class="nc-sin-corte">${fechaCorta(n.fecha_inicio)} – ${fechaCorta(n.fecha_fin)}</td>
      <td class="num"><strong>${esc(n.dias_mes)}</strong></td>
      <td>${liquidados.includes(n.empleado) ? insignia("Nómina ya liquidada: actualícela", "pendiente") : insignia("Se aplica al liquidar", "ok")}</td>
      <td class="nc-celda-acciones">
        <button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="editar-novedad" data-id="${n.id}">✏️ Editar</button>
        <button type="button" class="nc-btn nc-btn-peligro nc-btn-mini" data-accion="eliminar-novedad" data-id="${n.id}">Eliminar</button></td>
    </tr>`;
  });
  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>🩺 Novedades de nómina · ${esc(nombreMes(mesSeleccionado()))}</h2>
        <small>Incapacidades, permisos no remunerados y suspensiones. La nómina del mes descuenta sola los días.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-primario" data-accion="nueva-novedad">➕ Nueva novedad</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-pestana="empleados" data-vista="nomina">💵 Ir a la nómina</button>
      </div>
    </div>
    <div class="nc-mini-resumen">
      <div class="nc-mini"><span>Novedades del mes</span><b>${novedades.length}</b></div>
      <div class="nc-mini"><span>Empleados con novedad</span><b>${personas}</b></div>
      <div class="nc-mini"><span>Días de incapacidad</span><b>${suma("INCAPACIDAD")}</b></div>
      <div class="nc-mini rojo"><span>Días sin pago</span><b>${suma("SIN_PAGO")}</b></div>
    </div>
    <div class="nc-aviso nc-aviso-info">
      <strong>🩺 Incapacidad:</strong> se le paga el salario, pero esos días no llevan auxilio de transporte.
      <strong>⛔ Permiso no remunerado</strong> y <strong>suspensión:</strong> esos días no se pagan, ni salario ni auxilio.
      Los días se cuentan sobre meses de 30, igual que la nómina. Si la nómina del mes ya estaba liquidada, vuelva a liquidarla con <em>Actualizar</em>.
    </div>
    <div class="nc-subpestanas">
      ${[["", "Todas"], ...estado.novedades.tipos.map((t) => [t.valor, t.etiqueta])].map(([valor, etiqueta]) =>
        `<button type="button" class="nc-subpestana${filtro === valor ? " activa" : ""}" data-accion="filtro-novedades" data-tipo="${valor}">${esc(etiqueta)} (${novedades.filter((n) => !valor || n.tipo === valor).length})</button>`).join("")}
    </div>
    ${lista.length
      ? tabla(["Empleado", "Novedad", "Fechas", ["Días en el mes", "num"], "Nómina", "Acciones"], filas)
      : vacio("🩺", novedades.length ? "Ninguna novedad de este tipo" : "Sin novedades en el mes",
        "Registre una incapacidad, un permiso no remunerado o una suspensión con el botón Nueva novedad.",
        novedades.length ? "" : `<button type="button" class="nc-btn nc-btn-primario" data-accion="nueva-novedad">➕ Nueva novedad</button>`)}`);
}

/** Sin id abre una novedad nueva; con id, la misma ventana llena para corregirla. */
function modalNovedad(id) {
  const previa = id == null ? null : estado.novedades.novedades.find((x) => String(x.id) === String(id));
  // Al editar se conserva a la persona aunque ya este desactivada.
  const empleados = estado.novedades.empleados.filter((e) => Number(e.activo ?? 1) !== 0 || (previa && e.nombre === previa.empleado));
  if (!empleados.length) {
    mostrarLog("No hay empleados de nómina activos.", "advertencia");
    return;
  }
  const mes = mesSeleccionado();
  const fecha = hoy().startsWith(mes) ? hoy() : `${mes}-01`;
  const inicio = previa ? previa.fecha_inicio : fecha;
  const fin = previa ? previa.fecha_fin : fecha;
  abrirModal({
    titulo: previa ? `Editar novedad #${previa.id}` : "Nueva novedad de nómina",
    cuerpo: `<div class="nc-form">
        <div class="nc-campo nc-campo-ancho"><label for="m-nov-empleado">Empleado</label><select id="m-nov-empleado" class="nc-control">
          ${opciones(empleados.map((e) => [e.nombre, `${nombreCompleto(e)}${e.cargo ? " · " + e.cargo : ""}`]), previa ? previa.empleado : empleados[0].nombre)}</select></div>
        <div class="nc-campo nc-campo-ancho"><label for="m-nov-tipo">Tipo de novedad</label><select id="m-nov-tipo" class="nc-control" data-cambio="novedad">
          ${opciones(estado.novedades.tipos.map((t) => [t.valor, t.etiqueta]), previa ? previa.tipo : "INCAPACIDAD")}</select>
          <small id="m-nov-efecto"></small></div>
        <div class="nc-campo"><label for="m-nov-inicio">Desde</label><input id="m-nov-inicio" type="date" class="nc-control" data-cambio="novedad" value="${esc(inicio)}"></div>
        <div class="nc-campo"><label for="m-nov-fin">Hasta (inclusive)</label><input id="m-nov-fin" type="date" class="nc-control" data-cambio="novedad" value="${esc(fin)}"></div>
        <div class="nc-campo nc-campo-ancho"><label for="m-nov-obs">Observaciones</label><input id="m-nov-obs" class="nc-control" value="${esc(previa ? previa.observaciones || "" : "")}" placeholder="Ej: incapacidad EPS n.º 123, motivo del permiso..."></div>
      </div>
      <div class="nc-aviso nc-aviso-info" id="m-nov-resumen"></div>`,
    pie: `<button type="button" class="nc-btn nc-btn-primario" data-accion="guardar-novedad"${previa ? ` data-id="${previa.id}"` : ""}>${previa ? "Guardar cambios" : "Registrar novedad"}</button>`,
  });
  resumirNovedad();
}

/** Dias del rango, para que el administrador vea lo que se descontara. */
function resumirNovedad() {
  const tipo = valorModal("m-nov-tipo");
  const inicio = valorModal("m-nov-inicio");
  const fin = valorModal("m-nov-fin");
  const efecto = document.getElementById("m-nov-efecto");
  if (efecto) efecto.textContent = EFECTO_NOVEDAD[tipo] || "";
  const caja = document.getElementById("m-nov-resumen");
  if (!caja) return;
  if (!inicio || !fin || fin < inicio) {
    caja.textContent = "Indique la fecha inicial y la final.";
    return;
  }
  const dias = Math.round((new Date(fin + "T00:00") - new Date(inicio + "T00:00")) / 86400000) + 1;
  caja.innerHTML = `<strong>${dias} día(s) calendario.</strong> ${esc(EFECTO_NOVEDAD[tipo] || "")}.` +
    (tipo === "INCAPACIDAD" ? "" : " Los días se restan de los días a pagar de la nómina.");
}

async function guardarNovedad(id) {
  const resultado = await api(id ? "/api/novedades/editar" : "/api/novedades/crear", {
    ...(id ? { id } : {}),
    empleado: valorModal("m-nov-empleado"),
    tipo: valorModal("m-nov-tipo"),
    fecha_inicio: valorModal("m-nov-inicio"),
    fecha_fin: valorModal("m-nov-fin"),
    observaciones: valorModal("m-nov-obs"),
  });
  if (!resultado.ok) return;
  cerrarModal();
  await refrescar();
}

function preguntarEliminarNovedad(id) {
  const n = estado.novedades.novedades.find((x) => String(x.id) === String(id));
  if (!n) return;
  confirmar("Eliminar novedad",
    `¿Eliminar la <strong>${esc(n.etiqueta.toLowerCase())}</strong> de <strong>${esc(etiquetaEmpleado(n.empleado))}</strong>
     (${fechaCorta(n.fecha_inicio)} – ${fechaCorta(n.fecha_fin)})? Queda en la auditoría.`,
    "Sí, eliminar", "confirmar-eliminar-novedad", n.id);
}

async function eliminarNovedad(id) {
  const resultado = await api("/api/novedades/eliminar", { id });
  cerrarModal();
  if (resultado.ok) await refrescar();
}

async function cargarHistorialPagos(turno) {
  const resultado = await api("/api/liquidaciones/contratistas/mes", { mes: mesSeleccionado() }, true);
  if (!sigueVigente(turno) || !resultado.ok) return;
  estado.historialPagos = resultado;
  pintarHistorialPagos();
}

function pintarHistorialPagos() {
  const datos = estado.historialPagos || { pagos: [] };
  const filtro = estado.filtroHistorialPagos || "";
  const nombres = [...new Set(datos.pagos.map((p) => p.empleado))].sort();
  const pagos = datos.pagos.filter((p) => !filtro || p.empleado === filtro);
  const suma = (campo) => pagos.reduce((t, p) => t + Number(p[campo] || 0), 0);
  const filas = pagos.map((p) => `<tr>
      <td class="nc-sin-corte">${p.tipo === "DIA" ? fechaCorta(p.periodo) : "Semana del " + fechaCorta(p.periodo)}</td>
      <td>${p.tipo === "DIA" ? insignia("Diario", "azul") : insignia("Semanal", "ok")}</td>
      <td><strong>${esc(p.empleado)}</strong></td>
      <td class="num">${esc(p.entregas)}</td>
      <td class="num">${pesos(p.valor_encomienda)}</td>
      <td class="num">${pesos(p.subtotal)}</td>
      <td class="num">${pesos(Number(p.descuento_prestamos || 0) + Number(p.otros_descuentos || 0))}</td>
      <td class="num nc-neto">${pesos(p.total_pagar)}</td>
      <td>${esc(p.forma_pago || "—")}</td>
      <td class="nc-sin-corte"><small>${p.registrada_en ? esc(String(p.registrada_en).replace("T", " ").slice(0, 16)) : "—"}</small></td>
    </tr>`);
  const pie = `<tr><td colspan="3">TOTAL (${pagos.length} pago(s))</td><td class="num">${suma("entregas")}</td><td></td>` +
    `<td class="num">${pesos(suma("subtotal"))}</td><td class="num">${pesos(suma("descuento_prestamos") + suma("otros_descuentos"))}</td>` +
    `<td class="num">${pesos(suma("total_pagar"))}</td><td colspan="2"></td></tr>`;
  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>Historial de pagos de ${esc(nombreMes(mesSeleccionado()))}</h2>
        <small>Cada pago diario o semanal que se liquida queda guardado aquí, con su fecha de registro.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-contorno" data-pestana="contabilidad" data-vista="egresos">📒 Ver en Contabilidad</button>
      </div>
    </div>
    <div class="nc-aviso nc-aviso-info">El total del mes entra <strong>solo</strong> al libro de caja como egreso
      <strong>PAGO A CONTRATISTAS</strong>, ya neto de préstamos y descuentos. Un pago semanal cuenta en el mes de su lunes.
      Para cambiar un pago, vuelva a liquidarlo en <em>Pago diario</em> o <em>Pago semanal</em>: el historial y la contabilidad se actualizan juntos.</div>
    <div class="nc-filtros nc-filtros-dos">
      <div><label for="nc-hist-contratista">Contratista</label><select id="nc-hist-contratista" data-filtro="historial-pagos">
        ${opciones([["", "Todos"], ...nombres.map((n) => [n, n])], filtro)}</select></div>
    </div>
    <div class="nc-estado-linea"><span><b>${pagos.length}</b> pago(s)</span><span>Entregas pagadas: <b>${suma("entregas")}</b></span>
      <span>Total pagado: <b>${pesos(suma("total_pagar"))}</b></span></div>
    ${pagos.length
      ? tabla(["Fecha", "Tipo", "Contratista", ["Entregas", "num"], ["Valor c/u", "num"], ["Subtotal", "num"],
        ["Descuentos", "num"], ["Neto pagado", "num"], "Forma de pago", "Registrado"], filas, pie)
      : vacio("🧾", "No hay pagos registrados en este mes", "Los pagos aparecen aquí apenas se liquidan en Pago diario o Pago semanal.",
        `<button type="button" class="nc-btn nc-btn-primario" data-pestana="contratistas" data-vista="diaria">📅 Ir al pago diario</button>`)}`);
}

async function cargarPago(turno, modo) {
  if (!estado.pagoFecha[modo]) estado.pagoFecha[modo] = hoy();
  const resultado = await api(MODOS_PAGO[modo].ruta, { fecha: estado.pagoFecha[modo] }, true);
  if (!sigueVigente(turno) || !resultado.ok) return;
  estado.pago = { modo, ...resultado };
  pintarPago();
}

function rangoSemanaTexto(inicio, fin) {
  const [a1, m1, d1] = inicio.split("-").map((x) => parseInt(x, 10));
  const [a2, m2, d2] = fin.split("-").map((x) => parseInt(x, 10));
  if (m1 === m2) return `Lunes ${d1} al domingo ${d2} de ${MESES[m2 - 1]} de ${a2}`;
  return `Lunes ${d1} de ${MESES[m1 - 1]}${a1 !== a2 ? " de " + a1 : ""} al domingo ${d2} de ${MESES[m2 - 1]} de ${a2}`;
}

/** Una fila que no se puede liquidar en este modo (la semana ya se pago). */
function filaBloqueada(e) {
  return estado.pago.modo === "diaria" && e.semana_liquidada;
}

function pintarPago() {
  const pago = estado.pago;
  const modo = MODOS_PAGO[pago.modo];
  const empleados = pago.empleados || [];
  const diario = pago.modo === "diaria";
  const filas = empleados.map((e, indice) => {
    const bloqueada = filaBloqueada(e);
    const inactivo = bloqueada ? " disabled" : "";
    const distinto = e.liquidada && Number(e.entregas) !== Number(e.entregas_reales);
    const notas = [];
    if (bloqueada) notas.push(insignia("Semana ya liquidada: este día ya está pagado", "azul"));
    if (distinto) notas.push(insignia(`Guardado con ${e.entregas}; hoy el sistema cuenta ${e.entregas_reales}`, "pendiente"));
    if (!diario && (e.dias_pagados_por_dia || []).length) {
      const dias = e.dias_pagados_por_dia.map((d) => `${nombreDia(d)} ${parseInt(d.slice(8), 10)}`).join(", ");
      notas.push(insignia(`Ya cobró por día: ${dias}`, "azul"));
    }
    const estadoFila = bloqueada ? insignia("Pagado en la semana", "azul")
      : e.liquidada ? insignia("Liquidada", "ok") : insignia("Pendiente", "pendiente");
    return `<tr data-pago="${indice}"${bloqueada ? ' class="nc-fila-bloqueada"' : ""}>
      <td><strong>${esc(nombreCompleto(e))}</strong><small>${esc(e.cargo || "Contratista")}</small>
        ${notas.map((n) => `<small>${n}</small>`).join("")}</td>
      <td class="num"><input class="nc-entrada nc-entrada-corta" inputmode="numeric" data-pago="${indice}" data-campo="entregas" value="${esc(e.entregas)}"${inactivo}></td>
      <td class="num"><input class="nc-entrada" inputmode="numeric" data-pago="${indice}" data-campo="valor" data-moneda value="${esc(miles(e.valor_encomienda))}"${inactivo}></td>
      <td class="num" data-salida="subtotal"></td>
      <td class="num"><input class="nc-entrada" inputmode="numeric" data-pago="${indice}" data-campo="prestamos" data-moneda value="${esc(miles(e.descuento_prestamos))}"${inactivo}></td>
      <td class="num"><input class="nc-entrada" inputmode="numeric" data-pago="${indice}" data-campo="otros" data-moneda value="${esc(miles(e.otros_descuentos))}"${inactivo}></td>
      <td class="num nc-neto"><span data-salida="neto"></span><small>${estadoFila}</small></td>
      <td><input class="nc-entrada nc-entrada-texto" list="nc-formas-pago" data-pago="${indice}" data-campo="forma" value="${esc(e.forma_pago || "")}" placeholder="Elegir..."${inactivo}></td>
      <td class="nc-celda-acciones">${bloqueada ? "" : `<button type="button" class="nc-btn nc-btn-primario nc-btn-mini" data-accion="liquidar-pago" data-fila="${indice}">${e.liquidada ? "Actualizar" : "Liquidar"}</button>`}</td>
    </tr>`;
  });
  const pie = `<tr><td>TOTALES</td><td class="num" id="nc-pago-entregas"></td><td></td><td class="num" id="nc-pago-subtotal"></td>` +
    `<td colspan="2"></td><td class="num" id="nc-pago-neto"></td><td colspan="2"></td></tr>`;
  const rango = diario
    ? `${nombreDia(pago.fecha).replace(/^./, (l) => l.toUpperCase())} ${fechaLarga(pago.fecha)}`
    : rangoSemanaTexto(pago.semana_inicio, pago.semana_fin);
  const liquidables = empleados.filter((e) => !filaBloqueada(e)).length;

  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>${esc(modo.titulo)}</h2><small>Se paga cada encomienda entregada (estado E) según su fecha de entrega.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-pago">${modo.informeTexto}</button>
        <button type="button" class="nc-btn nc-btn-primario" data-accion="liquidar-pago-todos" ${liquidables ? "" : "disabled"}>✅ Liquidar todos</button>
      </div>
    </div>
    <div class="nc-semana">
      <button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="pago-anterior">${modo.anterior}</button>
      <input type="date" id="nc-pago-fecha" class="nc-control" value="${esc(estado.pagoFecha[pago.modo])}" aria-label="${diario ? "Día a liquidar" : "Cualquier día de la semana"}">
      <button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="pago-siguiente">${modo.siguiente}</button>
      ${diario ? `<button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="pago-hoy">Hoy</button>` : ""}
      <span class="nc-semana-rango">${esc(rango)}</span>
    </div>
    <div class="nc-aviso nc-aviso-info">${diario
      ? "Cada día se paga aparte. Si la <strong>semana</strong> de ese día ya se le liquidó a un contratista, su fila queda bloqueada: esas entregas ya están pagadas."
      : "La semana va de <strong>lunes a domingo</strong>. Los días que el contratista ya cobró por <strong>pago diario</strong> no se vuelven a contar."}
      El descuento de préstamos y adelantos del mes se propone <strong>una sola vez</strong>: lo que ya se descontó en otros pagos del mes no se vuelve a proponer.</div>
    <datalist id="nc-formas-pago">${FORMAS_PAGO.map((f) => `<option value="${f}">`).join("")}</datalist>
    ${empleados.length
      ? tabla(["Contratista", ["Entregas", "num"], ["Valor encomienda", "num"], ["Subtotal", "num"], ["Préstamos", "num"],
        ["Otros desc.", "num"], ["Neto a pagar", "num"], "Forma de pago", "Acción"], filas, pie)
      : vacio("🚚", "No hay contratistas", "Asigne el contrato de SERVICIOS en el listado de Contratistas o en el Módulo Usuarios.",
        `<button type="button" class="nc-btn nc-btn-primario" data-pestana="empleados" data-vista="lista">Ir al listado de empleados</button>`)}`);
  empleados.forEach((_, indice) => refrescarFilaPago(indice));
}

function valoresFilaPago(indice) {
  const valores = {};
  contenido.querySelectorAll(`input[data-pago="${indice}"]`).forEach((campo) => {
    valores[campo.dataset.campo] = campo.value;
  });
  return valores;
}

function refrescarFilaPago(indice) {
  const fila = contenido.querySelector(`tr[data-pago="${indice}"]`);
  if (!fila) return;
  const v = valoresFilaPago(indice);
  const subtotal = numero(v.entregas) * numero(v.valor);
  fila.querySelector('[data-salida="subtotal"]').textContent = pesos(subtotal);
  const neto = subtotal - numero(v.prestamos) - numero(v.otros);
  const celdaNeto = fila.querySelector('[data-salida="neto"]');
  celdaNeto.textContent = pesos(neto);
  // Un neto negativo casi siempre es un descuento mal digitado.
  celdaNeto.classList.toggle("nc-negativo", neto < 0);
  celdaNeto.title = neto < 0 ? "Los descuentos superan lo ganado en este pago" : "";

  let entregas = 0;
  let subtotales = 0;
  let netos = 0;
  (estado.pago.empleados || []).forEach((e, i) => {
    if (filaBloqueada(e)) return;
    const x = valoresFilaPago(i);
    const sub = numero(x.entregas) * numero(x.valor);
    entregas += numero(x.entregas);
    subtotales += sub;
    netos += sub - numero(x.prestamos) - numero(x.otros);
  });
  const poner = (id, texto) => {
    const celda = document.getElementById(id);
    if (celda) celda.textContent = texto;
  };
  poner("nc-pago-entregas", String(entregas));
  poner("nc-pago-subtotal", pesos(subtotales));
  poner("nc-pago-neto", pesos(netos));
}

function datosFilaPago(indice) {
  const e = estado.pago.empleados[indice];
  const v = valoresFilaPago(indice);
  return {
    fecha: estado.pagoFecha[estado.pago.modo],
    empleado: e.nombre,
    entregas: String(numero(v.entregas)),
    valor_encomienda: String(numero(v.valor)),
    descuento_prestamos: String(numero(v.prestamos)),
    otros_descuentos: String(numero(v.otros)),
    forma_pago: String(v.forma || "").trim().toUpperCase(),
    observaciones: e.observaciones || "",
  };
}

/** Repinta el pago solo si el usuario sigue en el: no lo devuelve a la fuerza. */
async function repintarPagoSiSigue(modo) {
  if (estado.pestana === "contratistas" && estado.vista === modo) await cambiarPestana("contratistas", modo, true);
  actualizarResumen();
}

async function liquidarPago(indice) {
  const modo = estado.pago.modo;
  if (filaBloqueada(estado.pago.empleados[indice])) return;
  const resultado = await api(MODOS_PAGO[modo].guardar, datosFilaPago(indice));
  if (resultado.ok) await repintarPagoSiSigue(modo);
}

function preguntarLiquidarPagoTodos() {
  const liquidables = (estado.pago.empleados || []).filter((e) => !filaBloqueada(e)).length;
  const diario = estado.pago.modo === "diaria";
  confirmar(
    diario ? "Liquidar el día" : "Liquidar la semana",
    `Se liquidarán <strong>${liquidables}</strong> contratista(s) con los valores de la tabla` +
      (diario ? ` para el <strong>${esc(fechaLarga(estado.pagoFecha.diaria))}</strong>.` : "."),
    "Sí, liquidar todos",
    "confirmar-liquidar-pago-todos",
  );
}

async function liquidarPagoTodos() {
  cerrarModal();
  const modo = estado.pago.modo;
  // El lote se arma completo antes de enviar nada: si el usuario cambia de
  // pestana o de fecha mientras corre, la tabla ya no existe y leerla despues
  // mandaria ceros.
  const lote = (estado.pago.empleados || [])
    .map((e, indice) => (filaBloqueada(e) ? null : datosFilaPago(indice)))
    .filter(Boolean);
  let procesados = 0;
  for (const datos of lote) {
    const resultado = await api(MODOS_PAGO[modo].guardar, datos, true);
    if (resultado.ok) procesados += 1;
  }
  mostrarLog(`Se liquidaron ${procesados} de ${lote.length} contratista(s).`, procesados === lote.length ? "exito" : "advertencia");
  await repintarPagoSiSigue(modo);
}

function moverPago(sentido) {
  const modo = estado.pago ? estado.pago.modo : estado.vista;
  estado.pagoFecha[modo] = sumarDias(estado.pagoFecha[modo] || hoy(), sentido * MODOS_PAGO[modo].paso);
  cambiarPestana("contratistas", modo, true);
}

// ------------------------ Liquidaciones laborales -------------------------

async function cargarLaborales(turno) {
  const resultado = await api("/api/liquidaciones/laboral", {}, true);
  if (!sigueVigente(turno) || !resultado.ok) return;
  estado.laborales = {
    liquidaciones: resultado.liquidaciones || [],
    empleados: resultado.empleados || [],
    clases: resultado.clases || [],
  };
  if (!estado.empleados.length) estado.empleados = estado.laborales.empleados;
  pintarLaborales();
}

function etiquetaClase(valor) {
  const clase = estado.laborales.clases.find((c) => c.valor === valor);
  return clase ? clase.etiqueta : valor || "";
}

function pintarLaborales() {
  const { liquidaciones } = estado.laborales;
  const nombres = [...new Set(liquidaciones.map((l) => l.empleado))].sort();
  const lista = liquidaciones.filter((l) => !estado.filtroLaborales || l.empleado === estado.filtroLaborales);
  const filas = lista.map((l) => `<tr>
      <td><input type="checkbox" class="nc-liq-check nc-ficha-check" value="${l.id}" aria-label="Seleccionar la liquidación de ${esc(etiquetaEmpleado(l.empleado))}"></td>
      <td><strong>${esc(etiquetaEmpleado(l.empleado))}</strong>${l.observaciones ? `<small>${esc(l.observaciones)}</small>` : ""}</td>
      <td>${esc(etiquetaClase(l.tipo_liquidacion))}</td>
      <td>${fechaCorta(l.fecha_ingreso)} – ${fechaCorta(l.fecha_retiro)}<small>${esc(l.dias_trabajados)} días</small></td>
      <td class="num">${pesos(l.cesantias)}</td>
      <td class="num">${Number(l.cesantias_consignadas) ? `${pesos(l.cesantias_consignadas)}<small>${esc(fondoLiquidacion(l) || "sin fondo en la ficha")}</small>` : `<span class="nc-cero">$ 0</span>`}</td>
      <td class="num">${pesos(l.intereses_cesantias)}</td>
      <td class="num">${pesos(l.prima)}</td>
      <td class="num">${pesos(l.vacaciones)}</td>
      <td class="num">${pesos(l.indemnizacion)}</td>
      <td class="num nc-neto">${pesos(l.total_pagar)}</td>
      <td>${fechaCorta(String(l.registrada_en || "").slice(0, 10))}</td>
      <td class="nc-celda-acciones nc-acciones-pila"><button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="imprimir-liquidacion" data-id="${l.id}">🖨️ Imprimir</button>
        <button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="reversar-liquidacion" data-id="${l.id}">↩️ Reversar</button></td>
    </tr>`);

  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>Liquidaciones laborales</h2><small>Solo empleados de nómina: corte anual de cesantías y liquidación definitiva al retiro. Quedan guardadas como soporte del pago.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="imprimir-liquidaciones" ${lista.length ? "" : "disabled"}>🖨️ ${estado.filtroLaborales ? "Imprimir visibles" : "Imprimir todas"} (${lista.length})</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-laborales">📊 Informe (Excel)</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="reversar-seleccionadas" id="nc-liq-reversar" disabled>↩️ Reversar seleccionadas</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="liquidacion-lote">👥 Liquidar varios</button>
        <button type="button" class="nc-btn nc-btn-primario" data-accion="nueva-liquidacion">+ Liquidar uno</button>
      </div>
    </div>
    <div class="nc-aviso nc-aviso-info">Todas las clases liquidan cesantías, intereses (12 %) y prima con la convención de 360 días.
      Las vacaciones se pagan en los retiros; en el corte anual se disfrutan y solo se le pagan a quien lo solicite. Solo el <strong>retiro forzoso</strong> (despido sin justa causa) lleva indemnización (art. 64 del CST).
      En el <strong>corte anual</strong> usted elige a quién se le retienen las cesantías para consignarlas a su fondo
      (antes del 15 de febrero) y a quién se le entregan. Si una liquidación quedó mal, use <strong>Reversar</strong> y liquide de nuevo.</div>
    <div class="nc-filtros">
      <div><label for="nc-lab-empleado">Empleado</label><select id="nc-lab-empleado" data-filtro="laborales">
        ${opciones([["", "Todos"], ...nombres.map((n) => [n, etiquetaEmpleado(n)])], estado.filtroLaborales)}</select></div>
      <div class="nc-estado-linea" style="margin:0 0 10px"><span><b>${lista.length}</b> liquidación(es)</span></div>
    </div>
    ${lista.length
      ? tabla([`<input type="checkbox" id="nc-liq-todas" class="nc-ficha-check" aria-label="Seleccionar todas">`,
        "Empleado", "Clase", "Período", ["Cesantías", "num"], ["Al fondo", "num"], ["Intereses", "num"], ["Prima", "num"],
        ["Vacaciones", "num"], ["Indemnización", "num"], ["Total", "num"], "Registrada", "Acciones"], filas)
      : vacio("🧾", "Aún no hay liquidaciones registradas", "Liquide a una persona con Liquidar uno, o a varias con Liquidar varios.")}`);
}

/** El fondo con el que se liquido o, si entonces no lo tenia, el de su ficha. */
function fondoLiquidacion(l) {
  const ficha = estado.laborales.empleados.find((e) => e.nombre === l.empleado) || {};
  return l.fondo_cesantias || ficha.fondo_cesantias || "";
}

function liquidacionesMarcadas() {
  return [...contenido.querySelectorAll(".nc-liq-check:checked")].map((c) => c.value);
}

function alMarcarLiquidacion(campo) {
  if (campo.id === "nc-liq-todas") {
    contenido.querySelectorAll(".nc-liq-check").forEach((c) => { c.checked = campo.checked; });
  }
  const marcadas = liquidacionesMarcadas().length;
  document.getElementById("nc-liq-todas").checked = marcadas === contenido.querySelectorAll(".nc-liq-check").length;
  const boton = document.getElementById("nc-liq-reversar");
  boton.disabled = !marcadas;
  boton.textContent = marcadas ? `↩️ Reversar ${marcadas} seleccionada(s)` : "↩️ Reversar seleccionadas";
}

function preguntarReversarLiquidaciones(ids) {
  const lista = estado.laborales.liquidaciones.filter((l) => ids.includes(String(l.id)));
  if (!lista.length) return;
  confirmar(
    lista.length === 1 ? "Reversar liquidación" : `Reversar ${lista.length} liquidaciones`,
    `Se eliminará(n) del registro y podrá liquidar de nuevo a estas personas:<br>` +
      lista.map((l) => `• <strong>${esc(etiquetaEmpleado(l.empleado))}</strong> · ${esc(etiquetaClase(l.tipo_liquidacion))} ·
        ${fechaCorta(l.fecha_ingreso)} – ${fechaCorta(l.fecha_retiro)} · ${pesos(l.total_pagar)}`).join("<br>") +
      `<br>Queda copia en la auditoría y un respaldo de la base. No devuelve dinero: si ya les pagó, arréglelo con cada persona.`,
    "↩️ Sí, reversar",
    "confirmar-reversar-liquidaciones",
    lista.map((l) => l.id).join(","),
  );
}

async function reversarLiquidaciones(ids) {
  if (!window.confirm(`¿Confirma que quiere reversar ${ids.length} liquidación(es)? No se puede deshacer desde el panel.`)) return;
  await api("/api/liquidaciones/laboral/reversar", { ids: ids.map(Number) });
  cerrarModal();
  await cambiarPestana("empleados", "laborales", true);
}

const PAGOS_VACACIONES = [["DISFRUTA", "Las disfruta"], ["MITAD", "Pagar la mitad"], ["TODAS", "Pagar todas"]];
const AYUDA_VACACIONES = "Con el contrato vigente la ley permite pagar en dinero hasta la mitad, si la persona lo solicita y lo acuerdan por escrito (CST, art. 189).";

function modalNuevaLiquidacion() {
  const { clases } = estado.laborales;
  // Los contratistas de servicios no tienen prestaciones sociales: solo se
  // liquida a los empleados de nomina.
  const empleados = estado.laborales.empleados.filter((e) => contratoDe(e) === "NOMINA");
  if (!empleados.length) {
    mostrarLog("No hay empleados de nómina para liquidar.", "advertencia");
    return;
  }
  const activos = empleados.filter(estaActivo);
  const lista = (activos.length ? activos : empleados).concat(empleados.filter((e) => !activos.includes(e)));
  abrirModal({
    titulo: "Nueva liquidación laboral",
    ancho: true,
    cuerpo: `<div class="nc-liquidacion">
      <div class="nc-form">
        <div class="nc-campo nc-campo-ancho"><label for="m-liq-empleado">Empleado</label><select id="m-liq-empleado" class="nc-control" data-cambio="empleado-liquidacion">
          ${opciones(lista.map((e) => [e.nombre, `${nombreCompleto(e)}${e.cargo ? " · " + e.cargo : ""}${estaRetirado(e) ? " · retirado" : ""}`]), lista[0].nombre)}</select></div>
        <div class="nc-campo nc-campo-ancho"><label for="m-liq-clase">Clase de liquidación</label><select id="m-liq-clase" class="nc-control" data-cambio="clase-liquidacion">
          ${opciones(clases.map((c) => [c.valor, c.etiqueta]), "RETIRO_VOLUNTARIO")}</select></div>
        <div class="nc-campo"><label for="m-liq-ingreso" id="m-liq-label-ingreso">Fecha de ingreso</label><input id="m-liq-ingreso" type="date" class="nc-control"></div>
        <div class="nc-campo"><label for="m-liq-retiro" id="m-liq-label-retiro">Fecha de retiro</label><input id="m-liq-retiro" type="date" class="nc-control"></div>
        <div class="nc-campo"><label for="m-liq-salario">Salario base</label><input id="m-liq-salario" class="nc-control" inputmode="numeric" data-moneda></div>
        <div class="nc-campo"><label for="m-liq-auxilio">Auxilio de transporte</label><input id="m-liq-auxilio" class="nc-control" inputmode="numeric" data-moneda></div>
        <div class="nc-campo"><label for="m-liq-prima">Días de prima</label><input id="m-liq-prima" class="nc-control" inputmode="numeric" placeholder="Todo el período"></div>
        <div class="nc-campo"><label for="m-liq-vacaciones">Días de vacaciones</label><input id="m-liq-vacaciones" class="nc-control" inputmode="numeric" placeholder="Todo el período"></div>
        <div class="nc-campo" id="m-liq-campo-indemnizacion"><label for="m-liq-indemnizacion">Indemnización</label><input id="m-liq-indemnizacion" class="nc-control" inputmode="numeric" placeholder="Vacío = la de ley">
          <small>Vacío usa la del art. 64 del CST.</small></div>
        <div class="nc-campo"><label for="m-liq-otros">Otros descuentos</label><input id="m-liq-otros" class="nc-control" inputmode="numeric" value="0"></div>
        <div class="nc-campo nc-campo-ancho nc-oculto" id="m-liq-campo-vacaciones"><label for="m-liq-pago-vacaciones">Vacaciones</label>
          <select id="m-liq-pago-vacaciones" class="nc-control">${opciones(PAGOS_VACACIONES, "DISFRUTA")}</select>
          <small>${AYUDA_VACACIONES}</small></div>
        <div class="nc-campo nc-campo-ancho nc-oculto" id="m-liq-campo-fondo"><label class="nc-check"><input id="m-liq-fondo" type="checkbox" checked>
          <span><strong>Retener las cesantías y consignarlas a su fondo</strong><small id="m-liq-fondo-nombre"></small></span></label></div>
        <div class="nc-campo nc-campo-ancho"><label for="m-liq-obs">Observaciones</label><textarea id="m-liq-obs" class="nc-control"></textarea></div>
      </div>
      <div class="nc-calculo" id="m-liq-calculo"><h4>Cálculo</h4>${vacio("🧮", "Pulse Calcular", "Revise el resultado antes de guardar la liquidación definitiva.")}</div>
    </div>`,
    pie: `<button type="button" class="nc-btn nc-btn-contorno" data-accion="calcular-liquidacion">🧮 Calcular</button>` +
      `<button type="button" class="nc-btn nc-btn-primario" data-accion="guardar-liquidacion">Guardar liquidación definitiva</button>`,
  });
  cargarEmpleadoLiquidacion();
  alternarClaseLiquidacion();
}

function empleadoLiquidacion() {
  return estado.laborales.empleados.find((e) => e.nombre === valorModal("m-liq-empleado"));
}

function sugerirPeriodoAnual() {
  const e = empleadoLiquidacion();
  const anio = new Date().getFullYear();
  const inicioAnio = `${anio}-01-01`;
  const ingreso = e && e.fecha_ingreso ? e.fecha_ingreso : "";
  document.getElementById("m-liq-ingreso").value = ingreso && ingreso > inicioAnio ? ingreso : inicioAnio;
  document.getElementById("m-liq-retiro").value = `${anio}-12-31`;
}

function cargarEmpleadoLiquidacion() {
  const e = empleadoLiquidacion();
  if (!e) return;
  document.getElementById("m-liq-salario").value = miles(e.salario_base);
  document.getElementById("m-liq-auxilio").value = miles(e.auxilio_transporte);
  document.getElementById("m-liq-fondo-nombre").textContent =
    `Fondo: ${e.fondo_cesantias || "sin registrar en la ficha"}. Si la desmarca, se le entregan a la persona.`;
  if (valorModal("m-liq-clase") === "ANUAL") {
    sugerirPeriodoAnual();
  } else {
    document.getElementById("m-liq-ingreso").value = e.fecha_ingreso || "";
    document.getElementById("m-liq-retiro").value = e.fecha_retiro || hoy();
  }
  limpiarCalculoLiquidacion();
}

function alternarClaseLiquidacion() {
  const clase = valorModal("m-liq-clase");
  const forzoso = clase === "RETIRO_FORZOSO";
  document.getElementById("m-liq-campo-indemnizacion").classList.toggle("nc-oculto", !forzoso);
  if (!forzoso) document.getElementById("m-liq-indemnizacion").value = "";
  const anual = clase === "ANUAL";
  document.getElementById("m-liq-campo-fondo").classList.toggle("nc-oculto", !anual);
  document.getElementById("m-liq-campo-vacaciones").classList.toggle("nc-oculto", !anual);
  document.getElementById("m-liq-vacaciones").placeholder = anual ? "Según la opción de abajo" : "Todo el período";
  document.getElementById("m-liq-label-ingreso").textContent = anual ? "Desde (inicio del período)" : "Fecha de ingreso";
  document.getElementById("m-liq-label-retiro").textContent = anual ? "Hasta (fin del período)" : "Fecha de retiro";
  if (anual) sugerirPeriodoAnual();
  else cargarEmpleadoLiquidacionFechas();
  limpiarCalculoLiquidacion();
}

function cargarEmpleadoLiquidacionFechas() {
  const e = empleadoLiquidacion();
  if (!e) return;
  document.getElementById("m-liq-ingreso").value = e.fecha_ingreso || "";
  document.getElementById("m-liq-retiro").value = e.fecha_retiro || hoy();
}

function limpiarCalculoLiquidacion() {
  const caja = document.getElementById("m-liq-calculo");
  if (caja) caja.innerHTML = `<h4>Cálculo</h4>${vacio("🧮", "Pulse Calcular", "Revise el resultado antes de guardar la liquidación definitiva.")}`;
}

function datosLiquidacionLaboral() {
  const opcional = (id) => {
    const texto = valorModal(id);
    return texto === "" ? "" : String(numero(texto));
  };
  return {
    empleado: valorModal("m-liq-empleado"),
    tipo_liquidacion: valorModal("m-liq-clase"),
    fecha_ingreso: valorModal("m-liq-ingreso"),
    fecha_retiro: valorModal("m-liq-retiro"),
    salario_base: String(numero(valorModal("m-liq-salario"))),
    auxilio_transporte: String(numero(valorModal("m-liq-auxilio"))),
    dias_prima: opcional("m-liq-prima"),
    dias_vacaciones: opcional("m-liq-vacaciones"),
    indemnizacion: opcional("m-liq-indemnizacion"),
    otros_descuentos: String(numero(valorModal("m-liq-otros"))),
    consignar_cesantias: document.getElementById("m-liq-fondo").checked ? "1" : "0",
    pago_vacaciones: valorModal("m-liq-pago-vacaciones"),
    observaciones: valorModal("m-liq-obs"),
  };
}

function filasCalculoLiquidacion(l, paraImprimir) {
  const filas = [
    ["", "Días trabajados (360)", String(l.dias_trabajados)],
    ["", "Cesantías causadas", pesos(l.cesantias)],
  ];
  if (l.cesantias_consignadas) {
    if (Number(l.cesantias_pagadas)) filas.push(["sub", "Se le entregan al empleado", pesos(l.cesantias_pagadas)]);
    const fondo = l.empleado ? fondoLiquidacion(l) : "";
    filas.push(["sub", `Se retienen para consignar al fondo${fondo ? " " + fondo : ""}`, pesos(l.cesantias_consignadas)]);
  }
  filas.push(
    ["", "Intereses de cesantías (12 %)", pesos(l.intereses_cesantias)],
    ["", "Prima de servicios", pesos(l.prima)],
    ["", l.tipo_liquidacion === "ANUAL" && !Number(l.vacaciones) ? "Vacaciones (las disfruta, no se pagan)" : "Vacaciones", pesos(l.vacaciones)],
  );
  if (Number(l.indemnizacion)) filas.push(["", "Indemnización", pesos(l.indemnizacion)]);
  if (Number(l.otros_descuentos)) filas.push(["", "(−) Otros descuentos", pesos(l.otros_descuentos)]);
  filas.push(["total", "Total liquidado", pesos(l.total_pagar)]);
  const alEmpleado = l.total_al_empleado != null
    ? l.total_al_empleado
    : Number(l.total_pagar || 0) - Number(l.cesantias_consignadas || 0);
  filas.push(["total", "Total que recibe el empleado", pesos(alEmpleado)]);
  if (paraImprimir) {
    return filas.map(([clase, etiqueta, valor]) =>
      `<tr${clase === "total" ? ' class="t"' : ""}><td>${clase === "sub" ? "&nbsp;&nbsp;· " : ""}${esc(etiqueta)}</td><td class="v">${esc(valor)}</td></tr>`).join("");
  }
  return filas.map(([clase, etiqueta, valor]) => `<tr class="${clase}"><td>${esc(etiqueta)}</td><td>${esc(valor)}</td></tr>`).join("");
}

async function calcularLiquidacion() {
  const resultado = await api("/api/liquidaciones/laboral/calcular", datosLiquidacionLaboral(), true);
  if (!resultado.ok) return;
  document.getElementById("m-liq-calculo").innerHTML =
    `<h4>${esc(etiquetaEmpleado(valorModal("m-liq-empleado")))}<small style="display:block;font-weight:400;color:var(--nc-gris)">` +
    `${esc(resultado.liquidacion.etiqueta_tipo || etiquetaClase(valorModal("m-liq-clase")))}</small></h4>` +
    `<table>${filasCalculoLiquidacion(resultado.liquidacion)}</table>`;
}

async function guardarLiquidacion() {
  const datos = datosLiquidacionLaboral();
  const caja = document.getElementById("m-liq-calculo");
  if (!caja.querySelector("table")) {
    mostrarLog("Pulse Calcular y revise el resultado antes de guardar.", "advertencia");
    return;
  }
  if (!window.confirm(`¿Guardar la liquidación definitiva de ${etiquetaEmpleado(datos.empleado)}? Queda como soporte del pago.`)) return;
  const resultado = await api("/api/liquidaciones/laboral/guardar", datos);
  if (!resultado.ok) return;
  cerrarModal();
  await cambiarPestana("empleados", "laborales", true);
}

// ------------------------ Liquidacion por lote ----------------------------
// Varios empleados con la misma condicion (clase y fecha de corte) a la vez.
// Cada uno se calcula y se guarda igual que si se liquidara solo, con sus
// propias fechas y salario; la pantalla dice por que alguien no cumple.

function modalLiquidacionLote() {
  const anio = new Date().getFullYear();
  estado.lote = { calculados: [] };
  abrirModal({
    titulo: "Liquidar varios empleados",
    ancho: true,
    cuerpo: `<p class="nc-modal-ayuda">Elija la condición y marque a quiénes liquidar. A cada uno se le calcula con sus
      propias fechas y su salario de la ficha. Quien no cumple la condición aparece sin casilla y con el motivo.</p>
      <div class="nc-form">
        <div class="nc-campo"><label for="m-lote-clase">Clase de liquidación</label><select id="m-lote-clase" class="nc-control" data-lote="1">
          ${opciones(estado.laborales.clases.map((c) => [c.valor, c.etiqueta]), "ANUAL")}</select></div>
        <div class="nc-campo" id="m-lote-campo-desde"><label for="m-lote-desde">Desde (inicio del período)</label><input id="m-lote-desde" type="date" class="nc-control" data-lote="1" value="${anio}-01-01"></div>
        <div class="nc-campo"><label for="m-lote-hasta" id="m-lote-label-hasta">Hasta (fin del período)</label><input id="m-lote-hasta" type="date" class="nc-control" data-lote="1" value="${anio}-12-31"></div>
        <div class="nc-campo"><label for="m-lote-obs">Observaciones (para todos)</label><input id="m-lote-obs" class="nc-control"></div>
      </div>
      <div id="m-lote-lista"></div>
      <div id="m-lote-calculo"></div>`,
    pie: `<button type="button" class="nc-btn nc-btn-contorno" data-accion="calcular-lote">🧮 Calcular seleccionados</button>` +
      `<button type="button" class="nc-btn nc-btn-primario" data-accion="guardar-lote" id="m-lote-guardar" disabled>Guardar liquidaciones</button>`,
  });
  pintarListaLote();
}

/** Fechas del empleado para la condicion elegida, o el motivo por el que no cumple. */
function condicionLote(e, clase, desde, hasta) {
  if (!estaHabilitado(e)) return { motivo: "Desactivado" };
  if (!Number(e.salario_base)) return { motivo: "Sin salario en la ficha" };
  if (!e.fecha_ingreso) return { motivo: "Sin fecha de ingreso en la ficha" };
  if (!hasta) return { motivo: "Indique la fecha de corte" };
  if (e.fecha_ingreso > hasta) return { motivo: `Ingresó después del corte (${fechaCorta(e.fecha_ingreso)})` };
  const previas = estado.laborales.liquidaciones.filter((l) => l.empleado === e.nombre);
  if (clase === "ANUAL") {
    if (!desde || desde > hasta) return { motivo: "Revise el período" };
    if (e.fecha_retiro && e.fecha_retiro <= hasta) return { motivo: `Retirado el ${fechaCorta(e.fecha_retiro)}: liquide su retiro` };
    const inicio = e.fecha_ingreso > desde ? e.fecha_ingreso : desde;
    if (previas.some((l) => l.tipo_liquidacion === "ANUAL" && l.fecha_retiro >= inicio && l.fecha_ingreso <= hasta)) {
      return { motivo: "Ya tiene un corte anual en ese período" };
    }
    return { desde: inicio, hasta };
  }
  if (previas.some((l) => l.tipo_liquidacion !== "ANUAL")) return { motivo: "Ya tiene una liquidación de retiro" };
  return { desde: e.fecha_ingreso, hasta };
}

/** Empleado -> lo elegido para sus vacaciones (solo en el corte anual). */
function vacacionesDelLote() {
  return new Map([...zonaModal.querySelectorAll(".nc-lote-vacaciones")].map((c) => [c.dataset.empleado, c.value]));
}

function pintarListaLote() {
  const clase = valorModal("m-lote-clase");
  const anual = clase === "ANUAL";
  document.getElementById("m-lote-campo-desde").classList.toggle("nc-oculto", !anual);
  document.getElementById("m-lote-label-hasta").textContent = anual ? "Hasta (fin del período)" : "Fecha de retiro";
  const desde = valorModal("m-lote-desde");
  const hasta = valorModal("m-lote-hasta");
  const marcados = new Set([...zonaModal.querySelectorAll(".nc-lote-check:checked")].map((c) => c.value));
  // Se recuerda a quien se le quito el fondo; los demas arrancan marcados.
  const sinFondo = new Set([...zonaModal.querySelectorAll(".nc-lote-fondo:not(:checked)")].map((c) => c.value));
  const vacaciones = vacacionesDelLote();
  const primeraVez = !zonaModal.querySelector(".nc-lote-check");
  const empleados = estado.laborales.empleados.filter((e) => contratoDe(e) === "NOMINA");
  let cumplen = 0;
  const filas = empleados.map((e) => {
    const c = condicionLote(e, clase, desde, hasta);
    if (!c.motivo) cumplen += 1;
    // Al abrir, el corte anual marca a todos los que cumplen; un retiro no marca a nadie.
    const marcar = !c.motivo && (primeraVez ? anual : marcados.has(e.nombre));
    return `<tr${c.motivo ? ' class="nc-fila-inactiva"' : ""}>
      <td class="nc-celda-casilla">${c.motivo ? "" : `<input type="checkbox" class="nc-lote-check nc-ficha-check" value="${esc(e.nombre)}" data-lote="1"${marcar ? " checked" : ""} aria-label="Liquidar a ${esc(nombreCompleto(e))}">`}</td>
      <td><strong>${esc(nombreCompleto(e))}</strong><small>${esc(e.cargo || "sin cargo")}</small></td>
      <td>${e.fecha_ingreso ? fechaCorta(e.fecha_ingreso) : "—"}</td>
      <td class="num">${pesos(e.salario_base)}</td>
      <td>${c.motivo ? insignia(c.motivo, "pendiente") : `${insignia("Cumple", "ok")}<small>${fechaCorta(c.desde)} – ${fechaCorta(c.hasta)}</small>`}</td>
      ${anual ? `<td>${c.motivo ? "" : `<label class="nc-lote-todos"><input type="checkbox" class="nc-lote-fondo" value="${esc(e.nombre)}" data-lote="1"${sinFondo.has(e.nombre) ? "" : " checked"} aria-label="Consignar al fondo las cesantías de ${esc(nombreCompleto(e))}"> Consignar</label>
        <small>${esc(e.fondo_cesantias || "sin fondo en la ficha")}</small>`}</td>
      <td>${c.motivo ? "" : `<select class="nc-control nc-lote-vacaciones" data-empleado="${esc(e.nombre)}" data-lote="1" aria-label="Vacaciones de ${esc(nombreCompleto(e))}">${opciones(PAGOS_VACACIONES, vacaciones.get(e.nombre) || "DISFRUTA")}</select>`}</td>` : ""}
    </tr>`;
  });
  document.getElementById("m-lote-lista").innerHTML = `
    <div class="nc-estado-linea"><span><b>${cumplen}</b> de ${empleados.length} empleado(s) cumplen la condición</span>
      ${cumplen ? `<span><label class="nc-lote-todos"><input type="checkbox" id="m-lote-todos" data-lote="1"> Marcar todos los que cumplen</label></span>` : ""}
      ${cumplen && anual ? `<span><label class="nc-lote-todos"><input type="checkbox" id="m-lote-fondo-todos" data-lote="1"${sinFondo.size ? "" : " checked"}> Consignar al fondo a todos</label></span>` : ""}</div>
    ${anual ? `<p class="nc-modal-ayuda">Al marcado en <strong>Cesantías al fondo</strong> se le retienen completas para consignarlas;
      al que no, se le entregan completas con la liquidación. La ley pide consignarlas mientras el contrato siga vigente
      (Ley 50 de 1990, art. 99). Las <strong>vacaciones</strong> se disfrutan;
      cámbielo solo a quien solicite que se las paguen. ${AYUDA_VACACIONES}</p>` : ""}
    ${empleados.length ? tabla(["", "Empleado", "Ingreso", ["Salario", "num"], "Condición", ...(anual ? ["Cesantías al fondo", "Vacaciones"] : [])], filas)
      : vacio("👤", "No hay empleados de nómina", "Agréguelos en el listado de Empleados.")}`;
  limpiarCalculoLote();
}

function limpiarCalculoLote() {
  estado.lote = { calculados: [] };
  const caja = document.getElementById("m-lote-calculo");
  if (caja) caja.innerHTML = "";
  const boton = document.getElementById("m-lote-guardar");
  if (boton) {
    boton.disabled = true;
    boton.textContent = "Guardar liquidaciones";
  }
}

function alCambiarLote(evento) {
  const campo = evento.target;
  if (!campo.dataset || !campo.dataset.lote) return;
  if (campo.id === "m-lote-todos") {
    zonaModal.querySelectorAll(".nc-lote-check").forEach((c) => { c.checked = campo.checked; });
    limpiarCalculoLote();
  } else if (campo.id === "m-lote-fondo-todos") {
    zonaModal.querySelectorAll(".nc-lote-fondo").forEach((c) => { c.checked = campo.checked; });
    limpiarCalculoLote();
  } else if (campo.classList.contains("nc-lote-check") || campo.classList.contains("nc-lote-fondo")
    || campo.classList.contains("nc-lote-vacaciones")) {
    const todos = document.getElementById("m-lote-fondo-todos");
    if (todos) todos.checked = !zonaModal.querySelector(".nc-lote-fondo:not(:checked)");
    limpiarCalculoLote();
  } else {
    pintarListaLote();
  }
}

async function calcularLote() {
  const clase = valorModal("m-lote-clase");
  const desde = valorModal("m-lote-desde");
  const hasta = valorModal("m-lote-hasta");
  const observaciones = valorModal("m-lote-obs");
  const nombres = [...zonaModal.querySelectorAll(".nc-lote-check:checked")].map((c) => c.value);
  if (!nombres.length) {
    mostrarAviso("Marque al menos un empleado.", "error");
    return;
  }
  const alFondo = new Set([...zonaModal.querySelectorAll(".nc-lote-fondo:checked")].map((c) => c.value));
  const vacaciones = vacacionesDelLote();
  // El lote completo se arma antes de la primera peticion (ver liquidarTodos).
  const lote = nombres.map((nombre) => {
    const e = estado.laborales.empleados.find((x) => x.nombre === nombre);
    const c = condicionLote(e, clase, desde, hasta);
    return {
      empleado: nombre, tipo_liquidacion: clase, fecha_ingreso: c.desde, fecha_retiro: c.hasta,
      salario_base: String(Number(e.salario_base) || 0), auxilio_transporte: String(Number(e.auxilio_transporte) || 0),
      dias_prima: "", dias_vacaciones: "", indemnizacion: "", otros_descuentos: "0", observaciones,
      consignar_cesantias: alFondo.has(nombre) ? "1" : "0", pago_vacaciones: vacaciones.get(nombre) || "",
    };
  });
  const calculados = [];
  for (const datos of lote) {
    const resultado = await api("/api/liquidaciones/laboral/calcular", datos, true);
    if (!resultado.ok) return;
    calculados.push({ datos, calculo: resultado.liquidacion });
  }
  if (!document.getElementById("m-lote-calculo")) return; // se cerro el modal mientras calculaba
  estado.lote = { calculados };
  const suma = (campo) => calculados.reduce((total, x) => total + Number(x.calculo[campo] || 0), 0);
  const recibe = (l) => (l.total_al_empleado != null ? l.total_al_empleado : Number(l.total_pagar || 0) - Number(l.cesantias_consignadas || 0));
  const filas = calculados.map(({ datos, calculo }) => `<tr>
      <td><strong>${esc(etiquetaEmpleado(datos.empleado))}</strong><small>${fechaCorta(datos.fecha_ingreso)} – ${fechaCorta(datos.fecha_retiro)}</small></td>
      <td class="num">${esc(calculo.dias_trabajados)}</td>
      <td class="num">${pesos(calculo.cesantias)}</td>
      <td class="num">${pesos(calculo.intereses_cesantias)}</td>
      <td class="num">${pesos(calculo.prima)}</td>
      <td class="num">${pesos(calculo.vacaciones)}</td>
      <td class="num">${pesos(calculo.indemnizacion)}</td>
      <td class="num nc-neto">${pesos(calculo.total_pagar)}</td>
      <td class="num">${pesos(calculo.cesantias_consignadas)}</td>
      <td class="num">${pesos(recibe(calculo))}</td>
    </tr>`);
  const pie = `<tr><td><strong>Total (${calculados.length})</strong></td><td></td>
    <td class="num">${pesos(suma("cesantias"))}</td><td class="num">${pesos(suma("intereses_cesantias"))}</td>
    <td class="num">${pesos(suma("prima"))}</td><td class="num">${pesos(suma("vacaciones"))}</td>
    <td class="num">${pesos(suma("indemnizacion"))}</td><td class="num nc-neto" id="m-lote-total">${pesos(suma("total_pagar"))}</td>
    <td class="num" id="m-lote-total-fondo">${pesos(suma("cesantias_consignadas"))}</td>
    <td class="num">${pesos(calculados.reduce((t, x) => t + Number(recibe(x.calculo) || 0), 0))}</td></tr>`;
  document.getElementById("m-lote-calculo").innerHTML = `<h4 class="nc-lote-titulo">Cálculo: ${esc(etiquetaClase(clase))}</h4>` +
    tabla(["Empleado", ["Días", "num"], ["Cesantías", "num"], ["Intereses", "num"], ["Prima", "num"], ["Vacaciones", "num"],
      ["Indemnización", "num"], ["Total liquidado", "num"], ["Al fondo", "num"], ["Recibe", "num"]], filas, pie);
  const boton = document.getElementById("m-lote-guardar");
  boton.disabled = false;
  boton.textContent = `Guardar ${calculados.length} liquidación(es)`;
}

async function guardarLote() {
  const { calculados } = estado.lote || { calculados: [] };
  if (!calculados.length) {
    mostrarLog("Pulse Calcular y revise el resultado antes de guardar.", "advertencia");
    return;
  }
  if (!window.confirm(`¿Guardar ${calculados.length} liquidación(es) definitivas? Quedan como soporte del pago.`)) return;
  const lote = calculados.map((x) => x.datos);
  let guardadas = 0;
  for (const datos of lote) {
    const resultado = await api("/api/liquidaciones/laboral/guardar", datos, true);
    if (resultado.ok) guardadas += 1;
  }
  mostrarLog(`Se guardaron ${guardadas} de ${lote.length} liquidación(es).`, guardadas === lote.length ? "exito" : "error");
  cerrarModal();
  estado.lote = null;
  await cambiarPestana("empleados", "laborales", true);
}

function liquidacionLaboralHTML(l) {
  const oficina = estado.oficina || {};
  const ficha = estado.laborales.empleados.find((e) => e.nombre === l.empleado) || {};
  return `<section class="liquidacion-documento">${cabeceraDocumento("Liquidación de prestaciones sociales", `<b>N.º ${esc(l.id)}</b>${fechaCorta(String(l.registrada_en || "").slice(0, 10))}`)}
    <div class="colilla" style="page-break-after:auto">
      <div class="datos">
        <div><span>Empleado</span>${esc(etiquetaEmpleado(l.empleado))}</div>
        <div><span>Cédula</span>${esc(ficha.cedula || "[CÉDULA]")}</div>
        <div><span>Cargo</span>${esc(ficha.cargo || "[CARGO]")}</div>
        <div><span>Clase</span>${esc(etiquetaClase(l.tipo_liquidacion))}</div>
        <div><span>Desde</span>${fechaCorta(l.fecha_ingreso)}</div>
        <div><span>Hasta</span>${fechaCorta(l.fecha_retiro)}</div>
        <div><span>Salario base</span>${pesos(l.salario_base)}</div>
        <div><span>Auxilio de transporte</span>${pesos(l.auxilio_transporte)}</div>
      </div>
      <table><tr><th>CONCEPTO</th><th style="text-align:right">VALOR</th></tr>
        ${filasCalculoLiquidacion(l, true)}
      </table>
      ${l.observaciones ? `<div class="obs"><b>Observaciones:</b> ${esc(l.observaciones)}</div>` : ""}
      <div class="firmas">
        <div class="firma"><b>${esc(etiquetaEmpleado(l.empleado))}</b>Recibí conforme · C.C. ${esc(ficha.cedula || "")}</div>
        <div class="firma"><b>${esc(oficina.admin_name || "")}</b>Administrador</div>
      </div>
    </div></section>`;
}

async function imprimirLiquidaciones(id = null) {
  const lista = estado.laborales.liquidaciones.filter((l) => id == null
    ? !estado.filtroLaborales || l.empleado === estado.filtroLaborales
    : String(l.id) === String(id));
  if (!lista.length) return;
  const ventana = abrirVentanaImpresion();
  if (!ventana) return;
  await asegurarOficina();
  const titulo = id == null ? "Liquidaciones de prestaciones sociales" : `Liquidación ${etiquetaEmpleado(lista[0].empleado)}`;
  imprimirDocumento(titulo, lista.map(liquidacionLaboralHTML).join(""), ventana);
}

// ------------------------- Contabilidad (caja) ----------------------------

async function cargarContabilidad(turno) {
  const mes = mesSeleccionado();
  const meses = [5, 4, 3, 2, 1, 0].map((atras) => sumarMeses(mes, -atras));
  const respuestas = await Promise.all(meses.map((m) => api("/api/movimientos", { mes: m }, true)));
  if (!sigueVigente(turno)) return;
  const actual = respuestas[respuestas.length - 1];
  if (!actual.ok) return;
  estado.caja = actual;
  estado.historialCaja = meses.map((m, i) => ({
    mes: m,
    ingresos: respuestas[i].ok ? Number(respuestas[i].ingresos || 0) : 0,
    egresos: respuestas[i].ok ? Number(respuestas[i].egresos || 0) : 0,
  }));
  repintarCaja();
}

/** La Contabilidad tiene tres vistas sobre los mismos datos del mes. */
function repintarCaja() {
  if (estado.vista === "ingresos") pintarRegistro("INGRESO");
  else if (estado.vista === "egresos") pintarRegistro("EGRESO");
  else pintarContabilidad();
}

// -------------------------------- Balances --------------------------------
// Varios meses seguidos (un anio o un rango) con el saldo de cada uno, y la
// comparacion contra otro periodo del mismo largo. El servidor arma cada mes
// igual que el libro de caja, asi que los numeros cuadran con esa pantalla.

const GRUPOS_EGRESO_BALANCE = [
  ["nomina", "Nómina"],
  ["contratistas", "Contratistas"],
  ["gastos_cierre", "Gastos del cierre"],
  ["prestamos", "Préstamos y adelantos"],
  ["otros_egresos", "Otros egresos"],
];

const COMPARACIONES_BALANCE = [
  ["", "Sin comparar"],
  ["anio_anterior", "Mismo período del año anterior"],
  ["periodo_anterior", "Período inmediatamente anterior"],
  ["personalizado", "Otro período, desde el mes…"],
];

/** El balance arranca en el año del mes elegido arriba, hasta ese mes. */
function prepararBalance() {
  const b = estado.balance;
  const mes = mesSeleccionado();
  if (!b.anio) b.anio = mes.slice(0, 4);
  if (!b.desde) b.desde = `${mes.slice(0, 4)}-01`;
  if (!b.hasta) b.hasta = mes;
  if (!b.compararDesde) b.compararDesde = sumarMeses(b.desde, -12);
}

function rangoBalance() {
  const b = estado.balance;
  return b.modo === "anio" ? [`${b.anio}-01`, `${b.anio}-12`] : [b.desde, b.hasta];
}

function peticionBalance() {
  const [desde, hasta] = rangoBalance();
  const b = estado.balance;
  return { desde, hasta, comparar: b.comparar, comparar_desde: b.comparar === "personalizado" ? b.compararDesde : "" };
}

async function cargarBalances(turno) {
  prepararBalance();
  const datos = await api("/api/movimientos/balance", peticionBalance(), true);
  if (!sigueVigente(turno)) return;
  estado.datosBalance = datos.ok ? datos : null;
  pintarBalances(datos.ok ? "" : datos.output || "No se pudo armar el balance.");
}

function leerFiltrosBalance() {
  const b = estado.balance;
  const valor = (id) => (document.getElementById(id) || {}).value || "";
  b.modo = valor("nc-bal-modo") || "anio";
  if (valor("nc-bal-anio")) b.anio = valor("nc-bal-anio");
  if (valor("nc-bal-desde")) b.desde = valor("nc-bal-desde");
  if (valor("nc-bal-hasta")) b.hasta = valor("nc-bal-hasta");
  b.comparar = valor("nc-bal-comparar");
  if (valor("nc-bal-comparar-desde")) b.compararDesde = valor("nc-bal-comparar-desde");
  cambiarPestana("contabilidad", "balances", true);
}

function nombreRango(balance) {
  if (!balance) return "";
  const { desde, hasta } = balance;
  if (desde.endsWith("-01") && hasta.endsWith("-12") && desde.slice(0, 4) === hasta.slice(0, 4)) return `año ${desde.slice(0, 4)}`;
  if (desde === hasta) return nombreMes(desde);
  return `${nombreMes(desde)} a ${nombreMes(hasta)}`;
}

function mesCorto(periodo) {
  const [anio, mes] = String(periodo || "").split("-");
  return `${MESES_CORTOS[parseInt(mes, 10) - 1] || ""} ${anio || ""}`;
}

/** "+12,5 %" en verde o rojo; `alReves` para los egresos, donde subir es malo. */
function etiquetaVariacion(valor, alReves) {
  if (valor === null || valor === undefined) return `<small class="nc-var">sin base para comparar</small>`;
  const bueno = alReves ? valor <= 0 : valor >= 0;
  const texto = `${valor > 0 ? "+" : ""}${String(valor).replace(".", ",")} %`;
  return `<small class="nc-var ${bueno ? "positivo" : "negativo"}">${valor > 0 ? "▲" : valor < 0 ? "▼" : "="} ${texto}</small>`;
}

function controlesBalance() {
  const b = estado.balance;
  const anioActual = parseInt(mesDeHoy().slice(0, 4), 10);
  const anios = [];
  for (let a = anioActual + 1; a >= Math.min(2024, parseInt(b.anio || anioActual, 10)); a--) anios.push([String(a), String(a)]);
  return `<div class="nc-filtros nc-filtros-balance">
    <div><label for="nc-bal-modo">Ver</label><select id="nc-bal-modo" data-filtro="balance">
      ${opciones([["anio", "Un año completo"], ["rango", "Un rango de meses"]], b.modo)}</select></div>
    ${b.modo === "anio"
      ? `<div><label for="nc-bal-anio">Año</label><select id="nc-bal-anio" data-filtro="balance">${opciones(anios, b.anio)}</select></div>`
      : `<div><label for="nc-bal-desde">Desde</label><input type="month" id="nc-bal-desde" data-filtro="balance" value="${esc(b.desde)}"></div>
         <div><label for="nc-bal-hasta">Hasta</label><input type="month" id="nc-bal-hasta" data-filtro="balance" value="${esc(b.hasta)}"></div>`}
    <div><label for="nc-bal-comparar">Comparar con</label><select id="nc-bal-comparar" data-filtro="balance">
      ${opciones(COMPARACIONES_BALANCE, b.comparar)}</select></div>
    ${b.comparar === "personalizado"
      ? `<div><label for="nc-bal-comparar-desde">Comparar desde</label><input type="month" id="nc-bal-comparar-desde" data-filtro="balance" value="${esc(b.compararDesde)}"></div>`
      : ""}
  </div>`;
}

function tablaMesesBalance(balance) {
  // Un origen de egreso que no tuvo nada en todo el periodo no ocupa columna:
  // con todas, la tabla no cabia y el saldo quedaba fuera de la vista.
  const grupos = GRUPOS_EGRESO_BALANCE.filter(([clave]) => Number(balance.totales[clave] || 0));
  const columnas = [["ingresos", "Ingresos"], ...grupos, ["egresos", "Total egresos"], ["saldo", "Saldo"], ["acumulado", "Acumulado"]];
  const celda = (fila, clave) => {
    const valor = Number(fila[clave] || 0);
    const clase = clave === "ingresos" ? " nc-signo-ingreso" : (clave === "saldo" || clave === "acumulado") && valor < 0 ? " nc-signo-egreso" : "";
    return `<td class="num${clase}">${valor ? pesos(valor) : `<span class="nc-cero">$ 0</span>`}</td>`;
  };
  const filas = balance.meses.map((m) => `<tr>
      <td class="nc-sin-corte"><button type="button" class="nc-enlace" data-accion="ver-mes-caja" data-mes="${m.mes}" title="Abrir el libro de caja de ${esc(nombreMes(m.mes))}">${esc(mesCorto(m.mes))}</button></td>
      ${columnas.map(([clave]) => celda(m, clave)).join("")}</tr>`);
  const t = balance.totales;
  const pie = `<tr><td>Total</td>${columnas.map(([clave]) => clave === "acumulado"
    ? `<td class="num">${pesos(t.saldo)}</td>`
    : `<td class="num">${pesos(t[clave])}</td>`).join("")}</tr>`;
  return tabla([["Mes"], ...columnas.map(([, titulo]) => [titulo, "num"])], filas, pie);
}

function tablaComparativo(actual, comparado) {
  const filas = actual.meses.map((uno, i) => {
    const otro = comparado.meses[i] || { mes: "", ingresos: 0, egresos: 0, saldo: 0 };
    const diferencia = uno.saldo - otro.saldo;
    return `<tr>
      <td class="nc-sin-corte"><strong>${esc(mesCorto(uno.mes))}</strong></td>
      <td class="num nc-signo-ingreso">${pesos(uno.ingresos)}</td><td class="num">${pesos(uno.egresos)}</td><td class="num"><strong>${pesos(uno.saldo)}</strong></td>
      <td class="nc-sin-corte">${esc(mesCorto(otro.mes))}</td>
      <td class="num nc-signo-ingreso">${pesos(otro.ingresos)}</td><td class="num">${pesos(otro.egresos)}</td><td class="num"><strong>${pesos(otro.saldo)}</strong></td>
      <td class="num ${diferencia < 0 ? "nc-signo-egreso" : "nc-signo-ingreso"}">${diferencia > 0 ? "+ " : ""}${pesos(diferencia)}</td></tr>`;
  });
  const a = actual.totales;
  const c = comparado.totales;
  const pie = `<tr><td>Total</td><td class="num">${pesos(a.ingresos)}</td><td class="num">${pesos(a.egresos)}</td><td class="num">${pesos(a.saldo)}</td>
    <td>Total</td><td class="num">${pesos(c.ingresos)}</td><td class="num">${pesos(c.egresos)}</td><td class="num">${pesos(c.saldo)}</td>
    <td class="num">${a.saldo - c.saldo > 0 ? "+ " : ""}${pesos(a.saldo - c.saldo)}</td></tr>`;
  return tabla([["Mes"], ["Ingresos", "num"], ["Egresos", "num"], ["Saldo", "num"], ["Comparado con"], ["Ingresos", "num"], ["Egresos", "num"], ["Saldo", "num"], ["Diferencia de saldo", "num"]], filas, pie);
}

function tablaCategoriasComparadas(actual, comparado) {
  const nombres = [...new Set([...Object.keys(actual.por_categoria || {}), ...Object.keys(comparado.por_categoria || {})])].sort();
  const filas = [];
  ["INGRESO", "EGRESO"].forEach((tipo) => {
    nombres.forEach((nombre) => {
      const uno = Number(((actual.por_categoria || {})[nombre] || {})[tipo] || 0);
      const otro = Number(((comparado.por_categoria || {})[nombre] || {})[tipo] || 0);
      if (!uno && !otro) return;
      const cambio = otro ? Math.round(((uno - otro) / otro) * 1000) / 10 : null;
      filas.push(`<tr><td><strong>${esc(nombre)}</strong><small>${tipo === "INGRESO" ? "Ingreso" : "Egreso"}</small></td>
        <td class="num">${pesos(uno)}</td><td class="num">${pesos(otro)}</td>
        <td class="num">${uno - otro > 0 ? "+ " : ""}${pesos(uno - otro)}</td>
        <td class="num">${etiquetaVariacion(cambio, tipo === "EGRESO")}</td></tr>`);
    });
  });
  return filas.length
    ? tabla([["Categoría"], ["Período", "num"], ["Comparado", "num"], ["Diferencia", "num"], ["Variación", "num"]], filas)
    : `<p class="nc-nota">Sin movimientos en ninguno de los dos períodos.</p>`;
}

/** Saldo de cada mes, uno al lado del otro: barra oscura el período, clara el comparado. */
function barrasSaldoComparado(actual, comparado) {
  const pares = actual.meses.map((m, i) => [m, comparado.meses[i]]);
  const maximo = Math.max(1, ...pares.flatMap(([a, c]) => [Math.abs(a.saldo), Math.abs(c ? c.saldo : 0)]));
  const barra = (valor, clase) => `<span class="nc-barra-pista" title="${pesos(valor)}"><span class="nc-barra-relleno ${clase}${valor < 0 ? " negativo" : ""}" style="width:${Math.max(valor ? 2 : 0, (Math.abs(valor) / maximo) * 100)}%"></span></span>`;
  return `<div class="nc-meses">${pares.map(([a, c]) => `<div class="nc-mes">
      <span>${MESES_CORTOS[parseInt(a.mes.slice(5), 10) - 1]}</span>
      <span class="barras">${barra(a.saldo, "periodo")}${barra(c ? c.saldo : 0, "comparado")}</span>
      <span class="saldo ${a.saldo - (c ? c.saldo : 0) < 0 ? "negativo" : "positivo"}">${pesos(a.saldo - (c ? c.saldo : 0))}</span></div>`).join("")}</div>
    <div class="nc-leyenda"><span><i style="background:var(--nc-tinta)"></i>${esc(nombreRango(actual))}</span>
      <span><i style="background:#a9b3c1"></i>${esc(nombreRango(comparado))}</span><span>Derecha: diferencia de saldo</span></div>`;
}

// Lectura gerencial independiente del libro de caja.
async function cargarPrestaciones(turno) {
  const anio = mesSeleccionado().slice(0, 4);
  const d = await api("/api/movimientos/prestaciones", {anio}, true);
  if (!sigueVigente(turno)) return;
  if (!d.ok) { pintarVista(vacio("⚠️", "No se pudo calcular", d.output || "")); return; }
  const conceptos = [["cesantias", "Cesantías"], ["intereses_cesantias", "Intereses"],
    ["prima", "Prima guardada"], ["vacaciones_compensadas", "Vac. compensadas"],
    ["indemnizacion", "Indemnización"], ["otros_descuentos", "Descuentos"], ["total_documento", "Neto documento distribuido"],
    ["vacaciones_estimadas", "Vac. causadas estimadas"], ["total", "Costo bruto estimado"]];
  const cab = conceptos.map(([, titulo]) => [titulo, "num"]);
  const celdas = f => conceptos.map(([clave]) => `<td class="num">${pesos(f[clave])}</td>`).join("");
  const meses = d.meses.map(f => `<tr><td>${esc(mesCorto(f.mes))}</td>${celdas(f)}</tr>`);
  const total = Object.fromEntries(conceptos.map(([clave]) => [clave, d.meses.reduce((s, f) => s + f[clave], 0)]));
  const filas = d.filas.map(f => `<tr><td>${esc(mesCorto(f.mes))}</td><td>${esc(f.empleado)}</td><td>${esc(f.id)}</td><td class="num">${f.dias}</td>${celdas(f)}</tr>`);
  pintarVista(`<div class="nc-cabecera"><div><h2>Prestaciones laborales por mes · ${esc(anio)}</h2>
    <small>Seleccione cualquier mes de otro año en el filtro superior para cambiar de año.</small></div></div>
    <div class="nc-aviso nc-aviso-info">Distribución gerencial estimada de liquidaciones registradas, según días del período 30/360. No son egresos de caja ni asientos contables.
    No incluye pagos previos de prima, provisiones, cambios salariales ni vacaciones disfrutadas: concilie esos soportes antes de usar como costo definitivo.
    El neto del documento distribuye los importes registrados y sus descuentos (no acredita pago). El costo bruto estimado sustituye las vacaciones compensadas por las causadas estimadas; no las suma. Los descuentos y el destino de cesantías no reducen el costo bruto. La indemnización queda en el mes del retiro.
    Para estimar rentabilidad, sustituya el gasto laboral ya reconocido por el costo causado conciliado; no sume ambos. Consulte Balances para los movimientos de caja.</div>
    <div class="nc-tarjeta"><h3>Resumen por mes</h3>${tabla(["Mes", ...cab], meses, `<tr><td><strong>Total</strong></td>${celdas(total)}</tr>`)}</div>
    <div class="nc-tarjeta"><h3>Detalle por empleado y liquidación</h3>${filas.length ? tabla(["Mes", "Empleado", "Liquidación", ["Días", "num"], ...cab], filas) : "<p>No hay liquidaciones utilizables para este año.</p>"}</div>
    ${d.alertas.length ? `<div class="nc-tarjeta"><h3>⚠️ Revisiones necesarias</h3><ul>${d.alertas.map(a => `<li>${esc(a.empleado)} #${esc(a.id)}: ${esc(a.mensaje)}</li>`).join("")}</ul></div>` : ""}`);
}

function pintarBalances(error) {
  const datos = estado.datosBalance;
  const cabecera = `
    <div class="nc-cabecera">
      <div><h2>Balances${datos ? " · " + esc(nombreRango(datos.actual)) : ""}</h2><small>Ingresos, egresos y saldo de cada mes, para verlos juntos y compararlos.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-balance"${datos ? "" : " disabled"}>📊 Exportar a Excel</button>
      </div>
    </div>
    ${controlesBalance()}`;
  if (!datos) {
    pintarVista(cabecera + vacio("⚠️", "No se pudo armar el balance", error));
    return;
  }
  const { actual, comparado, variaciones } = datos;
  const t = actual.totales;
  const comparando = Boolean(comparado);
  const mini = (clase, etiqueta, valor, clave, alReves) => `<div class="nc-mini ${clase}"><span>${etiqueta}</span><b>${pesos(valor)}</b>` +
    (comparando ? `<small class="nc-mini-sub">${esc(nombreRango(comparado))}: ${pesos(comparado.totales[clave])}</small>${etiquetaVariacion(variaciones[clave], alReves)}` : "") + `</div>`;
  const historial = actual.meses.map((m) => ({ mes: m.mes, ingresos: m.ingresos, egresos: m.egresos }));
  const sinMovimiento = !actual.meses_con_movimiento;

  pintarVista(`${cabecera}
    <div class="nc-mini-resumen">
      ${mini("verde", "Ingresos", t.ingresos, "ingresos", false)}
      ${mini("rojo", "Egresos", t.egresos, "egresos", true)}
      ${mini(t.saldo < 0 ? "rojo" : "verde", "Saldo del período", t.saldo, "saldo", false)}
      <div class="nc-mini"><span>Promedio por mes</span><b>${pesos(actual.promedio_saldo)}</b>
        <small class="nc-mini-sub">${actual.meses_con_movimiento} mes(es) con movimiento</small>
        ${actual.mejor_mes ? `<small class="nc-mini-sub">Mejor: ${esc(mesCorto(actual.mejor_mes))} · Peor: ${esc(mesCorto(actual.peor_mes))}</small>` : ""}</div>
    </div>
    ${sinMovimiento ? `<div class="nc-aviso">No hay movimientos en ${esc(nombreRango(actual))}. Elija otro año o rango.</div>` : ""}
    <div class="nc-tarjeta"><h3>📅 Mes a mes</h3>${tablaMesesBalance(actual)}
      <p class="nc-nota">Toque un mes para abrir su libro de caja. El acumulado suma el saldo de los meses anteriores del período.</p></div>
    ${comparando ? `
    <div class="nc-tarjeta"><h3>⚖️ ${esc(nombreRango(actual))} frente a ${esc(nombreRango(comparado))}</h3>${tablaComparativo(actual, comparado)}</div>
    <div class="nc-tarjeta"><h3>🏷️ Por categoría</h3>${tablaCategoriasComparadas(actual, comparado)}</div>
    <div class="nc-tarjeta"><h3>📈 Saldo de cada mes</h3>${barrasSaldoComparado(actual, comparado)}</div>` : `
    <div class="nc-dos-columnas">
      <div class="nc-tarjeta"><h3>📈 Ingresos y egresos</h3>${barrasMeses(historial, "")}</div>
      <div>
        <div class="nc-tarjeta"><h3>💸 Egresos por categoría</h3>${barrasCategorias(actual.por_categoria, "EGRESO")}</div>
        <div class="nc-tarjeta"><h3>💰 Ingresos por categoría</h3>${barrasCategorias(actual.por_categoria, "INGRESO")}</div>
      </div>
    </div>`}`);
}

// ----------------------- Registro de ingresos / egresos -------------------
// Cada tipo con su propia pantalla: lo digitado se edita y se elimina aqui;
// lo automatico (nomina, contratistas, cierres, prestamos) solo se consulta,
// porque se corrige en su origen.

const TEXTOS_REGISTRO = {
  INGRESO: {
    titulo: "Ingresos", singular: "ingreso", icono: "💰", boton: "nc-btn-verde", color: "verde",
    ayuda: "Plata que entra a la oficina. El <strong>recaudo no es ingreso</strong>: es plata de Envía; el ingreso real es la comisión, y se digita aquí.",
  },
  EGRESO: {
    titulo: "Egresos", singular: "egreso", icono: "💸", boton: "nc-btn-primario", color: "rojo",
    ayuda: "Plata que sale de la oficina. La <strong>nómina</strong>, el <strong>pago a contratistas</strong>, los <strong>gastos del cierre</strong>, los <strong>adelantos</strong> y los <strong>préstamos entregados</strong> llegan solos (marcados como automáticos): digite solo lo demás, como arriendo o servicios.",
  },
};

function registroFiltrado(tipo) {
  const f = estado.filtrosRegistro[tipo];
  const buscado = f.texto.trim().toLowerCase();
  return (estado.caja.movimientos || [])
    .filter((m) => m.tipo === tipo)
    .filter((m) => !f.categoria || (m.categoria || "SIN CATEGORÍA") === f.categoria)
    .filter((m) => !f.forma || (m.forma_pago || "") === f.forma)
    .filter((m) => !f.origen || (f.origen === "automatico" ? m.automatico : !m.automatico))
    .filter((m) => !buscado || [m.categoria, m.descripcion, m.forma_pago, m.registrado_por].join(" ").toLowerCase().includes(buscado))
    .sort((a, b) => String(b.fecha).localeCompare(String(a.fecha)) || Number(b.id || 0) - Number(a.id || 0));
}

function pintarRegistro(tipo) {
  const t = TEXTOS_REGISTRO[tipo];
  const f = estado.filtrosRegistro[tipo];
  const todos = (estado.caja.movimientos || []).filter((m) => m.tipo === tipo);
  const lista = registroFiltrado(tipo);
  const suma = (filas) => filas.reduce((total, m) => total + Number(m.valor || 0), 0);
  const total = suma(todos);
  const digitado = suma(todos.filter((m) => !m.automatico));
  const historial = estado.historialCaja || [];
  const anterior = historial.length > 1 ? historial[historial.length - 2] : null;
  const totalAnterior = anterior ? (tipo === "INGRESO" ? anterior.ingresos : anterior.egresos) : 0;
  const variacion = totalAnterior ? Math.round(((total - totalAnterior) / totalAnterior) * 100) : null;
  const categorias = [...new Set(todos.map((m) => m.categoria || "SIN CATEGORÍA"))].sort();
  const formas = [...new Set(todos.map((m) => m.forma_pago).filter(Boolean))].sort();

  const porCategoria = {};
  todos.forEach((m) => {
    const c = m.categoria || "SIN CATEGORÍA";
    porCategoria[c] = (porCategoria[c] || 0) + Number(m.valor || 0);
  });
  const ranking = Object.entries(porCategoria).sort((a, b) => b[1] - a[1]);
  const barras = ranking.length
    ? ranking.map(([nombre, valor]) => `<button type="button" class="nc-barra-fila nc-barra-boton${f.categoria === nombre ? " activa" : ""}" data-accion="filtro-registro-categoria" data-tipo="${tipo}" data-categoria="${esc(nombre)}" title="Filtrar por ${esc(nombre)}">
        <span class="etiqueta">${esc(nombre)}</span>
        <span class="nc-barra-pista"><span class="nc-barra-relleno${tipo === "INGRESO" ? " verde" : ""}" style="width:${Math.max(3, (valor / ranking[0][1]) * 100)}%"></span></span>
        <span class="valor">${pesos(valor)}<small>${total ? Math.round((valor / total) * 100) : 0} %</small></span></button>`).join("")
    : `<p class="nc-nota">Sin ${t.titulo.toLowerCase()} en el mes.</p>`;

  const filas = lista.map((m) => `<tr>
      <td class="nc-sin-corte">${fechaCorta(m.fecha)}</td>
      <td><strong>${esc(m.categoria || "SIN CATEGORÍA")}</strong></td>
      <td>${esc(m.descripcion || "")}</td>
      <td>${esc(m.forma_pago || "—")}</td>
      <td>${m.automatico ? insignia("Automático", "azul") : `${esc(m.registrado_por || "—")}`}</td>
      <td class="num nc-neto ${tipo === "INGRESO" ? "nc-signo-ingreso" : "nc-signo-egreso"}">${pesos(m.valor)}</td>
      <td class="nc-celda-acciones">${m.automatico
        ? `<small title="Viene de la nómina, el pago a contratistas, el cierre o los préstamos: se corrige allá.">Se corrige en su origen</small>`
        : `<button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="editar-movimiento" data-id="${m.id}">✏️ Editar</button>
           <button type="button" class="nc-btn nc-btn-peligro nc-btn-mini" data-accion="eliminar-movimiento" data-id="${m.id}">Eliminar</button>`}</td>
    </tr>`);
  const pie = lista.length
    ? `<tr><td colspan="5"><strong>Total ${lista.length === todos.length ? "del mes" : "filtrado"} (${lista.length})</strong></td>
       <td class="num nc-neto" id="nc-registro-total">${pesos(suma(lista))}</td><td></td></tr>`
    : "";
  const hayFiltro = f.texto || f.categoria || f.forma || f.origen;

  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>${t.icono} ${esc(t.titulo)} · ${esc(nombreMes(mesSeleccionado()))}</h2><small>Registro de ${esc(t.titulo.toLowerCase())} de la oficina: digitados y automáticos.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn ${t.boton}" data-accion="nuevo-movimiento" data-tipo="${tipo}">➕ Nuevo ${esc(t.singular)}</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-caja">📊 Exportar a Excel</button>
      </div>
    </div>
    <div class="nc-mini-resumen">
      <div class="nc-mini ${t.color}"><span>Total del mes</span><b id="nc-registro-mes">${pesos(total)}</b></div>
      <div class="nc-mini"><span>Digitado</span><b>${pesos(digitado)}</b></div>
      <div class="nc-mini"><span>Automático</span><b>${pesos(total - digitado)}</b></div>
      <div class="nc-mini"><span>Frente al mes anterior</span><b>${variacion == null ? "—" : `${variacion > 0 ? "▲" : variacion < 0 ? "▼" : ""} ${Math.abs(variacion)} %`}</b></div>
    </div>
    <div class="nc-aviso${tipo === "INGRESO" ? " nc-aviso-info" : ""}">${t.ayuda}</div>
    <div class="nc-dos-columnas">
      <div>
        <div class="nc-filtros nc-filtros-registro">
          <div><label for="nc-reg-texto">Buscar</label><input id="nc-reg-texto" data-filtro="registro" data-tipo="${tipo}" placeholder="Descripción, categoría o quién registró" value="${esc(f.texto)}"></div>
          <div><label for="nc-reg-categoria">Categoría</label><select id="nc-reg-categoria" data-filtro="registro" data-tipo="${tipo}">
            ${opciones([["", "Todas"], ...categorias.map((c) => [c, c])], f.categoria)}</select></div>
          <div><label for="nc-reg-forma">Forma de pago</label><select id="nc-reg-forma" data-filtro="registro" data-tipo="${tipo}">
            ${opciones([["", "Todas"], ...formas.map((x) => [x, x])], f.forma)}</select></div>
          <div><label for="nc-reg-origen">Origen</label><select id="nc-reg-origen" data-filtro="registro" data-tipo="${tipo}">
            ${opciones([["", "Todos"], ["digitado", "Digitados"], ["automatico", "Automáticos"]], f.origen)}</select></div>
        </div>
        ${hayFiltro ? `<div class="nc-estado-linea"><span><b>${lista.length}</b> de ${todos.length} ${esc(t.titulo.toLowerCase())}</span>
          <span><button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="limpiar-filtro-registro" data-tipo="${tipo}">Quitar filtros</button></span></div>` : ""}
        ${lista.length
          ? tabla(["Fecha", "Categoría", "Descripción", "Forma de pago", "Registró", ["Valor", "num"], "Acciones"], filas, pie)
          : vacio(t.icono, todos.length ? "Ningún movimiento coincide con el filtro" : `Sin ${t.titulo.toLowerCase()} en el mes`,
            todos.length ? "Cambie o quite los filtros." : `Regístrelos con el botón Nuevo ${t.singular}.`,
            todos.length ? "" : `<button type="button" class="nc-btn ${t.boton}" data-accion="nuevo-movimiento" data-tipo="${tipo}">➕ Nuevo ${esc(t.singular)}</button>`)}
      </div>
      <div>
        <div class="nc-tarjeta"><h3>${t.icono} Por categoría</h3>${barras}
          <p class="nc-nota">Pulse una categoría para filtrar la tabla.</p></div>
      </div>
    </div>`);
}

function leerFiltrosRegistro(tipo) {
  estado.filtrosRegistro[tipo] = {
    texto: document.getElementById("nc-reg-texto").value,
    categoria: document.getElementById("nc-reg-categoria").value,
    forma: document.getElementById("nc-reg-forma").value,
    origen: document.getElementById("nc-reg-origen").value,
  };
  const foco = document.activeElement && document.activeElement.id;
  const posicion = document.activeElement && document.activeElement.selectionStart;
  pintarRegistro(tipo);
  const campo = foco && document.getElementById(foco);
  if (campo) {
    campo.focus();
    if (typeof posicion === "number" && campo.setSelectionRange) campo.setSelectionRange(posicion, posicion);
  }
}

function movimientosFiltrados() {
  const { tipo, texto, origen } = estado.filtrosCaja;
  const buscado = texto.trim().toLowerCase();
  return (estado.caja.movimientos || [])
    .filter((m) => !tipo || m.tipo === tipo)
    .filter((m) => !origen || (origen === "automatico" ? m.automatico : !m.automatico))
    .filter((m) => !buscado || [m.categoria, m.descripcion, m.forma_pago].join(" ").toLowerCase().includes(buscado))
    .sort((a, b) => String(b.fecha).localeCompare(String(a.fecha)));
}

function barrasCategorias(porCategoria, tipo) {
  const filas = Object.entries(porCategoria || {})
    .map(([nombre, totales]) => [nombre, Number(totales[tipo] || 0)])
    .filter(([, valor]) => valor > 0)
    .sort((a, b) => b[1] - a[1]);
  if (!filas.length) return `<p class="nc-nota">Sin ${tipo === "INGRESO" ? "ingresos" : "egresos"} en el mes.</p>`;
  const maximo = filas[0][1];
  return filas.map(([nombre, valor]) => `<div class="nc-barra-fila"><span class="etiqueta" title="${esc(nombre)}">${esc(nombre)}</span>` +
    `<span class="nc-barra-pista"><span class="nc-barra-relleno${tipo === "INGRESO" ? " verde" : ""}" style="width:${Math.max(3, (valor / maximo) * 100)}%"></span></span>` +
    `<span class="valor">${pesos(valor)}</span></div>`).join("");
}

function barrasMeses(lista, resaltado) {
  const historial = lista || estado.historialCaja;
  const maximo = Math.max(1, ...historial.map((h) => Math.max(h.ingresos, h.egresos)));
  const actual = resaltado === undefined ? mesSeleccionado() : resaltado;
  return `<div class="nc-meses">${historial.map((h) => {
    const saldo = h.ingresos - h.egresos;
    const [anio, mes] = h.mes.split("-");
    return `<div class="nc-mes${h.mes === actual ? " actual" : ""}"><span>${MESES_CORTOS[parseInt(mes, 10) - 1]} ${anio.slice(2)}</span>` +
      `<span class="barras"><span class="nc-barra-pista" title="Ingresos ${pesos(h.ingresos)}"><span class="nc-barra-relleno verde" style="width:${(h.ingresos / maximo) * 100}%"></span></span>` +
      `<span class="nc-barra-pista" title="Egresos ${pesos(h.egresos)}"><span class="nc-barra-relleno" style="width:${(h.egresos / maximo) * 100}%"></span></span></span>` +
      `<span class="saldo ${saldo < 0 ? "negativo" : "positivo"}">${pesos(saldo)}</span></div>`;
  }).join("")}</div>
  <div class="nc-leyenda"><span><i style="background:var(--nc-verde)"></i>Ingresos</span><span><i style="background:var(--nc-rojo)"></i>Egresos</span><span>Derecha: saldo del mes</span></div>`;
}

function pintarContabilidad() {
  const caja = estado.caja;
  const movimientos = caja.movimientos || [];
  const filtros = estado.filtrosCaja;
  const lista = movimientosFiltrados();
  const automaticos = movimientos.filter((m) => m.automatico).reduce((total, m) => total + Number(m.valor || 0), 0);
  const cuenta = (tipo) => movimientos.filter((m) => !tipo || m.tipo === tipo).length;

  const filas = lista.map((m) => {
    const ingreso = m.tipo === "INGRESO";
    return `<tr>
      <td class="nc-sin-corte">${fechaCorta(m.fecha)}</td>
      <td><strong>${esc(m.categoria || "SIN CATEGORÍA")}</strong>${m.forma_pago ? `<small>${esc(m.forma_pago)}</small>` : ""}</td>
      <td>${esc(m.descripcion || "")}</td>
      <td class="num nc-neto ${ingreso ? "nc-signo-ingreso" : "nc-signo-egreso"}" title="${ingreso ? "Ingreso" : "Egreso"}">${ingreso ? "▲ " : "▼ - "}${pesos(m.valor)}</td>
      <td class="nc-celda-acciones">${m.automatico
        ? `<span title="Viene de la nómina, el pago a contratistas, el cierre o los préstamos: se corrige allá.">${insignia("Automático", "azul")}</span>`
        : `<button type="button" class="nc-btn nc-btn-contorno nc-btn-mini" data-accion="editar-movimiento" data-id="${m.id}" title="Editar movimiento">✏️</button>
           <button type="button" class="nc-btn nc-btn-peligro nc-btn-mini" data-accion="eliminar-movimiento" data-id="${m.id}" title="Eliminar movimiento">Eliminar</button>`}</td>
    </tr>`;
  });

  const categoriasDigitadas = [...new Set(movimientos.filter((m) => !m.automatico).map((m) => m.categoria).filter(Boolean))];
  estado.categoriasCaja = categoriasDigitadas;

  pintarVista(`
    <div class="nc-cabecera">
      <div><h2>Libro de caja · ${esc(nombreMes(mesSeleccionado()))}</h2><small>Plata que entra y sale de la oficina.</small></div>
      <div class="nc-acciones">
        <button type="button" class="nc-btn nc-btn-verde" data-accion="nuevo-movimiento" data-tipo="INGRESO">💰 Nuevo ingreso</button>
        <button type="button" class="nc-btn nc-btn-primario" data-accion="nuevo-movimiento" data-tipo="EGRESO">💸 Nuevo egreso</button>
        <button type="button" class="nc-btn nc-btn-contorno" data-accion="informe-caja">📊 Exportar a Excel</button>
      </div>
    </div>
    <div class="nc-mini-resumen">
      <div class="nc-mini verde"><span>Ingresos</span><b>${pesos(caja.ingresos)}</b></div>
      <div class="nc-mini rojo"><span>Egresos</span><b>${pesos(caja.egresos)}</b></div>
      <div class="nc-mini ${Number(caja.saldo) < 0 ? "rojo" : "verde"}"><span>Saldo del mes</span><b>${pesos(caja.saldo)}</b></div>
      <div class="nc-mini"><span>Egresos automáticos</span><b>${pesos(automaticos)}</b></div>
    </div>
    <div class="nc-aviso">La <strong>nómina</strong> liquidada, el <strong>pago a contratistas</strong> (diario y semanal), los
      <strong>gastos del cierre</strong> de los repartidores (por concepto), los <strong>adelantos</strong> tomados del recaudo y los
      <strong>préstamos entregados</strong> entran solos como egresos automáticos: no los digite.
      El <strong>recaudo no es ingreso</strong> de la oficina: es plata de Envía; el ingreso real es la comisión, y se digita.</div>
    <div class="nc-dos-columnas">
      <div>
        <div class="nc-subpestanas">
          ${[["", "Todos"], ["INGRESO", "Ingresos"], ["EGRESO", "Egresos"]].map(([valor, etiqueta]) =>
            `<button type="button" class="nc-subpestana${filtros.tipo === valor ? " activa" : ""}" data-accion="filtro-caja-tipo" data-tipo="${valor}">${etiqueta} (${cuenta(valor)})</button>`).join("")}
        </div>
        <div class="nc-filtros nc-filtros-dos">
          <div><label for="nc-caja-texto">Buscar</label><input id="nc-caja-texto" data-filtro="caja" placeholder="Categoría, descripción o forma de pago" value="${esc(filtros.texto)}"></div>
          <div><label for="nc-caja-origen">Origen</label><select id="nc-caja-origen" data-filtro="caja">
            ${opciones([["", "Todos"], ["digitado", "Digitados"], ["automatico", "Automáticos"]], filtros.origen)}</select></div>
        </div>
        ${lista.length
          ? tabla(["Fecha", "Categoría", "Descripción", ["Valor", "num"], "Origen"], filas)
          : vacio("📒", movimientos.length ? "Ningún movimiento coincide con el filtro" : "Sin movimientos en el mes", "Registre ingresos y egresos con los botones de arriba.")}
      </div>
      <div>
        <div class="nc-tarjeta"><h3>💸 Egresos por categoría</h3>${barrasCategorias(caja.por_categoria, "EGRESO")}</div>
        <div class="nc-tarjeta"><h3>💰 Ingresos por categoría</h3>${barrasCategorias(caja.por_categoria, "INGRESO")}</div>
        <div class="nc-tarjeta"><h3>📈 Últimos 6 meses</h3>${barrasMeses()}
          <p class="nc-nota">Compara ingresos y egresos del libro de caja, con el mes elegido en negrilla.</p></div>
      </div>
    </div>`);
}

function leerFiltrosCaja() {
  estado.filtrosCaja.texto = document.getElementById("nc-caja-texto").value;
  estado.filtrosCaja.origen = document.getElementById("nc-caja-origen").value;
  const foco = document.activeElement && document.activeElement.id;
  const posicion = document.activeElement && document.activeElement.selectionStart;
  pintarContabilidad();
  const campo = foco && document.getElementById(foco);
  if (campo) {
    campo.focus();
    if (typeof posicion === "number" && campo.setSelectionRange) campo.setSelectionRange(posicion, posicion);
  }
}

function modalMovimiento(tipo, id) {
  const mes = mesSeleccionado();
  const previo = id == null ? null : (estado.caja.movimientos || []).find((m) => String(m.id) === String(id) && !m.automatico);
  if (previo) tipo = previo.tipo;
  const fecha = previo ? previo.fecha : hoy().startsWith(mes) ? hoy() : `${mes}-01`;
  const digitadas = (estado.caja.movimientos || []).filter((m) => !m.automatico && m.tipo === tipo).map((m) => m.categoria).filter(Boolean);
  const sugeridas = [...new Set([...digitadas, ...CATEGORIAS_SUGERIDAS[tipo]])].sort();
  const nombre = tipo === "INGRESO" ? "ingreso" : "egreso";
  abrirModal({
    titulo: previo ? `Editar ${nombre} #${previo.id}` : `Nuevo ${nombre}`,
    cuerpo: `
      <p class="nc-modal-ayuda">${tipo === "INGRESO"
        ? "Plata que entra a la oficina, por ejemplo la comisión de Envía."
        : "Plata que sale de la oficina. La nómina, el pago a contratistas y los gastos del cierre no se digitan: llegan solos."}</p>
      <div class="nc-form">
        <div class="nc-campo"><label for="m-mov-fecha">Fecha</label><input id="m-mov-fecha" type="date" class="nc-control" value="${fecha}"></div>
        <div class="nc-campo"><label for="m-mov-valor">Valor</label><input id="m-mov-valor" class="nc-control" inputmode="numeric" placeholder="0" data-moneda value="${previo ? miles(previo.valor) : ""}"></div>
        <div class="nc-campo"><label for="m-mov-categoria">Categoría</label><input id="m-mov-categoria" class="nc-control" list="m-mov-categorias" value="${esc(previo ? previo.categoria || "" : "")}" placeholder="${tipo === "INGRESO" ? "Ej: COMISION ENVIA" : "Ej: ARRIENDO"}">
          <datalist id="m-mov-categorias">${sugeridas.map((c) => `<option value="${esc(c)}">`).join("")}</datalist></div>
        <div class="nc-campo"><label for="m-mov-forma">Forma de pago</label><select id="m-mov-forma" class="nc-control">
          ${opciones([["EFECTIVO", "Efectivo"], ["TRANSFERENCIA", "Transferencia"], ["NEQUI", "Nequi"], ["OTRO", "Otra"]], previo ? previo.forma_pago || "EFECTIVO" : "EFECTIVO")}</select></div>
        <div class="nc-campo nc-campo-ancho"><label for="m-mov-descripcion">Descripción</label><input id="m-mov-descripcion" class="nc-control" placeholder="Detalle del movimiento" value="${esc(previo ? previo.descripcion || "" : "")}"></div>
      </div>`,
    pie: `<button type="button" class="nc-btn ${tipo === "INGRESO" ? "nc-btn-verde" : "nc-btn-primario"}" data-accion="guardar-movimiento" data-tipo="${tipo}"${previo ? ` data-id="${previo.id}"` : ""}>${previo ? "Guardar cambios" : `Registrar ${nombre}`}</button>`,
  });
}

async function guardarMovimiento(tipo, id) {
  const resultado = await api(id ? "/api/movimientos/editar" : "/api/movimientos/crear", {
    ...(id ? { id } : {}),
    tipo,
    fecha: valorModal("m-mov-fecha"),
    categoria: valorModal("m-mov-categoria"),
    descripcion: valorModal("m-mov-descripcion"),
    valor: String(numero(valorModal("m-mov-valor"))),
    forma_pago: valorModal("m-mov-forma"),
  });
  if (!resultado.ok) return;
  cerrarModal();
  await refrescar();
}

function preguntarEliminarMovimiento(id) {
  const m = (estado.caja.movimientos || []).find((x) => String(x.id) === String(id) && !x.automatico);
  if (!m) return;
  confirmar(
    "Eliminar movimiento",
    `¿Eliminar el ${m.tipo === "INGRESO" ? "ingreso" : "egreso"} de <strong>${pesos(m.valor)}</strong>
     (${esc(m.categoria || "sin categoría")}, ${fechaCorta(m.fecha)})? Queda registrado en la auditoría.`,
    "Sí, eliminar",
    "confirmar-eliminar-movimiento",
    m.id,
  );
}

async function eliminarMovimiento(id) {
  const resultado = await api("/api/movimientos/eliminar", { id });
  cerrarModal();
  if (resultado.ok) await refrescar();
}

// ------------------------------ Eventos -----------------------------------

const ACCIONES = {
  "cerrar-modal": () => cerrarModal(),
  "editar-empleado": (b) => modalEmpleado(b.dataset.usuario),
  "nuevo-empleado": (b) => modalEmpleado("", b.dataset.contrato),
  "crear-empleado": () => crearEmpleado(),
  "importar-fichas": () => modalImportarFichas(),
  "confirmar-leer-fichas": () => leerFichas(),
  "confirmar-aplicar-fichas": () => aplicarFichas(),
  "estado-empleado": (b) => preguntarEstadoEmpleado(b.dataset.usuario, b.dataset.activo === "1"),
  "confirmar-desactivar-empleado": (b) => cambiarEstadoEmpleado(b.dataset.id, false),
  "guardar-empleado": (b) => guardarEmpleado(b.dataset.usuario),
  certificado: (b) => imprimirCertificado(b.dataset.usuario),
  liquidar: (b) => liquidarFila(Number(b.dataset.fila)),
  "liquidar-todos": () => preguntarLiquidarTodos(),
  "confirmar-liquidar-todos": () => liquidarTodos(),
  colilla: (b) => imprimirColillas(Number(b.dataset.fila)),
  colillas: () => imprimirColillas(null),
  "informe-nomina": (b) => api("/api/nomina/informe", { mes: mesSeleccionado(), formato: b.dataset.formato }),
  "nuevo-prestamo": () => modalNuevoPrestamo(),
  "guardar-prestamo": () => guardarPrestamo(),
  abonar: (b) => modalAbono(b.dataset.id),
  "guardar-abono": (b) => guardarAbono(b.dataset.id),
  "ver-abonos": (b) => verAbonos(b.dataset.id),
  "anular-prestamo": (b) => preguntarAnularPrestamo(b.dataset.id),
  "confirmar-anular-prestamo": (b) => anularPrestamo(b.dataset.id),
  "informe-prestamos": () => api("/api/prestamos/informe", { mes: mesSeleccionado() }),
  "liquidar-pago": (b) => liquidarPago(Number(b.dataset.fila)),
  "liquidar-pago-todos": () => preguntarLiquidarPagoTodos(),
  "confirmar-liquidar-pago-todos": () => liquidarPagoTodos(),
  "informe-pago": () => api(MODOS_PAGO[estado.pago.modo].informe, { fecha: estado.pagoFecha[estado.pago.modo] }),
  "pago-anterior": () => moverPago(-1),
  "pago-siguiente": () => moverPago(1),
  "pago-hoy": () => {
    estado.pagoFecha.diaria = hoy();
    cambiarPestana("contratistas", "diaria", true);
  },
  "nueva-liquidacion": () => modalNuevaLiquidacion(),
  "nueva-novedad": () => modalNovedad(),
  "editar-novedad": (b) => modalNovedad(b.dataset.id),
  "guardar-novedad": (b) => guardarNovedad(b.dataset.id),
  "eliminar-novedad": (b) => preguntarEliminarNovedad(b.dataset.id),
  "confirmar-eliminar-novedad": (b) => eliminarNovedad(b.dataset.id),
  "filtro-novedades": (b) => {
    estado.filtroNovedades = b.dataset.tipo;
    pintarNovedades();
  },
  "liquidacion-lote": () => modalLiquidacionLote(),
  "calcular-lote": () => calcularLote(),
  "guardar-lote": () => guardarLote(),
  "calcular-liquidacion": () => calcularLiquidacion(),
  "guardar-liquidacion": () => guardarLiquidacion(),
  "reversar-liquidacion": (b) => preguntarReversarLiquidaciones([b.dataset.id]),
  "reversar-seleccionadas": () => preguntarReversarLiquidaciones(liquidacionesMarcadas()),
  "confirmar-reversar-liquidaciones": (b) => reversarLiquidaciones(b.dataset.id.split(",")),
  "imprimir-liquidacion": (b) => imprimirLiquidaciones(b.dataset.id),
  "imprimir-liquidaciones": () => imprimirLiquidaciones(),
  "informe-laborales": () => api("/api/liquidaciones/laboral/informe", {}),
  "nuevo-movimiento": (b) => modalMovimiento(b.dataset.tipo),
  "guardar-movimiento": (b) => guardarMovimiento(b.dataset.tipo, b.dataset.id),
  "editar-movimiento": (b) => modalMovimiento(null, b.dataset.id),
  "filtro-registro-categoria": (b) => {
    const f = estado.filtrosRegistro[b.dataset.tipo];
    f.categoria = f.categoria === b.dataset.categoria ? "" : b.dataset.categoria;
    pintarRegistro(b.dataset.tipo);
  },
  "limpiar-filtro-registro": (b) => {
    estado.filtrosRegistro[b.dataset.tipo] = { texto: "", categoria: "", forma: "", origen: "" };
    pintarRegistro(b.dataset.tipo);
  },
  "eliminar-movimiento": (b) => preguntarEliminarMovimiento(b.dataset.id),
  "confirmar-eliminar-movimiento": (b) => eliminarMovimiento(b.dataset.id),
  "informe-caja": () => api("/api/movimientos/informe", { mes: mesSeleccionado() }),
  "informe-balance": () => api("/api/movimientos/balance/informe", peticionBalance()),
  "ver-mes-caja": (b) => {
    campoMes.value = b.dataset.mes;
    pintarResumenCargando();
    actualizarResumen();
    cambiarPestana("contabilidad", "caja");
  },
  "filtro-caja-tipo": (b) => {
    estado.filtrosCaja.tipo = b.dataset.tipo;
    pintarContabilidad();
  },
};

/** Evita el doble envio: el boton queda inactivo mientras la orden corre. */
async function ejecutarAccion(boton) {
  const accion = ACCIONES[boton.dataset.accion];
  if (!accion || boton.disabled) return;
  const esperar = boton.dataset.accion.startsWith("guardar") || boton.dataset.accion.startsWith("confirmar") ||
    boton.dataset.accion.startsWith("liquidar") || boton.dataset.accion.startsWith("informe") ||
    boton.dataset.accion === "calcular-liquidacion" || boton.dataset.accion === "calcular-lote";
  if (esperar) boton.disabled = true;
  try {
    await accion(boton);
  } finally {
    if (esperar && boton.isConnected) boton.disabled = false;
  }
}

function alClic(evento) {
  const pestana = evento.target.closest("[data-pestana]");
  if (pestana) {
    cambiarPestana(pestana.dataset.pestana, pestana.dataset.vista);
    return;
  }
  const boton = evento.target.closest("[data-accion]");
  if (!boton) return;
  if (boton.dataset.accion === "cerrar-fondo") {
    if (evento.target === boton) cerrarModal();
    return;
  }
  ejecutarAccion(boton);
}

document.getElementById("nc-pestanas").addEventListener("click", alClic);
contenido.addEventListener("click", alClic);
zonaModal.addEventListener("click", alClic);

contenido.addEventListener("input", (evento) => {
  const campo = evento.target;
  if (campo.dataset.fila !== undefined && campo.dataset.campo) {
    refrescarFilaNomina(Number(campo.dataset.fila));
    refrescarTotalesNomina();
  } else if (campo.dataset.pago !== undefined && campo.dataset.campo) refrescarFilaPago(Number(campo.dataset.pago));
  else if (campo.dataset.filtro === "personal" && campo.tagName === "INPUT") leerFiltrosPersonal(campo.dataset.contrato);
  else if (campo.dataset.filtro === "caja" && campo.tagName === "INPUT") leerFiltrosCaja();
  else if (campo.dataset.filtro === "registro" && campo.tagName === "INPUT") leerFiltrosRegistro(campo.dataset.tipo);
});

contenido.addEventListener("change", (evento) => {
  const campo = evento.target;
  if (campo.id === "nc-pago-fecha" && campo.value) {
    estado.pagoFecha[estado.pago.modo] = campo.value;
    cambiarPestana("contratistas", estado.pago.modo, true);
    return;
  }
  if (campo.dataset.filtro === "balance") {
    leerFiltrosBalance();
    return;
  }
  if (campo.id === "nc-liq-todas" || campo.classList.contains("nc-liq-check")) {
    alMarcarLiquidacion(campo);
    return;
  }
  if (campo.tagName !== "SELECT") return;
  if (campo.dataset.filtro === "personal") leerFiltrosPersonal(campo.dataset.contrato);
  else if (campo.dataset.filtro === "prestamos") leerFiltrosPrestamos();
  else if (campo.dataset.filtro === "caja") leerFiltrosCaja();
  else if (campo.dataset.filtro === "registro") leerFiltrosRegistro(campo.dataset.tipo);
  else if (campo.dataset.filtro === "historial-pagos") {
    estado.filtroHistorialPagos = campo.value;
    pintarHistorialPagos();
  } else if (campo.dataset.filtro === "laborales") {
    estado.filtroLaborales = campo.value;
    pintarLaborales();
  }
});

// Enter en una fila de nomina o de la semana liquida esa fila.
contenido.addEventListener("keydown", (evento) => {
  if (evento.key !== "Enter") return;
  const campo = evento.target;
  if (campo.dataset.fila !== undefined && campo.dataset.campo) liquidarFila(Number(campo.dataset.fila));
  else if (campo.dataset.pago !== undefined && campo.dataset.campo) liquidarPago(Number(campo.dataset.pago));
});

const CAMBIOS_MODAL = {
  "contrato-modal": alternarCamposContrato,
  "simular-prestamo": simularPrestamo,
  "empleado-liquidacion": cargarEmpleadoLiquidacion,
  "clase-liquidacion": alternarClaseLiquidacion,
  novedad: resumirNovedad,
};

zonaModal.addEventListener("input", (evento) => {
  const manejador = CAMBIOS_MODAL[evento.target.dataset.cambio];
  if (manejador && evento.target.tagName === "INPUT") manejador();
  if (evento.target.closest(".nc-liquidacion") && !evento.target.dataset.cambio) limpiarCalculoLiquidacion();
});

zonaModal.addEventListener("change", (evento) => {
  const manejador = CAMBIOS_MODAL[evento.target.dataset.cambio];
  if (manejador && evento.target.tagName === "SELECT") manejador();
});

zonaModal.addEventListener("change", alCambiarLote);

document.addEventListener("keydown", (evento) => {
  if (evento.key === "Escape" && zonaModal.innerHTML) cerrarModal();
});

// Los campos de dinero se leen con puntos de miles: al salir se reescriben.
document.addEventListener("focusout", (evento) => {
  const campo = evento.target;
  if (campo.matches && campo.matches("input[data-moneda]") && campo.value.trim() !== "") {
    campo.value = miles(campo.value);
  }
});

campoMes.addEventListener("change", () => {
  if (!campoMes.value) campoMes.value = mesDeHoy();
  pintarResumenCargando();
  refrescar();
});

/** "#contratistas/diaria" -> ["contratistas", "diaria"]; tambien las de antes ("#nomina"). */
function leerDireccion(hash) {
  const texto = String(hash || "").replace(/^#/, "");
  if (!texto) return null;
  if (HASH_ANTERIOR[texto]) return HASH_ANTERIOR[texto];
  const [pestana, vista] = texto.split("/");
  return PESTANAS.some((p) => p.id === pestana) ? [pestana, vista || ""] : null;
}

window.addEventListener("hashchange", () => {
  const destino = leerDireccion(location.hash);
  if (destino && (destino[0] !== estado.pestana || (destino[1] && destino[1] !== estado.vista))) {
    cambiarPestana(destino[0], destino[1], true);
  }
});

// -------------------------------- Inicio ----------------------------------

(async function iniciar() {
  campoMes.value = mesDeHoy();
  const [pestana, vista] = leerDireccion(location.hash) || RUTA_A_PESTANA[location.pathname] || ["empleados", "nomina"];
  estado.pestana = pestana;
  pintarPestanas();
  pintarResumenCargando();
  contenido.innerHTML = cargando("Verificando la sesión...");
  if (!(await verificarSesion())) {
    mostrarSesionRequerida();
    return;
  }
  cambiarPestana(pestana, vista, true);
  actualizarResumen();
})();
