const contador = document.getElementById("contador");
const campoMes = document.getElementById("mes");
const tablaResumen = document.getElementById("tabla-resumen");
const tablaGuias = document.getElementById("tabla-guias");
const buscarGuia = document.getElementById("buscar-guia");

let guiasMes = [];

function formatoPesos(valor) {
  return "$ " + Number(valor || 0).toLocaleString("es-CO");
}

function formatoFecha(valor) {
  return String(valor || "").slice(0, 10);
}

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
    mostrarLog(resultado.output || (resultado.ok ? "Listo." : "Ocurrio un error."));
    mostrarDescargas(resultado.descargas);
    return resultado;
  } catch (error) {
    mostrarLog("No se pudo conectar con el panel: " + error);
    return { ok: false };
  }
}

function mesSeleccionado() {
  const mes = campoMes.value.trim();
  if (!mes) {
    mostrarLog("Selecciona el mes a consultar.");
    return null;
  }
  return mes;
}

async function consultarMes() {
  const mes = mesSeleccionado();
  if (!mes) return;
  const resultado = await llamar("/api/admin/entregas-mes", { mes });
  if (!resultado.ok) return;

  tablaResumen.innerHTML = "";
  for (const fila of resultado.resumen || []) {
    const tr = document.createElement("tr");
    const esTotal = fila["OPERADOR"] === "TOTAL" || fila["OPERADOR"] === "PROMEDIO POR EMPLEADO";
    if (esTotal) tr.style.fontWeight = "bold";
    for (const valor of [fila["OPERADOR"], fila["GUIAS ENTREGADAS"], fila["UNIDADES ENTREGADAS"], formatoPesos(fila["VALOR RECAUDADO"])]) {
      const td = document.createElement("td");
      td.textContent = valor;
      tr.appendChild(td);
    }
    tablaResumen.appendChild(tr);
  }

  guiasMes = resultado.guias || [];
  renderizarGuias();
}

function renderizarGuias() {
  const texto = buscarGuia.value.trim().toUpperCase();
  // Las guias se guardan con 12 digitos, pero se puede buscar sin los ceros iniciales.
  const textoSinCero = texto.replace(/^0+(?=\d)/, "");
  const filtradas = !texto
    ? guiasMes
    : guiasMes.filter((guia) => {
        const numero = String(guia.guia || "").toUpperCase();
        if (numero.includes(texto) || numero.includes(textoSinCero)) return true;
        return [guia.destinatario, guia.municipio, guia.operador, guia.planilla]
          .some((campo) => String(campo || "").toUpperCase().includes(texto));
      });

  tablaGuias.innerHTML = "";
  for (const guia of filtradas) {
    const tr = document.createElement("tr");
    const valores = [
      guia.planilla, guia.guia, guia.unid, guia.servicio, guia.destinatario,
      guia.direccion, guia.municipio, formatoPesos(guia.valor),
      guia.operador, formatoFecha(guia.entrega),
    ];
    for (const valor of valores) {
      const td = document.createElement("td");
      td.textContent = valor || "";
      tr.appendChild(td);
    }
    const accion = document.createElement("td");
    if (guia.archivada) {
      // Solo las del archivo: las entregadas de hoy siguen en la zona de trabajo.
      const boton = document.createElement("button");
      boton.className = "boton boton-accion boton-devolver";
      boton.textContent = "Devolver";
      boton.title = "Devolver a la Zona de Trabajo para corregirla";
      boton.dataset.guia = guia.guia;
      accion.appendChild(boton);
    } else {
      accion.textContent = "En la zona";
    }
    tr.appendChild(accion);
    tablaGuias.appendChild(tr);
  }

  contador.textContent = texto
    ? `Guias visibles: ${filtradas.length} de ${guiasMes.length} entregadas en el mes`
    : `Guias entregadas en el mes: ${guiasMes.length}`;
}

buscarGuia.addEventListener("input", renderizarGuias);

async function devolverAZona(numero) {
  const guia = guiasMes.find((fila) => fila.guia === numero);
  if (!guia) return;
  const detalle = `${guia.guia} (${guia.operador}, entregada el ${formatoFecha(guia.entrega)})`;
  if (!confirm(`¿Devolver la guia ${detalle} a la zona de trabajo? Sale del archivo con el mismo estado y operador, para corregirla alli.`)) return;
  if (!confirm("Si al corregirla cambia lo que el repartidor entrego, despues hay que regenerar su cierre en la Zona de Trabajo. ¿Confirmas?")) return;
  const resultado = await llamar("/api/admin/entregas-mes/devolver", { guias: [guia.guia] });
  if (resultado.ok) await consultarMes();
}

tablaGuias.addEventListener("click", (evento) => {
  const boton = evento.target.closest(".boton-devolver");
  if (boton) devolverAZona(boton.dataset.guia);
});

document.getElementById("btn-limpiar-busqueda").addEventListener("click", () => {
  buscarGuia.value = "";
  renderizarGuias();
});

document.getElementById("btn-consultar").addEventListener("click", consultarMes);

document.getElementById("btn-informe-excel").addEventListener("click", async () => {
  const mes = mesSeleccionado();
  if (!mes) return;
  await llamar("/api/admin/entregas-mes/informe", { mes, formato: "excel" });
});

document.getElementById("btn-informe-pdf").addEventListener("click", async () => {
  const mes = mesSeleccionado();
  if (!mes) return;
  await llamar("/api/admin/entregas-mes/informe", { mes, formato: "pdf" });
});

document.getElementById("btn-eliminar-mes").addEventListener("click", async () => {
  const mes = mesSeleccionado();
  if (!mes) return;
  if (!confirm(`¿Borrar TODAS las guias entregadas de ${mes}? Se eliminan del archivo historico y de la zona de trabajo.`)) return;
  if (!confirm("Esta accion es definitiva y no se puede deshacer desde el panel (queda un respaldo automatico de la base). ¿Confirmas?")) return;
  const resultado = await llamar("/api/admin/entregas-mes/eliminar", { mes });
  if (resultado.ok) await consultarMes();
});

const rendimientoOperador = document.getElementById("rendimiento-operador");

async function cargarOperadores() {
  try {
    const respuesta = await fetch("/api/operadores-guias", { credentials: "same-origin" });
    const resultado = await respuesta.json();
    if (!resultado.ok) return;
    rendimientoOperador.innerHTML = "";
    for (const nombre of resultado.operadores) {
      const opcion = document.createElement("option");
      opcion.value = nombre;
      opcion.textContent = nombre;
      rendimientoOperador.appendChild(opcion);
    }
  } catch (error) {
    // sin operadores disponibles, el selector queda vacio
  }
}

document.getElementById("btn-rendimiento-operador").addEventListener("click", async () => {
  const mes = mesSeleccionado();
  if (!mes) return;
  const operador = rendimientoOperador.value;
  if (!operador) {
    mostrarLog("Selecciona el operador.");
    return;
  }
  await llamar("/api/admin/rendimiento-mensual", { mes, operador });
});

document.getElementById("btn-rendimiento-todos").addEventListener("click", async () => {
  const mes = mesSeleccionado();
  if (!mes) return;
  await llamar("/api/admin/rendimiento-mensual", { mes });
});

// Al abrir, deja seleccionado el mes actual y consulta.
(function () {
  const hoy = new Date();
  campoMes.value = `${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, "0")}`;
  consultarMes();
  cargarOperadores();
})();
