"use strict";

const $ = (id) => document.getElementById(id);
const formulario = $("formulario");
const campo = $("pregunta");
const boton = $("boton");
const mensajes = $("mensajes");
const hilo = $("hilo");
const panel = $("panel");

const RUTAS = {
  cualitativa: "Respondida con documentos",
  cuantitativa: "Respondida con series estadísticas",
  mixta: "Respondida con documentos y series",
  fuera_de_alcance: "Fuera del alcance de las fuentes",
};
const ETAPAS = { interpretar: "Interpretar", evidencias: "Buscar evidencias", redactar: "Redactar" };
const COLORES = 6; // --serie-1 … --serie-6 en estilo.css
const suave = () => !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const respuestas = []; // una entrada por respuesta del hilo; el panel muestra las evidencias de una de ellas
let pendiente = false;
let conversacion = null; // identificador que da el servidor al responder la primera pregunta

/* Mismo redondeo que el servidor (toFixed, como el formato de Python), para que las tablas
   muestren exactamente las cifras que recibió el LLM. Miles con espacio y coma decimal. */
function numero(v, decimales = 2) {
  const d = Math.abs(v) >= 1000 ? 0 : decimales;
  const [entera, frac] = Number(v).toFixed(d).split(".");
  const miles = entera.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return frac && !/^0+$/.test(frac) ? `${miles},${frac}` : miles;
}

function escapar(texto) {
  return String(texto ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function elemento(etiqueta, clase, html = "") {
  const e = document.createElement(etiqueta);
  if (clase) e.className = clase;
  e.innerHTML = html;
  return e;
}

/* Markdown sencillo (títulos, párrafos, listas y negrita) y citas convertidas en sellos. */
function renderizarRespuesta(texto, idsValidos) {
  const bloques = escapar(texto).trim().split(/\n\s*\n/);
  const html = bloques.map((bloque) => {
    const lineas = bloque.split("\n");
    if (lineas.length === 1 && /^#{1,4}\s+/.test(lineas[0])) {
      return `<h3>${lineas[0].replace(/^#{1,4}\s+/, "")}</h3>`;
    }
    if (lineas.every((l) => /^\s*[-*]\s+/.test(l))) {
      return "<ul>" + lineas.map((l) => `<li>${l.replace(/^\s*[-*]\s+/, "")}</li>`).join("") + "</ul>";
    }
    if (lineas.every((l) => /^\s*\d+[.)]\s+/.test(l))) {
      return "<ol>" + lineas.map((l) => `<li>${l.replace(/^\s*\d+[.)]\s+/, "")}</li>`).join("") + "</ol>";
    }
    return `<p>${lineas.join("<br>")}</p>`;
  }).join("");
  return html
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([DN]\d+)\]/g, (_, id) => {
      const clase = "cita" + (id.startsWith("N") ? " cifra" : "") + (idsValidos.has(id) ? "" : " inexistente");
      return `<button type="button" class="${clase}" data-id="${id}" aria-label="Ver evidencia ${id}">${id}</button>`;
    });
}

/* ------------------------------------------------------------ evidencias (panel lateral) */

function tarjetaDocumento(d, n) {
  const li = elemento("li", "evidencia");
  li.id = `ev-${n}-${d.id}`;
  const largo = d.texto.length > 360;
  const extracto = largo ? d.texto.slice(0, 360).replace(/\s+\S*$/, "") + "…" : d.texto;
  const titulo = d.url ? `<a href="${escapar(d.url)}" target="_blank" rel="noopener">${escapar(d.titulo)}</a>` : escapar(d.titulo);
  li.innerHTML = `
    <div class="evidencia-cabecera"><span class="etiqueta">${d.id}</span>
      <p class="evidencia-titulo">${titulo}</p></div>
    <p class="evidencia-meta">${escapar(d.autor)}${d.ubicacion ? ", " + escapar(d.ubicacion) : ""}</p>
    <blockquote class="evidencia-texto">${escapar(extracto)}</blockquote>
    ${largo ? `<details><summary>Leer el fragmento completo</summary><p>${escapar(d.texto)}</p></details>` : ""}
    <p class="evidencia-relevancia">Relevancia según el reranker: ${numero(d.puntuacion, 2)}</p>`;
  return li;
}

function tarjetaCifra(c, n) {
  const li = elemento("li", "evidencia");
  li.id = `ev-${n}-${c.id}`;
  const unidad = c.unidad + (c.precios ? `, precios ${c.precios}` : "") + (c.anio_base ? `, año base ${c.anio_base}` : "");
  const filas = (c.datos.length <= 12 ? c.datos : [c.datos[0], c.datos[c.datos.length - 1]])
    .map(([a, v]) => `<tr><th>${a}</th><td>${numero(v)}</td></tr>`).join("");
  const composicion = c.composicion.length ? ` Agregado de ${c.composicion.length} países.` : "";
  li.innerHTML = `
    <div class="evidencia-cabecera"><span class="etiqueta cifra">${c.id}</span>
      <p class="evidencia-titulo">${escapar(c.indicador)}: ${escapar(c.ambito)}</p></div>
    <p class="evidencia-meta"><a href="${escapar(c.url)}" target="_blank" rel="noopener">${escapar(c.fuente)}</a>.
      ${escapar(unidad)}.${composicion}</p>
    <table class="tabla-datos"><tbody>${filas}</tbody></table>
    ${c.datos.length > 12 ? `<p class="calculo">${c.datos.length} valores anuales; el gráfico de la respuesta muestra la serie completa.</p>` : ""}
    ${c.faltan.length ? `<p class="calculo">Años sin dato: ${c.faltan.length}.</p>` : ""}
    ${c.calculo ? `<p class="calculo"><strong>Cálculo:</strong> ${escapar(c.calculo)}</p>` : ""}
    ${c.nota ? `<p class="calculo"><strong>Dato alternativo:</strong> no existe el que se pedía para estos años.</p>` : ""}`;
  return li;
}

function abrirPanel(n, id = null) {
  const r = respuestas[n];
  const lista = $("evidencias");
  lista.innerHTML = "";
  r.evidencias.documentos.forEach((d) => lista.append(tarjetaDocumento(d, n)));
  r.evidencias.cifras.forEach((c) => lista.append(tarjetaCifra(c, n)));
  if (!lista.children.length) {
    lista.append(elemento("li", "panel-vacio", "Esta respuesta no ha usado ninguna evidencia."));
  }
  $("panel-pregunta").textContent = r.pregunta;
  panel.hidden = false;
  document.body.classList.add("con-panel");
  document.querySelectorAll(".mensaje.activo").forEach((m) => m.classList.remove("activo"));
  document.querySelector(`.mensaje[data-n="${n}"]`)?.classList.add("activo");
  panel.dataset.n = n;

  const destino = id && $(`ev-${n}-${id}`);
  if (destino) {
    destino.classList.add("senalada");
    destino.scrollIntoView({ behavior: suave() ? "smooth" : "auto", block: "start" });
  } else {
    lista.scrollTop = 0;
  }
}

function cerrarPanel() {
  panel.hidden = true;
  document.body.classList.remove("con-panel");
  document.querySelectorAll(".mensaje.activo").forEach((m) => m.classList.remove("activo"));
}

/* ------------------------------------------------------------ gráfico (SVG dibujado por código) */

function grafico(cifras) {
  // Solo series con al menos 3 años; se dibuja el grupo más numeroso con la misma unidad,
  // para no mezclar en un mismo eje magnitudes distintas.
  const grupos = new Map();
  for (const c of cifras.filter((c) => c.datos.length >= 3)) {
    const clave = c.unidad + "|" + c.precios + "|" + c.anio_base;
    grupos.set(clave, [...(grupos.get(clave) || []), c]);
  }
  if (!grupos.size) return null;
  const series = [...grupos.values()].sort((a, b) => b.length - a.length)[0].slice(0, COLORES);

  const an = window.innerWidth < 600 ? 380 : 640, al = window.innerWidth < 600 ? 220 : 230, m = { izq: 60, der: 12, sup: 12, inf: 30 };
  const puntos = series.flatMap((s) => s.datos);
  const anios = puntos.map((p) => p[0]), valores = puntos.map((p) => p[1]);
  const [a0, a1] = [Math.min(...anios), Math.max(...anios)];
  // Eje vertical: desde 0 si los valores son positivos y muy dispersos; si no, ajustado a los datos.
  let v0 = Math.min(...valores), v1 = Math.max(...valores);
  if (v0 > 0 && v0 / v1 <= 0.4) v0 = 0;
  if (v0 === v1) { v0 -= 1; v1 += 1; }
  // Marcas redondas (1, 2, 2,5 o 5 por potencia de 10) que abarcan los datos.
  const bruto = (v1 - v0) / 4, potencia = 10 ** Math.floor(Math.log10(bruto));
  const paso_v = [1, 2, 2.5, 5, 10].map((k) => k * potencia).find((k) => k >= bruto);
  v0 = Math.floor(v0 / paso_v) * paso_v;
  v1 = Math.ceil(v1 / paso_v) * paso_v;
  const x = (a) => m.izq + ((a - a0) / Math.max(1, a1 - a0)) * (an - m.izq - m.der);
  const y = (v) => al - m.inf - ((v - v0) / (v1 - v0)) * (al - m.sup - m.inf);

  const marcasY = [];
  for (let v = v0; v <= v1 + paso_v / 2; v += paso_v) marcasY.push(v);
  const decimalesY = Math.min(3, (String(+paso_v.toPrecision(3)).split(".")[1] || "").length);
  const paso = Math.max(1, Math.ceil((a1 - a0) / 8));
  const marcasX = [];
  for (let a = a0; a <= a1; a += paso) marcasX.push(a);

  let svg = `<svg viewBox="0 0 ${an} ${al}" role="img" aria-label="Gráfico de ${escapar(series[0].indicador)}">`;
  svg += marcasY.map((v) => `<line class="rejilla" x1="${m.izq}" x2="${an - m.der}" y1="${y(v)}" y2="${y(v)}"/>
    <text x="${m.izq - 8}" y="${y(v) + 4}" text-anchor="end">${numero(Math.abs(v) < paso_v / 1e6 ? 0 : v, decimalesY)}</text>`).join("");
  if (v0 < 0 && v1 > 0) svg += `<line class="cero" x1="${m.izq}" x2="${an - m.der}" y1="${y(0)}" y2="${y(0)}"/>`;
  svg += marcasX.map((a) => `<text x="${x(a)}" y="${al - 10}" text-anchor="middle">${a}</text>`).join("");
  series.forEach((s, i) => {
    const color = `var(--serie-${i + 1})`;
    const d = s.datos.map(([a, v], j) => `${j ? "L" : "M"}${x(a).toFixed(1)},${y(v).toFixed(1)}`).join("");
    svg += `<path d="${d}" style="stroke:${color}" class="linea"/>`;
    if (s.datos.length <= 15) {
      svg += s.datos.map(([a, v]) =>
        `<circle cx="${x(a)}" cy="${y(v)}" r="2.8" style="fill:${color}"><title>${a}: ${numero(v)}</title></circle>`).join("");
    }
  });
  svg += "</svg>";

  const leyenda = series.map((s, i) =>
    `<span style="--color:var(--serie-${i + 1})">${s.id}: ${escapar(s.ambito)} (${escapar(s.fuente.split(",")[0])})</span>`).join("");
  const unidad = series[0].unidad + (series[0].anio_base ? `, año base ${series[0].anio_base}` : "");
  return elemento("figure", "grafico", `
    <figcaption><strong>${escapar(series[0].indicador)}</strong> <span>${escapar(unidad)}</span></figcaption>
    ${svg}<div class="leyenda">${leyenda}</div>`);
}

/* ------------------------------------------------------------ mensajes del hilo */

function mensajeUsuario(texto) {
  const li = elemento("li", "mensaje usuario");
  li.append(elemento("p", "burbuja", escapar(texto)));
  return li;
}

function mensajeEspera() {
  const li = elemento("li", "mensaje asistente esperando");
  li.innerHTML = `
    <div class="espera" role="status">
      <span class="puntos" aria-hidden="true"><i></i><i></i><i></i></span>
      <span>Interpretando la pregunta, buscando evidencias y redactando</span>
      <span class="segundos">0 s</span>
    </div>`;
  const inicio = performance.now();
  li._reloj = setInterval(() => {
    li.querySelector(".segundos").textContent = `${Math.floor((performance.now() - inicio) / 1000)} s`;
  }, 1000);
  return li;
}

function mensajeError(texto, pregunta) {
  const li = elemento("li", "mensaje asistente");
  li.innerHTML = `
    <div class="aviso-error" role="alert">
      <p><strong>No se ha podido responder.</strong> ${escapar(texto)}</p>
      <p>Comprueba que el servidor sigue en marcha y vuelve a intentarlo.</p>
      <button type="button" class="accion">Reintentar</button>
    </div>`;
  li.querySelector("button").addEventListener("click", () => { li.remove(); preguntar(pregunta, false); });
  return li;
}

function icono(trazo) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${trazo}"/></svg>`;
}

function mensajeRespuesta(r, n) {
  const docs = r.evidencias.documentos, cifras = r.evidencias.cifras;
  const ids = new Set([...docs.map((d) => d.id), ...cifras.map((c) => c.id)]);
  const li = elemento("li", "mensaje asistente");
  li.dataset.n = n;

  const ruta = r.abstencion ? "Sin evidencia suficiente" : RUTAS[docs.length && !cifras.length ? "cualitativa" : r.interpretacion.tipo] || "Respuesta";
  li.append(elemento("p", "meta" + (r.abstencion ? " abstencion" : ""),
    `${escapar(ruta)} en ${numero(r.tiempos_s.total, 1)} s`));

  const cuerpo = elemento("div", "respuesta");
  cuerpo.innerHTML = r.abstencion ? `<p>${escapar(r.respuesta)}</p>` : renderizarRespuesta(r.respuesta, ids);
  li.append(cuerpo);

  const red = r.redaccion;
  if (red?.premisa_corregida) {
    li.append(elemento("p", "nota", `<strong>Premisa corregida.</strong> ${escapar(red.premisa_corregida)}`));
  }
  if (red?.partes_sin_respuesta?.length) {
    li.append(elemento("p", "nota",
      `<strong>Sin respuesta por falta de evidencia:</strong> ${red.partes_sin_respuesta.map(escapar).join("; ")}.`));
  }
  if (r.avisos.length) {
    li.append(elemento("p", "nota aviso", `<strong>Comprobaciones del sistema:</strong> ${r.avisos.map(escapar).join("; ")}.`));
  }

  const figura = grafico(cifras);
  if (figura) li.append(figura);

  if (ids.size) {
    const fuentes = elemento("div", "fuentes");
    fuentes.append(elemento("p", "fuentes-titulo", `Fuentes (${ids.size})`));
    const fila = elemento("div", "fuentes-fila");
    docs.forEach((d) => fila.append(elemento("button", "fuente",
      `<span class="etiqueta">${d.id}</span><span class="fuente-nombre">${escapar(d.titulo)}</span>`)));
    cifras.forEach((c) => fila.append(elemento("button", "fuente",
      `<span class="etiqueta cifra">${c.id}</span><span class="fuente-nombre">${escapar(c.indicador)}: ${escapar(c.ambito)}</span>`)));
    [...fila.children].forEach((b, i) => {
      b.type = "button";
      b.dataset.id = [...docs, ...cifras][i].id;
    });
    fuentes.append(fila);
    li.append(fuentes);
  }

  const t = r.tiempos_s;
  const etapas = Object.keys(ETAPAS).filter((k) => t[k] !== undefined);
  const acciones = elemento("div", "acciones");
  acciones.innerHTML = `
    ${ids.size ? `<button type="button" class="accion" data-accion="evidencias">
      ${icono("M4 6h16M4 12h16M4 18h10")}Ver evidencias</button>` : ""}
    <button type="button" class="accion" data-accion="copiar">
      ${icono("M9 9h10v10H9zM5 15V5h10")}<span>Copiar</span></button>
    <details class="detalles">
      <summary class="accion">${icono("M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0")}Tiempo y coste</summary>
      <div class="detalles-cuerpo">
        <div class="etapas">${etapas.map((k) =>
          `<div class="etapa" style="flex:${Math.max(t[k], 0.05)}" title="${ETAPAS[k]}: ${numero(t[k], 1)} s"></div>`).join("")}</div>
        <ul class="etapas-leyenda">${etapas.map((k) => `<li>${ETAPAS[k]}: ${numero(t[k], 1)} s</li>`).join("")}</ul>
        <p>Total ${numero(t.total, 1)} s. Coste de la consulta: ${numero(r.coste_usd * 100, 2)} céntimos de dólar.</p>
      </div>
    </details>`;
  li.append(acciones);
  return li;
}

/* ------------------------------------------------------------ interacción */

mensajes.addEventListener("click", (e) => {
  const li = e.target.closest(".mensaje[data-n]");
  if (!li) return;
  const n = Number(li.dataset.n);
  const cita = e.target.closest(".cita, .fuente");
  if (cita) { abrirPanel(n, cita.dataset.id); return; }
  const accion = e.target.closest("[data-accion]")?.dataset.accion;
  if (accion === "evidencias") abrirPanel(n);
  if (accion === "copiar") {
    const etiqueta = e.target.closest("[data-accion]").querySelector("span");
    navigator.clipboard?.writeText(respuestas[n].respuesta).then(() => {
      etiqueta.textContent = "Copiado";
      setTimeout(() => { etiqueta.textContent = "Copiar"; }, 1600);
    });
  }
});

$("cerrar-panel").addEventListener("click", cerrarPanel);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) cerrarPanel(); });

function bajarAlFinal() {
  hilo.scrollTo({ top: hilo.scrollHeight, behavior: suave() ? "smooth" : "auto" });
}

function ajustarCampo() {
  campo.style.height = "auto";
  campo.style.height = Math.min(campo.scrollHeight, 200) + "px";
  boton.disabled = pendiente || campo.value.trim().length < 3;
}

async function preguntar(texto, conMensaje = true) {
  if (pendiente) return;
  pendiente = true;
  marcarConversaciones();
  document.body.classList.add("conversando");
  $("nueva").hidden = false;
  if (conMensaje) mensajes.append(mensajeUsuario(texto));
  const espera = mensajeEspera();
  mensajes.append(espera);
  campo.value = "";
  ajustarCampo();
  bajarAlFinal();
  try {
    const resp = await fetch("/api/preguntar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pregunta: texto, conversacion }),
    });
    const datos = await resp.json();
    if (!resp.ok) throw new Error(datos.detail?.[0]?.msg || datos.detail || `Error ${resp.status}`);
    respuestas.push(datos);
    conversacion = datos.conversacion;
    espera.replaceWith(mensajeRespuesta(datos, respuestas.length - 1));
  } catch (err) {
    espera.replaceWith(mensajeError(err.message, texto));
  } finally {
    clearInterval(espera._reloj);
    pendiente = false;
    ajustarCampo();
    campo.focus();
    cargarConversaciones();
    // Muestra la pregunta y el principio de la respuesta, no el final.
    const ultimo = mensajes.lastElementChild;
    const inicio = ultimo.previousElementSibling?.classList.contains("usuario") ? ultimo.previousElementSibling : ultimo;
    hilo.scrollTo({ top: inicio.offsetTop - 16, behavior: suave() ? "smooth" : "auto" });
  }
}

formulario.addEventListener("submit", (e) => {
  e.preventDefault();
  const texto = campo.value.trim();
  if (texto.length >= 3) preguntar(texto);
});

campo.addEventListener("input", ajustarCampo);
campo.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); formulario.requestSubmit(); }
});

document.querySelectorAll(".ejemplo").forEach((b) =>
  b.addEventListener("click", () => preguntar(b.textContent)));

/* ------------------------------------------------------------ conversaciones de la sesión (barra lateral) */

const estrecha = window.matchMedia("(max-width: 1100px)"); // la barra se abre por encima del chat

function mostrarLateral(abierta) {
  document.body.classList.toggle("con-lateral", abierta);
  $("alternar-lateral").setAttribute("aria-expanded", abierta);
}

function vaciarHilo() {
  mensajes.innerHTML = "";
  respuestas.length = 0;
  cerrarPanel();
}

function nuevaConversacion() {
  if (pendiente) return;
  vaciarHilo();
  conversacion = null;
  document.body.classList.remove("conversando");
  $("nueva").hidden = true;
  marcarConversaciones();
  if (estrecha.matches) mostrarLateral(false);
  campo.focus();
}

/* Señala la conversación abierta y bloquea el cambio mientras llega una respuesta. */
function marcarConversaciones() {
  $("nueva-lateral").disabled = pendiente;
  document.querySelectorAll(".conversacion").forEach((b) => {
    b.disabled = pendiente;
    if (b.dataset.id === conversacion) b.setAttribute("aria-current", "true");
    else b.removeAttribute("aria-current");
  });
}

async function cargarConversaciones() {
  try {
    const resp = await fetch("/api/conversaciones");
    if (!resp.ok) return;
    const lista = await resp.json();
    $("conversaciones").replaceChildren(...lista.map((c) => {
      const b = elemento("button", "conversacion", `<span>${escapar(c.titulo)}</span>${
        c.preguntas > 1 ? `<small>${c.preguntas} preguntas</small>` : ""}`);
      b.type = "button";
      b.title = c.titulo;
      b.dataset.id = c.id;
      const li = elemento("li");
      li.append(b);
      return li;
    }));
    $("sin-conversaciones").hidden = lista.length > 0;
    marcarConversaciones();
  } catch { /* servidor cerrado: se deja la lista como está */ }
}

async function abrirConversacion(id) {
  if (pendiente) return;
  let guardadas;
  try {
    const resp = await fetch(`/api/conversaciones/${encodeURIComponent(id)}`);
    if (!resp.ok) { cargarConversaciones(); return; } // el servidor se ha reiniciado
    guardadas = await resp.json();
  } catch { return; }
  if (pendiente) return;
  vaciarHilo();
  conversacion = id;
  document.body.classList.add("conversando");
  $("nueva").hidden = false;
  guardadas.forEach((r, n) => {
    respuestas.push(r);
    mensajes.append(mensajeUsuario(r.pregunta), mensajeRespuesta(r, n));
  });
  hilo.scrollTop = 0;
  marcarConversaciones();
  if (estrecha.matches) mostrarLateral(false);
}

$("conversaciones").addEventListener("click", (e) => {
  const b = e.target.closest(".conversacion");
  if (b) abrirConversacion(b.dataset.id);
});
$("nueva").addEventListener("click", nuevaConversacion);
$("nueva-lateral").addEventListener("click", nuevaConversacion);
$("alternar-lateral").addEventListener("click", () =>
  mostrarLateral(!document.body.classList.contains("con-lateral")));
$("velo").addEventListener("click", () => mostrarLateral(false));

mostrarLateral(!estrecha.matches);
estrecha.addEventListener("change", () => mostrarLateral(!estrecha.matches));
cargarConversaciones();
ajustarCampo();
campo.focus();
