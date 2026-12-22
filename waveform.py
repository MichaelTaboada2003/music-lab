"""Forma de onda de una canción para dibujarla en el navegador."""

import hashlib
import json
import subprocess
import threading
from pathlib import Path

import numpy as np

_BASE_DIR = Path(__file__).resolve().parent
WAVEFORMS_DIR = _BASE_DIR / ".waveforms"
BUCKETS = 600
_SAMPLE_RATE = 4000
_VERSION = 1
# Decodificar es breve pero intensivo: al saltar entre canciones no se apilan.
_decoding = threading.Semaphore(2)


def _cache_path(song: Path) -> Path:
    return WAVEFORMS_DIR / f"{hashlib.sha1(song.name.encode('utf-8')).hexdigest()}.json"


def _peaks(samples: np.ndarray, buckets: int = BUCKETS) -> list[int]:
    """Nivel de cada tramo entre 0 y 100, mezclando pico y energía media."""
    if samples.size == 0:
        return []
    edges = np.linspace(0, samples.size, min(buckets, samples.size) + 1, dtype=np.int64)[:-1]
    level = np.abs(samples.astype(np.float32))
    counts = np.diff(np.append(edges, samples.size))
    peak = np.maximum.reduceat(level, edges)
    rms = np.sqrt(np.add.reduceat(level ** 2, edges) / counts)
    mixed = 0.35 * peak + 0.65 * rms * 1.6
    # El percentil evita que un solo golpe aplaste el resto del dibujo.
    top = float(np.percentile(mixed, 98)) or 1.0
    return [int(round(value)) for value in np.clip(mixed / top, 0.0, 1.0) * 100]


def waveform_for(song: Path) -> list[int]:
    stat = song.stat()
    signature = [_VERSION, stat.st_mtime_ns, stat.st_size]
    cache = _cache_path(song)
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("signature") == signature:
            return data["peaks"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass

    command = [
        "ffmpeg", "-v", "error", "-nostdin", "-i", str(song), "-vn",
        "-ac", "1", "-ar", str(_SAMPLE_RATE), "-f", "s16le", "-",
    ]
    with _decoding:
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("No se pudo leer el audio con ffmpeg.") from exc
    raw = result.stdout
    peaks = _peaks(np.frombuffer(raw[: len(raw) // 2 * 2], dtype=np.int16))
    if not peaks:
        raise RuntimeError("El archivo no contiene audio legible.")
    try:
        WAVEFORMS_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"signature": signature, "peaks": peaks}), encoding="utf-8")
    except OSError:
        pass
    return peaks


def forget(song: Path) -> None:
    _cache_path(song).unlink(missing_ok=True)
