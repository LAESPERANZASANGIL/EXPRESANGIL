// Mi ruta: las guias en reparto del operador en el mapa, en orden de visita
// saliendo de donde esta parado, y la confirmacion de la entrega en la calle.
//
// El orden lo calcula el servidor (rutas.py) y tambien ubica las direcciones.
// Aqui solo se pinta, se pide la ubicacion del celular y se mandan las
// acciones. Todo texto que viene de las guias se pone con textContent.

const ESTADO_ENTREGADA = "E";
const MAX_PARADAS_GOOGLE = 10; // Google Maps admite destino + 9 puntos intermedios.
const ETIQUETAS_PRECISION = {
  manual: "Puesta a mano",
  entrega: "Ubicada al entregar",
  google: "Ubicada",
  cruce: "Cerca del cruce",
  aproximada: "Aproximada",
  sin_ubicar: "Sin ubicar",
};
const NOMBRES_ESTADO = { E: "Entregada", RO: "Reclama en oficina", N: "Novedad", D: "Devolucion" };

const estado = {
  operador: "",
  fecha: "",
  gps: null, // {lat, lon, exactitud}
  ruta: null,
  fijando: null, // guia que se esta ubicando en el mapa
  ubicando: false,
};

let mapa = null;
let capaRuta = null;

function hoy() {
  const ahora = new Date();
  const mes = String(ahora.getMonth() + 1).padStart(2, "0");
  const dia = String(ahora.getDate()).padStart(2, "0");
  return `${ahora.getFullYear()}-${mes}-${dia}`;
}

function pesos(valor) {
  return "$ " + Number(valor || 0).toLocaleString("es-CO");
}

async function enviar(ruta, datos, { silencio = false } = {}) {
  try {
    const respuesta = await fetch(ruta, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(datos || {}),
      credentials: "same-origin",
    });
    const resultado = await respuesta.json();
    if (!silencio && resultado.output) {
      mostrarLog(resultado.output, !resultado.ok || resultado.completo === false ? "error" : "info");
    }
    return resultado;
  } catch (error) {
    mostrarLog("No se pudo conectar con el panel: " + error, "error");
    return { ok: false };
  }
}

/** La ubicacion del celular. Nunca falla: sin permiso o sin senal da null. */
function pedirUbicacion({ fresca = false } = {}) {
  return new Promise((resolver) => {
    if (!navigator.geolocation) {
      resolver(null);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (posicion) =>
        resolver({
          lat: posicion.coords.latitude,
          lon: posicion.coords.longitude,
          exactitud: posicion.coords.accuracy,
        }),
      () => resolver(null),
      { enableHighAccuracy: true, timeout: fresca ? 8000 : 12000, maximumAge: fresca ? 15000 : 60000 }
    );
  });
}

function iniciarMapa() {
  if (mapa || typeof L === "undefined") return;
  mapa = L.map("rt-mapa", { zoomControl: true }).setView([6.5553, -73.1338], 15);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(mapa);
  capaRuta = L.layerGroup().addTo(mapa);
  mapa.on("click", (evento) => {
    if (estado.fijando) fijarUbicacion(estado.fijando, evento.latlng.lat, evento.latlng.lng);
  });
}

function icono(texto, clase) {
  // El texto es un numero de orden o un simbolo fijo, nunca dato de una guia.
  return L.divIcon({
    className: "rt-marca " + clase,
    html: `<span>${texto}</span>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });
}

function contenidoPopup(paradas) {
  const caja = document.createElement("div");
  paradas.forEach((p) => {
    const linea = document.createElement("p");
    linea.className = "rt-popup";
    const fuerte = document.createElement("strong");
    fuerte.textContent = p.guia;
    linea.appendChild(fuerte);
    linea.appendChild(document.createTextNode(` · ${p.destinatario} · ${p.direccion}`));
    caja.appendChild(linea);
  });
  return caja;
}

function pintarMapa() {
  if (!mapa) return;
  capaRuta.clearLayers();
  const ruta = estado.ruta;
  const puntos = [];
  const origen = [ruta.origen.lat, ruta.origen.lon];
  L.marker(origen, { icon: icono("●", ruta.origen.es_gps ? "rt-marca-yo" : "rt-marca-oficina") })
    .bindPopup(ruta.origen.es_gps ? "Tu ubicacion" : "Punto de partida (oficina)")
    .addTo(capaRuta);
  puntos.push(origen);

  const porOrden = new Map();
  ruta.paradas.forEach((p) => {
    if (p.orden == null) return;
    if (!porOrden.has(p.orden)) porOrden.set(p.orden, []);
    porOrden.get(p.orden).push(p);
  });
  const trazo = [origen];
  [...porOrden.keys()].sort((a, b) => a - b).forEach((orden) => {
    const grupo = porOrden.get(orden);
    const punto = [grupo[0].lat, grupo[0].lon];
    const clase = grupo[0].precision === "aproximada" ? "rt-marca-aprox" : "rt-marca-pendiente";
    L.marker(punto, { icon: icono(String(orden), clase) })
      .bindPopup(contenidoPopup(grupo))
      .on("click", () => resaltarParada(grupo[0].guia))
      .addTo(capaRuta);
    trazo.push(punto);
    puntos.push(punto);
  });
  if (trazo.length > 1) {
    L.polyline(trazo, { color: "#a31515", weight: 4, opacity: 0.7, dashArray: "8 8" }).addTo(capaRuta);
  }

  ruta.hechas.forEach((p) => {
    if (p.lat == null || p.lon == null) return;
    const entregada = p.estado === ESTADO_ENTREGADA;
    L.marker([p.lat, p.lon], { icon: icono(entregada ? "✔" : "!", entregada ? "rt-marca-hecha" : "rt-marca-novedad") })
      .bindPopup(contenidoPopup([p]))
      .addTo(capaRuta);
    puntos.push([p.lat, p.lon]);
  });

  if (puntos.length > 1) {
    mapa.fitBounds(L.latLngBounds(puntos).pad(0.15), { maxZoom: 17 });
  } else {
    mapa.setView(origen, 15);
  }
}

function resaltarParada(guia) {
  const tarjeta = document.querySelector(`.rt-parada[data-guia="${CSS.escape(guia)}"]`);
  if (!tarjeta) return;
  tarjeta.scrollIntoView({ behavior: "smooth", block: "center" });
  tarjeta.classList.add("rt-resaltada");
  setTimeout(() => tarjeta.classList.remove("rt-resaltada"), 1500);
}

function enlaceGoogle(destino, intermedios) {
  const parametros = new URLSearchParams({ api: "1", travelmode: "driving" });
  const origen = estado.ruta && estado.ruta.origen;
  if (origen && origen.es_gps) parametros.set("origin", `${origen.lat},${origen.lon}`);
  parametros.set("destination", `${destino.lat},${destino.lon}`);
  if (intermedios && intermedios.length) {
    parametros.set("waypoints", intermedios.map((p) => `${p.lat},${p.lon}`).join("|"));
  }
  return "https://www.google.com/maps/dir/?" + parametros.toString();
}

function pintarLista() {
  const ruta = estado.ruta;
  const lista = document.getElementById("rt-lista");
  const plantilla = document.getElementById("rt-plantilla-parada");
  lista.replaceChildren();
  ruta.paradas.forEach((p) => {
    const nodo = plantilla.content.firstElementChild.cloneNode(true);
    nodo.dataset.guia = p.guia;
    nodo.querySelector(".rt-orden").textContent = p.orden == null ? "?" : String(p.orden);
    nodo.querySelector(".rt-guia").textContent = p.guia;
    nodo.querySelector(".rt-valor").textContent = p.valor > 0 ? pesos(p.valor) : "Sin cobro";
    const chip = nodo.querySelector(".rt-chip");
    chip.textContent = ETIQUETAS_PRECISION[p.precision] || p.precision;
    chip.classList.add("rt-chip-" + p.precision);
    nodo.querySelector(".rt-destinatario").textContent = p.destinatario || "(sin destinatario)";
    nodo.querySelector(".rt-direccion").textContent =
      [p.direccion || "(sin direccion)", p.municipio].filter(Boolean).join(" · ");
    if (["RO", "N", "D"].includes(p.estado)) {
      const previa = document.createElement("p");
      previa.className = "rt-estado-previo";
      previa.textContent = `Ya tiene novedad ${p.estado}${p.causal ? " " + p.causal : ""}: puedes entregarla si la recibieron en el segundo intento.`;
      nodo.insertBefore(previa, nodo.querySelector(".rt-acciones"));
    }
    const ir = nodo.querySelector('[data-accion="ir"]');
    if (p.lat != null && p.lon != null) {
      ir.href = enlaceGoogle(p, []);
    } else {
      ir.classList.add("oculto");
    }
    if (estado.ruta.cerrado) {
      nodo.querySelector('[data-accion="entregar"]').disabled = true;
    }
    lista.appendChild(nodo);
  });
  document.getElementById("rt-vacia").classList.toggle("oculto", ruta.paradas.length > 0);

  const hechas = document.getElementById("rt-hechas");
  hechas.replaceChildren();
  ruta.hechas.forEach((p) => {
    const item = document.createElement("li");
    item.className = "rt-parada rt-hecha " + (p.estado === ESTADO_ENTREGADA ? "rt-hecha-e" : "rt-hecha-novedad");
    item.dataset.guia = p.guia;
    const cabeza = document.createElement("div");
    cabeza.className = "rt-parada-cabeza";
    const guia = document.createElement("span");
    guia.className = "rt-guia";
    guia.textContent = p.guia;
    const est = document.createElement("span");
    est.className = "rt-chip";
    est.textContent = (NOMBRES_ESTADO[p.estado] || p.estado) + (p.causal ? " " + p.causal : "");
    cabeza.append(guia, est);
    const dir = document.createElement("p");
    dir.className = "rt-direccion";
    dir.textContent = [p.destinatario, p.direccion].filter(Boolean).join(" · ");
    item.append(cabeza, dir);
    if (p.estado === ESTADO_ENTREGADA && !estado.ruta.cerrado) {
      const deshacer = document.createElement("button");
      deshacer.type = "button";
      deshacer.className = "boton boton-volver";
      deshacer.dataset.accion = "deshacer";
      deshacer.textContent = "Deshacer entrega";
      item.appendChild(deshacer);
    }
    hechas.appendChild(item);
  });
  document.getElementById("rt-hechas-vacia").classList.toggle("oculto", ruta.hechas.length > 0);
}

function pintarResumen() {
  const ruta = estado.ruta;
  document.getElementById("rt-pendientes").textContent = String(ruta.en_reparto);
  document.getElementById("rt-paradas").textContent = String(ruta.numero_paradas);
  document.getElementById("rt-km").textContent = String(ruta.distancia_km).replace(".", ",");
  document.getElementById("rt-recaudar").textContent = pesos(ruta.por_recaudar);
  const origenTexto = document.getElementById("rt-origen-texto");
  if (ruta.origen.es_gps) {
    origenTexto.textContent = "La ruta sale de tu ubicacion actual.";
  } else {
    origenTexto.textContent =
      "No se pudo leer tu ubicacion (revisa que el navegador tenga permiso de ubicacion): la ruta sale de la oficina.";
  }
  if (ruta.sin_ubicar) {
    origenTexto.textContent += ` ${ruta.sin_ubicar} guia(s) sin ubicar en el mapa: estan al final de la lista.`;
  }
  document.getElementById("rt-aviso-cierre").classList.toggle("oculto", !ruta.cerrado);

  const google = document.getElementById("rt-google");
  const unicas = [];
  const vistas = new Set();
  ruta.paradas.forEach((p) => {
    if (p.orden == null || vistas.has(p.orden)) return;
    vistas.add(p.orden);
    unicas.push(p);
  });
  const tramo = unicas.slice(0, MAX_PARADAS_GOOGLE);
  if (tramo.length) {
    google.href = enlaceGoogle(tramo[tramo.length - 1], tramo.slice(0, -1));
    google.textContent = `🧭 Abrir las proximas ${tramo.length} parada(s) en Google Maps`;
    google.classList.remove("oculto");
  } else {
    google.classList.add("oculto");
  }
}

async function cargarRuta() {
  const datos = { fecha: estado.fecha };
  if (estado.gps) {
    datos.lat = estado.gps.lat;
    datos.lon = estado.gps.lon;
  }
  const ruta = await enviar("/api/operador/ruta", datos, { silencio: true });
  if (!ruta.ok) {
    mostrarLog(ruta.output || "No se pudo cargar la ruta.", "error");
    return;
  }
  estado.ruta = ruta;
  pintarResumen();
  pintarLista();
  pintarMapa();
  if (ruta.por_ubicar > 0 && !estado.ubicando) ubicarPendientes();
}

/** Ubica en el mapa las direcciones nuevas, por tandas, y repinta tras cada una. */
async function ubicarPendientes() {
  estado.ubicando = true;
  const progreso = document.getElementById("rt-progreso");
  progreso.classList.remove("oculto");
  try {
    for (let vuelta = 0; vuelta < 40; vuelta++) {
      progreso.textContent = `Ubicando direcciones en el mapa... faltan ${estado.ruta.por_ubicar}.`;
      const tanda = await enviar("/api/operador/ruta/ubicar", {}, { silencio: true });
      if (!tanda.ok) break;
      await cargarRutaSinUbicar();
      // Sin internet en el servidor o el mapa no responde: no insistir.
      if (tanda.intentadas === 0 || tanda.errores === tanda.intentadas) {
        if (tanda.errores) mostrarLog("El mapa no respondio; algunas direcciones quedaron sin ubicar.", "error");
        break;
      }
      if (estado.ruta.por_ubicar === 0) break;
    }
  } finally {
    estado.ubicando = false;
    progreso.classList.add("oculto");
  }
}

async function cargarRutaSinUbicar() {
  const anterior = estado.ubicando;
  estado.ubicando = true;
  try {
    await cargarRuta();
  } finally {
    estado.ubicando = anterior;
  }
}

async function recalcular() {
  document.getElementById("rt-origen-texto").textContent = "Buscando tu ubicacion...";
  estado.gps = await pedirUbicacion();
  await cargarRuta();
}

function empezarFijar(guia) {
  const parada = estado.ruta.paradas.find((p) => p.guia === guia);
  if (!parada) return;
  estado.fijando = guia;
  const barra = document.getElementById("rt-fijando");
  document.getElementById("rt-fijando-texto").textContent =
    `Toca en el mapa donde queda ${parada.direccion || "la guia " + guia}.`;
  barra.classList.remove("oculto");
  document.getElementById("rt-mapa").classList.add("rt-mapa-fijando");
  document.getElementById("rt-mapa").scrollIntoView({ behavior: "smooth", block: "center" });
}

function terminarFijar() {
  estado.fijando = null;
  document.getElementById("rt-fijando").classList.add("oculto");
  document.getElementById("rt-mapa").classList.remove("rt-mapa-fijando");
}

async function fijarUbicacion(guia, lat, lon) {
  const resultado = await enviar("/api/operador/ruta/fijar", { guia, lat, lon, fecha: estado.fecha });
  if (resultado.ok) {
    terminarFijar();
    await cargarRuta();
  }
}

async function entregar(guia, boton) {
  boton.disabled = true;
  try {
    const gps = await pedirUbicacion({ fresca: true });
    const datos = { guia, fecha: estado.fecha };
    if (gps) {
      datos.lat = gps.lat;
      datos.lon = gps.lon;
      datos.exactitud_gps = gps.exactitud;
      estado.gps = gps;
    }
    const resultado = await enviar("/api/operador/ruta/entregar", datos);
    if (resultado.ok) await cargarRuta();
  } finally {
    boton.disabled = false;
  }
}

async function registrarNovedad(guia, formulario) {
  const novedad = formulario.elements.estado.value;
  const causal = formulario.elements.causal.value.trim();
  const observacion = formulario.elements.observacion.value.trim().replace(/\s+/g, " ");
  if (causal && !/^\d{2}$/.test(causal)) {
    mostrarLog("La causal son 2 digitos, por ejemplo 10.", "error");
    return;
  }
  if (novedad === "D" && !causal) {
    mostrarLog("La devolucion (D) necesita la causal de 2 digitos.", "error");
    return;
  }
  const boton = formulario.querySelector('button[type="submit"]');
  boton.disabled = true;
  try {
    const resultado = await enviar("/api/operador/ruta/novedad", {
      guia,
      estado: novedad,
      causal,
      observacion,
      fecha: estado.fecha,
    });
    if (resultado.ok) await cargarRuta();
  } finally {
    boton.disabled = false;
  }
}

function escucharLista() {
  document.getElementById("rt-lista").addEventListener("click", (evento) => {
    const boton = evento.target.closest("[data-accion]");
    if (!boton) return;
    const tarjeta = boton.closest(".rt-parada");
    const guia = tarjeta && tarjeta.dataset.guia;
    if (!guia) return;
    const accion = boton.dataset.accion;
    if (accion === "entregar") entregar(guia, boton);
    else if (accion === "novedad") tarjeta.querySelector(".rt-novedad").classList.toggle("oculto");
    else if (accion === "ubicar") empezarFijar(guia);
  });
  document.getElementById("rt-lista").addEventListener("submit", (evento) => {
    evento.preventDefault();
    const tarjeta = evento.target.closest(".rt-parada");
    if (tarjeta) registrarNovedad(tarjeta.dataset.guia, evento.target);
  });
  document.getElementById("rt-hechas").addEventListener("click", async (evento) => {
    const boton = evento.target.closest('[data-accion="deshacer"]');
    if (!boton) return;
    const guia = boton.closest(".rt-parada").dataset.guia;
    boton.disabled = true;
    const resultado = await enviar("/api/operador/ruta/deshacer", { guia, fecha: estado.fecha });
    if (resultado.ok) await cargarRuta();
    else boton.disabled = false;
  });
}

async function iniciar() {
  let sesion = null;
  try {
    const respuesta = await fetch("/api/operador/sesion", { credentials: "same-origin" });
    sesion = respuesta.ok ? await respuesta.json() : null;
  } catch (error) {
    sesion = null;
  }
  if (!sesion || !sesion.ok) {
    document.getElementById("rt-sin-sesion").classList.remove("oculto");
    return;
  }
  estado.operador = sesion.nombre;
  document.getElementById("rt-operador").textContent = sesion.nombre;
  document.getElementById("rt-pantalla").classList.remove("oculto");

  const fechaPedida = new URLSearchParams(location.search).get("fecha");
  estado.fecha = /^\d{4}-\d{2}-\d{2}$/.test(fechaPedida || "") ? fechaPedida : hoy();
  const campoFecha = document.getElementById("rt-fecha");
  campoFecha.value = estado.fecha;
  campoFecha.addEventListener("change", () => {
    if (!campoFecha.value) return;
    estado.fecha = campoFecha.value;
    cargarRuta();
  });

  iniciarMapa();
  escucharLista();
  document.getElementById("rt-recalcular").addEventListener("click", recalcular);
  document.getElementById("rt-fijar-cancelar").addEventListener("click", terminarFijar);
  document.getElementById("rt-fijar-aqui").addEventListener("click", async () => {
    if (!estado.fijando) return;
    const gps = await pedirUbicacion({ fresca: true });
    if (!gps) {
      mostrarLog("No se pudo leer tu ubicacion. Toca el punto en el mapa.", "error");
      return;
    }
    fijarUbicacion(estado.fijando, gps.lat, gps.lon);
  });

  await recalcular();
}

iniciar();
