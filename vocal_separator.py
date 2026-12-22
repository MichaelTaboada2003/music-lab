"""
vocal_separator.py
=====================
Aísla la pista de voz de una canción usando Demucs. Transcribir solo la voz
(en vez de la mezcla completa) reduce drásticamente las "alucinaciones" de
Whisper sobre secciones instrumentales y mejora mucho la precisión de los
tiempos, que es la clave para una sincronía casi perfecta del karaoke.

El resultado se cachea en vocals/<nombre>.vocals.wav y
vocals/<nombre>.instrumental.wav para no volver a separar la misma canción
(Demucs es costoso en CPU).

Uso como librería:
    from vocal_separator import separate_vocals
    vocals_path = separate_vocals("canciones/cancion.mp3")
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VOCALS_DIR = BASE_DIR / "vocals"

DEFAULT_MODEL = "htdemucs"


STEM_EXTS = (".flac", ".mp3", ".wav")


def _find_cached_stem(stem: str, kind: str) -> Path | None:
    for ext in STEM_EXTS:
        p = VOCALS_DIR / f"{stem}.{kind}{ext}"
        if p.is_file():
            return p
    return None


def _cached_vocals_path(audio_path: Path) -> Path:
    found = _find_cached_stem(audio_path.stem, "vocals")
    return found if found is not None else (VOCALS_DIR / f"{audio_path.stem}.vocals.flac")


def _cached_instrumental_path(audio_path: Path) -> Path:
    found = _find_cached_stem(audio_path.stem, "instrumental")
    return found if found is not None else (VOCALS_DIR / f"{audio_path.stem}.instrumental.flac")


def _is_current(cache_path: Path, audio_path: Path) -> bool:
    try:
        return cache_path.is_file() and cache_path.stat().st_mtime >= audio_path.stat().st_mtime
    except OSError:
        return False


_PERCENT_RE = re.compile(r"(\d{1,3})%\|")


def _run_demucs(cmd: list[str], progress_cb=None) -> str:
    """Ejecuta Demucs leyendo su barra de progreso. Devuelve la salida si falla.

    Si `progress_cb` lanza (tarea cancelada), el proceso se detiene: antes
    seguía ocupando CPU y memoria hasta acabar."""
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    tail = ""
    last = -1
    try:
        # tqdm repinta con \r, así que no hay líneas que esperar.
        while chunk := process.stdout.read1(4096):
            tail = (tail + chunk.decode("utf-8", "replace"))[-4000:]
            found = _PERCENT_RE.findall(tail)
            if found and progress_cb and int(found[-1]) != last:
                last = int(found[-1])
                progress_cb("Separando voz e instrumental (Demucs)", last)
        process.wait()
    except BaseException:
        process.kill()
        process.wait()
        raise
    if process.returncode != 0:
        raise RuntimeError("Demucs falló al separar la voz.\n" + tail[-1500:])
    return tail


def separate_stems(audio_path: str, model: str = DEFAULT_MODEL, force: bool = False,
                   progress_cb=None) -> tuple[Path, Path]:
    """
    Separa voz e instrumental y devuelve ambas rutas (.flac, .mp3 o .wav).
    La caché se considera válida solo si los dos stems corresponden al audio
    actual: así una instalación previa que guardó solo la voz se actualiza al
    primer uso del modo karaoke.
    """
    audio_path = Path(audio_path)
    if not audio_path.is_file():
        raise FileNotFoundError(f"No existe el audio: {audio_path}")

    VOCALS_DIR.mkdir(parents=True, exist_ok=True)
    cached_vocals = _cached_vocals_path(audio_path)
    cached_instrumental = _cached_instrumental_path(audio_path)

    if not force and _is_current(cached_vocals, audio_path) and _is_current(cached_instrumental, audio_path):
        print(f"Usando stems cacheados: {cached_vocals}")
        return cached_vocals, cached_instrumental

    print(f"Separando la voz con Demucs ('{model}'), esto puede tardar un poco...")
    with tempfile.TemporaryDirectory() as tmpdir:
        # --two-stems=vocals genera vocals y no_vocals (usamos --flac para ahorrar ~50% de espacio sin pérdida).
        cmd = [
            sys.executable, "-m", "demucs",
            "--two-stems=vocals",
            "--flac",
            "-n", model,
            "-o", tmpdir,
            str(audio_path),
        ]
        _run_demucs(cmd, progress_cb)

        # Buscar stems generados (preferencia .flac, luego .wav o .mp3)
        vocal_matches = []
        instrumental_matches = []
        for ext in ("flac", "wav", "mp3"):
            vocal_matches = list(Path(tmpdir).glob(f"**/{audio_path.stem}/vocals.{ext}")) or list(Path(tmpdir).glob(f"**/vocals.{ext}"))
            instrumental_matches = list(Path(tmpdir).glob(f"**/{audio_path.stem}/no_vocals.{ext}")) or list(Path(tmpdir).glob(f"**/no_vocals.{ext}"))
            if vocal_matches and instrumental_matches:
                break

        if not vocal_matches or not instrumental_matches:
            raise RuntimeError("Demucs terminó pero no se encontraron los stems de voz e instrumental.")

        produced_vocals = vocal_matches[0]
        produced_instrumental = instrumental_matches[0]

        target_ext = produced_vocals.suffix
        cached_vocals = VOCALS_DIR / f"{audio_path.stem}.vocals{target_ext}"
        cached_instrumental = VOCALS_DIR / f"{audio_path.stem}.instrumental{target_ext}"

        shutil.move(str(produced_vocals), str(cached_vocals))
        shutil.move(str(produced_instrumental), str(cached_instrumental))

    print(f"Stems guardados en: {cached_vocals} y {cached_instrumental}")
    return cached_vocals, cached_instrumental


def separate_vocals(audio_path: str, model: str = DEFAULT_MODEL, force: bool = False,
                    progress_cb=None) -> Path:
    """Compatibilidad con la sincronización: devuelve solo el stem vocal."""
    vocals, _ = separate_stems(audio_path, model=model, force=force, progress_cb=progress_cb)
    return vocals


def separate_instrumental(audio_path: str, model: str = DEFAULT_MODEL, force: bool = False,
                          progress_cb=None) -> Path:
    """Devuelve la instrumental sin voz, preparándola con Demucs si hace falta."""
    _, instrumental = separate_stems(audio_path, model=model, force=force, progress_cb=progress_cb)
    return instrumental


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Aísla la voz de una canción con Demucs.")
    parser.add_argument("audio", help="Ruta al audio (mp3, wav, etc.)")
    parser.add_argument("-m", "--model", default=DEFAULT_MODEL, help="Modelo Demucs (htdemucs, htdemucs_ft, mdx_extra...)")
    parser.add_argument("--force", action="store_true", help="Fuerza re-separación aunque exista cache.")
    args = parser.parse_args()

    path = separate_vocals(args.audio, model=args.model, force=args.force)
    print(path)
