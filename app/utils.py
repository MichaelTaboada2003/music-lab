"""
app.utils
=============
Helpers compartidos entre routers: rutas a letras/sync cache, listado de
canciones locales, duración vía ffprobe y normalización de parámetros de
sincronización.
"""

import os
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import HTTPException

import media_probe

from .config import AUDIO_EXTS, CANCIONES_DIR, LETRAS_DIR, VOCALS_DIR


def obtener_duracion(ruta_archivo: Path) -> str:
    """Devuelve la duración del audio como 'M:SS'. Si no se puede leer
    (ffprobe no instalado o archivo corrupto), devuelve 'Desconocida'."""
    segundos = media_probe.duration(ruta_archivo)
    if segundos is None:
        return "Desconocida"
    return f"{int(segundos // 60)}:{int(segundos % 60):02d}"


def write_text_atomic(path: Path, text: str) -> None:
    """Escribe el archivo completo o no lo toca (corte de luz, disco lleno)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name[:40]}.", dir=path.parent, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(text)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def lyrics_path_for(stem: str) -> Path:
    return LETRAS_DIR / f"{stem}.txt"


def sync_cache_path_for(stem: str) -> Path:
    return LETRAS_DIR / f"{stem}.sync.json"


STEM_EXTS = (".flac", ".mp3", ".wav")


def find_cached_stem(stem: str, kind: str) -> Path | None:
    """Busca el stem cacheado probando .flac, .mp3 y .wav."""
    for ext in STEM_EXTS:
        p = VOCALS_DIR / f"{stem}.{kind}{ext}"
        if p.is_file():
            return p
    return None


def vocals_path_for(stem: str) -> Path:
    found = find_cached_stem(stem, "vocals")
    return found if found is not None else (VOCALS_DIR / f"{stem}.vocals.flac")


def instrumental_path_for(stem: str) -> Path:
    found = find_cached_stem(stem, "instrumental")
    return found if found is not None else (VOCALS_DIR / f"{stem}.instrumental.flac")


def cached_stem_is_current(stem_path: Path, song_path: Path) -> bool:
    """Comprueba que un stem cacheado sigue perteneciendo al audio actual."""
    try:
        return stem_path.is_file() and stem_path.stat().st_mtime >= song_path.stat().st_mtime
    except OSError:
        return False


def list_songs():
    if not CANCIONES_DIR.is_dir():
        return []
    return sorted(
        (p for p in CANCIONES_DIR.iterdir()
         if p.suffix.lower() in AUDIO_EXTS and not p.name.startswith(".") and p.is_file()),
        key=lambda p: p.stem.lower(),
    )


def find_song(stem: str) -> Path:
    """Busca una canción por stem. Lanza 404 HTTPException si no existe."""
    if stem and Path(stem).name == stem and not stem.startswith("."):
        for ext in AUDIO_EXTS:
            candidate = CANCIONES_DIR / f"{stem}{ext}"
            if candidate.is_file():
                return candidate
        # Extensión en mayúsculas u otra rareza: se recorre la carpeta.
        for p in list_songs():
            if p.stem == stem:
                return p
    raise HTTPException(404, "Canción no encontrada")


def vad_value(vad: Optional[str]):
    """Normaliza el parámetro VAD para pasarlo a lyrics_sync:
    'none'/'no'/'off'/'' → None (desactiva); otro string se propaga tal cual."""
    if not vad or str(vad).lower() in ("none", "no", "off", ""):
        return None
    return vad
