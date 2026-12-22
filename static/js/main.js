// ============================================================
// main.js — punto de entrada de la SPA.
//
// Los imports de ES modules son siempre hoisted; el código de
// inicialización que viene después se ejecuta una vez que todos
// los módulos han sido evaluados y sus efectos laterales
// (event listeners, DOM queries) completados.
// ============================================================

// --- Imports -------------------------------------------------------
import { init as initKaraoke } from "./karaoke.js";
import { audioPlayer, cargarListaCanciones } from "./player.js";
import { activateFromHash } from "./nav.js";
import { apiPost, setStatus, pollJob, renderProgress, hideProgress } from "./api.js";
import { enhanceSelect } from "./dropdown.js";

// Módulos con efectos laterales: registran listeners al ser evaluados.
import "./trim.js";
import "./studio.js";
import "./discover.js";
import "./visualizer.js";
import "./commands.js";
import { initActivity } from "./activity.js";
import { openLyricsFor } from "./lyrics.js";
import { activateView } from "./nav.js";
import { showToast } from "./ui.js";

// --- Inicialización ------------------------------------------------

// Conectar el motor de karaoke con los nodos del reproductor.
const karaokeStage = document.getElementById("karaokeStage");
const karaokeText  = document.getElementById("karaokeText");
initKaraoke(audioPlayer, karaokeStage, karaokeText);

// Mejorar los <select> del sistema para que coincidan con el diseño.
[
  document.getElementById("lyricsSongSelect"),
  document.getElementById("trimSongSelect"),
  document.getElementById("studioSongSelect"),
  document.getElementById("studioLanguage"),
  document.getElementById("studioModel"),
  document.getElementById("videoFontFamily"),
  document.getElementById("playlistSort"),
  document.getElementById("playbackSpeed"),
  document.getElementById("sleepTimer"),
].forEach(enhanceSelect);

// Cargar biblioteca de canciones y renderizar la playlist.
cargarListaCanciones();

// Activar la vista indicada por el hash (ej. /#view-spotify tras OAuth).
activateFromHash();

// Recuperar las tareas que ya estaban en marcha antes de recargar.
initActivity();

// Spotify devuelve aquí con ?spotify=… si no se pudo completar el acceso.
{
  const params = new URLSearchParams(location.search);
  const outcome = params.get("spotify");
  if (outcome) {
    const messages = {
      denegado: "No se conectó Spotify: cancelaste el permiso.",
      caducado: "El inicio de sesión caducó. Vuelve a intentarlo.",
      error: "Spotify no completó el inicio de sesión. Vuelve a intentarlo.",
    };
    showToast(messages[outcome] || messages.error);
    history.replaceState(null, "", location.pathname + location.hash);
  }
}

// En Windows y Linux el atajo es Ctrl, no ⌘.
if (!/mac|iphone|ipad/i.test(navigator.userAgentData?.platform || navigator.platform || "")) {
  document.querySelectorAll("[data-mod]").forEach((node) => {
    node.textContent = node.textContent.replace("⌘", "Ctrl ");
  });
}

// --- Download form -------------------------------------------------
// No justifica un módulo propio por su bajo volumen.

const downloadForm   = document.getElementById("downloadForm");
const downloadStatus = document.getElementById("downloadStatus");
const downloadSubmit = document.getElementById("downloadSubmit");

downloadForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const url    = document.getElementById("downloadUrl").value.trim();
  const nombre = document.getElementById("downloadName").value.trim();
  if (!url) return;
  downloadSubmit.disabled = true;
  setStatus(downloadStatus, "Descargando... esto puede tardar un momento.");
  try {
    const { job_id } = await apiPost("/api/descargar", {
      url,
      nombre: nombre || null,
    });
    pollJob(job_id, {
      onTick: (job) => renderProgress("download", job),
      onDone: (data) => {
        hideProgress("download");
        const nombre = data.stem || data.archivo;
        setStatus(
          downloadStatus,
          data.ya_existia ? `«${nombre}» ya estaba en tu biblioteca.` : `Descargada: ${nombre}. ` + (data.letra
            ? "Su letra se añadió automáticamente."
            : "No se encontró su letra en el catálogo; puedes escribirla en «Letras»."),
          "ok"
        );
        if (!data.letra && !data.ya_existia && data.stem) {
          const write = document.createElement("button");
          write.type = "button";
          write.className = "status-action";
          write.textContent = "Escribir letra";
          write.addEventListener("click", () => { activateView("lyrics"); openLyricsFor(data.stem); });
          downloadStatus.append(" ", write);
        }
        downloadForm.reset();
        downloadSubmit.disabled = false;
        cargarListaCanciones();
      },
      onError: (error) => {
        hideProgress("download");
        setStatus(downloadStatus, `Error: ${error}`, "error");
        downloadSubmit.disabled = false;
      },
    });
  } catch (err) {
    setStatus(downloadStatus, `Error: ${err.message}`, "error");
    downloadSubmit.disabled = false;
  }
});
