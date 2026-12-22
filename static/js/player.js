// ============================================================
// player.js — reproductor de audio, playlist, buscador y
//             carga de letras en el reproductor.
// ============================================================

import { apiGet, apiPost, getLibrary, pollJob, refreshSongSelect, waitForJob } from "./api.js";
import { formatClock, normalizeText } from "./format.js";
import { downloadFrom, el, showToast } from "./ui.js";
import {
  showKaraoke,
  showPlainLyrics,
  resetKaraoke,
} from "./karaoke.js";

// ---- Estado mutable (leído también por studio.js y discover.js) --------
// `canciones` es lo que suena en el reproductor: solo temas completos.
// `biblioteca` incluye además los recortes, que se gestionan en «Recortar».
export let canciones = [];
export let biblioteca = [];

const _collator = new Intl.Collator("es", { sensitivity: "base", numeric: true });
const _byTitle = (a, b) => _collator.compare(a.title || a.stem, b.title || b.stem);
const SONG_SORTERS = {
  title: _byTitle,
  // Las que no tienen artista van al final.
  artist: (a, b) => (a.artist ? 0 : 1) - (b.artist ? 0 : 1)
    || _collator.compare(a.artist || "", b.artist || "") || _byTitle(a, b),
  recent: (a, b) => (b.agregada || 0) - (a.agregada || 0),
  duration: (a, b) => (a.segundos || 0) - (b.segundos || 0),
};

/** El orden elegido es también el orden en que suenan las canciones. */
function _setLibrary(all) {
  biblioteca = all || [];
  canciones = biblioteca
    .filter((song) => (song.kind || "song") !== "clip")
    .sort(SONG_SORTERS[sortMode] || SONG_SORTERS.title);
  window.dispatchEvent(new CustomEvent("music-lab:library"));
}
export let indiceActual = 0;

// ---- DOM refs ---------------------------------------------------------------
export const audioPlayer = document.getElementById("audioPlayer");
const progressBar = document.querySelector(".progress");
const progressBarContainer = document.querySelector(".progress-bar");
export const prevBtn = document.getElementById("prevBtn");
export const nextBtn = document.getElementById("nextBtn");
export const playBtn = document.getElementById("playBtn");
const currentSongTitle = document.getElementById("currentSongTitle");
const currentArtistName = document.getElementById("currentArtistName");
const volumeSlider = document.querySelector(".volume-slider");
const npArtwork = document.getElementById("npArtwork");
const npArtworkImage = document.getElementById("npArtworkImage");
const artworkMonogram = document.getElementById("artworkMonogram");
const npTrackStatus = document.getElementById("npTrackStatus");
const libraryCount = document.getElementById("libraryCount");
const lyricsMode = document.getElementById("lyricsMode");
const miniPlayer = document.getElementById("miniPlayer");

// En la vista Reproductor el mini-reproductor solo hace falta cuando los
// controles principales quedan fuera de pantalla (p. ej. al bajar por la
// biblioteca). Esta clase la activa un observador sobre el botón de play.
const mainPlayButton = document.getElementById("playBtn");
if (mainPlayButton && "IntersectionObserver" in window) {
  new IntersectionObserver(([entry]) => {
    document.body.classList.toggle("player-controls-hidden", !entry.isIntersecting);
  }).observe(mainPlayButton);
}
const miniArtworkImage = document.getElementById("miniArtworkImage");
const miniArtworkFallback = document.getElementById("miniArtworkFallback");
const miniSongTitle = document.getElementById("miniSongTitle");
const miniArtistName = document.getElementById("miniArtistName");
const miniPlayBtn = document.getElementById("miniPlayBtn");
const soundcheckPanel = document.getElementById("soundcheckPanel");
const soundcheckDetail = document.getElementById("soundcheckDetail");
const soundcheckBtn = document.getElementById("soundcheckBtn");
const playerTools = document.getElementById("playerTools");
const metadataTitle = document.getElementById("metadataTitle");
const metadataArtist = document.getElementById("metadataArtist");
const metadataSaveBtn = document.getElementById("metadataSaveBtn");
const metadataStatus = document.getElementById("metadataStatus");
const coverModalOpenBtn = document.getElementById("coverModalOpenBtn");
const coverDialog = document.getElementById("coverDialog");
const coverDialogCloseBtn = document.getElementById("coverDialogCloseBtn");
const coverDialogQuery = document.getElementById("coverDialogQuery");
const coverDialogSearchBtn = document.getElementById("coverDialogSearchBtn");
const coverDialogResults = document.getElementById("coverDialogResults");
const coverDialogFileInput = document.getElementById("coverDialogFileInput");
const coverDialogAutoBtn = document.getElementById("coverDialogAutoBtn");
const coverDialogStatus = document.getElementById("coverDialogStatus");
const karaokeModeBtn = document.getElementById("karaokeModeBtn");
const karaokeModeLabel = document.getElementById("karaokeModeLabel");
const karaokeModeDetail = document.getElementById("karaokeModeDetail");
const karaokeModeControl = document.getElementById("karaokeModeControl");

let isDragging = false;
let newTime = 0;
let libraryLoaded = false;

// ---- Preferencias persistentes ---------------------------------------------
const STORE = {
  volume: "music-lab:volume",
  shuffle: "music-lab:shuffle",
  repeat: "music-lab:repeat",
  session: "music-lab:session",
  sort: "music-lab:sort",
  speed: "music-lab:speed",
  lyricSize: "music-lab:lyric-size",
};

function _read(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function _write(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Almacenamiento bloqueado: las preferencias duran lo que la pestaña.
  }
}

let shuffleOn = _read(STORE.shuffle, false) === true;
// "all" repite la biblioteca (comportamiento histórico), "one" la canción.
let repeatMode = ["off", "all", "one"].includes(_read(STORE.repeat, "all")) ? _read(STORE.repeat, "all") : "all";
const shuffleHistory = [];
// Aleatorio sin repeticiones: se baraja la biblioteca y se recorre entera.
let shuffleBag = [];
let sortMode = _read(STORE.sort, "title");
let libraryFilter = "all";
// "Reproducir a continuación": stems pendientes y a dónde volver después.
const queue = [];
let queueReturn = null;
// Posición a restaurar cuando cargue la canción de la sesión anterior.
let pendingSeek = null;

// Versión de portada por canción: solo cambia cuando el usuario la sustituye,
// así el navegador reutiliza la imagen en vez de volver a pedirla en cada
// cambio de pista.
const coverVersions = new Map();

/** URL de la portada; con `size` pide una miniatura en vez de la imagen entera. */
export function coverUrl(song, size) {
  const params = new URLSearchParams();
  if (size) params.set("size", size);
  if (coverVersions.has(song.stem)) params.set("v", coverVersions.get(song.stem));
  const query = params.toString();
  return `/api/canciones/${encodeURIComponent(song.stem)}/cover${query ? `?${query}` : ""}`;
}
let soundcheckStem = null;
let playbackMode = "original";
let preparingInstrumental = false;
let karaokeModeError = "";

export const playIcon = `<svg viewBox="0 0 24 24" fill="currentColor" width="24" height="24" aria-hidden="true"><path d="M8 5.6v12.8a1 1 0 0 0 1.53.85l10.2-6.4a1 1 0 0 0 0-1.7L9.53 4.75A1 1 0 0 0 8 5.6Z"></path></svg>`;
export const pauseIcon = `<svg viewBox="0 0 24 24" fill="currentColor" width="24" height="24" aria-hidden="true"><rect x="6" y="5" width="4.2" height="14" rx="1.2"></rect><rect x="13.8" y="5" width="4.2" height="14" rx="1.2"></rect></svg>`;

const karaokeStage = document.getElementById("karaokeStage");
const karaokeText = document.getElementById("karaokeText");

// ---- API pública ------------------------------------------------------------

export async function cargarListaCanciones({ fresh = false } = {}) {
  // Tras la primera carga, refrescar no debe reiniciar la canción que suena
  // (pasaba al terminar una descarga o guardar un recorte).
  if (libraryLoaded) {
    try {
      await refreshLibrary({ fresh });
    } catch (e) {
      console.error("Error actualizando canciones:", e);
    }
    return;
  }
  try {
    const data = await getLibrary();
    _setLibrary(data.canciones);
    libraryLoaded = true;
    librarySignature = JSON.stringify(data.canciones);
    const session = _read(STORE.session, null);
    const restored = session ? canciones.findIndex((song) => song.stem === session.stem) : -1;
    if (restored >= 0) {
      indiceActual = restored;
      if (Number.isFinite(session.time) && session.time > 3) pendingSeek = session.time;
    }
    if (canciones.length > 0) cargarCancion(indiceActual);
    renderPlaylist();
  } catch (e) {
    console.error("Error obteniendo canciones:", e);
    _renderLibraryError();
  }
}

/** Vuelve a leer la biblioteca sin interrumpir la canción en curso, salvo que
 *  haya sido eliminada (en ese caso se detiene y se carga la primera). */
let librarySignature = "";

export async function refreshLibrary({ fresh = false } = {}) {
  const before = canciones[indiceActual];
  const currentStem = before?.stem;
  const data = await getLibrary({ fresh });
  const signature = JSON.stringify(data.canciones);
  // Nada cambió: no se reconstruyen las filas ni se pierde el foco o el scroll.
  if (libraryLoaded && signature === librarySignature) return;
  librarySignature = signature;
  _setLibrary(data.canciones);
  libraryLoaded = true;
  shuffleHistory.length = 0;
  shuffleBag = [];
  const index = canciones.findIndex((song) => song.stem === currentStem);
  if (index >= 0) {
    indiceActual = index;
    const now = canciones[index];
    _renderKaraokeMode();
    // La letra de lo que suena llegó, cambió o se borró desde otra vista.
    if (before.tiene_letra !== now.tiene_letra || before.tiene_sync !== now.tiene_sync) {
      _loadPlayerLyrics(now);
    }
  } else {
    audioPlayer.pause();
    indiceActual = 0;
    cargarCancion(0);
  }
  renderPlaylist();
}

/** Carga la canción `index` y, salvo que se pida lo contrario, la reproduce. */
export function playIndex(index, { autoplay = true } = {}) {
  if (!canciones.length) return;
  indiceActual = ((index % canciones.length) + canciones.length) % canciones.length;
  pendingSeek = null;
  cargarCancion(indiceActual);
  _markActiveSong();
  if (autoplay) _play();
}

export function playStem(stem) {
  const index = canciones.findIndex((song) => song.stem === stem);
  if (index >= 0) playIndex(index);
}

function _play() {
  // play() rechaza si el navegador exige un gesto o si se cambia de pista
  // antes de que cargue; no es un error que deba llegar a la consola.
  audioPlayer.play()?.catch(() => {});
}

export function togglePlay() {
  if (!audioPlayer.getAttribute("src")) return;
  if (audioPlayer.paused) _play();
  else audioPlayer.pause();
}

const LIBRARY_FILTERS = {
  all: () => true,
  favorites: (song) => song.favorita,
  karaoke: (song) => song.tiene_sync,
  pending: (song) => !song.tiene_letra,
};
const _indexOf = (stem) => canciones.findIndex((song) => song.stem === stem);

/** Índices entre los que se mueve "siguiente": la lista filtrada, si hay filtro. */
function _playOrder() {
  const all = canciones.map((_, index) => index);
  const order = all.filter((index) => LIBRARY_FILTERS[libraryFilter](canciones[index]));
  return order.length ? order : all;
}

function _nextShuffled() {
  const order = _playOrder();
  shuffleBag = shuffleBag.filter((stem) => order.includes(_indexOf(stem)));
  if (!shuffleBag.length) {
    shuffleBag = order.filter((index) => index !== indiceActual).map((index) => canciones[index].stem);
    for (let i = shuffleBag.length - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.random() * (i + 1));
      [shuffleBag[i], shuffleBag[j]] = [shuffleBag[j], shuffleBag[i]];
    }
  }
  return shuffleBag.length ? _indexOf(shuffleBag.pop()) : indiceActual;
}

export function playNext() {
  if (!canciones.length) return;
  while (queue.length) {
    const index = _indexOf(queue.shift());
    if (index < 0) continue; // se borró mientras esperaba
    queueReturn ??= canciones[indiceActual]?.stem ?? null;
    playIndex(index);
    _renderQueue();
    return;
  }
  // Agotada la cola, se retoma la lista donde se dejó.
  const resume = queueReturn === null ? -1 : _indexOf(queueReturn);
  const from = resume >= 0 ? resume : indiceActual;
  queueReturn = null;
  if (shuffleOn && canciones.length > 1) {
    shuffleHistory.push(canciones[indiceActual].stem);
    if (shuffleHistory.length > 200) shuffleHistory.shift();
    playIndex(_nextShuffled());
    return;
  }
  const order = _playOrder();
  playIndex(order.find((index) => index > from) ?? order[0]);
}

/** Pone una canción justo después de la actual sin cortar lo que suena. */
export function queueNext(stem) {
  const song = canciones[_indexOf(stem)];
  if (!song) return;
  queue.push(stem);
  _renderQueue();
  showToast(queue.length === 1
    ? `A continuación: ${song.title || song.stem}`
    : `En cola (${queue.length}): ${song.title || song.stem}`);
}

function _renderQueue() {
  playlistDiv.querySelectorAll(".song-item").forEach((item) => {
    const position = queue.indexOf(canciones[Number(item.dataset.index)]?.stem);
    const button = item.querySelector(".song-queue");
    if (!button) return;
    button.classList.toggle("is-on", position >= 0);
    button.dataset.position = position >= 0 ? position + 1 : "";
  });
}

export function playPrevious() {
  if (!canciones.length) return;
  // Como en cualquier reproductor: pasado el arranque, "anterior" reinicia.
  if (audioPlayer.currentTime > 4) {
    audioPlayer.currentTime = 0;
    return;
  }
  if (shuffleOn && shuffleHistory.length) {
    const index = _indexOf(shuffleHistory.pop());
    if (index >= 0) { playIndex(index); return; }
  }
  const order = _playOrder();
  playIndex(order.findLast((index) => index < indiceActual) ?? order[order.length - 1]);
}

export function seekBy(seconds) {
  if (!Number.isFinite(audioPlayer.duration)) return;
  audioPlayer.currentTime = Math.min(
    Math.max(0, audioPlayer.currentTime + seconds), Math.max(0, audioPlayer.duration - 0.2));
}

export function cargarCancion(index) {
  const cancion = canciones[index];
  if (!cancion) {
    audioPlayer.removeAttribute("src");
    audioPlayer.load();
    _renderTime();
    currentSongTitle.textContent = "Sin canción";
    currentArtistName.textContent = "Artista";
    _setArtwork(null);
    _syncMiniPlayer(null);
    soundcheckStem = null;
    window.dispatchEvent(
      new CustomEvent("music-lab:songchange", {
        detail: { title: "Music Lab Ambient" },
      })
    );
    _setTrackGain(0);
    _renderSoundcheck(null);
    _renderMetadata(null);
    _resetKaraokeMode();
    _loadPlayerLyrics(null);
    return;
  }
  currentSongTitle.textContent = cancion.title || cancion.stem;
  currentArtistName.textContent = cancion.artist || "";
  _setArtwork(cancion);
  _syncMiniPlayer(cancion);
  _resetKaraokeMode();
  audioPlayer.src = `/canciones/${encodeURIComponent(cancion.nombre)}`;
  _renderTime();
  _updateMediaSession(cancion);
  _saveSession(0);
  _announceSong(cancion);
  _setTrackGain(0);
  _loadSoundcheck(cancion);
  _renderMetadata(cancion);
  _loadPlayerLyrics(cancion);
}

function _announceSong(song) {
  window.dispatchEvent(
    new CustomEvent("music-lab:songchange", {
      detail: {
        title: song.title || song.stem,
        artist: song.artist || "",
        filename: song.nombre,
        stem: song.stem,
        coverUrl: coverUrl(song),
      },
    })
  );
}

function _instrumentalSource(song) {
  if (song && song.pista_url) {
    return song.pista_url;
  }
  return `/vocals/${encodeURIComponent(song.stem)}.instrumental.flac`;
}

function _resetKaraokeMode() {
  playbackMode = "original";
  preparingInstrumental = false;
  karaokeModeError = "";
  _renderKaraokeMode();
}

function _renderKaraokeMode() {
  if (!karaokeModeBtn || !karaokeModeLabel || !karaokeModeDetail) return;
  const song = canciones[indiceActual];
  const hasSong = Boolean(song);
  const hasInstrumental = Boolean(song?.tiene_pista);
  const active = playbackMode === "instrumental";

  karaokeModeControl?.classList.toggle("is-active", active);
  karaokeModeControl?.classList.toggle("is-preparing", preparingInstrumental);
  karaokeModeBtn.disabled = !hasSong || preparingInstrumental;
  karaokeModeBtn.setAttribute("aria-pressed", String(active));

  if (!hasSong) {
    karaokeModeLabel.textContent = "Sin canción";
    karaokeModeDetail.textContent = "Elige una canción";
  } else if (preparingInstrumental) {
    karaokeModeLabel.textContent = "Preparando";
    karaokeModeDetail.textContent = "Separando voz e instrumental...";
  } else if (active) {
    karaokeModeLabel.textContent = "Desactivar";
    karaokeModeDetail.textContent = "Instrumental sin voz";
  } else if (karaokeModeError) {
    karaokeModeLabel.textContent = "Reintentar";
    karaokeModeDetail.textContent = karaokeModeError;
  } else {
    karaokeModeLabel.textContent = hasInstrumental ? "Activar" : "Preparar";
    karaokeModeDetail.textContent = hasInstrumental ? "Pista original" : "Se prepara una sola vez";
  }
}

function _swapPlaybackSource(song, mode) {
  const currentTime = audioPlayer.currentTime || 0;
  const wasPlaying = !audioPlayer.paused;
  const source = mode === "instrumental"
    ? _instrumentalSource(song)
    : `/canciones/${encodeURIComponent(song.nombre)}`;

  return new Promise((resolve, reject) => {
    const events = new AbortController();
    const once = { signal: events.signal };
    // Si se cambia de canción a mitad, esta carga ya no debe tocar nada.
    window.addEventListener("music-lab:songchange", () => { events.abort(); resolve(); }, once);
    audioPlayer.addEventListener("error", () => {
      events.abort();
      reject(new Error("no se pudo abrir la pista"));
    }, once);
    const restorePlayback = async () => {
      events.abort();
      if (Number.isFinite(audioPlayer.duration)) {
        audioPlayer.currentTime = Math.min(currentTime, Math.max(0, audioPlayer.duration - 0.05));
      }
      if (wasPlaying) {
        try {
          await audioPlayer.play();
        } catch {
          // La interfaz conserva el estado; el navegador puede requerir un nuevo gesto.
        }
      }
      resolve();
    };
    audioPlayer.addEventListener("loadedmetadata", restorePlayback, once);
    audioPlayer.src = source;
    audioPlayer.load();
  });
}

async function _toggleKaraokeMode() {
  const song = canciones[indiceActual];
  if (!song || preparingInstrumental) return;

  if (playbackMode === "instrumental") {
    playbackMode = "original";
    _renderKaraokeMode();
    await _swapPlaybackSource(song, playbackMode);
    return;
  }

  if (!song.tiene_pista) {
    karaokeModeError = "";
    preparingInstrumental = true;
    _renderKaraokeMode();
    try {
      const result = await apiPost(`/api/karaoke/${encodeURIComponent(song.stem)}/pista`);
      if (!result.lista) {
        await waitForJob(result.job_id, (job) => {
          if (canciones[indiceActual]?.stem !== song.stem) return;
          const pct = job.progress?.pct;
          karaokeModeDetail.textContent = job.queued
            ? "En cola, espera a la tarea anterior"
            : `Separando voz e instrumental${pct ? ` · ${Math.round(pct)}%` : ""}`;
        });
      }
      if (canciones[indiceActual]?.stem !== song.stem) return;
      song.tiene_pista = true;
    } catch (error) {
      if (canciones[indiceActual]?.stem === song.stem) {
        karaokeModeError = `No se pudo preparar: ${error.message || error}`;
      }
      return;
    } finally {
      preparingInstrumental = false;
      _renderKaraokeMode();
    }
  }

  if (canciones[indiceActual]?.stem !== song.stem) return;
  playbackMode = "instrumental";
  _renderKaraokeMode();
  try {
    await _swapPlaybackSource(song, playbackMode);
  } catch (error) {
    // El archivo se borró o está dañado: se vuelve a la pista original.
    playbackMode = "original";
    song.tiene_pista = false;
    karaokeModeError = `Error: ${error.message}`;
    _renderKaraokeMode();
    await _swapPlaybackSource(song, playbackMode).catch(() => {});
  }
}

function _renderMetadata(cancion) {
  if (!playerTools || !metadataTitle || !metadataArtist || !metadataSaveBtn) return;
  playerTools.open = false;
  metadataStatus.textContent = "";
  metadataTitle.value = cancion?.title || "";
  metadataArtist.value = cancion?.artist || "";
  metadataSaveBtn.disabled = !cancion;
}

function _hashString(value) {
  let hash = 0;
  for (let i = 0; i < value.length; i += 1) {
    hash = (hash << 5) - hash + value.charCodeAt(i);
    hash |= 0;
  }
  return Math.abs(hash);
}

function _initials(song) {
  const source = song?.title || song?.stem || "Music Lab";
  return source
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase();
}

function _setTrackPalette(red, green, blue) {
  const root = document.documentElement.style;
  root.setProperty("--track-primary-rgb", `${red}, ${green}, ${blue}`);
  root.setProperty("--track-primary", `rgb(${red}, ${green}, ${blue})`);
  root.setProperty("--track-primary-soft", `rgba(${red}, ${green}, ${blue}, 0.16)`);
  root.setProperty("--track-primary-glow", `rgba(${red}, ${green}, ${blue}, 0.30)`);
}

function _setFallbackPalette(song) {
  const hue = _hashString(`${song?.title || "Music Lab"}:${song?.artist || ""}`) % 360;
  const color = `hsl(${hue} 82% 58%)`;
  document.documentElement.style.setProperty("--art-hue", hue);
  document.documentElement.style.setProperty("--track-primary", color);
  document.documentElement.style.setProperty("--track-primary-soft", `hsl(${hue} 82% 58% / 0.16)`);
  document.documentElement.style.setProperty("--track-primary-glow", `hsl(${hue} 82% 58% / 0.30)`);
}

function _colorDistance(a, b) {
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

function _sampleArtworkPalette(image) {
  const canvas = document.createElement("canvas");
  canvas.width = 28;
  canvas.height = 28;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (!context) return;
  try {
    context.drawImage(image, 0, 0, 28, 28);
    const pixels = context.getImageData(0, 0, 28, 28).data;
    const buckets = new Map();

    for (let i = 0; i < pixels.length; i += 4) {
      const color = [pixels[i], pixels[i + 1], pixels[i + 2]];
      const max = Math.max(...color);
      const min = Math.min(...color);
      const chroma = max - min;
      const luminance = color[0] * 0.2126 + color[1] * 0.7152 + color[2] * 0.0722;
      if (pixels[i + 3] < 220 || luminance < 28 || luminance > 238 || chroma < 22) continue;

      // Cuantizar evita que un degradado produzca decenas de tonos casi iguales.
      const key = color.map((channel) => Math.round(channel / 40) * 40).join(":");
      const bucket = buckets.get(key) || { sum: [0, 0, 0], weight: 0 };
      const weight = 1 + chroma / 80;
      bucket.sum[0] += color[0] * weight;
      bucket.sum[1] += color[1] * weight;
      bucket.sum[2] += color[2] * weight;
      bucket.weight += weight;
      buckets.set(key, bucket);
    }

    const candidates = [...buckets.values()]
      .sort((a, b) => b.weight - a.weight)
      .map((bucket) => bucket.sum.map((channel) => Math.round(channel / bucket.weight)));
    if (!candidates.length) return;

    const colors = [candidates[0]];
    for (const candidate of candidates.slice(1)) {
      if (colors.every((color) => _colorDistance(color, candidate) > 78)) colors.push(candidate);
      if (colors.length === 3) break;
    }
    while (colors.length < 3) {
      const base = colors[0];
      const offset = colors.length === 1 ? [36, -24, 58] : [-28, 48, 20];
      colors.push(base.map((channel, index) => Math.max(24, Math.min(238, channel + offset[index]))));
    }

    _setTrackPalette(...colors[0]);
    window.dispatchEvent(
      new CustomEvent("music-lab:artworkpalette", {
        detail: { colors, imageSrc: image.currentSrc || image.src },
      })
    );
  } catch {
    // El fallback determinista ya mantiene la identidad si el canvas no puede leer la imagen.
  }
}

function _setArtwork(song) {
  const initials = _initials(song);
  npArtwork?.classList.remove("track-change");
  requestAnimationFrame(() => npArtwork?.classList.add("track-change"));
  if (artworkMonogram) artworkMonogram.textContent = initials;
  if (miniArtworkFallback) miniArtworkFallback.textContent = initials;
  _setFallbackPalette(song);
  if (!npArtworkImage || !song) {
    npArtwork?.classList.remove("has-image");
    if (npArtworkImage) npArtworkImage.hidden = true;
    return;
  }
  npArtwork?.classList.remove("has-image");
  npArtworkImage.hidden = true;
  npArtworkImage.alt = `Carátula de ${song.title || song.stem}`;
  npArtworkImage.onload = () => {
    npArtworkImage.hidden = false;
    npArtwork?.classList.add("has-image");
    _sampleArtworkPalette(npArtworkImage);
  };
  npArtworkImage.onerror = () => {
    npArtworkImage.hidden = true;
    npArtwork?.classList.remove("has-image");
  };
  npArtworkImage.src = coverUrl(song);
}

/** La portada de `song` cambió en el servidor: se vuelve a pedir en el
 *  reproductor, el fondo ambiental y la lista. */
function _renderArtwork(song) {
  coverVersions.set(song.stem, Date.now());
  if (canciones[indiceActual]?.stem !== song.stem) return;
  _setArtwork(song);
  _updateMediaSession(song);
  _announceSong(song);
}

function _syncMiniPlayer(song) {
  if (!miniPlayer) return;
  miniPlayer.hidden = !song;
  if (!song) return;
  miniSongTitle.textContent = song.title || song.stem;
  miniArtistName.textContent = song.artist || "";
  miniArtworkImage.hidden = true;
  miniArtworkImage.alt = `Carátula de ${song.title || song.stem}`;
  miniArtworkImage.onload = () => { miniArtworkImage.hidden = false; };
  miniArtworkImage.onerror = () => { miniArtworkImage.hidden = true; };
  miniArtworkImage.src = coverUrl(song, 96);
  _updatePlaybackChrome();
}

function _updatePlaybackChrome() {
  const playing = !audioPlayer.paused && Boolean(audioPlayer.getAttribute("src"));
  npArtwork?.classList.toggle("playing", playing);
  document.body.classList.toggle("is-playing", playing);
  const song = canciones[indiceActual];
  document.title = playing && song
    ? `${song.title || song.stem}${song.artist ? ` · ${song.artist}` : ""} — Music Lab`
    : "Music Lab";
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = playing ? "playing" : "paused";
  // El icono sale siempre del estado real del audio: antes se cambiaba a mano
  // en cada botón y quedaba en "pausa" si play() era rechazado.
  playBtn.innerHTML = playing ? pauseIcon : playIcon;
  playBtn.setAttribute("aria-label", playing ? "Pausar" : "Reproducir");
  if (npTrackStatus) {
    npTrackStatus.textContent = playbackMode === "instrumental"
      ? (playing ? "Karaoke activo" : "Karaoke listo")
      : (playing ? "Reproduciendo" : "En pausa");
  }
  if (miniPlayBtn) {
    miniPlayBtn.innerHTML = playing ? pauseIcon : playIcon;
    miniPlayBtn.setAttribute("aria-label", playing ? "Pausar" : "Reproducir");
  }
}

function _setTrackGain(gainDb) {
  window.dispatchEvent(
    new CustomEvent("music-lab:trackgain", { detail: { gainDb } })
  );
}

function _formatGain(gainDb) {
  const gain = Number(gainDb) || 0;
  return `${gain >= 0 ? "+" : ""}${gain.toFixed(1)} dB`;
}

function _renderSoundcheck(analysis) {
  if (!soundcheckPanel || !soundcheckDetail || !soundcheckBtn) return;
  if (!analysis) {
    soundcheckDetail.textContent = "Sin calibrar";
    soundcheckBtn.textContent = "Analizar";
    soundcheckBtn.disabled = !soundcheckStem;
    return;
  }
  soundcheckDetail.textContent = `${_formatGain(analysis.gain_db)} · ${analysis.integrated_lufs.toFixed(1)} LUFS`;
  soundcheckBtn.textContent = "Reanalizar";
  soundcheckBtn.disabled = false;
}

async function _loadSoundcheck(cancion) {
  soundcheckStem = cancion.stem;
  _renderSoundcheck(null);
  try {
    const data = await apiGet(`/api/audio-calidad/${encodeURIComponent(cancion.stem)}`);
    if (soundcheckStem !== cancion.stem || !data.existe) return;
    _setTrackGain(data.datos.gain_db);
    _renderSoundcheck(data.datos);
  } catch {
    // Soundcheck es opcional: el reproductor sigue funcionando sin análisis.
  }
}

soundcheckBtn?.addEventListener("click", async () => {
  const stem = soundcheckStem;
  if (!stem) return;
  soundcheckBtn.disabled = true;
  soundcheckDetail.textContent = "Midiendo volumen...";
  try {
    const { job_id } = await apiPost(`/api/audio-calidad/${encodeURIComponent(stem)}`);
    pollJob(job_id, {
      onTick: (job) => {
        if (soundcheckStem === stem) soundcheckDetail.textContent = job.progress?.phase || "Midiendo volumen...";
      },
      onDone: (analysis) => {
        if (soundcheckStem === stem) {
          _setTrackGain(analysis.gain_db);
          _renderSoundcheck(analysis);
        }
      },
      onError: (error) => {
        if (soundcheckStem === stem) {
          soundcheckDetail.textContent = `No se pudo medir: ${error}`;
          soundcheckBtn.disabled = false;
        }
      },
    });
  } catch (error) {
    soundcheckDetail.textContent = `No se pudo medir: ${error.message}`;
    soundcheckBtn.disabled = false;
  }
});

metadataSaveBtn?.addEventListener("click", async () => {
  const song = canciones[indiceActual];
  if (!song) return;
  metadataSaveBtn.disabled = true;
  metadataStatus.textContent = "Guardando ficha...";
  try {
    const result = await apiPost(
      `/api/canciones/${encodeURIComponent(song.stem)}/metadata`,
      { title: metadataTitle.value, artist: metadataArtist.value }
    );
    Object.assign(song, result.metadata);
    currentSongTitle.textContent = song.title;
    currentArtistName.textContent = song.artist || "";
    metadataStatus.textContent = "Ficha guardada.";
    _renderArtwork(song);
    _syncMiniPlayer(song);
    renderPlaylist();
    const [{ studioSongSelect }, { refreshLyricsSongs }] = await Promise.all([
      import("./studio.js"),
      import("./lyrics.js"),
    ]);
    refreshSongSelect(studioSongSelect);
    refreshLyricsSongs();
  } catch (error) {
    metadataStatus.textContent = `No se pudo guardar: ${error.message}`;
  } finally {
    metadataSaveBtn.disabled = false;
  }
});

let coverSearchId = 0;

async function _searchAndRenderCoverCandidates(song, query) {
  if (!coverDialogResults) return;
  coverDialogResults.innerHTML = '<div class="cover-dialog-empty">Buscando carátulas disponibles…</div>';
  if (coverDialogStatus) coverDialogStatus.textContent = "";

  const searchId = ++coverSearchId;
  try {
    const qParam = query ? `?q=${encodeURIComponent(query)}` : "";
    const res = await apiGet(`/api/canciones/${encodeURIComponent(song.stem)}/cover/search${qParam}`);
    // Una búsqueda anterior más lenta no debe pisar los resultados de la nueva.
    if (searchId !== coverSearchId) return;
    const candidates = res.candidates || [];
    if (!candidates.length) {
      coverDialogResults.innerHTML = '<div class="cover-dialog-empty">No se encontraron carátulas relevantes para esta búsqueda. Prueba con otro término o sube un archivo local.</div>';
      return;
    }

    coverDialogResults.innerHTML = "";
    candidates.forEach((cand) => {
      const card = document.createElement("div");
      card.className = "cover-candidate-card";
      card.title = `Aplicar carátula de "${cand.title}" por ${cand.artist}`;
      // Los textos vienen de catálogos externos: nunca como HTML.
      const img = document.createElement("img");
      img.className = "cover-candidate-img";
      img.loading = "lazy";
      img.alt = cand.title || "";
      img.src = cand.preview_url || cand.cover_url;
      const info = document.createElement("div");
      info.className = "cover-candidate-info";
      [["cover-candidate-title", cand.title], ["cover-candidate-artist", cand.artist],
        ["cover-candidate-source", cand.source]].forEach(([className, text]) => {
        const span = document.createElement("span");
        span.className = className;
        span.textContent = text || "";
        info.appendChild(span);
      });
      card.append(img, info);
      card.addEventListener("click", async () => {
        if (coverDialogStatus) coverDialogStatus.textContent = "Aplicando portada...";
        try {
          await apiPost(`/api/canciones/${encodeURIComponent(song.stem)}/cover/apply`, {
            image_url: cand.cover_url,
          });
          _renderArtwork(song);
          _syncMiniPlayer(song);
          renderPlaylist();
          if (coverDialogStatus) coverDialogStatus.textContent = "Portada actualizada.";
          setTimeout(() => coverDialog?.close(), 400);
        } catch (err) {
          if (coverDialogStatus) coverDialogStatus.textContent = `Error: ${err.message}`;
        }
      });
      coverDialogResults.appendChild(card);
    });
  } catch (err) {
    const failure = document.createElement("div");
    failure.className = "cover-dialog-empty";
    failure.textContent = `Error al buscar: ${err.message}`;
    coverDialogResults.replaceChildren(failure);
  }
}

coverModalOpenBtn?.addEventListener("click", () => {
  const song = canciones[indiceActual];
  if (!song || !coverDialog) return;
  const initialQuery = `${song.title || song.stem} ${song.artist || ""}`.trim();
  if (coverDialogQuery) coverDialogQuery.value = initialQuery;
  coverDialog.showModal();
  _searchAndRenderCoverCandidates(song, initialQuery);
});

coverDialogCloseBtn?.addEventListener("click", () => coverDialog?.close());
coverDialog?.addEventListener("click", (e) => {
  if (e.target === coverDialog) coverDialog.close();
});

coverDialogSearchBtn?.addEventListener("click", () => {
  const song = canciones[indiceActual];
  if (!song) return;
  const query = coverDialogQuery?.value.trim() || "";
  _searchAndRenderCoverCandidates(song, query);
});

coverDialogQuery?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    coverDialogSearchBtn?.click();
  }
});

coverDialogAutoBtn?.addEventListener("click", async () => {
  const song = canciones[indiceActual];
  if (!song) return;
  if (coverDialogStatus) coverDialogStatus.textContent = "Rebuscando en catálogos...";
  try {
    await apiPost(`/api/canciones/${encodeURIComponent(song.stem)}/cover/refresh`, {});
    _renderArtwork(song);
    _syncMiniPlayer(song);
    renderPlaylist();
    if (coverDialogStatus) coverDialogStatus.textContent = "Portada re-evaluada.";
    setTimeout(() => coverDialog?.close(), 400);
  } catch (err) {
    if (coverDialogStatus) coverDialogStatus.textContent = `Error: ${err.message}`;
  }
});

coverDialogFileInput?.addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  const song = canciones[indiceActual];
  if (!file || !song) return;
  if (coverDialogStatus) coverDialogStatus.textContent = "Subiendo imagen...";
  try {
    const res = await fetch(`/api/canciones/${encodeURIComponent(song.stem)}/cover/upload`, {
      method: "POST",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Fallo en subida");
    }
    _renderArtwork(song);
    _syncMiniPlayer(song);
    renderPlaylist();
    if (coverDialogStatus) coverDialogStatus.textContent = "Portada asignada con éxito.";
    setTimeout(() => coverDialog?.close(), 400);
  } catch (err) {
    if (coverDialogStatus) coverDialogStatus.textContent = `Error: ${err.message}`;
  } finally {
    coverDialogFileInput.value = "";
  }
});


const npLyricsEmpty = document.getElementById("npLyricsEmpty");
const npLyrics = document.querySelector(".np-lyrics");
const lyricsFetchBtn = document.getElementById("npLyricsFetchBtn");
const lyricsWriteBtn = document.getElementById("npLyricsWriteBtn");
const lyricsEmptyText = document.getElementById("npLyricsEmptyText");
const lyricsSyncBtn = document.getElementById("npLyricsSyncBtn");

/** Estado del panel de letra: "synced", "plain" o "none" (con sus acciones). */
function _setLyricsState(state, message) {
  const labels = { synced: "Sincronizada", plain: "Lectura", none: "Sin letra" };
  npLyrics.dataset.state = state;
  if (state === "none") karaokeStage.hidden = true;
  npLyricsEmpty.hidden = state !== "none";
  lyricsSyncBtn.hidden = state !== "plain";
  if (lyricsMode) lyricsMode.textContent = labels[state];
  if (state !== "none") return;
  const song = canciones[indiceActual];
  lyricsEmptyText.textContent = message || (song
    ? "Esta canción todavía no tiene letra."
    : "Tu biblioteca está vacía. Añade una canción para empezar.");
  lyricsFetchBtn.hidden = !song;
  lyricsWriteBtn.hidden = !song;
}

async function _loadPlayerLyrics(cancion) {
  resetKaraoke();
  if (!cancion) return _setLyricsState("none");
  const stillCurrent = () => canciones[indiceActual]?.stem === cancion.stem;
  const stem = encodeURIComponent(cancion.stem);
  try {
    if (cancion.tiene_sync) {
      const r = await apiGet(`/api/karaoke/${stem}`);
      // Al saltar rápido entre canciones, la respuesta lenta de la anterior
      // pintaba su letra sobre la canción nueva.
      if (!stillCurrent()) return;
      if (r.existe) {
        _setLyricsState("synced");
        showKaraoke(cancion.stem, r.datos);
        return;
      }
    }
    if (cancion.tiene_letra) {
      const r = await apiGet(`/api/letra/${stem}`);
      if (!stillCurrent()) return;
      _setLyricsState("plain");
      showPlainLyrics(r.texto || "");
      return;
    }
    _setLyricsState("none");
  } catch (error) {
    if (stillCurrent()) _setLyricsState("none", `No se pudo cargar la letra: ${error.message}`);
  }
}

/** La sincronización acaba de terminar: se muestra sin recargar la canción. */
export function showSyncedLyrics(stem, data) {
  const song = canciones[indiceActual];
  if (!song || song.stem !== stem) return;
  song.tiene_sync = true;
  _setLyricsState("synced");
  showKaraoke(stem, data);
}

lyricsFetchBtn?.addEventListener("click", async () => {
  const song = canciones[indiceActual];
  if (!song) return;
  lyricsFetchBtn.disabled = true;
  lyricsEmptyText.textContent = "Buscando la letra en el catálogo…";
  try {
    const found = await apiPost(`/api/letra/${encodeURIComponent(song.stem)}/buscar?guardar=true`);
    if (canciones[indiceActual]?.stem !== song.stem) return;
    if (found.encontrada) await refreshLibrary();
    else lyricsEmptyText.textContent = "El catálogo no tiene esta letra. Puedes escribirla tú.";
  } catch (error) {
    if (canciones[indiceActual]?.stem === song.stem) {
      lyricsEmptyText.textContent = `No se pudo buscar: ${error.message}`;
    }
  } finally {
    lyricsFetchBtn.disabled = false;
  }
});

lyricsWriteBtn?.addEventListener("click", async () => {
  const song = canciones[indiceActual];
  if (!song) return;
  const [{ activateView }, { openLyricsFor }] = await Promise.all([import("./nav.js"), import("./lyrics.js")]);
  activateView("lyrics");
  openLyricsFor(song.stem);
});

lyricsSyncBtn?.addEventListener("click", async () => {
  const song = canciones[indiceActual];
  if (!song) return;
  const [{ activateView }, { openStudioFor }] = await Promise.all([import("./nav.js"), import("./studio.js")]);
  activateView("studio");
  openStudioFor(song.stem);
});

const playlistDiv = document.getElementById("playlistContainer");
const playlistSearch = document.getElementById("playlistSearch");

function _playlistNote(text) {
  const note = document.createElement("div");
  note.className = "playlist-note";
  note.textContent = text;
  return note;
}

function _renderLibraryError() {
  playlistDiv.replaceChildren(
    _playlistNote("No se pudo cargar la biblioteca. Comprueba que el servidor sigue en marcha y recarga.")
  );
}

const KARAOKE_GLYPH = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
const LYRICS_GLYPH = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M5 7h14M5 12h14M5 17h8"/></svg>';
const HEART_GLYPH = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 20.3 4.4 12.8a4.9 4.9 0 0 1 6.9-6.9l.7.7.7-.7a4.9 4.9 0 0 1 6.9 6.9Z"/></svg>';
const QUEUE_GLYPH = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h16M4 12h9M4 18h9M18 12v7M14.5 15.5h7"/></svg>';

function _songArtwork(song) {
  const box = el("div", "song-artwork", _initials(song));
  const img = document.createElement("img");
  img.alt = "";
  img.loading = "lazy";
  img.decoding = "async";
  img.onload = () => box.classList.add("has-image");
  img.onerror = () => img.remove();
  img.src = coverUrl(song, 96);
  const eq = el("span", "eq");
  eq.append(el("i"), el("i"), el("i"));
  box.append(img, eq);
  return box;
}

function _rowButton(className, glyph, label) {
  const button = el("button", className);
  button.type = "button";
  button.innerHTML = glyph;
  button.title = label;
  button.setAttribute("aria-label", label);
  return button;
}

function _renderFavorite(button, song) {
  const name = song.title || song.stem;
  button.classList.toggle("is-on", Boolean(song.favorita));
  button.setAttribute("aria-pressed", String(Boolean(song.favorita)));
  button.title = song.favorita ? "Quitar de favoritas" : "Añadir a favoritas";
  button.setAttribute("aria-label", `${button.title}: ${name}`);
}

function _buildSongRow(cancion, index) {
  const row = el("div", "song-item" + (index === indiceActual ? " active" : ""));
  row.dataset.index = index;
  row.setAttribute("role", "listitem");
  row.dataset.search = normalizeText(
    [cancion.title, cancion.artist, cancion.stem].filter(Boolean).join(" ")
  );
  const name = cancion.title || cancion.stem;

  // Un botón real cubre la fila; las acciones van aparte, por encima.
  const hit = el("button", "song-hit");
  hit.type = "button";
  hit.setAttribute("aria-label", ["Reproducir", name, cancion.artist && `de ${cancion.artist}`].filter(Boolean).join(" "));
  if (index === indiceActual) hit.setAttribute("aria-current", "true");

  const details = el("div", "song-details");
  const title = el("span", "song-title", name);
  title.title = name;
  details.appendChild(title);
  const sub = el("span", "song-artist");
  if (cancion.tiene_sync || cancion.tiene_letra) {
    const mark = el("span", "song-mark" + (cancion.tiene_sync ? " on" : ""));
    mark.innerHTML = cancion.tiene_sync ? KARAOKE_GLYPH : LYRICS_GLYPH;
    mark.title = cancion.tiene_sync ? "Con karaoke" : "Con letra";
    sub.appendChild(mark);
  }
  sub.append(cancion.artist || "Artista desconocido");
  details.appendChild(sub);

  const actions = el("div", "song-actions");
  const favorite = _rowButton("song-favorite", HEART_GLYPH, "Favorita");
  _renderFavorite(favorite, cancion);
  actions.append(
    _rowButton("song-queue", QUEUE_GLYPH, `Reproducir a continuación: ${name}`),
    favorite,
  );

  const duration = el("span", "song-duration",
    cancion.duracion && cancion.duracion !== "Desconocida" ? cancion.duracion : "–:––");
  row.append(hit, _songArtwork(cancion), details, actions, duration);
  return row;
}

export async function toggleFavorite(stem = canciones[indiceActual]?.stem) {
  const song = canciones[_indexOf(stem)];
  if (!song) return;
  const favorita = !song.favorita;
  try {
    await apiPost(`/api/canciones/${encodeURIComponent(stem)}/favorita`, { favorita });
  } catch (error) {
    showToast(`No se pudo guardar: ${error.message}`);
    return;
  }
  song.favorita = favorita;
  const button = playlistDiv.querySelector(`.song-item[data-index="${_indexOf(stem)}"] .song-favorite`);
  if (button) _renderFavorite(button, song);
  if (libraryFilter === "favorites") applyPlaylistFilter();
  _renderFilterChips();
  showToast(favorita ? "Añadida a favoritas" : "Quitada de favoritas");
}

const filterBox = document.getElementById("playlistFilters");
const sortSelect = document.getElementById("playlistSort");
const FILTER_LABELS = { all: "Todas", favorites: "Favoritas", karaoke: "Karaoke", pending: "Sin letra" };

function _renderFilterChips() {
  if (!filterBox) return;
  const counts = Object.fromEntries(Object.keys(FILTER_LABELS)
    .map((key) => [key, canciones.filter(LIBRARY_FILTERS[key]).length]));
  // Un filtro que se quedó sin canciones dejaría la lista vacía sin explicación.
  if (!counts[libraryFilter]) libraryFilter = "all";
  filterBox.replaceChildren(...Object.entries(FILTER_LABELS)
    .filter(([key]) => key === "all" || counts[key])
    .map(([key, label]) => {
      const chip = el("button", "playlist-chip" + (key === libraryFilter ? " is-on" : ""), label);
      chip.type = "button";
      chip.dataset.filter = key;
      chip.setAttribute("aria-pressed", String(key === libraryFilter));
      if (key !== "all") chip.appendChild(el("span", "", String(counts[key])));
      return chip;
    }));
}

filterBox?.addEventListener("click", (event) => {
  const chip = event.target.closest(".playlist-chip");
  if (!chip) return;
  libraryFilter = chip.dataset.filter;
  shuffleBag = [];
  _renderFilterChips();
  applyPlaylistFilter();
  filterBox.querySelector(".is-on")?.focus();
});

if (sortSelect) {
  sortSelect.value = SONG_SORTERS[sortMode] ? sortMode : "title";
  sortSelect.addEventListener("change", () => {
    sortMode = sortSelect.value;
    _write(STORE.sort, sortMode);
    const current = canciones[indiceActual]?.stem;
    _setLibrary(biblioteca);
    indiceActual = Math.max(0, _indexOf(current));
    renderPlaylist();
    _markActiveSong();
  });
}

function _formatTotal(seconds) {
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function renderPlaylist() {
  if (libraryCount) {
    const total = canciones.reduce((sum, song) => sum + (song.segundos || 0), 0);
    libraryCount.textContent = `${canciones.length} ${canciones.length === 1 ? "canción" : "canciones"}`
      + (total ? ` · ${_formatTotal(total)}` : "");
  }
  const rows = canciones.map(_buildSongRow);
  if (!canciones.length) {
    rows.push(_playlistNote("Tu biblioteca está vacía. Añade una canción desde «Video» o «Descubrir»."));
  }
  playlistDiv.replaceChildren(...rows);
  _renderFilterChips();
  applyPlaylistFilter();
  _renderQueue();
}

/** Marca la fila activa sin reconstruir la lista (antes cada "siguiente"
 *  recreaba todas las filas y volvía a pedir todas las portadas). */
function _markActiveSong() {
  playlistDiv.querySelectorAll(".song-item.active").forEach((item) => {
    item.classList.remove("active");
    item.querySelector(".song-hit")?.removeAttribute("aria-current");
  });
  const active = playlistDiv.querySelector(`.song-item[data-index="${indiceActual}"]`);
  if (!active) return;
  active.classList.add("active");
  active.querySelector(".song-hit")?.setAttribute("aria-current", "true");
  if (active.hidden) return;
  // Solo se desplaza la lista: scrollIntoView movía también la página y
  // dejaba la portada fuera de pantalla.
  const top = active.offsetTop - playlistDiv.offsetTop;
  if (top < playlistDiv.scrollTop) playlistDiv.scrollTop = top;
  else if (top + active.offsetHeight > playlistDiv.scrollTop + playlistDiv.clientHeight) {
    playlistDiv.scrollTop = top + active.offsetHeight - playlistDiv.clientHeight;
  }
}

export function applyPlaylistFilter() {
  const words = normalizeText(playlistSearch?.value || "").split(/\s+/).filter(Boolean);
  const passes = LIBRARY_FILTERS[libraryFilter];
  let visible = 0;
  playlistDiv.querySelectorAll(".song-item").forEach((item) => {
    const song = canciones[Number(item.dataset.index)];
    const match = passes(song) && words.every((word) => item.dataset.search.includes(word));
    item.hidden = !match;
    if (match) visible += 1;
  });
  playlistDiv.querySelector(".playlist-note.is-filter")?.remove();
  if (words.length && !visible && canciones.length) {
    const note = _playlistNote(`Nada coincide con «${playlistSearch.value.trim()}».`);
    note.classList.add("is-filter");
    playlistDiv.appendChild(note);
  }
}

// Un único listener para toda la lista en vez de uno por fila.
playlistDiv.addEventListener("click", (event) => {
  const item = event.target.closest(".song-item");
  if (!item) return;
  const index = Number(item.dataset.index);
  if (event.target.closest(".song-favorite")) toggleFavorite(canciones[index].stem);
  else if (event.target.closest(".song-queue")) queueNext(canciones[index].stem);
  else if (index === indiceActual) togglePlay(); // pulsar la que suena la pausa
  else playIndex(index);
});
playlistDiv.addEventListener("keydown", (event) => {
  const item = event.target.closest(".song-item");
  if (!item || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
  event.preventDefault();
  event.stopPropagation();
  let sibling = item;
  do {
    sibling = event.key === "ArrowDown" ? sibling.nextElementSibling : sibling.previousElementSibling;
  } while (sibling && (sibling.hidden || !sibling.classList.contains("song-item")));
  if (sibling) sibling.querySelector(".song-hit").focus();
  else if (event.key === "ArrowUp") playlistSearch?.focus();
});
playlistSearch?.addEventListener("input", applyPlaylistFilter);
playlistSearch?.addEventListener("keydown", (event) => {
  const first = playlistDiv.querySelector(".song-item:not([hidden])");
  if (event.key === "ArrowDown" && first) {
    event.preventDefault();
    first.querySelector(".song-hit").focus();
  } else if (event.key === "Enter" && first) {
    event.preventDefault();
    playIndex(Number(first.dataset.index)); // el primer resultado, sin ratón
  }
  if (event.key === "Escape" && playlistSearch.value) {
    playlistSearch.value = "";
    applyPlaylistFilter();
  }
});

// ---- Transporte --------------------------------------------------------------

prevBtn.addEventListener("click", playPrevious);
nextBtn.addEventListener("click", playNext);
playBtn.addEventListener("click", togglePlay);
miniPlayBtn?.addEventListener("click", togglePlay);
document.getElementById("miniPrevBtn")?.addEventListener("click", playPrevious);
document.getElementById("miniNextBtn")?.addEventListener("click", playNext);

const shuffleBtn = document.getElementById("shuffleBtn");
const repeatBtn = document.getElementById("repeatBtn");
const REPEAT_LABELS = { off: "Repetición desactivada", all: "Repetir biblioteca", one: "Repetir esta canción" };

function _renderModes() {
  if (shuffleBtn) {
    shuffleBtn.classList.toggle("is-on", shuffleOn);
    shuffleBtn.setAttribute("aria-pressed", String(shuffleOn));
    shuffleBtn.title = shuffleOn ? "Aleatorio activado (S)" : "Aleatorio (S)";
  }
  if (repeatBtn) {
    repeatBtn.classList.toggle("is-on", repeatMode !== "off");
    repeatBtn.dataset.mode = repeatMode;
    repeatBtn.title = `${REPEAT_LABELS[repeatMode]} (R)`;
    repeatBtn.setAttribute("aria-label", REPEAT_LABELS[repeatMode]);
  }
}

export function toggleShuffle() {
  shuffleOn = !shuffleOn;
  shuffleHistory.length = 0;
  shuffleBag = [];
  _write(STORE.shuffle, shuffleOn);
  _renderModes();
  return shuffleOn;
}

export function cycleRepeat() {
  repeatMode = { off: "all", all: "one", one: "off" }[repeatMode];
  _write(STORE.repeat, repeatMode);
  _renderModes();
  return REPEAT_LABELS[repeatMode];
}

shuffleBtn?.addEventListener("click", toggleShuffle);
repeatBtn?.addEventListener("click", cycleRepeat);
_renderModes();

// Pulsar la portada o el título del mini-reproductor vuelve a la vista Reproductor.
const miniOpen = document.getElementById("miniOpen");
const _goToPlayer = () => document.querySelector('.nav-item[data-view="player"]')?.click();
miniOpen?.addEventListener("click", _goToPlayer);
miniOpen?.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    event.stopPropagation();
    _goToPlayer();
  }
});
karaokeModeBtn?.addEventListener("click", _toggleKaraokeMode);

audioPlayer.addEventListener("play", _updatePlaybackChrome);
audioPlayer.addEventListener("pause", _updatePlaybackChrome);
audioPlayer.addEventListener("emptied", _updatePlaybackChrome);

audioPlayer.addEventListener("ended", () => {
  if (!canciones.length) return;
  if (sleepAtEnd) {
    setSleepTimer(0);
    _updatePlaybackChrome();
  } else if (repeatMode === "one") {
    audioPlayer.currentTime = 0;
    _play();
  } else if (repeatMode === "off" && !shuffleOn && !queue.length && queueReturn === null
    && indiceActual >= _playOrder().at(-1)) {
    _updatePlaybackChrome(); // fin de la biblioteca: se queda en pausa
  } else {
    playNext();
  }
});

audioPlayer.addEventListener("error", () => {
  if (!audioPlayer.getAttribute("src")) return;
  if (npTrackStatus) npTrackStatus.textContent = "No se pudo reproducir";
});

// ---- Velocidad y temporizador -------------------------------------------------

const speedSelect = document.getElementById("playbackSpeed");
const sleepSelect = document.getElementById("sleepTimer");
let sleepTimer = null;
let sleepAtEnd = false;

/** Cambia la velocidad sin alterar el tono (útil para aprenderse una letra). */
export function setSpeed(value) {
  const speed = Math.min(2, Math.max(0.5, Number(value) || 1));
  // defaultPlaybackRate es la que se aplica al cargar la siguiente canción.
  audioPlayer.defaultPlaybackRate = speed;
  audioPlayer.playbackRate = speed;
  if (speedSelect && speedSelect.value !== String(speed)) speedSelect.value = String(speed);
  _write(STORE.speed, speed);
  _updatePositionState();
  return speed;
}

/** Pausa la música al cabo de `minutes`, o al acabar la canción con "end". */
export function setSleepTimer(minutes) {
  clearTimeout(sleepTimer);
  sleepAtEnd = minutes === "end";
  const amount = Number(minutes);
  if (amount > 0) {
    sleepTimer = setTimeout(() => {
      audioPlayer.pause();
      setSleepTimer(0);
      showToast("Temporizador: música en pausa");
    }, amount * 60000);
  }
  if (sleepSelect && sleepSelect.value !== String(minutes)) sleepSelect.value = String(minutes);
}

speedSelect?.addEventListener("change", () => setSpeed(speedSelect.value));
sleepSelect?.addEventListener("change", () => {
  setSleepTimer(sleepSelect.value);
  if (sleepSelect.value === "end") showToast("Se detendrá al terminar esta canción");
  else if (Number(sleepSelect.value)) showToast(`Se detendrá en ${sleepSelect.value} minutos`);
});

document.getElementById("downloadSongBtn")?.addEventListener("click", () => {
  const song = canciones[indiceActual];
  if (song) downloadFrom(`/api/canciones/${encodeURIComponent(song.stem)}/archivo`);
});

// ---- Letra: tamaño y pantalla completa ------------------------------------------

const LYRIC_SIZES = [0.8, 1, 1.2, 1.45, 1.75];

function _setLyricSize(scale) {
  const value = LYRIC_SIZES.includes(scale) ? scale : 1;
  npLyrics.style.setProperty("--lyric-scale", value);
  _write(STORE.lyricSize, value);
  document.getElementById("lyricsSmallerBtn").disabled = value === LYRIC_SIZES[0];
  document.getElementById("lyricsLargerBtn").disabled = value === LYRIC_SIZES.at(-1);
  // El verso activo cambia de alto: se vuelve a centrar.
  window.dispatchEvent(new Event("music-lab:lyriclayout"));
}

function _stepLyricSize(delta) {
  const at = Math.max(0, LYRIC_SIZES.indexOf(_read(STORE.lyricSize, 1)));
  _setLyricSize(LYRIC_SIZES[Math.min(LYRIC_SIZES.length - 1, Math.max(0, at + delta))]);
}

export async function toggleLyricsFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await npLyrics.requestFullscreen();
  } catch {
    showToast("Este navegador no permite la pantalla completa");
  }
}

document.getElementById("lyricsSmallerBtn")?.addEventListener("click", () => _stepLyricSize(-1));
document.getElementById("lyricsLargerBtn")?.addEventListener("click", () => _stepLyricSize(1));
document.getElementById("lyricsFullscreenBtn")?.addEventListener("click", toggleLyricsFullscreen);
document.addEventListener("fullscreenchange", () => {
  const on = document.fullscreenElement === npLyrics;
  const button = document.getElementById("lyricsFullscreenBtn");
  button.setAttribute("aria-pressed", String(on));
  button.title = on ? "Salir de pantalla completa (F)" : "Letra a pantalla completa (F)";
});
_setLyricSize(_read(STORE.lyricSize, 1));

// ---- Volumen -----------------------------------------------------------------

let lastAudibleVolume = 0.5;

export function setVolume(value) {
  const volume = Math.min(1, Math.max(0, Number(value) || 0));
  audioPlayer.volume = volume;
  audioPlayer.muted = false;
  if (volume > 0) lastAudibleVolume = volume;
  volumeSlider.value = volume;
  volumeSlider.style.setProperty("--value", `${volume * 100}%`);
  document.body.classList.toggle("is-muted", volume === 0);
  _write(STORE.volume, volume);
  return volume;
}

export function toggleMute() {
  return setVolume(audioPlayer.volume > 0 ? 0 : lastAudibleVolume);
}

volumeSlider.step = "0.01";
{
  const stored = Number(_read(STORE.volume, 0.5));
  setVolume(Number.isFinite(stored) ? stored : 0.5);
}
volumeSlider.addEventListener("input", (e) => setVolume(parseFloat(e.target.value)));
document.getElementById("volumeMuteBtn")?.addEventListener("click", toggleMute);

// ---- Tiempo y barra de progreso ---------------------------------------------

const currentTimeElem = document.getElementById("currentTime");
const durationElem = document.getElementById("duration");

function _renderTime() {
  const duration = audioPlayer.duration;
  const hasDuration = Number.isFinite(duration) && duration > 0;
  const current = isDragging ? newTime : audioPlayer.currentTime || 0;
  currentTimeElem.textContent = formatClock(current);
  durationElem.textContent = formatClock(hasDuration ? duration : 0);
  const percent = hasDuration ? Math.min(100, (current / duration) * 100) : 0;
  progressBar.style.width = `${percent}%`;
  miniPlayer?.style.setProperty("--mini-progress", `${percent.toFixed(2)}%`);
  progressBarContainer.setAttribute("aria-valuenow", String(Math.round(percent)));
  progressBarContainer.setAttribute("aria-valuetext", `${formatClock(current)} de ${formatClock(hasDuration ? duration : 0)}`);
}

audioPlayer.addEventListener("timeupdate", () => {
  if (!isDragging) _renderTime();
  _saveSession();
});
audioPlayer.addEventListener("durationchange", () => { _renderTime(); _updatePositionState(); });
audioPlayer.addEventListener("seeked", _updatePositionState);
audioPlayer.addEventListener("loadedmetadata", () => {
  // Retoma donde se quedó la sesión anterior (solo la primera canción cargada).
  if (pendingSeek !== null && Number.isFinite(audioPlayer.duration)) {
    if (pendingSeek < audioPlayer.duration - 5) audioPlayer.currentTime = pendingSeek;
    pendingSeek = null;
  }
  _renderTime();
});

progressBarContainer.setAttribute("role", "slider");
progressBarContainer.setAttribute("tabindex", "0");
progressBarContainer.setAttribute("aria-label", "Posición de la canción");
progressBarContainer.setAttribute("aria-valuemin", "0");
progressBarContainer.setAttribute("aria-valuemax", "100");

const progressTip = document.createElement("span");
progressTip.className = "progress-tip";
progressTip.setAttribute("aria-hidden", "true");
progressBarContainer.appendChild(progressTip);

function _pointerRatio(event) {
  const rect = progressBarContainer.getBoundingClientRect();
  return rect.width ? Math.min(Math.max((event.clientX - rect.left) / rect.width, 0), 1) : 0;
}

function _showTip(event) {
  const duration = audioPlayer.duration;
  if (!Number.isFinite(duration) || duration <= 0) return;
  const ratio = _pointerRatio(event);
  progressTip.textContent = formatClock(ratio * duration);
  progressTip.style.left = `${ratio * 100}%`;
}

// Pointer events: el arrastre funciona igual con ratón, táctil y lápiz (antes
// solo ratón), y sin duración cargada ya no se asigna NaN a currentTime.
progressBarContainer.addEventListener("pointerdown", (event) => {
  if (event.button !== 0 || !Number.isFinite(audioPlayer.duration)) return;
  isDragging = true;
  progressBarContainer.classList.add("is-dragging");
  progressBarContainer.setPointerCapture?.(event.pointerId);
  newTime = _pointerRatio(event) * audioPlayer.duration;
  _showTip(event);
  _renderTime();
});
progressBarContainer.addEventListener("pointermove", (event) => {
  _showTip(event);
  if (!isDragging) return;
  newTime = _pointerRatio(event) * audioPlayer.duration;
  _renderTime();
});
const _endDrag = (commit) => () => {
  if (!isDragging) return;
  isDragging = false;
  progressBarContainer.classList.remove("is-dragging");
  if (commit && Number.isFinite(newTime)) audioPlayer.currentTime = newTime;
  _renderTime();
};
progressBarContainer.addEventListener("pointerup", _endDrag(true));
progressBarContainer.addEventListener("pointercancel", _endDrag(false));
progressBarContainer.addEventListener("keydown", (event) => {
  if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
    event.preventDefault();
    event.stopPropagation();
    seekBy(event.key === "ArrowRight" ? 5 : -5);
  } else if ((event.key === "Home" || event.key === "End") && Number.isFinite(audioPlayer.duration)) {
    event.preventDefault();
    audioPlayer.currentTime = event.key === "Home" ? 0 : Math.max(0, audioPlayer.duration - 5);
  }
});

// La línea del mini-reproductor también sirve para saltar.
const miniProgress = document.getElementById("miniProgress");
miniProgress?.addEventListener("click", (event) => {
  const rect = miniProgress.getBoundingClientRect();
  if (!rect.width || !Number.isFinite(audioPlayer.duration)) return;
  audioPlayer.currentTime = ((event.clientX - rect.left) / rect.width) * audioPlayer.duration;
});

// ---- Sesión ------------------------------------------------------------------

let lastSessionSave = 0;

function _saveSession(forcedTime) {
  const song = canciones[indiceActual];
  if (!song) return;
  const now = performance.now();
  if (forcedTime === undefined && now - lastSessionSave < 2000) return;
  // Mientras hay una posición pendiente de restaurar no se pisa con 0.
  if (pendingSeek !== null) return;
  lastSessionSave = now;
  _write(STORE.session, { stem: song.stem, time: forcedTime ?? audioPlayer.currentTime ?? 0 });
}

window.addEventListener("pagehide", () => {
  if (!audioPlayer.getAttribute("src")) return;
  _saveSession(audioPlayer.currentTime || 0);
});

// ---- Media Session: teclas multimedia, auriculares y control del sistema -----

function _updateMediaSession(song) {
  if (!("mediaSession" in navigator) || !song) return;
  try {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: song.title || song.stem,
      artist: song.artist || "",
      album: "Music Lab",
      artwork: [{ src: new URL(coverUrl(song), location.href).href, sizes: "512x512", type: "image/jpeg" }],
    });
  } catch {
    // Metadatos opcionales: sin ellos las teclas multimedia siguen funcionando.
  }
}

/** El sistema muestra una barra de progreso real en el control multimedia. */
function _updatePositionState() {
  const duration = audioPlayer.duration;
  if (!navigator.mediaSession?.setPositionState || !Number.isFinite(duration) || duration <= 0) return;
  try {
    navigator.mediaSession.setPositionState({
      duration, playbackRate: audioPlayer.playbackRate,
      position: Math.min(audioPlayer.currentTime || 0, duration),
    });
  } catch {
    // Valores a medio cargar: se corrige en el siguiente evento.
  }
}

if ("mediaSession" in navigator) {
  const handlers = {
    play: _play,
    pause: () => audioPlayer.pause(),
    previoustrack: playPrevious,
    nexttrack: playNext,
    seekbackward: (details) => seekBy(-(details?.seekOffset || 10)),
    seekforward: (details) => seekBy(details?.seekOffset || 10),
    seekto: (details) => {
      if (Number.isFinite(details?.seekTime)) audioPlayer.currentTime = details.seekTime;
    },
  };
  for (const [action, handler] of Object.entries(handlers)) {
    try {
      navigator.mediaSession.setActionHandler(action, handler);
    } catch {
      // Acción no soportada por este navegador.
    }
  }
}

setSpeed(_read(STORE.speed, 1));
_updatePlaybackChrome();
