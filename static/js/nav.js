// ============================================================
// nav.js — sistema de navegación SPA + activación desde hash
// ============================================================

// Importaciones diferidas para evitar ciclos: lyrics y studio necesitan
// nav (a través de discover) y nav necesita refrescar sus selectores.
import { refreshSongSelect } from "./api.js";
import { pauseSideAudio } from "./ui.js";
import { refreshLyricsSongs } from "./lyrics.js";
import { studioSongSelect, onStudioSongChange } from "./studio.js";
import { loadVideoGallery } from "./videos.js";
import { loadManage } from "./manage.js";
import { trimSongSelect, onTrimSongChange, soloCanciones } from "./trim.js";
import { cargarListaCanciones } from "./player.js";
import {
  discoverLoaded, setDiscoverLoaded, loadRecap,
} from "./discover.js";

const navItems = document.querySelectorAll(".nav-item");
const views = document.querySelectorAll(".view");

// La pestaña activa vive en la URL (#view-…) para que al recargar la página
// el usuario se quede donde estaba.
// localStorage cubre el caso de abrir la dirección sin hash.
const VIEW_KEY = "music-lab:view";

function rememberView(view, replace) {
  const hash = `#view-${view}`;
  if (window.location.hash !== hash) {
    // Cada vista es una entrada del historial: "Atrás" vuelve a la anterior.
    history[replace ? "replaceState" : "pushState"](null, "", hash);
  }
  try {
    localStorage.setItem(VIEW_KEY, view);
  } catch {
    // Almacenamiento bloqueado: la URL sigue siendo suficiente.
  }
}

function storedView() {
  try {
    return localStorage.getItem(VIEW_KEY);
  } catch {
    return null;
  }
}

/** Rejillas y listas largas: cada vista recuerda por dónde ibas. */
const scrollPositions = new Map();

export function activateView(view, { replace = false } = {}) {
  const btn = document.querySelector(`.nav-item[data-view="${view}"]`);
  const section = document.getElementById(`view-${view}`);
  if (!btn || !section) return false;

  const previous = document.querySelector(".view.active")?.id.slice("view-".length);
  const changed = previous !== view;
  if (changed && previous) {
    scrollPositions.set(previous, window.scrollY);
    pauseSideAudio(); // una escucha previa no sigue sonando en otra vista
  }

  navItems.forEach((b) => {
    const on = b === btn;
    b.classList.toggle("active", on);
    if (on) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  views.forEach((v) => v.classList.toggle("active", v === section));
  document.body.dataset.activeView = view;
  rememberView(view, replace);
  if (changed) window.scrollTo({ top: scrollPositions.get(view) || 0, behavior: "instant" });

  if (view === "lyrics") refreshLyricsSongs();
  if (view === "manage") loadManage();
  if (view === "trim") {
    refreshSongSelect(trimSongSelect, onTrimSongChange, soloCanciones);
    // Los videos exportados cambian qué recortes se pueden limpiar.
    cargarListaCanciones();
  }
  if (view === "studio") {
    refreshSongSelect(studioSongSelect, onStudioSongChange);
    loadVideoGallery();
  }
  if (view === "spotify" && !discoverLoaded) {
    setDiscoverLoaded(true);
    loadRecap();
  }
  return true;
}

navItems.forEach((btn) => {
  btn.addEventListener("click", () => activateView(btn.dataset.view));
});

export function activateFromHash() {
  const m = /^#view-([\w-]+)$/.exec(window.location.hash || "");
  if (m && activateView(m[1], { replace: true })) return;
  // Sin hash válido (p. ej. la URL base): vuelve a la última pestaña usada.
  const last = storedView();
  if (!m && last) activateView(last, { replace: true });
}

window.addEventListener("hashchange", activateFromHash);

// Un trabajo que termina cambia lo que muestran los selectores de la vista abierta.
window.addEventListener("music-lab:jobdone", () => {
  const view = document.body.dataset.activeView;
  if (view === "lyrics") refreshLyricsSongs();
  if (view === "manage") loadManage();
  if (view === "studio") loadVideoGallery();
});
