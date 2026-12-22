"""
Endpoints de canciones y letras:
  - GET  /api/canciones            → listado con flags (letra/karaoke cache)
  - POST /api/descargar            → descarga vía yt-dlp (audio_downloader)
  - GET  /api/letra/{stem}         → obtener texto de la letra
  - POST /api/letra/{stem}         → guardar/actualizar letra
  - POST /api/canciones/{stem}/recortar → recorta un fragmento como copia nueva
  - GET  /api/canciones/{stem}/onda → forma de onda para dibujarla
  - GET  /api/canciones/{stem}/archivo → descarga el audio original
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from audio_downloader import is_url, resolve_audio_source
from audio_trim import MIN_DURATION, probe_duration, trim_audio
import clip_lyrics
import lyrics_catalog
import media_probe
import waveform
from library_metadata import clip_span, get_metadata, mark_as_clip, save_metadata, set_favorite
from library_artwork import (
    apply_custom_cover, has_manual_cover, invalidate_cover, resolve_cover, search_catalog_covers, thumbnail,
)
from lyrics_sync import (
    _atomic_json_write, _lyrics_signature, parse_lyrics_file, quality_from_stanzas, retext_sync,
    sync_cache_is_current,
)

from ..config import CANCIONES_DIR, VIDEOS_DIR
from ..jobs import start_job
from ..utils import (
    cached_stem_is_current, find_song, instrumental_path_for, list_songs, lyrics_path_for, obtener_duracion,
    sync_cache_path_for, vocals_path_for, write_text_atomic,
)

router = APIRouter(tags=["songs"])


_sync_state_cache: dict[str, tuple[tuple, bool]] = {}


def _has_playable_sync(song) -> bool:
    """Leer y validar cada .sync.json (cientos de KB + sha256 de la letra) en
    cada listado es lo más caro de /api/canciones; el resultado se recuerda
    mientras no cambien audio, letra ni cache."""
    lyrics_path = lyrics_path_for(song.stem)
    cache_path = sync_cache_path_for(song.stem)
    try:
        firma = tuple(
            (st.st_mtime_ns, st.st_size)
            for st in (song.stat(), lyrics_path.stat(), cache_path.stat())
        )
    except OSError:
        return False  # falta la letra o la sincronización
    cached = _sync_state_cache.get(song.stem)
    if cached and cached[0] == firma:
        return cached[1]
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        playable = bool(
            sync_cache_is_current(data, str(song), str(lyrics_path))
            and data.get("quality", {}).get("playable")
        )
    except (OSError, ValueError, TypeError, AttributeError):
        playable = False
    _sync_state_cache[song.stem] = (firma, playable)
    return playable


def _video_stems() -> list[str]:
    try:
        return [v.stem for v in VIDEOS_DIR.iterdir() if v.suffix.lower() == ".mp4"]
    except OSError:
        return []


def _song_entry(p, video_stems=()) -> dict:
    metadata = get_metadata(p)
    extra = {}
    if metadata["kind"] == "clip":
        # Los videos se nombran "<canción> - <formato>…": así se sabe qué
        # recortes ya cumplieron su función y se pueden limpiar.
        extra["videos"] = sum(
            1 for name in video_stems if name == p.stem or name.startswith(f"{p.stem} - "))
        span = clip_span(p.stem)
        if span:
            extra["clip_start"] = span[0]
    inst_path = instrumental_path_for(p.stem)
    has_pista = cached_stem_is_current(inst_path, p)
    voc_path = vocals_path_for(p.stem)
    has_vocals = voc_path.is_file()
    return {
        "nombre": p.name,
        "stem": p.stem,
        "duracion": obtener_duracion(p),
        "segundos": media_probe.duration(p),
        "agregada": p.stat().st_mtime,
        **metadata,
        "tiene_letra": lyrics_path_for(p.stem).is_file(),
        "tiene_sync": _has_playable_sync(p),
        "tiene_pista": has_pista,
        "pista_url": f"/vocals/{quote(inst_path.name)}" if has_pista else None,
        "tiene_vocals": has_vocals,
        "vocals_url": f"/vocals/{quote(voc_path.name)}" if has_vocals else None,
        **extra,
    }


@router.get("/api/canciones")
def api_canciones():
    # El primer listado tras arrancar lanza ffprobe por canción; en paralelo
    # tarda lo que el archivo más lento, no la suma. Después todo sale de cache.
    with ThreadPoolExecutor(max_workers=8) as pool:
        videos = _video_stems()
        canciones = [entry for entry in pool.map(
            lambda song: _entry_or_none(song, videos), list_songs()) if entry]
    media_probe.flush()
    return {"canciones": canciones}


def _entry_or_none(song, videos) -> dict | None:
    try:
        return _song_entry(song, videos)
    except FileNotFoundError:
        return None  # se borró mientras se listaba


def _duration_or_none(song) -> float | None:
    try:
        return probe_duration(song)
    except Exception:
        return None


class DescargaRequest(BaseModel):
    url: str
    nombre: Optional[str] = None
    # Los conoce quien descarga desde un catálogo; evitan adivinarlos del nombre.
    titulo: Optional[str] = None
    artista: Optional[str] = None


@router.post("/api/descargar")
def api_descargar(payload: DescargaRequest):
    if not is_url(payload.url):
        raise HTTPException(400, "La fuente debe ser una URL válida (YouTube, etc.)")

    def task(progress_cb):
        progress_cb("Buscando el audio", None)
        antes = {p.name for p in list_songs()}
        resultado = resolve_audio_source(
            payload.url, output_dir=str(CANCIONES_DIR),
            filename=(payload.nombre or "").strip() or None,
            progress_cb=progress_cb,
        )
        ya_existia = resultado.name in antes
        if payload.titulo and payload.titulo.strip() and not ya_existia:
            save_metadata(resultado.stem, payload.titulo, payload.artista or "")
        # La letra llega con la canción; si el catálogo no la tiene o no hay
        # red, la descarga sigue siendo válida.
        letra = None
        try:
            progress_cb("Buscando la letra", 96)
            letra = lyrics_catalog.save_for_song(
                resultado, lyrics_path_for(resultado.stem), _duration_or_none(resultado))
        except Exception:
            letra = None
        progress_cb("Actualizando biblioteca", 100)
        return {
            "archivo": resultado.name,
            "stem": resultado.stem,
            "ya_existia": ya_existia,
            "letra": bool(letra),
            "letra_con_tiempos": bool(letra and letra["con_tiempos"]),
        }

    key = f"download:{payload.url}:{payload.nombre or ''}"
    return {"job_id": start_job(task, key=key, kind="descarga",
                                label=(payload.nombre or "").strip() or payload.url)}


@router.get("/api/letra/{stem}")
def api_obtener_letra(stem: str):
    if Path(stem).name != stem or stem.startswith("."):
        raise HTTPException(404, "Canción no encontrada")
    path = lyrics_path_for(stem)
    if not path.is_file():
        return {"existe": False, "texto": ""}
    return {"existe": True, "texto": path.read_text(encoding="utf-8")}


@router.post("/api/letra/{stem}/buscar")
def api_buscar_letra(stem: str, guardar: bool = False):
    """Busca la letra en el catálogo. Con `guardar` la escribe (sin pisar una
    existente salvo que se pida desde la vista de Letras tras revisarla)."""
    song = find_song(stem)
    duration = _duration_or_none(song)
    metadata = get_metadata(song)
    found = lyrics_catalog.find_lyrics(metadata["title"], metadata.get("artist", ""), duration)
    if not found or not found["plain"]:
        return {"encontrada": False, "texto": ""}
    guardada = False
    if guardar and not lyrics_path_for(stem).is_file():
        guardada = bool(lyrics_catalog.save_for_song(song, lyrics_path_for(stem), duration))
    elif found["synced"]:
        # Aunque la letra se revise antes de guardarla, los tiempos por verso
        # ya sirven para recortar con letra.
        lyrics_catalog.lrc_path_for(stem).write_text(found["synced"].strip() + "\n", encoding="utf-8")
    return {
        "encontrada": True, "texto": found["plain"], "guardada": guardada,
        "con_tiempos": bool(found["synced"]),
        "titulo": found["title"], "artista": found["artist"],
    }


class LetraRequest(BaseModel):
    texto: str


class MetadataRequest(BaseModel):
    title: str
    artist: str = ""


@router.post("/api/canciones/{stem}/metadata")
def api_guardar_metadata(stem: str, payload: MetadataRequest):
    song = find_song(stem)
    try:
        metadata = save_metadata(song.stem, payload.title, payload.artist)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not has_manual_cover(song):
        invalidate_cover(song)
        resolve_cover(song)
    return {"status": "ok", "metadata": metadata}


class FavoritaRequest(BaseModel):
    favorita: bool


@router.post("/api/canciones/{stem}/favorita")
def api_favorita(stem: str, payload: FavoritaRequest):
    set_favorite(find_song(stem).stem, payload.favorita)
    return {"favorita": payload.favorita}


@router.get("/api/canciones/{stem}/onda")
def api_onda(stem: str):
    song = find_song(stem)
    try:
        return {"picos": waveform.waveform_for(song), "duracion": media_probe.duration(song)}
    except RuntimeError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/canciones/{stem}/archivo")
def api_archivo(stem: str):
    song = find_song(stem)
    return FileResponse(song, filename=song.name)


@router.get("/api/canciones/{stem}/cover")
def api_cover_cancion(stem: str, size: Optional[int] = Query(default=None, ge=16, le=2000)):
    song = find_song(stem)
    cover = resolve_cover(song)
    if not cover:
        # Sin no-store el navegador cachea el 404 por heurística y sigue
        # mostrando el hueco aunque la canción ya tenga portada (por ejemplo,
        # un recorte que hereda la del original).
        raise HTTPException(
            404, "No hay carátula disponible",
            headers={"Cache-Control": "no-store"},
        )
    if size:
        cover = thumbnail(song, cover, size)
    return FileResponse(
        cover,
        media_type="image/jpeg",
        # no-cache: el navegador revalida con ETag (304 si no cambió). Con
        # max-age largo seguía mostrando la portada anterior tras corregirla.
        headers={"Cache-Control": "no-cache"},
    )


@router.post("/api/canciones/{stem}/cover/refresh")
def api_refresh_cover(stem: str):
    song = find_song(stem)
    invalidate_cover(song)
    cover = resolve_cover(song)
    return {"status": "ok", "has_cover": bool(cover)}


@router.get("/api/canciones/{stem}/cover/search")
def api_search_cover(stem: str, q: Optional[str] = None):
    song = find_song(stem)
    metadata = get_metadata(song)
    title = (q or "").strip() or metadata.get("title") or song.stem
    artist = metadata.get("artist") or ""
    candidates = search_catalog_covers(title, artist, limit=8)
    return {"candidates": candidates}


class CoverApplyRequest(BaseModel):
    image_url: Optional[str] = None


@router.post("/api/canciones/{stem}/cover/apply")
def api_apply_cover(stem: str, payload: CoverApplyRequest):
    song = find_song(stem)
    if not payload.image_url:
        raise HTTPException(400, "Debe proporcionar una URL de imagen.")
    success = apply_custom_cover(song, image_url=payload.image_url)
    if not success:
        raise HTTPException(400, "No se pudo descargar o procesar la imagen seleccionada.")
    return {"status": "ok"}


@router.post("/api/canciones/{stem}/cover/upload")
async def api_upload_cover(stem: str, request: Request):
    song = find_song(stem)
    # Se corta en cuanto se pasa del límite, sin cargar antes todo en memoria.
    contents = bytearray()
    async for chunk in request.stream():
        contents += chunk
        if len(contents) > 10_000_000:
            raise HTTPException(413, "La imagen es demasiado pesada (máximo 10MB).")
    if not contents:
        raise HTTPException(400, "No se recibieron datos de imagen.")
    success = await run_in_threadpool(apply_custom_cover, song, bytes(contents))
    if not success:
        raise HTTPException(400, "El archivo subido no es una imagen válida (usa JPG, PNG o WebP).")
    return {"status": "ok"}


class RecorteRequest(BaseModel):
    start: float = Field(default=0.0, ge=0)
    end: Optional[float] = Field(default=None, gt=0)
    nombre_salida: Optional[str] = None
    fade_in: float = Field(default=0.0, ge=0, le=10)
    fade_out: float = Field(default=0.0, ge=0, le=10)


@router.post("/api/canciones/{stem}/recortar")
def api_recortar_cancion(stem: str, payload: RecorteRequest):
    """Guarda el tramo elegido como una canción nueva. El original no se toca:
    la letra y el karaoke del tema completo siguen siendo válidos."""
    song = find_song(stem)
    if payload.end is not None and payload.end - payload.start < MIN_DURATION:
        raise HTTPException(400, f"El fragmento debe durar al menos {MIN_DURATION:g} segundos.")

    nombre = (payload.nombre_salida or "").strip() or None
    if nombre and Path(nombre).name != nombre:
        raise HTTPException(400, "El nombre del recorte no puede incluir carpetas.")

    def task(progress_cb):
        progress_cb("Preparando recorte", None)
        # La portada del original viaja al recorte: el corte descarta las pistas
        # de video del archivo, que es donde vive la carátula incrustada.
        recorte = trim_audio(
            song,
            start=payload.start, end=payload.end,
            output_dir=CANCIONES_DIR, filename=nombre,
            fade_in=payload.fade_in, fade_out=payload.fade_out,
            cover=resolve_cover(song),
            progress_cb=progress_cb,
        )
        # Sin ficha propia el recorte aparecería con el nombre crudo del
        # archivo; hereda la del original para no perder el artista.
        origen = get_metadata(song)
        try:
            save_metadata(
                recorte.stem,
                recorte.stem if nombre else f"{origen['title']} (recorte)",
                origen.get("artist", ""),
            )
        except ValueError:
            pass  # La ficha es un extra: el recorte ya está en disco.
        # La marca sobrevive a cualquier renombrado de la ficha, así que la
        # interfaz puede separar canciones de recortes sin mirar el nombre.
        duracion_origen = probe_duration(song)
        mark_as_clip(recorte.stem, song.stem, start=payload.start,
                     source_duration=duracion_origen)
        # El recorte nace con los versos que suenan en él (y con karaoke si la
        # canción completa ya estaba sincronizada).
        letra = {"versos": 0, "karaoke": False}
        try:
            fin = duracion_origen if payload.end is None else min(payload.end, duracion_origen)
            letra = clip_lyrics.derive_clip_lyrics(
                song, recorte, payload.start, fin, probe_duration(recorte))
        except Exception:
            pass  # la letra heredada es un extra: el recorte ya está en disco
        return {
            "archivo": recorte.name,
            "stem": recorte.stem,
            "duracion": obtener_duracion(recorte),
            "versos": letra["versos"],
            "karaoke": letra["karaoke"],
        }

    key = (f"trim:{stem}:{payload.start}:{payload.end}:{nombre or ''}:"
           f"{payload.fade_in}:{payload.fade_out}")
    return {"job_id": start_job(task, key=key, kind="recorte", stem=stem,
                                label=nombre or get_metadata(song)["title"])}


def _carry_over_sync(song: Path, path: Path, cache_path: Path, texto: str) -> bool:
    """Guarda `texto` conservando los tiempos si la edición no los altera.

    Devuelve False si la letra cambió de verdad (la sincronización ya no vale)."""
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if not sync_cache_is_current(data, str(song), str(path)):
            return False
    except (OSError, ValueError):
        return False
    write_text_atomic(path, texto)
    stanzas = retext_sync(data, parse_lyrics_file(str(path)))
    if stanzas is None:
        return False
    data["stanzas"] = stanzas
    data["quality"] = quality_from_stanzas(stanzas)
    data["lyrics_signature"] = _lyrics_signature(str(path))
    data["lyrics_mtime"] = path.stat().st_mtime
    _atomic_json_write(cache_path, data)
    return True


@router.post("/api/letra/{stem}")
def api_guardar_letra(stem: str, payload: LetraRequest):
    song = find_song(stem)  # 404 si no existe la canción
    path = lyrics_path_for(stem)
    texto = payload.texto.replace("\r\n", "\n").strip()
    if not texto:
        raise HTTPException(400, "La letra está vacía.")
    texto += "\n"
    cache_path = sync_cache_path_for(stem)
    if path.is_file() and path.read_text(encoding="utf-8") == texto:
        return {"status": "ok", "cache_invalidada": False, "sin_cambios": True,
                "sync_conservada": cache_path.is_file()}
    if not cache_path.is_file():
        write_text_atomic(path, texto)
        return {"status": "ok", "cache_invalidada": False}
    if _carry_over_sync(song, path, cache_path, texto):
        return {"status": "ok", "cache_invalidada": False, "sync_conservada": True}
    # Palabras añadidas o quitadas desplazan toda la alineación posterior.
    write_text_atomic(path, texto)
    cache_path.unlink(missing_ok=True)
    return {"status": "ok", "cache_invalidada": True}
