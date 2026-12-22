"""Duración y tags de cada audio con una sola llamada a ffprobe por archivo.

Listar la biblioteca lanzaba dos ffprobe por canción en cada arranque. Aquí se
piden ambas cosas a la vez y el resultado se guarda en disco mientras el
archivo no cambie, así que el primer listado sale de caché.
"""

import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

_BASE_DIR = Path(__file__).resolve().parent
CANCIONES_DIR = _BASE_DIR / "canciones"
INDEX_PATH = _BASE_DIR / ".media_index.json"
_EMPTY = {"duration": None, "title": "", "artist": ""}

_lock = threading.Lock()
_index: dict[str, dict] | None = None
_dirty = False


def _load_locked() -> dict[str, dict]:
    global _index
    if _index is None:
        try:
            data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            _index = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _index = {}
    return _index


def _run_ffprobe(path: Path) -> dict | None:
    command = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:format_tags=title,artist",
        "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=15, check=False,
        )
        if result.returncode != 0:
            return None
        info = json.loads(result.stdout).get("format", {})
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    # Los contenedores no se ponen de acuerdo en mayúsculas (Ogg usa TITLE).
    tags = {str(key).lower(): value for key, value in (info.get("tags") or {}).items()}
    try:
        duration = float(info["duration"])
    except (KeyError, TypeError, ValueError):
        duration = None
    return {"duration": duration, "title": tags.get("title", ""), "artist": tags.get("artist", "")}


def probe(path: Path) -> dict:
    """``{"duration", "title", "artist"}`` del archivo; vacío si no se puede leer."""
    global _dirty
    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return dict(_EMPTY)
    signature = [stat.st_mtime_ns, stat.st_size]
    key = str(path)
    with _lock:
        entry = _load_locked().get(key)
        if entry and entry.get("signature") == signature:
            return entry["info"]
    info = _run_ffprobe(path)
    if info is None:
        return dict(_EMPTY)  # no se recuerda: ffprobe pudo fallar por otra causa
    with _lock:
        _load_locked()[key] = {"signature": signature, "info": info}
        _dirty = True
    return info


def duration(path: Path) -> float | None:
    return probe(path)["duration"]


def flush() -> None:
    """Guarda en disco lo aprendido y olvida los archivos que ya no existen."""
    global _dirty, _index
    with _lock:
        if not _dirty:
            return
        _dirty = False
        _index = {key: value for key, value in _load_locked().items() if os.path.exists(key)}
        # Solo la biblioteca se persiste; el resto (temporales, tests) es de paso.
        prefix = str(CANCIONES_DIR) + os.sep
        data = {key: value for key, value in _index.items() if key.startswith(prefix)}
        try:
            fd, temp = tempfile.mkstemp(prefix=".media-index.", dir=INDEX_PATH.parent, text=True)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(data, output, ensure_ascii=False)
            os.replace(temp, INDEX_PATH)
        except OSError:
            pass  # la caché es un extra: sin disco se vuelve a medir
