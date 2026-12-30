"""
Endpoints del generador de video estilo TikTok.
  - POST /api/video/{stem}              → lanza job de renderizado
  - GET  /api/video/{stem}/frame        → un frame de la exportación (vista previa)
  - GET  /api/videos                    → biblioteca de mp4 generados (con metadatos)
  - GET  /api/videos/{name}/poster      → portada del video
  - GET  /api/videos/{name}/download    → descarga el mp4
  - POST /api/videos/{name}/rename      → renombra
  - POST /api/videos/{name}/reveal      → lo muestra en el Finder (macOS)
  - DELETE /api/videos/{name}           → lo mueve a la papelera
"""

import io
import json
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from PIL import Image

import lyric_styles
import library_manager
import library_metadata
import media_probe
import tiktok_generator
import video_library
from library_artwork import resolve_cover

from ..config import VIDEOS_DIR
from ..jobs import start_job
from ..utils import find_song, lyrics_path_for, sync_cache_path_for, vad_value

router = APIRouter(tags=["video"])


class VideoRequest(BaseModel):
    language: str = "auto"
    model: str = "medium"
    force_sync: bool = False
    nombre_salida: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    titulo: Optional[str] = None
    artista: Optional[str] = None
    vad: Optional[str] = "auditok"
    separate_vocals: bool = True
    layout_style: Literal["player", "terminal", "color"] = "player"
    audio_volume: float = Field(default=1.0, ge=0.0, le=1.0)
    lyric_style: Literal["karaoke", "typing"] = "karaoke"
    lyric_flow: Literal["block", "line"] = "block"
    theme: Literal["terminal", "midnight", "sunset", "cloud"] = "terminal"
    font_family: Literal["mono", "modern", "editorial"] = "mono"
    font_size: Literal["compact", "balanced", "large"] = "balanced"
    bg_color: str = Field(default="#000000", pattern=r"^#[0-9a-fA-F]{6}$")
    text_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9a-fA-F]{6}$")


@router.post("/api/video/{stem}")
def api_generar_video(stem: str, payload: VideoRequest):
    song = find_song(stem)
    lp = lyrics_path_for(stem)
    if not lp.is_file():
        raise HTTPException(400, "Esta canción no tiene letra guardada todavía.")
    duration = media_probe.duration(song)
    start = payload.start_time or 0.0
    end = payload.end_time if payload.end_time is not None else duration
    if start < 0 or (end is not None and end - start < 0.5) or (duration and start >= duration):
        raise HTTPException(400, "El fragmento no es válido: revisa el inicio y el fin.")

    default_suffix = (
        "reproductor"
        if payload.layout_style == "player"
        else "color"
        if payload.layout_style == "color"
        else ("escritura" if payload.lyric_style == "typing" else "karaoke")
    )
    if payload.lyric_flow == "line":
        default_suffix = f"{default_suffix} - linea"
    # Tema, tipografía y estilo progresivo pertenecen únicamente a Terminal.
    # El Reproductor replica su identidad visual fija y no debe heredar una
    # selección oculta de la terminal ni reflejarla en el nombre del archivo.
    if payload.layout_style == "terminal":
        if payload.theme != "terminal":
            default_suffix = f"{default_suffix} - {payload.theme}"
        if payload.font_family != "mono" or payload.font_size != "balanced":
            default_suffix = f"{default_suffix} - {payload.font_family}-{payload.font_size}"
    if payload.layout_style == "color" and payload.lyric_style == "typing":
        default_suffix = f"{default_suffix} - escritura"
    audio_volume = payload.audio_volume if payload.layout_style == "player" else 1.0
    output_name = (payload.nombre_salida or f"{stem} - {default_suffix}").strip()
    if Path(output_name).name != output_name:
        raise HTTPException(400, "El nombre de salida no puede incluir carpetas.")
    # Solo se quita la extensión .mp4: cortar por el último punto dejaba
    # "Tema (feat. Sech) - reproductor" en "Tema (feat".
    if output_name.lower().endswith(".mp4"):
        output_name = output_name[:-4].strip()
    if not output_name or output_name.startswith("."):
        raise HTTPException(400, "El nombre de salida no es válido.")
    output_path = VIDEOS_DIR / f"{output_name}.mp4"

    clock_offset, clock_total = _audio_clock(song)
    titulo = (payload.titulo or "").strip() or library_metadata.get_metadata(song)["title"]

    def _tarea(progress_cb):
        tiktok_generator.create_tiktok_video(
            str(song), str(lp), str(output_path),
            language=payload.language, model=payload.model,
            force_sync=payload.force_sync,
            start_time=payload.start_time, end_time=payload.end_time,
            title=titulo, artist=payload.artista,
            vad=vad_value(payload.vad), separate_vocals=payload.separate_vocals,
            layout_style=payload.layout_style, audio_volume=audio_volume,
            lyric_style=payload.lyric_style, lyric_flow=payload.lyric_flow,
            theme=payload.theme,
            font_family=payload.font_family, font_size=payload.font_size,
            bg_color=payload.bg_color, text_color=payload.text_color,
            progress_cb=progress_cb, clock_offset=clock_offset, clock_total=clock_total,
        )
        return {"video": output_path.name}

    job_id = start_job(
        _tarea,
        key=(f"video:{stem}:{output_name}:{payload.layout_style}:{audio_volume}:"
             f"{payload.lyric_style}:{payload.lyric_flow}:{payload.theme}:"
             f"{payload.font_family}:{payload.font_size}:{payload.bg_color}:{payload.text_color}:"
             f"{payload.start_time}:{payload.end_time}"),
        kind="video", label=output_name, stem=stem, heavy=True,
    )
    return {"job_id": job_id}


def _video_path(name: str) -> Path:
    """Resuelve un mp4 de la carpeta de videos; rechaza rutas y archivos ajenos."""
    if Path(name).name != name or Path(name).suffix.lower() != ".mp4":
        raise HTTPException(400, "Nombre de video no válido.")
    path = VIDEOS_DIR / name
    if not path.is_file():
        raise HTTPException(404, "Video no encontrado.")
    return path


@router.get("/api/videos")
def api_videos():
    if not VIDEOS_DIR.is_dir():
        return {"videos": [], "items": [], "total_size": 0}
    items = video_library.describe_all(VIDEOS_DIR)
    return {
        "videos": [item["name"] for item in items],
        "items": items,
        "total_size": sum(item["size"] for item in items),
    }


@router.get("/api/videos/{name}/poster")
def api_video_poster(name: str):
    poster = video_library.poster_for(_video_path(name))
    if poster is None:
        raise HTTPException(404, "No se pudo generar la portada.")
    return FileResponse(poster, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get("/api/videos/{name}/download")
def api_video_download(name: str):
    path = _video_path(name)
    return FileResponse(path, media_type="video/mp4", filename=path.name)


class RenameRequest(BaseModel):
    nuevo_nombre: str = Field(min_length=1, max_length=180)


@router.post("/api/videos/{name}/rename")
def api_video_rename(name: str, payload: RenameRequest):
    path = _video_path(name)
    new_stem = payload.nuevo_nombre.strip()
    if new_stem.lower().endswith(".mp4"):
        new_stem = new_stem[:-4].strip()
    if not new_stem or Path(new_stem).name != new_stem or new_stem.startswith("."):
        raise HTTPException(400, "El nombre no puede incluir carpetas ni estar vacío.")
    target = VIDEOS_DIR / f"{new_stem}.mp4"
    if target == path:
        return video_library.describe(path)
    # En macOS "Tema" y "tema" son el mismo archivo: cambiar solo las
    # mayúsculas no es un choque.
    if target.exists() and not target.samefile(path):
        raise HTTPException(409, "Ya existe un video con ese nombre.")
    path.rename(target)
    video_library.forget(path)
    return video_library.describe(target)


@router.post("/api/videos/{name}/reveal")
def api_video_reveal(name: str):
    path = _video_path(name)
    if sys.platform != "darwin":
        raise HTTPException(501, "Mostrar en carpeta solo está disponible en macOS.")
    subprocess.Popen(["open", "-R", str(path)])
    return {"status": "ok"}


@router.delete("/api/videos/{name}")
def api_video_delete(name: str):
    path = _video_path(name)
    try:
        entry = library_manager.delete_video(path)
    except library_manager.LibraryError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    video_library.forget(path)
    return {"status": "ok", "entry": entry}


_SYNC_STANZAS: dict = {}


def _stanzas_for(stem: str):
    """Letra sincronizada del cache; se relee solo si el archivo cambió."""
    path = sync_cache_path_for(stem)
    if not path.is_file():
        raise HTTPException(400, "Sincroniza la canción antes de previsualizar.")
    stamp = path.stat().st_mtime_ns
    cached = _SYNC_STANZAS.get(stem)
    if cached is None or cached[0] != stamp:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HTTPException(409, "La sincronización está dañada. Vuelve a crearla.") from exc
        cached = (stamp, data.get("stanzas") or [])
        while len(_SYNC_STANZAS) >= 8:  # basta con las últimas canciones editadas
            _SYNC_STANZAS.pop(next(iter(_SYNC_STANZAS)), None)
        _SYNC_STANZAS[stem] = cached
    return cached[1]


def _audio_clock(song: Path) -> tuple[float, Optional[float]]:
    """(desplazamiento, duración total) del reloj que muestra la barra: el del
    tema original si la canción es un recorte guardado, o el propio archivo."""
    span = library_metadata.clip_span(song.stem)
    if span:
        return span
    return 0.0, media_probe.duration(song)


@lru_cache(maxsize=2)
def _player_scene(title, artist, cover_path, cover_stamp, audio_volume, audio_path):
    """Escena del Reproductor lista para pedirle cuadros (la portada va fechada
    para que un cambio de carátula la rehaga)."""
    del cover_stamp
    return tiktok_generator.build_karaoke_scene(
        None, title=title, artist=artist, video_size=tiktok_generator.PLAYER_VIDEO_SIZE,
        layout_style="player", cover_path=cover_path, audio_volume=audio_volume,
        audio_path=audio_path,
    )


@router.get("/api/video/{stem}/frame")
def api_video_frame(
    stem: str,
    t: float = Query(0.0, ge=0.0),
    layout_style: Literal["player", "terminal", "color"] = "color",
    audio_volume: float = Query(1.0, ge=0.0, le=1.0),
    theme: Literal["terminal", "midnight", "sunset", "cloud"] = "terminal",
    font_family: Literal["mono", "modern", "editorial"] = "modern",
    font_size: Literal["compact", "balanced", "large"] = "balanced",
    lyric_style: Literal["karaoke", "typing"] = "karaoke",
    lyric_flow: Literal["block", "line"] = "block",
    bg_color: str = Query("#5B21F5", pattern=r"^#[0-9a-fA-F]{6}$"),
    text_color: str = Query("#FFE14D", pattern=r"^#[0-9a-fA-F]{6}$"),
    start: Optional[float] = None,
    end: Optional[float] = None,
    titulo: Optional[str] = None,
    artista: Optional[str] = None,
    width: int = Query(540, ge=180, le=1080),
):
    """Un frame de la exportación (mismo código que el video) para la vista previa."""
    song = find_song(stem)
    stanzas = _stanzas_for(stem)
    try:
        cover = resolve_cover(song)
    except Exception:
        cover = None
    clock_offset, clock_total = _audio_clock(song)
    common = dict(
        audio_duration=clock_total, clock_offset=clock_offset,
        size=tiktok_generator.VIDEO_SIZE, title=titulo or stem, artist=artista, cover_path=cover,
        font_family=font_family, font_size=font_size, lyric_style=lyric_style,
        lyric_flow=lyric_flow, fragment_start=start, fragment_end=end, as_image=True,
    )
    if layout_style == "player":
        scene = _player_scene(titulo or stem, artista, str(cover) if cover else None,
                              cover.stat().st_mtime_ns if cover else 0, audio_volume, str(song))
        frame = scene.frame(
            stanzas, t, duration=clock_total, clock_offset=clock_offset,
            lyric_flow=lyric_flow, fragment_start=start, fragment_end=end,
        )
    elif layout_style == "color":
        frame = lyric_styles.render_color_frame(
            stanzas, t,
            bg=tiktok_generator.parse_hex_color(bg_color),
            text=tiktok_generator.parse_hex_color(text_color), **common,
        )
    else:
        frame = lyric_styles.render_terminal_frame(
            stanzas, t, theme=tiktok_generator._theme_for(theme), **common,
        )
    # La mitad exacta (1080 → 540, 1920 → 960) usa reduce(): es mucho más
    # rápido que un remuestreo general y se ve igual de nítido.
    if width == frame.width // 2:
        image = frame.reduce(2)
    else:
        image = frame.resize((width, round(width * frame.height / frame.width)), Image.BILINEAR)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=84)
    return Response(buffer.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
