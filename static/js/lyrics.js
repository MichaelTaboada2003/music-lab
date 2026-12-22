// ============================================================
// lyrics.js — vista "Letras": ver y editar la letra de una canción
//   o de un recorte guardado desde la vista "Recortar".
// ============================================================

import { apiGet, apiPost, setStatus, refreshSongSelect } from "./api.js";
import { biblioteca, cargarListaCanciones, playStem } from "./player.js";
import { downloadFrom } from "./ui.js";

export const lyricsSongSelect = document.getElementById("lyricsSongSelect");
const lyricsTextarea = document.getElementById("lyricsTextarea");
const lyricsSaveBtn = document.getElementById("lyricsSaveBtn");
const lyricsFindBtn = document.getElementById("lyricsFindBtn");
const lyricsStatus = document.getElementById("lyricsStatus");
const kindInputs = document.querySelectorAll('input[name="lyricsSongKind"]');
const lyricsSongLabel = document.getElementById("lyricsSongLabel");

const lyricsStats = document.getElementById("lyricsStats");
const lyricsDirty = document.getElementById("lyricsDirty");
const lyricsCleanBtn = document.getElementById("lyricsCleanBtn");
const lyricsPlayBtn = document.getElementById("lyricsPlayBtn");
const lyricsExport = document.getElementById("lyricsExport");
const lyricsExportHint = document.getElementById("lyricsExportHint");

// Texto tal como está en el servidor: lo que difiera de él está sin guardar.
let guardado = "";
let stemActual = "";
// Lo escrito y no guardado de cada canción: cambiar en el selector no lo pierde.
const borradores = new Map();

const _sinGuardar = () => Boolean(stemActual) && lyricsTextarea.value.trim() !== guardado.trim();

function _renderEditor() {
  const texto = lyricsTextarea.value;
  const versos = texto.split("\n").filter((linea) => linea.trim()).length;
  const estrofas = texto.split(/\n\s*\n/).filter((bloque) => bloque.trim()).length;
  const palabras = texto.split(/\s+/).filter(Boolean).length;
  [["versos", versos], ["estrofas", estrofas], ["palabras", palabras]].forEach(([clave, valor]) => {
    lyricsStats.querySelector(`[data-stat="${clave}"]`).textContent = valor.toLocaleString("es");
  });
  const pendiente = _sinGuardar();
  lyricsDirty.hidden = !pendiente;
  lyricsSaveBtn.disabled = !stemActual || !pendiente || !texto.trim();
  lyricsCleanBtn.disabled = !texto.trim() || _limpiar(texto) === texto;
  const cancion = biblioteca.find((item) => item.stem === stemActual);
  const exportable = Boolean(cancion?.tiene_sync) && !pendiente;
  lyricsExport.querySelectorAll("button").forEach((boton) => { boton.disabled = !exportable; });
  lyricsExportHint.textContent = exportable
    ? "Con los tiempos del karaoke, para otro reproductor o editor de video."
    : cancion?.tiene_sync ? "Guarda los cambios para exportar la letra con tiempos."
      : "Disponible cuando la canción esté sincronizada.";
  lyricsPlayBtn.disabled = !cancion || cancion.kind === "clip";
}

/** Quita lo que traen las letras copiadas de la web y no se canta. */
function _limpiar(texto) {
  return texto
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((linea) => linea
      .replace(/\[\d+:\d+(?:[.:]\d+)?\]/g, "") // tiempos de un .lrc
      .replace(/^\s*[[(](?:verso?|verse|coro|chorus|estribillo|hook|intro|outro|puente|bridge|pre-?coro|pre-?chorus|refr[aá]n|interludio|instrumental)\b[^\])]*[\])]\s*:?\s*$/i, "")
      .replace(/\s+/g, " ")
      .trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function _guardarBorrador() {
  if (!stemActual) return;
  if (_sinGuardar()) borradores.set(stemActual, lyricsTextarea.value);
  else borradores.delete(stemActual);
}

lyricsTextarea.addEventListener("input", () => { _guardarBorrador(); _renderEditor(); });
lyricsCleanBtn.addEventListener("click", () => {
  lyricsTextarea.value = _limpiar(lyricsTextarea.value);
  _guardarBorrador();
  _renderEditor();
  setStatus(lyricsStatus, "Texto limpio. Revísalo y guarda los cambios.");
});
lyricsPlayBtn.addEventListener("click", () => playStem(stemActual));
lyricsExport.addEventListener("click", (event) => {
  const formato = event.target.closest("[data-format]")?.dataset.format;
  if (formato) downloadFrom(`/api/karaoke/${encodeURIComponent(stemActual)}/exportar?formato=${formato}`);
});
// ⌘S / Ctrl+S guarda la letra en vez de la página.
document.addEventListener("keydown", (event) => {
  if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "s") return;
  if (document.body.dataset.activeView !== "lyrics") return;
  event.preventDefault();
  if (!lyricsSaveBtn.disabled) lyricsSaveBtn.click();
});
window.addEventListener("beforeunload", (event) => {
  if (borradores.size) event.preventDefault();
});
window.addEventListener("music-lab:library", _renderEditor);

/** "song" (canciones completas) o "clip" (recortes). */
function selectedKind() {
  return document.querySelector('input[name="lyricsSongKind"]:checked')?.value || "song";
}

/** Rellena el selector con la mitad de la biblioteca que toca. El backend
 *  marca cada canción con kind: "song" | "clip" (ver library_metadata). */
export function refreshLyricsSongs() {
  const kind = selectedKind();
  lyricsSongLabel.textContent = kind === "clip" ? "Recorte" : "Canción";
  return refreshSongSelect(
    lyricsSongSelect,
    onLyricsSongChange,
    (cancion) => (cancion.kind || "song") === kind
  );
}

export async function onLyricsSongChange() {
  _guardarBorrador();
  const stem = lyricsSongSelect.value;
  stemActual = stem;
  lyricsTextarea.disabled = !stem;
  if (!stem) {
    guardado = "";
    lyricsTextarea.value = "";
    _renderEditor();
    lyricsFindBtn.disabled = true;
    setStatus(
      lyricsStatus,
      selectedKind() === "clip"
        ? "Todavía no tienes recortes. Crea uno en la sección «Recortar»."
        : "No hay canciones en tu biblioteca."
    );
    return;
  }
  // Hasta que llegue la respuesta no hay nada que comparar ni que guardar.
  guardado = "";
  lyricsTextarea.value = "";
  _renderEditor();
  lyricsFindBtn.disabled = false;
  try {
    const data = await apiGet(`/api/letra/${encodeURIComponent(stem)}`);
    // Si se cambió de canción mientras llegaba, esta respuesta ya no aplica.
    if (lyricsSongSelect.value !== stem) return;
    guardado = data.texto || "";
    const borrador = borradores.get(stem);
    lyricsTextarea.value = borrador ?? guardado;
    _renderEditor();
    setStatus(
      lyricsStatus,
      borrador !== undefined ? "Recuperamos los cambios que no habías guardado."
        : data.existe ? "" : "Esta canción todavía no tiene letra guardada."
    );
  } catch (e) {
    setStatus(lyricsStatus, `Error: ${e.message}`, "error");
  }
}

kindInputs.forEach((input) => input.addEventListener("change", refreshLyricsSongs));
lyricsSongSelect.addEventListener("change", onLyricsSongChange);

/** Abre la vista con una canción o recorte ya elegido (desde «Recortar»). */
export async function openLyricsFor(stem, kind = "song") {
  const input = [...kindInputs].find((item) => item.value === kind);
  if (input) input.checked = true;
  await refreshLyricsSongs();
  if (![...lyricsSongSelect.options].some((option) => option.value === stem)) return;
  lyricsSongSelect.value = stem;
  lyricsSongSelect.dispatchEvent(new Event("change", { bubbles: true }));
}

async function _saveLyrics(stem, message = "Letra guardada.") {
  const texto = lyricsTextarea.value;
  lyricsSaveBtn.disabled = true;
  try {
    const result = await apiPost(`/api/letra/${encodeURIComponent(stem)}`, { texto });
    if (stem === stemActual) guardado = texto;
    borradores.delete(stem);
    const karaoke = result.cache_invalidada
      ? " Cambiaron las palabras: vuelve a sincronizarla en «Video» para recuperar el karaoke."
      : result.sync_conservada ? " El karaoke conserva sus tiempos." : "";
    setStatus(lyricsStatus, message + karaoke, "ok");
    cargarListaCanciones();
    // Refrescar el select del estudio para que aparezca la marca · letra
    const { studioSongSelect } = await import("./studio.js");
    refreshSongSelect(studioSongSelect);
  } catch (e) {
    setStatus(lyricsStatus, `Error: ${e.message}`, "error");
  } finally {
    _renderEditor();
  }
}

lyricsSaveBtn.addEventListener("click", () => {
  const stem = lyricsSongSelect.value;
  if (stem) _saveLyrics(stem);
});

lyricsFindBtn.addEventListener("click", async () => {
  const stem = lyricsSongSelect.value;
  if (!stem) return;
  const teniaTexto = Boolean(lyricsTextarea.value.trim());
  lyricsFindBtn.disabled = true;
  setStatus(lyricsStatus, "Buscando la letra en el catálogo…");
  try {
    const found = await apiPost(`/api/letra/${encodeURIComponent(stem)}/buscar`);
    if (lyricsSongSelect.value !== stem) return;
    if (!found.encontrada) {
      setStatus(lyricsStatus, "El catálogo no tiene esta letra. Revisa el título y el artista en la ficha de la canción, o escríbela a mano.", "error");
      return;
    }
    const origen = [found.titulo, found.artista].filter(Boolean).join(" — ");
    lyricsTextarea.value = found.texto;
    _guardarBorrador();
    _renderEditor();
    if (teniaTexto) {
      // Había una letra escrita: no se pisa en disco sin que la revises.
      setStatus(lyricsStatus, `Letra encontrada (${origen}). Sustituye a la que había: revísala y pulsa «Guardar letra».`);
    } else {
      await _saveLyrics(stem, `Letra encontrada y guardada (${origen}).`);
    }
  } catch (e) {
    setStatus(lyricsStatus, `Error: ${e.message}`, "error");
  } finally {
    lyricsFindBtn.disabled = !lyricsSongSelect.value;
  }
});

_renderEditor();
