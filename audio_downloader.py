"""
audio_downloader.py
======================
Descarga audio desde una URL (YouTube, SoundCloud, etc. - lo que soporte
yt-dlp) y lo convierte a MP3 usando ffmpeg. Pensado para usarse con audio
del que tienes derechos (contenido propio, licencia libre/Creative Commons,
dominio público) o con la librería de sonidos con licencia de la propia
plataforma donde vayas a publicar. Descargar y republicar música protegida
por derechos de autor sin autorización no es responsabilidad de esta
herramienta, sino de cómo la uses.

Uso como script:
    python audio_downloader.py "https://youtube.com/watch?v=..." -o descargas

Uso como librería:
    from audio_downloader import download_audio, is_url
    path = download_audio("https://youtube.com/watch?v=...")
"""

import argparse
import errno
import os
import re
import sys
from pathlib import Path

def _sanitize_stdio() -> None:
    """Redirige stdout y stderr a devnull si la tubería fue cerrada por el proceso padre (EPIPE/Errno 32)."""
    for fd, name in ((1, "stdout"), (2, "stderr")):
        try:
            os.write(fd, b"")
        except OSError as e:
            if e.errno == errno.EPIPE:
                try:
                    devnull = os.open(os.devnull, os.O_WRONLY)
                    os.dup2(devnull, fd)
                    os.close(devnull)
                    setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
                except Exception:
                    pass

_sanitize_stdio()

def _safe_print(*args, **kwargs) -> None:
    """Imprime de forma segura ignorando BrokenPipeError si la salida estándar está cerrada."""
    try:
        print(*args, **kwargs)
    except (BrokenPipeError, OSError):
        pass

from audio_trim import base_name

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def is_url(value: str) -> bool:
    """True si el string parece una URL (http/https) o un ytsearch, False si es una ruta local."""
    val = value.strip()
    return bool(_URL_RE.match(val)) or val.startswith("ytsearch:")


def _is_youtube(url: str) -> bool:
    return url.strip().startswith("ytsearch") or bool(
        re.match(r"^https?://([\w-]+\.)*(youtube\.com|youtu\.be|youtube-nocookie\.com)/", url.strip(), re.IGNORECASE))


_NETWORK_ERRORS = ("failed to resolve", "getaddrinfo", "nodename nor servname", "network is unreachable")
_GONE_ERRORS = ("has been removed", "account associated with this video has been terminated",
                "no longer available")


def _is_final_error(message: str) -> bool:
    """Errores que no cambian probando con otro cliente de YouTube."""
    lower = message.lower()
    return any(text in lower for text in (
        *_NETWORK_ERRORS, *_GONE_ERRORS, "private video", "unsupported url"))


def download_audio(url: str, output_dir: str = ".", filename: str = None,
                    force: bool = False, quiet: bool = False, progress_cb=None) -> Path:
    """
    Descarga el audio de una URL y lo deja como .mp3 en output_dir.
    Si el archivo de destino ya existe y force=False, no vuelve a descargar
    (evita re-bajar la misma canción cada vez que corres el script).

    `progress_cb(fase, pct)` recibe el avance real de la descarga.

    Devuelve la ruta (Path) al archivo .mp3 resultante.
    """
    if yt_dlp is None:
        raise RuntimeError(
            "yt-dlp no está instalado. Instálalo con: pip install yt-dlp"
        )

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if filename:
        stem = base_name(filename)
        if not stem:
            raise ValueError("El nombre de la canción no es válido.")
        target = output_dir / f"{stem}.mp3"
        if target.is_file() and not force:
            _safe_print(f"El audio ya existe, usando cache: {target}")
            return target
        # yt-dlp interpreta el nombre como plantilla: un "100%" lo rompía.
        outtmpl = str(output_dir / f"{stem.replace('%', '%%')}.%(ext)s")
    else:
        outtmpl = str(output_dir / "%(title)s.%(ext)s")

    partials: set[str] = set()

    def on_download(event):
        partials.update(p for p in (event.get("tmpfilename"), event.get("filename")) if p)
        if progress_cb and event.get("status") == "downloading":
            total = event.get("total_bytes") or event.get("total_bytes_estimate")
            done = event.get("downloaded_bytes") or 0
            # La conversión a MP3 viene después: la descarga llega hasta el 90 %.
            progress_cb("Descargando audio", done / total * 90 if total else None)

    def on_postprocess(event):
        if progress_cb and event.get("status") == "started":
            progress_cb("Convirtiendo a MP3", 92)

    base_opts = {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "noplaylist": True,
        "quiet": quiet,
        "no_warnings": quiet,
        "remote_components": ["ejs:github"],
        "progress_hooks": [on_download],
        "postprocessor_hooks": [on_postprocess],
        "socket_timeout": 20,
    }

    # YouTube capa distintos clientes según el video. Probamos varias combinaciones
    # de player_client como fallback (algunos videos solo dan URL válida con
    # ciertos clientes y no con otros). Priorizamos clientes modernos y estables
    # como web_safari y android_vr que no requieren PO tokens estrictos.
    client_attempts = [
        "web_safari",
        "android_vr",
        "web_music",
        "web",
        "android",
        "mweb",
        "ios",
        "tv",
        None,
    ]
    if not _is_youtube(url):
        client_attempts = [None]  # los clientes son cosa de YouTube
    last_error = None

    _safe_print(f"Descargando audio de: {url}")
    for client in client_attempts:
        ydl_opts = dict(base_opts)
        if client:
            ydl_opts["extractor_args"] = {"youtube": {"player_client": [client]}}
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if info and info.get("entries"):
                    # Una búsqueda devuelve una lista, no la canción.
                    info = next(iter(info["entries"]))
                if filename:
                    result_path = target
                else:
                    base = ydl.prepare_filename(info)
                    result_path = Path(base).with_suffix(".mp3")
            if result_path.is_file():
                _safe_print(f"Audio listo: {result_path}")
                return result_path
        except (yt_dlp.utils.DownloadError, BrokenPipeError, OSError) as e:
            last_error = e
            if _is_final_error(str(e)):
                break
            if client:
                _safe_print(f"Falló con cliente '{client}', probando siguiente opción... ({e})")
            continue
        except BaseException:
            # Descarga cancelada: no dejar trozos en la biblioteca.
            for partial in partials:
                Path(partial).unlink(missing_ok=True)
                Path(f"{partial}.part").unlink(missing_ok=True)
            raise

    # Si el error es de DRM/protección, damos un mensaje corto y accionable
    # para que el frontend lo muestre tal cual al usuario.
    err_msg = str(last_error) if last_error else "error desconocido"
    lower = err_msg.lower()
    if "drm" in lower:
        raise RuntimeError(
            "Este video está protegido con DRM y no se puede descargar. "
            "Intenta con otra versión del mismo tema (por ejemplo, un lyric video u otra subida)."
        )
    if any(text in lower for text in _NETWORK_ERRORS):
        raise RuntimeError("No hay conexión con el servidor. Revisa tu internet y vuelve a intentarlo.")
    if "private video" in lower:
        raise RuntimeError("Este video es privado y no se puede descargar.")
    if "unsupported url" in lower:
        raise RuntimeError("Ese enlace no es de un sitio compatible.")
    if any(text in lower for text in _GONE_ERRORS):
        raise RuntimeError("Este video ya no está disponible. Prueba con otra versión del tema.")
    if "403" in lower:
        raise RuntimeError(
            "YouTube rechazó la descarga (403). Suele arreglarse actualizando yt-dlp: "
            "uv lock --upgrade-package yt-dlp && uv sync."
        )
    if "sign in" in lower or "confirm your age" in lower or "age-restricted" in lower:
        raise RuntimeError(
            "Este video requiere iniciar sesión o verificar edad y no se puede descargar."
        )
    raise RuntimeError(
        f"No se pudo descargar el audio tras varios intentos. Detalle: {err_msg}"
    )


def resolve_audio_source(source: str, output_dir: str = ".", filename: str = None,
                          force: bool = False, progress_cb=None) -> Path:
    """
    Punto de entrada único: si `source` es una URL, la descarga y devuelve
    la ruta local del mp3. Si ya es una ruta local, la devuelve tal cual
    (validando que exista).
    """
    if is_url(source):
        return download_audio(source, output_dir=output_dir, filename=filename, force=force,
                              progress_cb=progress_cb)

    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"El archivo de audio '{source}' no existe.")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Descarga audio desde una URL (YouTube y similares) y lo convierte a MP3."
    )
    parser.add_argument("url", help="URL del video/audio a descargar.")
    parser.add_argument("-o", "--output-dir", default=".", help="Carpeta de destino.")
    parser.add_argument("-f", "--filename", default=None, help="Nombre base del archivo (sin extensión).")
    parser.add_argument("--force", action="store_true", help="Fuerza re-descarga aunque ya exista el mp3.")

    args = parser.parse_args()
    download_audio(args.url, output_dir=args.output_dir, filename=args.filename, force=args.force)
