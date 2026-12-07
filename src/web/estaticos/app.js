"use strict";

const $ = (id) => document.getElementById(id);
const formulario = $("formulario");
const campo = $("pregunta");
const boton = $("boton");

const RUTAS = {
  cualitativa: "Respondida con documentos.",
  cuantitativa: "Respondida con series estadísticas.",
  mixta: "Respondida con documentos y series estadísticas.",
  fuera_de_alcance: "Pregunta fuera del alcance de las fuentes.",
};
const ETAPAS = { interpretar: "Interpretar", evidencias: "Buscar evidencias", redactar: "Redactar" };
const COLORES = ["#1b2a33", "#2f5d50", "#7a8b3c", "#5b6f8f", "#8a6d3b", "#6b4f7a"];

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

/* Markdown sencillo (párrafos, listas y negrita) y citas convertidas en sellos. */
function renderizarRespuesta(texto, idsValidos) {
  const bloques = escapar(texto).trim().split(/\n\s*\n/);
  const html = bloques.map((bloque) => {
    const lineas = bloque.split("\n");
    if (lineas.every((l) => /^\s*[-*]\s+/.test(l))) {
      return "<ul>" + lineas.map((l) => `<li>${l.replace(/^\s*[-*]\s+/, "")}</li>`).join("") + "</ul>";
    }
    return `<p>${lineas.join("<br>")}</p>`;
  }).join("");
  return html
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([DN]\d+)\]/g, (_, id) => {
      const clase = "sello" + (id.startsWith("N") ? " cifra" : "") + (idsValidos.has(id) ? "" : " inexistente");
      return `<a class="${clase}" href="#ev-${id}" data-id="${id}" aria-label="Evidencia ${id}">${id}</a>`;
    });
}

function nota(texto, aviso = false) {
  const p = document.createElement("p");
  p.className = "nota" + (aviso ? " aviso" : "");
  p.innerHTML = texto;
  return p;
}

/* ------------------------------------------------------------ evidencias */

function tarjetaDocumento(d) {
  const li = document.createElement("li");
  li.className = "evidencia";
  li.id = `ev-${d.id}`;
  const extracto = d.texto.length > 320 ? d.texto.slice(0, 320).replace(/\s+\S*$/, "") + "…" : d.texto;
  const titulo = d.url ? `<a href="${escapar(d.url)}" target="_blank" rel="noopener">${escapar(d.titulo)}</a>` : escapar(d.titulo);
  li.innerHTML = `
    <div class="evidencia-cabecera"><span class="sello">${d.id}</span>
      <p class="evidencia-titulo">${titulo}</p></div>
    <p class="evidencia-meta">${escapar(d.autor)}${d.ubicacion ? ", " + escapar(d.ubicacion) : ""}.
      Relevancia según el reranker: ${numero(d.puntuacion, 2)}</p>
    <p class="evidencia-texto">${escapar(extracto)}</p>
    ${d.texto.length > 320 ? `<details><summary>Leer el fragmento completo</summary><p>${escapar(d.texto)}</p></details>` : ""}`;
  return li;
}

function tarjetaCifra(c) {
  const li = document.createElement("li");
  li.className = "evidencia";
  li.id = `ev-${c.id}`;
  const unidad = c.unidad + (c.precios ? `, precios ${c.precios}` : "") + (c.anio_base ? `, año base ${c.anio_base}` : "");
  const filas = c.datos.length <= 12
    ? c.datos.map(([a, v]) => `<tr><th>${a}</th><td>${numero(v)}</td></tr>`).join("")
    : [c.datos[0], c.datos[c.datos.length - 1]].map(([a, v]) => `<tr><th>${a}</th><td>${numero(v)}</td></tr>`).join("");
  const composicion = c.composicion.length ? ` Agregado de ${c.composicion.length} países.` : "";
  li.innerHTML = `
    <div class="evidencia-cabecera"><span class="sello cifra">${c.id}</span>
      <p class="evidencia-titulo">${escapar(c.indicador)}: ${escapar(c.ambito)}</p></div>
    <p class="evidencia-meta"><a href="${escapar(c.url)}" target="_blank" rel="noopener">${escapar(c.fuente)}</a>.
      ${escapar(unidad)}.${composicion}</p>
    <table class="tabla-datos"><tbody>${filas}</tbody></table>
    ${c.datos.length > 12 ? `<p class="calculo">${c.datos.length} valores anuales; el gráfico muestra la serie completa.</p>` : ""}
    ${c.faltan.length ? `<p class="calculo">Años sin dato: ${c.faltan.length}.</p>` : ""}
    ${c.calculo ? `<p class="calculo"><strong>Cálculo:</strong> ${escapar(c.calculo)}</p>` : ""}`;
  return li;
}

/* ------------------------------------------------------------ gráfico (SVG dibujado por código) */

function dibujarGrafico(cifras) {
  // Solo series con al menos 3 años; se dibuja el grupo más numeroso con la misma unidad,
  // para no mezclar en un mismo eje magnitudes distintas.
  const grupos = new Map();
  for (const c of cifras.filter((c) => c.datos.length >= 3)) {
    const clave = c.unidad + "|" + c.precios + "|" + c.anio_base;
    grupos.set(clave, [...(grupos.get(clave) || []), c]);
  }
  if (!grupos.size) return false;
  const series = [...grupos.values()].sort((a, b) => b.length - a.length)[0].slice(0, COLORES.length);

  const an = 640, al = 300, m = { izq: 64, der: 16, sup: 14, inf: 34 };
  const puntos = series.flatMap((s) => s.datos);
  const anios = puntos.map((p) => p[0]), valores = puntos.map((p) => p[1]);
  const [a0, a1] = [Math.min(...anios), Math.max(...anios)];
  // Eje vertical: desde 0 si los valores son positivos y muy dispersos; si no, ajustado a los datos.
  let v0 = Math.min(...valores), v1 = Math.max(...valores);
  if (v0 > 0) v0 = v0 / v1 <= 0.4 ? 0 : v0 * 0.95;
  if (v0 === v1) { v0 -= 1; v1 += 1; }
  const x = (a) => m.izq + ((a - a0) / Math.max(1, a1 - a0)) * (an - m.izq - m.der);
  const y = (v) => al - m.inf - ((v - v0) / (v1 - v0)) * (al - m.sup - m.inf);

  const marcasY = Array.from({ length: 5 }, (_, i) => v0 + ((v1 - v0) * i) / 4);
  const paso = Math.max(1, Math.ceil((a1 - a0) / 8));
  const marcasX = [];
  for (let a = a0; a <= a1; a += paso) marcasX.push(a);

  let svg = `<svg viewBox="0 0 ${an} ${al}" role="img" aria-label="Gráfico de ${escapar(series[0].indicador)}">`;
  svg += marcasY.map((v) => `<line x1="${m.izq}" x2="${an - m.der}" y1="${y(v)}" y2="${y(v)}" stroke="#c9d1c8"/>
    <text x="${m.izq - 8}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="#4b5a62">${numero(v, Math.abs(v1 - v0) < 20 ? 1 : 0)}</text>`).join("");
  if (v0 < 0 && v1 > 0) svg += `<line x1="${m.izq}" x2="${an - m.der}" y1="${y(0)}" y2="${y(0)}" stroke="#1b2a33"/>`;
  svg += marcasX.map((a) => `<text x="${x(a)}" y="${al - 12}" text-anchor="middle" font-size="11" fill="#4b5a62">${a}</text>`).join("");
  series.forEach((s, i) => {
    const d = s.datos.map(([a, v], j) => `${j ? "L" : "M"}${x(a).toFixed(1)},${y(v).toFixed(1)}`).join("");
    svg += `<path d="${d}" fill="none" stroke="${COLORES[i]}" stroke-width="2.25" stroke-linejoin="round"/>`;
    if (s.datos.length <= 15) svg += s.datos.map(([a, v]) => `<circle cx="${x(a)}" cy="${y(v)}" r="2.6" fill="${COLORES[i]}"/>`).join("");
  });
  svg += "</svg>";

  const leyenda = series.map((s, i) =>
    `<span style="--color:${COLORES[i]}">${s.id}: ${escapar(s.ambito)} (${escapar(s.fuente.split(",")[0])})</span>`).join("");
  const unidad = series[0].unidad + (series[0].anio_base ? `, año base ${series[0].anio_base}` : "");
  $("grafico").innerHTML = `${svg}<div class="leyenda">${leyenda}</div>
    <figcaption>${escapar(series[0].indicador)}. Unidad: ${escapar(unidad)}. Datos de las evidencias citadas.</figcaption>`;
  return true;
}

/* ------------------------------------------------------------ resultado */

function mostrar(r) {
  const docs = r.evidencias.documentos, cifras = r.evidencias.cifras;
  const ids = new Set([...docs.map((d) => d.id), ...cifras.map((c) => c.id)]);

  $("pregunta-respondida").textContent = r.pregunta;
  $("ruta").textContent = r.abstencion ? "" : RUTAS[r.interpretacion.tipo] || "";

  const respuesta = $("respuesta");
  respuesta.innerHTML = "";
  if (r.abstencion) {
    respuesta.innerHTML = `<p class="sello-abstencion">Sin evidencia suficiente</p><p>${escapar(r.respuesta)}</p>`;
  } else {
    respuesta.innerHTML = renderizarRespuesta(r.respuesta, ids);
  }

  const notas = $("notas");
  notas.innerHTML = "";
  const red = r.redaccion;
  if (red?.premisa_corregida) notas.append(nota(`<strong>Premisa corregida.</strong> ${escapar(red.premisa_corregida)}`));
  if (red?.partes_sin_respuesta?.length) {
    notas.append(nota(`<strong>Sin respuesta por falta de evidencia:</strong> ${red.partes_sin_respuesta.map(escapar).join("; ")}.`));
  }
  if (r.avisos.length) {
    notas.append(nota(`<strong>Comprobaciones del sistema:</strong> ${r.avisos.map(escapar).join("; ")}.`, true));
  }

  const lista = $("evidencias");
  lista.innerHTML = "";
  docs.forEach((d) => lista.append(tarjetaDocumento(d)));
  cifras.forEach((c) => lista.append(tarjetaCifra(c)));
  if (!docs.length && !cifras.length) {
    lista.innerHTML = `<li class="explicacion">No se ha usado ninguna evidencia: ${
      r.abstencion ? "el sistema se ha abstenido." : "—"}</li>`;
  }

  $("bloque-cifras").hidden = !dibujarGrafico(cifras);

  const tiempos = r.tiempos_s;
  const etapas = Object.keys(ETAPAS).filter((k) => tiempos[k] !== undefined);
  $("etapas").innerHTML = etapas.map((k) =>
    `<div class="etapa" style="flex:${Math.max(tiempos[k], 0.05)}" title="${ETAPAS[k]}: ${numero(tiempos[k], 1)} s">${
      tiempos[k] / tiempos.total > 0.12 ? `${ETAPAS[k]} ${numero(tiempos[k], 1)} s` : ""}</div>`).join("");
  $("coste").textContent = `Total: ${numero(tiempos.total, 1)} s. Coste de la consulta: ${numero(r.coste_usd * 100, 2)} céntimos de dólar.`;

  $("resultado").hidden = false;
}

function señalar(id) {
  document.querySelectorAll(".evidencia.senalada").forEach((e) => e.classList.remove("senalada"));
  const destino = $(`ev-${id}`);
  if (!destino) return;
  destino.classList.add("senalada");
  const suave = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  destino.scrollIntoView({ behavior: suave ? "smooth" : "auto", block: "nearest" });
}

$("respuesta").addEventListener("click", (e) => {
  const sello = e.target.closest(".sello[data-id]");
  if (!sello) return;
  e.preventDefault();
  señalar(sello.dataset.id);
});

async function preguntar(texto) {
  boton.disabled = true;
  boton.textContent = "Consultando…";
  $("error").hidden = true;
  $("cargando").hidden = false;
  try {
    const resp = await fetch("/api/preguntar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pregunta: texto }),
    });
    const datos = await resp.json();
    if (!resp.ok) throw new Error(datos.detail?.[0]?.msg || datos.detail || `Error ${resp.status}`);
    mostrar(datos);
  } catch (err) {
    $("error").textContent = `No se ha podido responder: ${err.message}. Comprueba que el servidor sigue en marcha y vuelve a preguntar.`;
    $("error").hidden = false;
  } finally {
    $("cargando").hidden = true;
    boton.disabled = false;
    boton.textContent = "Preguntar";
  }
}

formulario.addEventListener("submit", (e) => {
  e.preventDefault();
  const texto = campo.value.trim();
  if (texto.length >= 3) preguntar(texto);
});

campo.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); formulario.requestSubmit(); }
});

document.querySelectorAll(".ejemplo").forEach((b) =>
  b.addEventListener("click", () => { campo.value = b.textContent; preguntar(b.textContent); }));
