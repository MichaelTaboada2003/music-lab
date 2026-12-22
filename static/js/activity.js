// ============================================================
// activity.js — panel de actividad: tareas en marcha y en cola.
//
// Las tareas viven en el servidor, pero su progreso solo se veía en la vista que
// las lanzó y se perdía al recargar. Este panel las muestra siempre, permite
// cancelarlas y avisa cuando terminan.
// ============================================================

import { apiGet, apiPost } from "./api.js";
import { cargarListaCanciones } from "./player.js";
import { el, showToast } from "./ui.js";

const panel = document.getElementById("activityPanel");
const list = document.getElementById("activityList");
const summary = document.getElementById("activitySummary");
const POLL_MS = 1200;

const KIND = {
  descarga: ["Descargando", "Descarga lista"],
  sincronizar: ["Sincronizando", "Sincronización lista"],
  pista: ["Separando voz", "Instrumental lista"],
  video: ["Creando video", "Video listo"],
  recorte: ["Recortando", "Recorte listo"],
  soundcheck: ["Midiendo volumen", "Soundcheck listo"],
};
// Las breves ya se cuentan en su propia vista: avisar también aquí sería ruido.
const QUIET = new Set(["soundcheck", "recorte"]);

let timer = null;
let running = new Map();
let failures = 0;

/** Tiempo restante estimado a partir del avance; solo cuando es creíble. */
function _remaining(job) {
  const pct = job.progress?.pct;
  if (job.queued || !pct || pct < 8 || job.elapsed < 8) return "";
  const seconds = (job.elapsed / pct) * (100 - pct);
  if (seconds < 50) return "menos de un minuto";
  const minutes = Math.round(seconds / 60);
  return `unos ${minutes} min`;
}

function _row(job) {
  const row = el("li", "activity-item");
  const head = el("div", "activity-head");
  const label = el("span", "activity-label", job.label || KIND[job.kind]?.[0] || "Tarea");
  label.title = label.textContent;
  const cancel = el("button", "activity-cancel");
  cancel.type = "button";
  cancel.disabled = job.cancelling;
  cancel.setAttribute("aria-label", `Cancelar: ${label.textContent}`);
  cancel.title = "Cancelar";
  cancel.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>';
  cancel.addEventListener("click", async () => {
    cancel.disabled = true;
    try {
      await apiPost(`/api/job/${job.id}/cancelar`);
    } catch {
      // Terminó justo antes: la siguiente consulta lo refleja.
    }
    _tick();
  });
  head.append(label, cancel);

  const pct = job.progress?.pct;
  const known = Number.isFinite(pct) && !job.queued;
  const bar = el("div", "activity-bar" + (known ? "" : " is-unknown"));
  const fill = el("i");
  if (known) fill.style.width = `${Math.max(2, pct)}%`;
  bar.appendChild(fill);
  if (job.queued) bar.hidden = true;

  const phase = job.cancelling ? "Cancelando…" : (job.progress?.phase || KIND[job.kind]?.[0] || "En marcha");
  const detail = el("div", "activity-phase",
    [phase, known ? `${Math.round(pct)}%` : "", _remaining(job)].filter(Boolean).join(" · "));
  detail.title = detail.textContent;
  row.append(head, bar, detail);
  return row;
}

function _render(jobs) {
  panel.hidden = jobs.length === 0;
  document.body.classList.toggle("has-activity", jobs.length > 0);
  if (!jobs.length) return;
  summary.textContent = jobs.length === 1 ? "1 tarea en marcha" : `${jobs.length} tareas`;
  // Repintar bajo el cursor perdería el foco del botón de cancelar.
  const focused = [...list.children].indexOf(document.activeElement?.closest?.(".activity-item"));
  list.replaceChildren(...jobs.map(_row));
  if (focused >= 0) list.children[focused]?.querySelector(".activity-cancel")?.focus();
}

function _announce(job) {
  if (job.status === "cancelled") {
    showToast(`Cancelada: ${job.label || KIND[job.kind]?.[0] || "tarea"}`);
  } else if (!QUIET.has(job.kind)) {
    const done = KIND[job.kind]?.[1] || "Tarea lista";
    showToast(job.status === "done"
      ? `${done}: ${job.label}`
      : `No se pudo completar «${job.label}»`);
  }
  if (job.status === "done") {
    cargarListaCanciones();
    window.dispatchEvent(new CustomEvent("music-lab:jobdone", { detail: { kind: job.kind, stem: job.stem } }));
  }
}

async function _tick() {
  clearTimeout(timer);
  try {
    const { jobs } = await apiGet("/api/jobs");
    failures = 0;
    const active = jobs.filter((job) => job.status === "running");
    jobs.filter((job) => job.status !== "running" && running.has(job.id)).forEach(_announce);
    running = new Map(active.map((job) => [job.id, job]));
    _render(active);
  } catch {
    failures += 1;
  }
  // Sin tareas no se pregunta más: el aviso de una nueva vuelve a arrancarlo.
  if (running.size && failures < 10) timer = setTimeout(_tick, POLL_MS);
  else if (failures) { running.clear(); _render([]); }
}

export function initActivity() {
  if (!panel) return;
  window.addEventListener("music-lab:job", (event) => {
    running.set(event.detail.id, {}); // por si termina antes de la primera consulta
    failures = 0;
    clearTimeout(timer);
    timer = setTimeout(_tick, 250);
  });
  _tick();
}
