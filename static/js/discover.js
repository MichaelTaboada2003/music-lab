// ============================================================
// discover.js — vista Descubrir: Recap del mes, Mis playlists,
//               Mis favoritas (Spotify Web API)
// ============================================================

import { apiGet, apiPost, escapeHtml, setStatus, refreshSongSelect, waitForJob } from "./api.js";
import { normalizeText } from "./format.js";
import { canciones, cargarListaCanciones } from "./player.js";
import { studioSongSelect } from "./studio.js";

// Re-export para que nav.js pueda llamar a loadRecap la primera vez.
export let discoverLoaded = false;
export function setDiscoverLoaded(v) { discoverLoaded = v; }

// ---- DOM refs ---------------------------------------------------------------
const spotifyGrid = document.getElementById("spotifyGrid");
const spotifyStatus = document.getElementById("spotifyStatus");
const discoverTabs = document.querySelectorAll(".discover-tab");
const recapPanel = document.getElementById("recapPanel");
const recapArtists = document.getElementById("recapArtists");
const recapTracks = document.getElementById("recapTracks");
const playlistCrumb = document.getElementById("playlistCrumb");
const playlistBackBtn = document.getElementById("playlistBackBtn");
const playlistCrumbTitle = document.getElementById("playlistCrumbTitle");

// Un solo elemento, dentro del documento: así la regla "un sonido a la vez" y el
// cambio de vista también lo detienen.
const previewAudio = document.createElement("audio");
previewAudio.hidden = true;
previewAudio.volume = 0.5;
document.body.appendChild(previewAudio);
let currentPreviewBtn = null;

// ---- Helpers ----------------------------------------------------------------

function playPreview(url, btnElement) {
  const stopping = currentPreviewBtn === btnElement;
  previewAudio.pause(); // el evento "pause" limpia el botón anterior
  if (!url || stopping) return;
  currentPreviewBtn = btnElement;
  btnElement.classList.add("playing");
  previewAudio.src = url;
  previewAudio.play().catch(_clearPreview);
}

function _clearPreview() {
  currentPreviewBtn?.classList.remove("playing");
  currentPreviewBtn = null;
}

previewAudio.addEventListener("pause", _clearPreview);
previewAudio.addEventListener("ended", _clearPreview);

/** Título comparable: sin tildes, sin "(feat. X)" ni "- Remastered 2011". */
function _titleKey(value) {
  return normalizeText(value)
    .replace(/[([](?:feat|ft|with|con)\b[^)\]]*[)\]]/g, " ")
    .replace(/\s-\s.*(?:remaster|version|edit).*$/, " ")
    .replace(/[^a-z0-9ñ]+/g, " ")
    .trim();
}

/** Coincide el título completo y, si se conocen ambos, algún artista. Buscar el
 *  título "dentro de" otro daba por descargada "Uno" al tener "Veintiuno". */
export function isInLibrary(title, artists = "") {
  const wanted = _titleKey(title);
  if (!wanted) return false;
  const names = artists.split(",").map(normalizeText).filter(Boolean);
  return canciones.some((song) => {
    const words = ` ${_titleKey(`${song.title} ${song.stem}`)} `;
    if (_titleKey(song.title) !== wanted && !words.includes(` ${wanted} `)) return false;
    const owner = normalizeText(`${song.artist} ${song.stem}`);
    return !names.length || names.some((name) => owner.includes(name));
  });
}

export async function downloadFromSpotify(btn, title, artists) {
  btn.disabled = true;
  btn.textContent = "Descargando…";
  btn.title = "";
  let requestErr = null;
  try {
    const artist = artists.split(",")[0].trim();
    const { job_id } = await apiPost("/api/descargar", {
      url: `ytsearch:${title} ${artists} audio`,
      // Sin nombre, el archivo heredaba el título del video de YouTube.
      nombre: artist ? `${artist} - ${title}` : title,
      titulo: title,
      artista: artists,
    });
    await waitForJob(job_id, (job) => {
      const pct = job.progress?.pct;
      btn.textContent = pct ? `Descargando ${Math.round(pct)}%` : "Descargando…";
    });
  } catch (e) {
    requestErr = e;
  }

  // Verificación real: aunque haya habido error, ¿aparece la canción?
  await cargarListaCanciones();
  refreshSongSelect(studioSongSelect);
  if (!requestErr || isInLibrary(title, artists)) {
    btn.textContent = "En tu biblioteca";
    btn.classList.add("in-lib");
    btn.title = "";
    return;
  }

  const msg = ((requestErr && requestErr.message) || "").toLowerCase();
  if (msg.includes("drm") || msg.includes("protegido")) {
    btn.textContent = "Sin fuente disponible";
    btn.title =
      "El primer resultado de YouTube está protegido con DRM. Prueba buscando manualmente otra versión y pegando la URL en 'Añadir canción por URL'.";
  } else {
    btn.textContent = "Error, reintentar";
    btn.title =
      (requestErr && requestErr.message) ||
      "No se pudo descargar la canción.";
  }
  btn.disabled = false;
}

const SPOTIFY_GLYPH = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2C6.477 2 2 6.477 2 12s4.477 10 10 10 10-4.477 10-10S17.523 2 12 2zm4.586 14.424c-.18.295-.563.387-.857.207-2.35-1.434-5.305-1.76-8.786-.963-.335.077-.67-.133-.746-.468-.077-.334.132-.67.467-.746 3.816-.874 7.058-.496 9.715 1.122.295.18.388.563.207.848zm1.22-3.237c-.226.368-.706.485-1.072.26-2.687-1.65-6.785-2.13-9.965-1.166-.413.125-.845-.108-.97-.52-.125-.413.108-.844.52-.97 3.66-1.11 8.24-.57 11.226 1.264.367.225.485.705.26 1.072zm.106-3.41c-3.21-1.905-8.5-2.08-11.562-1.15-.49.148-.99-.126-1.138-.616-.148-.49.125-.99.615-1.137 3.51-.97 9.38-.767 13.06 1.417.44.26.582.846.32 1.286-.26.44-.847.582-1.295.32z"/></svg>';
const SPOTIFY_DASHBOARD_URL = "https://developer.spotify.com/dashboard";

/**
 * Estado centrado de la vista Descubrir (conectar, permisos o error).
 * `tone`: "connect" (verde) o "warn" (ámbar). Los textos se asignan con
 * textContent: el detalle técnico viene de la red y no debe interpretarse.
 */
function renderSpotifyState({ tone = "connect", title, text, steps = [], actions = [], detail = "" }) {
  recapPanel.hidden = true;
  spotifyGrid.innerHTML = "";
  spotifyStatus.className = "status-box";
  spotifyStatus.innerHTML = `
    <section class="spotify-state" data-tone="${tone}" role="${tone === "warn" ? "alert" : "region"}">
      <span class="spotify-state-icon" aria-hidden="true">${SPOTIFY_GLYPH}</span>
      <h3 class="spotify-state-title"></h3>
      <p class="spotify-state-text"></p>
      <ol class="spotify-state-steps" hidden></ol>
      <div class="spotify-state-actions"></div>
      <details class="spotify-state-detail" hidden><summary>Ver detalle técnico</summary><code></code></details>
    </section>`;
  const root = spotifyStatus.querySelector(".spotify-state");
  root.querySelector(".spotify-state-title").textContent = title;
  root.querySelector(".spotify-state-text").textContent = text;

  if (steps.length) {
    const list = root.querySelector(".spotify-state-steps");
    list.hidden = false;
    steps.forEach((step) => {
      const item = document.createElement("li");
      item.textContent = step;
      list.appendChild(item);
    });
  }

  const actionsBox = root.querySelector(".spotify-state-actions");
  actions.forEach(({ label, href, primary, onClick }) => {
    const node = document.createElement(href ? "a" : "button");
    node.textContent = label;
    node.className = primary ? "btn-spotify-login" : "btn-ghost";
    if (href) {
      node.href = href;
      node.target = "_blank";
      node.rel = "noopener noreferrer";
    } else {
      node.type = "button";
      node.addEventListener("click", onClick);
    }
    actionsBox.appendChild(node);
  });

  if (detail) {
    const box = root.querySelector(".spotify-state-detail");
    box.hidden = false;
    box.querySelector("code").textContent = detail;
  }
}

const goToSpotifyLogin = () => { window.location.href = "/api/spotify/login"; };
const retryActiveTab = () => document.querySelector(".discover-tab.active")?.click();

function showSpotifyLogin() {
  renderSpotifyState({
    title: "Conecta tu cuenta de Spotify",
    text: "Inicia sesión para ver tu recap del mes, tus playlists y tus favoritas, y traer cualquier canción al Lab con un clic.",
    actions: [{ label: "Iniciar sesión con Spotify", primary: true, onClick: goToSpotifyLogin }],
  });
}

function showSpotifyPermissions() {
  renderSpotifyState({
    title: "Necesitamos más permisos",
    text: "Para leer tus playlists hace falta que vuelvas a conectar tu cuenta y aceptes los permisos que faltan.",
    actions: [{ label: "Reconectar Spotify", primary: true, onClick: goToSpotifyLogin }],
  });
}

function showSpotifyError(message) {
  const notRegistered = /no está autorizada en la aplicación/.test(message);
  if (notRegistered) {
    renderSpotifyState({
      tone: "warn",
      title: "Falta dar acceso a tu cuenta",
      text: "La app de Spotify está en modo desarrollo y solo la pueden usar las cuentas que añadas como usuarios.",
      steps: [
        "Abre el panel de Spotify for Developers y entra a tu app.",
        "En «User Management» añade el correo de tu cuenta de Spotify.",
        "Vuelve aquí y pulsa «Reintentar».",
      ],
      actions: [
        { label: "Abrir panel de Spotify", primary: true, href: SPOTIFY_DASHBOARD_URL },
        { label: "Reintentar", onClick: retryActiveTab },
      ],
      detail: message,
    });
    return;
  }
  renderSpotifyState({
    tone: "warn",
    title: "No pudimos cargar tu música",
    text: "Revisa tu conexión o vuelve a intentarlo en unos segundos.",
    actions: [{ label: "Reintentar", primary: true, onClick: retryActiveTab }],
    detail: message,
  });
}

function _resetDiscoverPanels() {
  recapPanel.hidden = true;
  playlistCrumb.hidden = true;
  spotifyGrid.innerHTML = "";
  recapArtists.innerHTML = "";
  recapTracks.innerHTML = "";
  spotifyStatus.className = "status-box";
  spotifyStatus.textContent = "";
}

async function _withSpotifyAuth(fn) {
  try {
    await fn();
  } catch (err) {
    if (err.status === 401) {
      showSpotifyLogin();
    } else if (err.status === 403 && !/no está autorizada/.test(err.message)) {
      showSpotifyPermissions();
    } else {
      showSpotifyError(err.message);
    }
  }
}

// ---- Recap del mes ----------------------------------------------------------

export async function loadRecap() {
  _resetDiscoverPanels();
  recapPanel.hidden = false;
  setStatus(spotifyStatus, "Preparando tu recap del mes…");
  await _withSpotifyAuth(async () => {
    const [artistsRes, tracksRes] = await Promise.all([
      apiGet("/api/spotify/top-artists?time_range=short_term&limit=5"),
      apiGet("/api/spotify/top?time_range=short_term&limit=5"),
    ]);
    _renderRecapArtists(artistsRes.items || []);
    _renderRecapTracks(tracksRes.items || []);
    spotifyStatus.textContent = "";
  });
}

function _renderRecapArtists(artists) {
  recapArtists.innerHTML = "";
  if (!artists.length) {
    recapArtists.innerHTML = `<p class="hint">Aún no hay suficiente historial en Spotify para un recap del mes.</p>`;
    return;
  }
  artists.forEach((a, i) => {
    const img = a.images?.[0]?.url || "";
    const card = document.createElement("div");
    card.className = "recap-artist";
    card.innerHTML = `
      <div class="recap-rank">#${i + 1}</div>
      <div class="recap-artist-avatar">${img ? `<img src="${escapeHtml(img)}" alt="" loading="lazy">` : ""}</div>
      <div class="recap-artist-name">${escapeHtml(a.name)}</div>
    `;
    recapArtists.appendChild(card);
  });
}

function _renderRecapTracks(tracks) {
  recapTracks.innerHTML = "";
  if (!tracks.length) {
    recapTracks.innerHTML = `<p class="hint">Sin canciones destacadas este mes todavía.</p>`;
    return;
  }
  renderCardsInto(recapTracks, tracks);
}

// ---- Mis playlists ----------------------------------------------------------

async function loadPlaylists() {
  _resetDiscoverPanels();
  setStatus(spotifyStatus, "Cargando tus playlists…");
  await _withSpotifyAuth(async () => {
    const res = await apiGet("/api/spotify/playlists?limit=50");
    const items = res.items || [];
    if (!items.length) {
      setStatus(spotifyStatus, "Aún no tienes playlists en Spotify.");
      return;
    }
    spotifyStatus.textContent = "";
    spotifyGrid.innerHTML = "";
    items.forEach((pl) => spotifyGrid.appendChild(_renderPlaylistCard(pl)));
  });
}

function _tracksLabel(total) {
  return `${total} ${total === 1 ? "canción" : "canciones"}`;
}

function _renderPlaylistCard(pl) {
  const img = pl.images?.[0]?.url || "";
  const owner = pl.owner?.display_name || "";
  const card = document.createElement("button");
  card.type = "button";
  card.className = "spotify-card playlist-card";
  card.innerHTML = `
    <div class="spotify-img-container">
      ${img ? `<img src="${escapeHtml(img)}" class="spotify-img" alt="" loading="lazy">` : `<div class="playlist-cover-fallback"></div>`}
    </div>
    <div class="spotify-title" title="${escapeHtml(pl.name)}">${escapeHtml(pl.name)}</div>
    <div class="spotify-artist">${owner ? "por " + escapeHtml(owner) : ""}</div>
  `;
  card.addEventListener("click", () => _openPlaylist(pl));
  return card;
}

async function _openPlaylist(pl) {
  _resetDiscoverPanels();
  document.querySelector(".discover-tabs").style.display = "none";
  playlistCrumb.hidden = false;
  playlistCrumbTitle.textContent = pl.name;
  const meta = document.getElementById("playlistCrumbMeta");
  meta.textContent = pl.owner?.display_name ? `por ${pl.owner.display_name}` : "";

  setStatus(spotifyStatus, "Cargando canciones…");
  await _withSpotifyAuth(async () => {
    const res = await apiGet(`/api/spotify/playlist/${encodeURIComponent(pl.id)}/tracks`);
    const tracks = (res.items || [])
      .map((it) => it.track)
      .filter((t) => t && t.id);
    const total = res.total ?? tracks.length;
    meta.textContent =
      _tracksLabel(total) +
      (tracks.length < total ? ` (se muestran ${tracks.length})` : "") +
      (pl.owner?.display_name ? ` · por ${pl.owner.display_name}` : "");
    if (!tracks.length) {
      setStatus(spotifyStatus, "Esta playlist está vacía.");
      return;
    }
    spotifyStatus.textContent = "";
    renderCardsInto(spotifyGrid, tracks);
  });
}

playlistBackBtn.addEventListener("click", () => {
  document.querySelector(".discover-tabs").style.display = "";
  loadPlaylists();
});

// ---- Mis favoritas ----------------------------------------------------------

async function loadFavorites() {
  _resetDiscoverPanels();
  setStatus(spotifyStatus, "Trayendo tus favoritas de siempre…");
  await _withSpotifyAuth(async () => {
    const res = await apiGet("/api/spotify/top?time_range=long_term&limit=20");
    const tracks = res.items || [];
    if (!tracks.length) {
      setStatus(spotifyStatus, "Aún no tienes suficientes escuchas.");
      return;
    }
    spotifyStatus.textContent = "";
    renderCardsInto(spotifyGrid, tracks);
  });
}

// ---- Cards de tracks --------------------------------------------------------

function renderCardsInto(container, tracks) {
  container.innerHTML = "";
  const playSvg = `<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor"><path d="M8 5v14l11-7z"></path></svg>`;
  tracks.forEach((track) => {
    const imgUrl = track.album?.images?.[0]?.url || "";
    const artists = (track.artists || []).map((a) => a.name).join(", ");
    const title = track.name || "";
    const previewUrl = track.preview_url;
    const inLib = isInLibrary(title, artists);

    const card = document.createElement("div");
    card.className = "spotify-card";
    card.innerHTML = `
      <div class="spotify-img-container">
        ${imgUrl ? `<img src="${escapeHtml(imgUrl)}" class="spotify-img" alt="" loading="lazy">` : ""}
        ${previewUrl ? `<div class="spotify-preview-overlay"><button type="button" class="spotify-preview-btn" title="Adelanto" aria-label="Escuchar adelanto de ${escapeHtml(title)}">${playSvg}</button></div>` : ""}
      </div>
      <div class="spotify-title" title="${escapeHtml(title)}">${escapeHtml(title)}</div>
      <div class="spotify-artist" title="${escapeHtml(artists)}">${escapeHtml(artists)}</div>
      <button type="button" class="btn-download-spotify${inLib ? " in-lib" : ""}">${inLib ? "En tu biblioteca" : "Descargar al Lab"}</button>
    `;

    const previewBtn = card.querySelector(".spotify-preview-btn");
    if (previewBtn)
      previewBtn.addEventListener("click", () =>
        playPreview(previewUrl, previewBtn)
      );

    const btn = card.querySelector(".btn-download-spotify");
    if (inLib) {
      btn.disabled = true;
    } else {
      btn.addEventListener("click", () =>
        downloadFromSpotify(btn, title, artists)
      );
    }
    container.appendChild(card);
  });
}

// ---- Cableado de pestañas ---------------------------------------------------

discoverTabs.forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelector(".discover-tabs").style.display = "";
    discoverTabs.forEach((t) => {
      t.classList.toggle("active", t === tab);
      t.setAttribute("aria-pressed", String(t === tab));
    });
    const src = tab.dataset.src;
    if (src === "recap") loadRecap();
    else if (src === "playlists") loadPlaylists();
    else if (src === "top") loadFavorites();
  });
});
