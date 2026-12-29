const pantallaLogin = document.getElementById("pantalla-login");
const pantallaOperador = document.getElementById("pantalla-operador");
const nombreOperador = document.getElementById("nombre-operador");
const fechaTrabajo = document.getElementById("fecha-trabajo");
const resumenCierre = document.getElementById("resumen-cierre");
const tablaResumenBody = document.getElementById("tabla-resumen-body");

function hoy() {
  const ahora = new Date();
  const mes = String(ahora.getMonth() + 1).padStart(2, "0");
  const dia = String(ahora.getDate()).padStart(2, "0");
  return `${ahora.getFullYear()}-${mes}-${dia}`;
}

fechaTrabajo.value = hoy();

// La fecha de trabajo se mantiene al dia aunque la pestana quede abierta de
// un dia para otro: si el operador no la cambio a mano, se refresca sola.
// Sin esto, un cierre hecho al dia siguiente quedaba guardado con la fecha
// vieja y el cierre general del dia no lo sumaba.
let fechaTrabajoManual = false;
fechaTrabajo.addEventListener("input", () => {
  fechaTrabajoManual = true;
});
fechaTrabajo.addEventListener("change", () => cargarTablero());

function refrescarFechaTrabajo() {
  if (!fechaTrabajoManual && fechaTrabajo.value !== hoy()) {
    fechaTrabajo.value = hoy();
    cargarTablero();
  }
}

window.addEventListener("focus", refrescarFechaTrabajo);
setInterval(refrescarFechaTrabajo, 60_000);

async function llamar(ruta, datos) {
  mostrarLog("Procesando...");
  try {
    const respuesta = await fetch(ruta, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(datos || {}),
      credentials: "same-origin",
    });
    const resultado = await respuesta.json();
    // Un error, o un resultado a medias, se queda en pantalla hasta cerrarlo.
    const tipo = !resultado.ok || resultado.completo === false ? "error" : "info";
    mostrarLog(resultado.output || (resultado.ok ? "Listo." : "Ocurrio un error."), tipo);
    return resultado;
  } catch (error) {
    mostrarLog("No se pudo conectar con el panel: " + error);
    return { ok: false };
  }
}

function limpiarCamposCierre() {
  document.getElementById("cierre-bancos").value = "";
  document.getElementById("cierre-nequi").value = "";
  document.getElementById("cierre-envia").value = "";
  limpiarGastos();
  document.getElementById("cierre-adelanto").value = "";
  document.getElementById("btn-cierre").disabled = true;
}

function mostrarPantallaOperador(nombre) {
  nombreOperador.textContent = nombre;
  pantallaLogin.classList.add("oculto");
  pantallaOperador.classList.remove("oculto");
  limpiarCamposCierre();
  cargarTablero();
}

function mostrarPantallaLogin() {
  pantallaOperador.classList.add("oculto");
  pantallaLogin.classList.remove("oculto");
  resumenCierre.classList.add("oculto");
}

async function verificarSesion() {
  try {
    const respuesta = await fetch("/api/operador/sesion", { credentials: "same-origin" });
    const resultado = await respuesta.json();
    if (respuesta.ok && resultado.ok) {
      mostrarPantallaOperador(resultado.nombre);
      return;
    }
  } catch (error) {
    // sin sesion activa, se muestra el login
  }
  mostrarPantallaLogin();
}

document.getElementById("btn-login").addEventListener("click", async () => {
  const usuario = document.getElementById("login-usuario").value.trim();
  const password = document.getElementById("login-password").value;
  if (!usuario || !password) {
    mostrarLog("Escribe usuario y contrasena.");
    return;
  }
  const resultado = await llamar("/api/operador/login", { usuario, password });
  if (resultado.ok) {
    document.getElementById("login-password").value = "";
    mostrarPantallaOperador(resultado.nombre);
  }
});

document.getElementById("btn-logout").addEventListener("click", async () => {
  await llamar("/api/operador/logout");
  limpiarCamposCierre();
  mostrarPantallaLogin();
});

const salidasGuias = document.getElementById("salidas-guias");
const salidasContador = document.getElementById("salidas-contador");
const salidasResaltado = document.getElementById("salidas-resaltado");
const salidasInvalidas = document.getElementById("salidas-invalidas");
const salidasDuplicadas = document.getElementById("salidas-duplicadas");
const campoGuias = salidasGuias.closest(".campo-guias");
const btnSalidas = document.getElementById("btn-salidas");

// Mismo criterio que `parse_guias_salida` en el servidor: cada cosa escrita
// (separada por espacio, linea, coma o punto y coma) debe ser una guia de 12
// digitos. No se completa con ceros ni se ignora lo que sobra: un numero
// incompleto podria ser otra guia. Si cambia alla, hay que cambiarlo aqui.
const PATRON_ESCRITO = /[^\s,;]+/g;
const DIGITOS_GUIA = 12;

function guiaDeSalida(escrito) {
  const guia = escrito.replace(/-/g, "");
  return /^[0-9]{12}$/.test(guia) ? guia : null;
}

// Para comparar contra lo que devuelve el servidor (`normalize_guide`).
function normalizarGuia(texto) {
  return texto.padStart(12, "0");
}

function escapar(texto) {
  return texto.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function escaparValor(valor) {
  return escapar(String(valor ?? ""));
}

/** Separa lo escrito en guias validas, repetidas y lo que no tiene 12 digitos. */
function revisarSalidas(texto) {
  const validas = [];
  const repetidas = new Set();
  const invalidas = [];
  for (const escrito of texto.match(PATRON_ESCRITO) || []) {
    const guia = guiaDeSalida(escrito);
    if (guia === null) {
      invalidas.push(escrito);
      continue;
    }
    if (validas.includes(guia)) repetidas.add(guia);
    validas.push(guia);
  }
  return { validas, repetidas, invalidas };
}

/** Que le pasa a un numero que no es guia: "01414598866 (tiene 11, falta 1)". */
function describirInvalida(escrito) {
  const digitos = escrito.replace(/-/g, "");
  if (!/^[0-9]+$/.test(digitos)) return `${escrito} (solo se admiten numeros)`;
  const diferencia = DIGITOS_GUIA - digitos.length;
  const cuantos = Math.abs(diferencia);
  const verbo = diferencia > 0 ? "falta" : "sobra";
  return `${escrito} (tiene ${digitos.length}, ${verbo}${cuantos === 1 ? "" : "n"} ${cuantos})`;
}

/** Pinta la capa espejo marcando lo repetido y lo que no tiene 12 digitos. */
function pintarResaltado(texto, repetidas) {
  let html = "";
  let ultimo = 0;
  for (const coincidencia of texto.matchAll(PATRON_ESCRITO)) {
    const guia = guiaDeSalida(coincidencia[0]);
    html += escapar(texto.slice(ultimo, coincidencia.index));
    html += guia === null || repetidas.has(guia)
      ? `<mark>${escapar(coincidencia[0])}</mark>`
      : escapar(coincidencia[0]);
    ultimo = coincidencia.index + coincidencia[0].length;
  }
  // El espacio final evita que la ultima linea vacia se colapse y desalinee.
  salidasResaltado.innerHTML = html + escapar(texto.slice(ultimo)) + " ";
}

function actualizarContadorSalidas() {
  const texto = salidasGuias.value;
  const { validas, repetidas, invalidas } = revisarSalidas(texto);

  salidasContador.textContent = String(validas.length);
  pintarResaltado(texto, repetidas);

  // Con un numero mal escrito o repetido no se deja registrar: el conteo no
  // cuadraria con lo que el repartidor lleva encima.
  const hayInvalidas = invalidas.length > 0;
  const hayDuplicadas = repetidas.size > 0;
  campoGuias.classList.toggle("tiene-duplicadas", hayInvalidas || hayDuplicadas);
  salidasInvalidas.classList.toggle("oculto", !hayInvalidas);
  salidasDuplicadas.classList.toggle("oculto", !hayDuplicadas);
  btnSalidas.disabled = hayInvalidas || hayDuplicadas;
  if (hayInvalidas) {
    const lista = invalidas.map(describirInvalida).join(", ");
    salidasInvalidas.textContent =
      `Cada guia debe tener ${DIGITOS_GUIA} digitos. Corrige para poder registrar la salida: ${lista}.`;
  }
  if (hayDuplicadas) {
    const lista = [...repetidas].join(", ");
    salidasDuplicadas.textContent =
      repetidas.size === 1
        ? `La guia ${lista} esta repetida. Quitala para poder registrar la salida.`
        : `Hay ${repetidas.size} guias repetidas: ${lista}. Quitalas para poder registrar la salida.`;
  }
}

salidasGuias.addEventListener("input", actualizarContadorSalidas);
// La capa espejo no se desplaza sola: hay que seguirla al hacer scroll.
salidasGuias.addEventListener("scroll", () => {
  salidasResaltado.scrollTop = salidasGuias.scrollTop;
  salidasResaltado.scrollLeft = salidasGuias.scrollLeft;
});

btnSalidas.addEventListener("click", async () => {
  const guias = salidasGuias.value;
  const resultado = await llamar("/api/operador/salidas", { guias });
  if (resultado.ok) {
    salidasGuias.value = "";
  }
  actualizarContadorSalidas();
  cargarTablero();
});

actualizarContadorSalidas();

document.getElementById("btn-novedades").addEventListener("click", async () => {
  const ro = document.getElementById("novedad-ro").value;
  const n = document.getElementById("novedad-n").value;
  const d = document.getElementById("novedad-d").value;
  const fecha = fechaTrabajo.value.trim();
  const resultado = await llamar("/api/operador/novedades", { ro, n, d, fecha });
  if (resultado.ok) {
    document.getElementById("novedad-ro").value = "";
    document.getElementById("novedad-n").value = "";
    if (!resultado.errores_d || resultado.errores_d.length === 0) {
      document.getElementById("novedad-d").value = "";
    }
  }
  cargarTablero();
});

// Novedades sobre guias que no son del repartidor: la guia queda a su nombre,
// con ese estado y la fecha de gestion. Hay un cuadro por novedad, como en las
// del dia, y aqui se arma la linea "guia NOVEDAD [causal] [observacion]" que
// espera el servidor (parse_novedades_libres).
const CUADROS_NOVEDAD_LIBRE = { RO: "novedad-libre-ro", N: "novedad-libre-n", D: "novedad-libre-d" };

function leerCuadroNovedadLibre(novedad, texto) {
  const entradas = [];
  const agregar = (guia, resto) =>
    entradas.push({
      guia,
      escrito: `${guia} ${resto}`.trim(),
      linea: `${guia} ${novedad} ${resto}`.trim(),
    });
  for (const linea of texto.split("\n").map((l) => l.trim()).filter(Boolean)) {
    const partes = linea.split(/[\s,;-]+/).filter(Boolean);
    // Varias guias pegadas en la misma linea, como en las novedades del dia.
    if (novedad !== "D" && partes.every((parte) => /^\d{6,}$/.test(parte))) {
      partes.forEach((guia) => agregar(guia, ""));
      continue;
    }
    const [, guia, separado] = linea.match(/^(\d+)[\s,;-]*(.*)$/) || [null, linea, ""];
    // Quien siga escribiendo la novedad ("064108123 RO") no la deja como
    // observacion; y si no es la de este cuadro, no se adivina cual vale.
    const codigo = separado.match(/^(RO|N|D)(?=[\s,;-]|$)[\s,;-]*/i);
    if (codigo && codigo[1].toUpperCase() !== novedad) return { entradas, equivocada: linea };
    const resto = codigo ? separado.slice(codigo[0].length) : separado;
    // Dos devoluciones en una linea: la segunda se perderia como observacion.
    if (novedad === "D" && /^\d{2}[\s,;-]+\d{6,}[\s,;-]+\d{2}$/.test(resto)) {
      return { entradas, equivocada: linea };
    }
    agregar(guia, resto);
  }
  return { entradas, equivocada: "" };
}

document.getElementById("btn-novedad-libre").addEventListener("click", async () => {
  const cuadros = [];
  for (const [novedad, id] of Object.entries(CUADROS_NOVEDAD_LIBRE)) {
    const campo = document.getElementById(id);
    const { entradas, equivocada } = leerCuadroNovedadLibre(novedad, campo.value);
    if (equivocada) {
      mostrarLog(
        `No se registro nada: revisa "${equivocada}" en el cuadro ${novedad}. ` +
          "Va una guia por linea, en el cuadro de su novedad.",
        "error"
      );
      return;
    }
    cuadros.push({ campo, entradas });
  }
  const texto = cuadros.flatMap(({ entradas }) => entradas.map((e) => e.linea)).join("\n");
  if (!texto) {
    mostrarLog("Escribe al menos una guia.", "error");
    return;
  }
  const fecha = fechaTrabajo.value.trim();
  const resultado = await llamar("/api/operador/novedades-libres", { texto, fecha });
  if (!resultado.ok) return;
  // Lo que no esta en el sistema o ya se entrego queda en su cuadro, para corregirlo.
  const pendientes = new Set(resultado.no_encontradas || []);
  for (const { campo, entradas } of cuadros) {
    campo.value = entradas
      .filter((e) => pendientes.has(normalizarGuia(e.guia)))
      .map((e) => e.escrito)
      .join("\n");
  }
  cargarTablero();
});

// Historial de novedades de una guia: la primera fila es quien la gestiono de ultimo.
document.getElementById("btn-consulta-novedad-guia").addEventListener("click", async () => {
  const guia = document.getElementById("consulta-novedad-guia").value.trim();
  const caja = document.getElementById("historial-novedad-guia");
  const resultado = await llamar("/api/operador/novedades-libres/consultar", { guia });
  caja.innerHTML = "";
  if (!resultado.ok || !(resultado.historial || []).length) return;
  const filas = resultado.historial
    .map(
      (fila) =>
        `<tr><td>${escaparValor(fila.fecha_trabajo)}</td><td>${escaparValor(fila.operador)}</td>` +
        `<td>${escaparValor(fila.novedad)}${fila.causal ? " " + escaparValor(fila.causal) : ""}</td>` +
        `<td>${escaparValor(fila.observacion)}</td><td>${escaparValor(fila.operador_asignado)}</td></tr>`
    )
    .join("");
  caja.innerHTML =
    `<p><strong>Ultimo que la gestiono:</strong> ${escaparValor(resultado.ultimo_operador)}</p>` +
    "<table><thead><tr><th>Fecha</th><th>Gestiono</th><th>Novedad</th><th>Observacion</th>" +
    "<th>Operador asignado</th></tr></thead><tbody>" + filas + "</tbody></table>";
});

document.getElementById("btn-informe-salidas").addEventListener("click", async () => {
  const fecha = fechaTrabajo.value.trim();
  const resultado = await llamar("/api/operador/informe-salidas", { fecha });
  if (resultado.ok && resultado.archivo) {
    window.open(`/api/operador/descargar?archivo=${encodeURIComponent(resultado.archivo)}`, "_blank");
  }
});

const DENOMINACIONES = [100000, 50000, 20000, 10000, 5000, 2000, 1000, 500, 200, 100, 50];
const tablaDenominacionesBody = document.getElementById("tabla-denominaciones-body");
const subtotalContado = document.getElementById("subtotal-contado");

function construirTablaDenominaciones() {
  tablaDenominacionesBody.innerHTML = "";
  for (const denominacion of DENOMINACIONES) {
    const fila = document.createElement("tr");

    const tdDenominacion = document.createElement("td");
    tdDenominacion.textContent = formatoMoneda(denominacion);

    const tdCantidad = document.createElement("td");
    const input = document.createElement("input");
    input.type = "number";
    input.min = "0";
    input.placeholder = "0";
    input.dataset.denominacion = String(denominacion);
    input.addEventListener("input", actualizarSubtotalContado);
    tdCantidad.appendChild(input);

    const tdSubtotal = document.createElement("td");
    tdSubtotal.dataset.subtotalDe = String(denominacion);
    tdSubtotal.textContent = formatoMoneda(0);

    fila.appendChild(tdDenominacion);
    fila.appendChild(tdCantidad);
    fila.appendChild(tdSubtotal);
    tablaDenominacionesBody.appendChild(fila);
  }
}

function obtenerDenominaciones() {
  const denominaciones = {};
  for (const input of tablaDenominacionesBody.querySelectorAll("input")) {
    const cantidad = Number(input.value) || 0;
    if (cantidad > 0) denominaciones[input.dataset.denominacion] = cantidad;
  }
  return denominaciones;
}

function actualizarSubtotalContado() {
  let total = 0;
  for (const input of tablaDenominacionesBody.querySelectorAll("input")) {
    const cantidad = Number(input.value) || 0;
    const denominacion = Number(input.dataset.denominacion);
    const subtotal = cantidad * denominacion;
    total += subtotal;
    const celdaSubtotal = tablaDenominacionesBody.querySelector(`[data-subtotal-de="${denominacion}"]`);
    celdaSubtotal.textContent = formatoMoneda(subtotal);
  }
  subtotalContado.textContent = formatoMoneda(total);
}

construirTablaDenominaciones();

const FILAS_RESUMEN = [
  ["gestionadas", "Guias gestionadas (salidas del dia)"],
  ["ro", "Reclama oficina (RO)"],
  ["n", "Novedades operativas (N)"],
  ["d", "Devoluciones (D)"],
  ["e", "Entregadas y recaudadas (E)"],
  ["recaudado", "Dinero recaudado"],
  ["bancos", "Dinero en bancos"],
  ["nequi", "Dinero en Nequi"],
  ["envia", "Dinero en link Envia"],
  ["gastos", "Gastos"],
  ["adelanto_salario", "Adelanto de salario"],
  ["efectivo", "Efectivo a entregar"],
  ["efectivo_contado", "Efectivo contado en caja"],
  ["diferencia", "Diferencia"],
  ["nota", "Anotacion"],
];

const CAMPOS_MONEDA = new Set([
  "recaudado", "bancos", "nequi", "envia", "gastos", "adelanto_salario",
  "efectivo", "efectivo_contado", "diferencia",
]);

function formatoMoneda(valor) {
  return "$ " + Number(valor || 0).toLocaleString("es-CO");
}

const tituloResumenCierre = document.getElementById("titulo-resumen-cierre");
const btnCierre = document.getElementById("btn-cierre");

function mostrarResumen(resumen, simulado, denominaciones) {
  tituloResumenCierre.textContent = simulado ? "Resumen del dia (simulacion, aun no se ha guardado)" : "Resumen del dia";
  tablaResumenBody.innerHTML = "";
  for (const [clave, etiqueta] of FILAS_RESUMEN) {
    if (clave === "nota" && !resumen[clave]) continue;

    const fila = document.createElement("tr");
    if (clave === "efectivo" || clave === "nota") {
      fila.classList.add("fila-efectivo");
    }

    const celdaEtiqueta = document.createElement("td");
    celdaEtiqueta.textContent = etiqueta;

    const celdaValor = document.createElement("td");
    const valor = resumen[clave];
    celdaValor.textContent = CAMPOS_MONEDA.has(clave) ? formatoMoneda(valor) : valor;

    fila.appendChild(celdaEtiqueta);
    fila.appendChild(celdaValor);
    tablaResumenBody.appendChild(fila);

    if (clave === "efectivo_contado" && denominaciones) {
      agregarDesgloseDenominaciones(denominaciones);
    }
  }
  resumenCierre.classList.remove("oculto");
}

function agregarDesgloseDenominaciones(denominaciones) {
  const entradas = DENOMINACIONES
    .map((denominacion) => [denominacion, Number(denominaciones[denominacion]) || 0])
    .filter(([, cantidad]) => cantidad > 0);
  if (!entradas.length) return;

  for (const [denominacion, cantidad] of entradas) {
    const fila = document.createElement("tr");
    fila.classList.add("fila-denominacion");

    const celdaEtiqueta = document.createElement("td");
    celdaEtiqueta.textContent = `  ${formatoMoneda(denominacion)} x ${cantidad}`;

    const celdaValor = document.createElement("td");
    celdaValor.textContent = formatoMoneda(denominacion * cantidad);

    fila.appendChild(celdaEtiqueta);
    fila.appendChild(celdaValor);
    tablaResumenBody.appendChild(fila);
  }
}

// ----------------------------- Gastos del cierre -----------------------------
// Antes el gasto era un solo numero sin explicacion, asi que en contabilidad
// no habia forma de saber en que se fue la plata. Los conceptos deben
// coincidir con CONCEPTOS_GASTO en operadores.py: el servidor rechaza
// cualquier otro.

const CONCEPTOS_GASTO = [
  "COMBUSTIBLE VAN",
  "COMBUSTIBLE TURBO",
  "CAMBIO DE ACEITE",
  "MANTENIMIENTO MOTO",
  "OTROS MANTENIMIENTOS",
  "RESTAURANTE",
  "OTROS GASTOS DE OFICINA",
  "PAGO A TERCEROS",
];
const MAX_GASTOS = 5;

const cuerpoGastos = document.getElementById("tabla-gastos-body");
const totalGastos = document.getElementById("cierre-gastos-total");
const avisoGastos = document.getElementById("cierre-gastos-aviso");
const botonAgregarGasto = document.getElementById("agregar-gasto");
botonAgregarGasto.addEventListener("click", agregarFilaGasto);

/** Una fila de gasto. Se agregan a pedido: casi nunca son cinco. */
function agregarFilaGasto() {
  if (cuerpoGastos.querySelectorAll("tr").length >= MAX_GASTOS) return;
  const tr = document.createElement("tr");

  const tdConcepto = document.createElement("td");
  const select = document.createElement("select");
  select.className = "gasto-concepto";
  const vacia = document.createElement("option");
  vacia.value = "";
  vacia.textContent = "-- elige el concepto --";
  select.appendChild(vacia);
  for (const concepto of CONCEPTOS_GASTO) {
    const opcion = document.createElement("option");
    opcion.value = concepto;
    opcion.textContent = concepto;
    select.appendChild(opcion);
  }
  tdConcepto.appendChild(select);

  const tdValor = document.createElement("td");
  const valor = document.createElement("input");
  valor.type = "text";
  valor.className = "gasto-valor";
  valor.placeholder = "0";
  tdValor.appendChild(valor);

  const tdQuitar = document.createElement("td");
  const quitar = document.createElement("button");
  quitar.type = "button";
  quitar.className = "quitar-gasto";
  quitar.textContent = "Quitar";
  quitar.title = "Quitar esta linea de gasto";
  quitar.addEventListener("click", () => {
    tr.remove();
    actualizarTotalGastos();
  });
  tdQuitar.appendChild(quitar);

  select.addEventListener("change", actualizarTotalGastos);
  valor.addEventListener("input", actualizarTotalGastos);

  tr.appendChild(tdConcepto);
  tr.appendChild(tdValor);
  tr.appendChild(tdQuitar);
  cuerpoGastos.appendChild(tr);
  actualizarTotalGastos();
}

/** Las lineas con concepto y valor, tal como las espera el servidor. */
function obtenerGastos() {
  const lineas = [];
  for (const fila of cuerpoGastos.querySelectorAll("tr")) {
    const concepto = fila.querySelector(".gasto-concepto").value;
    const valor = sumarValores(fila.querySelector(".gasto-valor").value);
    if (concepto && valor > 0) lineas.push({ concepto, valor });
  }
  return lineas;
}

function actualizarTotalGastos() {
  const filas = [...cuerpoGastos.querySelectorAll("tr")];
  const lineas = obtenerGastos();
  const total = lineas.reduce((suma, linea) => suma + linea.valor, 0);
  totalGastos.textContent = "$ " + total.toLocaleString("es-CO");

  // Una sola linea no se puede quitar: es el espacio en blanco del dia sin
  // gastos, y dejarlo vacio es valido.
  for (const fila of filas) {
    fila.querySelector(".quitar-gasto").classList.toggle("oculto", filas.length <= 1);
  }
  botonAgregarGasto.disabled = filas.length >= MAX_GASTOS;
  botonAgregarGasto.textContent =
    filas.length >= MAX_GASTOS ? "Maximo " + MAX_GASTOS + " gastos" : "+ Agregar gasto";

  // Un concepto sin valor, o un valor sin concepto, no se manda: mejor
  // avisarlo que dejar que el gasto se pierda en silencio.
  const incompletas = filas.filter((fila) => {
    const concepto = fila.querySelector(".gasto-concepto").value;
    const valor = sumarValores(fila.querySelector(".gasto-valor").value);
    return (concepto && valor <= 0) || (!concepto && valor > 0);
  }).length;
  avisoGastos.classList.toggle("oculto", incompletas === 0);
  if (incompletas) {
    avisoGastos.textContent =
      "Hay " + incompletas + " linea(s) de gasto incompleta(s): falta el concepto o el valor.";
  }
}

/** Vuelve al estado inicial: una sola linea vacia. */
function limpiarGastos() {
  cuerpoGastos.innerHTML = "";
  agregarFilaGasto();
}

function sumarValores(texto) {
  const numeros = String(texto || "").match(/-?\d+(\.\d+)?/g) || [];
  return numeros.reduce((total, numero) => total + Number(numero), 0);
}

function datosCierre() {
  const fecha = fechaTrabajo.value.trim();
  const bancos = sumarValores(document.getElementById("cierre-bancos").value);
  const nequi = sumarValores(document.getElementById("cierre-nequi").value);
  const envia = sumarValores(document.getElementById("cierre-envia").value);
  const gastos_detalle = obtenerGastos();
  const gastos = gastos_detalle.reduce((suma, linea) => suma + linea.valor, 0);
  const adelanto_salario = sumarValores(document.getElementById("cierre-adelanto").value);
  const denominaciones = obtenerDenominaciones();
  return { fecha, bancos, nequi, envia, gastos, gastos_detalle, adelanto_salario, denominaciones };
}

document.getElementById("btn-simular-cierre").addEventListener("click", async () => {
  const datos = datosCierre();
  const resultado = await llamar("/api/operador/cierre", { ...datos, simular: true });
  if (resultado.ok && resultado.resumen) {
    mostrarResumen(resultado.resumen, true, datos.denominaciones);
    btnCierre.disabled = false;
  }
});

btnCierre.addEventListener("click", async () => {
  if (!confirm("¿Confirmas que quieres generar el cierre del dia? Esta accion no se puede deshacer.")) return;
  const datos = datosCierre();
  const resultado = await llamar("/api/operador/cierre", { ...datos, simular: false });
  if (resultado.ok && resultado.resumen) {
    mostrarResumen(resultado.resumen, false, datos.denominaciones);
    construirTablaDenominaciones();
    limpiarCamposCierre();
    btnCierre.disabled = true;
    cargarTablero();
    if (resultado.archivo_entregas) {
      window.open(`/api/operador/descargar?archivo=${encodeURIComponent(resultado.archivo_entregas)}`, "_blank");
    }
  }
});

// --- Tablero del dia ("Mi dia") ---
// Solo lee /api/operador/tablero. Antes del cierre las entregadas van en cero
// (la guia pasa de R a E al generar el cierre, decision del usuario), asi que
// el mensaje muestra lo que lleva por recaudar; despues del cierre, lo recaudado.
const tableroDia = document.getElementById("tablero-dia");

function pintarTablero(datos) {
  document.getElementById("tablero-reparto").textContent = datos.en_reparto;
  document.getElementById("tablero-entregadas").textContent = datos.entregadas;
  document.getElementById("tablero-novedades").textContent = datos.novedades;
  document.getElementById("tablero-desglose").textContent =
    `RO ${datos.ro} · N ${datos.n} · D ${datos.d}`;

  const mensaje = document.getElementById("tablero-mensaje");
  const titulo = document.getElementById("tablero-mensaje-titulo");
  const valor = document.getElementById("tablero-mensaje-valor");
  const detalle = document.getElementById("tablero-mensaje-detalle");
  const nota = document.getElementById("tablero-nota");
  mensaje.classList.toggle("cerrado", datos.cerrado);
  if (datos.cerrado) {
    titulo.textContent = "Hoy recaudaste";
    valor.textContent = formatoMoneda(datos.recaudado);
    detalle.textContent =
      `en ${datos.con_cobro_entregadas} guia(s) con cobro de ${datos.entregadas} entregada(s).`;
    nota.textContent = "Cierre del dia generado.";
  } else {
    titulo.textContent = "Llevas por recaudar";
    valor.textContent = formatoMoneda(datos.por_recaudar);
    detalle.textContent =
      `en ${datos.con_cobro_en_reparto} guia(s) con cobro de las ${datos.en_reparto} que tienes en reparto.`;
    nota.textContent = "Las entregadas y lo recaudado se cuentan al generar el cierre del dia.";
  }

  const tabla = document.getElementById("tablero-cierre");
  const cuerpo = document.getElementById("tablero-cierre-body");
  cuerpo.innerHTML = "";
  if (datos.cerrado && datos.cierre) {
    const filas = [
      ["Efectivo contado", datos.cierre.efectivo_contado],
      ["Bancos", datos.cierre.bancos],
      ["Nequi", datos.cierre.nequi],
      ["Link Envia", datos.cierre.envia],
      ["Gastos", datos.cierre.gastos],
      ["Adelanto de salario", datos.cierre.adelanto_salario],
    ];
    for (const [etiqueta, monto] of filas) {
      const fila = document.createElement("tr");
      const celdaEtiqueta = document.createElement("td");
      const celdaValor = document.createElement("td");
      celdaEtiqueta.textContent = etiqueta;
      celdaValor.textContent = formatoMoneda(monto);
      fila.append(celdaEtiqueta, celdaValor);
      cuerpo.append(fila);
    }
    tabla.classList.remove("oculto");
  } else {
    tabla.classList.add("oculto");
  }
}

async function cargarTablero() {
  if (pantallaOperador.classList.contains("oculto")) return;
  const fecha = (fechaTrabajo.value || hoy()).trim();
  try {
    const respuesta = await fetch(`/api/operador/tablero?fecha=${encodeURIComponent(fecha)}`, {
      credentials: "same-origin",
    });
    const datos = await respuesta.json();
    if (respuesta.ok && datos.ok) {
      pintarTablero(datos);
      tableroDia.classList.remove("oculto");
    }
  } catch (error) {
    // Sin conexion el tablero se queda con lo ultimo que mostro; no estorba
    // las salidas, novedades ni el cierre.
  }
}

// Se refresca solo cada dos minutos, por si la oficina cambia algo.
setInterval(cargarTablero, 120_000);

verificarSesion();

limpiarGastos();

// "Ver mi ruta" abre el mapa con la misma fecha de trabajo de esta pantalla.
document.getElementById("btn-mi-ruta").addEventListener("click", (evento) => {
  evento.currentTarget.href = "/ruta?fecha=" + encodeURIComponent(fechaTrabajo.value || hoy());
});
