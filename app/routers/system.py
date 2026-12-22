"""
Estado de la instalación.
  - GET /api/sistema → qué herramientas hay y cuánto espacio queda
"""

import importlib.metadata
import importlib.util
import shutil

from fastapi import APIRouter

from ..config import BASE_DIR

router = APIRouter(tags=["sistema"])


def _package(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


@router.get("/api/sistema")
def api_sistema():
    ytdlp = _package("yt-dlp")
    whisper = _package("whisper-timestamped")
    demucs = _package("demucs")
    disk = shutil.disk_usage(BASE_DIR)
    return {
        "herramientas": [
            {"nombre": "ffmpeg", "ok": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
             "detalle": "Convertir, recortar y exportar"},
            {"nombre": "yt-dlp", "ok": bool(ytdlp), "version": ytdlp,
             "detalle": "Descargar canciones"},
            {"nombre": "Whisper", "ok": bool(whisper), "version": whisper,
             "detalle": "Sincronizar la letra"},
            {"nombre": "Demucs", "ok": bool(demucs), "version": demucs,
             "detalle": "Separar voz e instrumental"},
        ],
        "disco": {"libre": disk.free, "total": disk.total},
    }
