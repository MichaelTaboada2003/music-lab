"""
Endpoints de karaoke (sincronización letra ↔ audio con Whisper).
  - GET  /api/karaoke/{stem}       → lee la cache .sync.json si existe
  - GET  /api/karaoke/{stem}/exportar?formato= → descarga .lrc / .srt / .vtt
  - POST /api/sincronizar/{stem}   → lanza job de sincronización
"""

import json
import math
from typing import Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

import lyrics_export
from library_metadata import get_metadata

from lyrics_sync import (
    _atomic_json_write,
    align_lyrics_to_audio,
    quality_from_stanzas,
    sync_cache_is_current,
)

from ..jobs import start_job
from ..utils import (
    cached_stem_is_current,
    find_song,
    instrumental_path_for,
    lyrics_path_for,
    sync_cache_path_for,
    vad_value,
    vocals_path_for,
)

router = APIRouter(tags=["karaoke"])


@router.get("/api/karaoke/{stem}")
def api_karaoke_cache(stem: str):
    song = find_song(stem)
    lyrics_path = lyrics_path_for(stem)
    cache = sync_cache_path_for(stem)
    voc_path = vocals_path_for(stem)
    inst_path = instrumental_path_for(stem)
    tiene_vocals = voc_path.is_file()
    tiene_pista = cached_stem_is_current(inst_path, song)
    vocals_url = f"/vocals/{quote(voc_path.name)}" if tiene_vocals else None
    pista_url = f"/vocals/{quote(inst_path.name)}" if tiene_pista else None

    base_payload = {
        "tiene_vocals": tiene_vocals,
        "tiene_pista": tiene_pista,
        "vocals_url": vocals_url,
        "pista_url": pista_url,
    }

    if not cache.is_file():
        return {"existe": False, "actual": False, **base_payload}

    try:
        with open(cache, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"existe": False, "actual": False, "stale": True, **base_payload}

    actual = lyrics_path.is_file() and sync_cache_is_current(
        data, str(song), str(lyrics_path)
    )
    quality = data.get("quality") if actual else None
    return {
        "existe": bool(actual and quality and quality.get("playable")),
        "actual": actual,
        "stale": not actual,
        "datos": data if actual else None,
        "calidad": quality,
        **base_payload,
    }


@router.get("/api/karaoke/{stem}/exportar")
def api_exportar_letra(stem: str, formato: Literal["lrc", "elrc", "srt", "vtt"] = "lrc"):
    """Letra sincronizada para usarla en otro reproductor o editor de video."""
    song = find_song(stem)
    try:
        data = json.loads(sync_cache_path_for(stem).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "Sincroniza la canción antes de exportar la letra.") from exc
    if not sync_cache_is_current(data, str(song), str(lyrics_path_for(stem))):
        raise HTTPException(409, "La letra o el audio cambiaron. Vuelve a sincronizar antes de exportar.")
    metadata = get_metadata(song)
    try:
        text = lyrics_export.export_lyrics(
            data.get("stanzas", []), formato, metadata["title"], metadata["artist"])
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    extension = "lrc" if formato == "elrc" else formato
    return Response(text, media_type="text/plain; charset=utf-8", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{stem}.{extension}')}",
    })


class SyncRequest(BaseModel):
    language: str = "auto"
    model: str = "medium"
    force: bool = False
    vad: Optional[str] = "auditok"
    separate_vocals: bool = True


@router.post("/api/karaoke/{stem}/pista")
def api_preparar_pista(stem: str):
    """Prepara la instrumental local para el modo karaoke del reproductor."""
    song = find_song(stem)
    if cached_stem_is_current(instrumental_path_for(stem), song):
        return {"lista": True}

    def _tarea(progress_cb):
        from vocal_separator import separate_instrumental

        progress_cb("Separando voz e instrumental (Demucs)", None)
        separate_instrumental(str(song), progress_cb=progress_cb)
        progress_cb("Pista instrumental lista", 100)
        return {"lista": True}

    job_id = start_job(_tarea, key=f"instrumental:{stem}", kind="pista", stem=stem,
                       label=get_metadata(song)["title"], heavy=True)
    return {"lista": False, "job_id": job_id}


class TimingAdjustment(BaseModel):
    stanza: int
    line: int
    word: int
    start: float
    end: float


class TimingAdjustmentsRequest(BaseModel):
    adjustments: list[TimingAdjustment]


def _all_words(stanzas):
    for stanza_index, stanza in enumerate(stanzas):
        for line_index, line in enumerate(stanza):
            for word_index, word in enumerate(line.get("words", [])):
                yield stanza_index, line_index, word_index, line, word


@router.post("/api/karaoke/{stem}/ajustes")
def api_guardar_ajustes(stem: str, payload: TimingAdjustmentsRequest):
    """Guarda tiempos manuales sin perder las firmas que validan el caché."""
    if not payload.adjustments:
        raise HTTPException(400, "No hay ajustes para guardar.")

    song = find_song(stem)
    lyrics_path = lyrics_path_for(stem)
    cache_path = sync_cache_path_for(stem)
    if not cache_path.is_file():
        raise HTTPException(404, "No existe una sincronización para esta canción.")

    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(409, "La sincronización no se puede leer. Vuelve a crearla.") from exc

    if not sync_cache_is_current(data, str(song), str(lyrics_path)):
        raise HTTPException(409, "La letra o el audio cambiaron. Vuelve a sincronizar antes de ajustar.")

    duration = data.get("duration")
    if not isinstance(duration, (int, float)) or duration <= 0:
        raise HTTPException(409, "La sincronización no tiene una duración válida. Vuelve a crearla.")

    lookup = {
        (stanza_index, line_index, word_index): (line, word)
        for stanza_index, line_index, word_index, line, word in _all_words(data.get("stanzas", []))
    }
    seen = set()
    for adjustment in payload.adjustments:
        key = (adjustment.stanza, adjustment.line, adjustment.word)
        if key in seen or key not in lookup:
            raise HTTPException(400, "Uno de los ajustes no corresponde a una palabra de esta canción.")
        seen.add(key)
        if not (
            math.isfinite(adjustment.start)
            and math.isfinite(adjustment.end)
            and 0 <= adjustment.start < adjustment.end <= duration
        ):
            raise HTTPException(400, "Cada palabra debe tener un inicio y fin válidos dentro de la canción.")

    for adjustment in payload.adjustments:
        line, word = lookup[(adjustment.stanza, adjustment.line, adjustment.word)]
        word["start"] = round(adjustment.start, 3)
        word["end"] = round(adjustment.end, 3)
        word["synced"] = True
        word["manual"] = True
        word["timing_repaired"] = False
        word["confidence"] = None

    previous_end = 0.0
    for _, _, _, line, word in _all_words(data["stanzas"]):
        start, end = word.get("start"), word.get("end")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or start < previous_end or end <= start:
            raise HTTPException(
                400,
                "Los tiempos deben mantenerse en el orden de la letra y no solaparse.",
            )
        previous_end = end
        line["start"] = line["words"][0]["start"]
        line["end"] = line["words"][-1]["end"]

    data["quality"] = quality_from_stanzas(data["stanzas"])
    _atomic_json_write(cache_path, data)
    return {"status": "ok", "datos": data, "calidad": data["quality"]}


@router.post("/api/sincronizar/{stem}")
def api_sincronizar(stem: str, payload: SyncRequest):
    song = find_song(stem)
    lp = lyrics_path_for(stem)
    if not lp.is_file():
        raise HTTPException(400, "Esta canción no tiene letra guardada todavía.")

    def _tarea(progress_cb):
        return align_lyrics_to_audio(
            str(song), str(lp),
            language=payload.language, model_name=payload.model, force=payload.force,
            vad=vad_value(payload.vad), separate_vocals=payload.separate_vocals,
            progress_cb=progress_cb,
        )

    job_id = start_job(_tarea, key=f"sync:{stem}", kind="sincronizar", stem=stem,
                       label=get_metadata(song)["title"], heavy=True)
    return {"job_id": job_id}
