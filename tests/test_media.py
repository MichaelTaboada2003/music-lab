import io
import json

import numpy as np
import pytest
from PIL import Image

import audio_downloader
import audio_quality
import library_artwork
import media_probe
import vocal_separator
import waveform
from audio_trim import base_name


@pytest.mark.parametrize("written, expected", [
    ("Sr. X", "Sr. X"), ("Tema.mp3", "Tema"), ("Tema feat. Sech.MP3", "Tema feat. Sech"),
    ("../../fuera", "fuera"), ("a/b", "a b"), ("", ""),
])
def test_los_puntos_del_nombre_no_lo_cortan(written, expected):
    assert base_name(written) == expected


def test_errores_definitivos_no_se_reintentan():
    assert audio_downloader._is_final_error("ERROR: [youtube] x: Private video. Sign in")
    assert audio_downloader._is_final_error("Failed to resolve 'www.youtube.com'")
    assert not audio_downloader._is_final_error("HTTP Error 403: Forbidden")
    assert audio_downloader._is_youtube("https://music.youtube.com/watch?v=1")
    assert not audio_downloader._is_youtube("https://notyoutube.com/watch?v=1")


def test_la_descarga_informa_y_usa_la_primera_busqueda(monkeypatch, tmp_path):
    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            for hook in self.options["progress_hooks"]:
                hook({"status": "downloading", "total_bytes": 200, "downloaded_bytes": 100})
            (tmp_path / "Encontrada.mp3").write_bytes(b"x")
            return {"title": "consulta", "entries": [{"title": "Encontrada"}]}

        def prepare_filename(self, info):
            return str(tmp_path / f"{info['title']}.webm")

    monkeypatch.setattr(audio_downloader.yt_dlp, "YoutubeDL", FakeYDL)
    seen = []
    path = audio_downloader.download_audio(
        "ytsearch:algo", str(tmp_path), quiet=True, progress_cb=lambda phase, pct: seen.append(pct))
    assert path.name == "Encontrada.mp3"
    assert seen == [45.0]


def test_soundcheck_sobrevive_a_mover_la_carpeta(monkeypatch, tmp_path):
    song = tmp_path / "Tema.mp3"
    song.write_bytes(b"audio")
    stat = song.stat()
    monkeypatch.setattr(audio_quality, "CACHE_PATH", tmp_path / "quality.json")
    old = {"path": "/otra/carpeta/Tema.mp3", "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    audio_quality.CACHE_PATH.write_text(json.dumps({
        "version": audio_quality.CACHE_VERSION,
        "tracks": {old["path"]: {"signature": old, "analysis": {"gain_db": 1.5}}},
    }), encoding="utf-8")
    assert audio_quality.get_cached_quality(song) == {"gain_db": 1.5}
    song.write_bytes(b"audio distinto")
    assert audio_quality.get_cached_quality(song) is None


def _image(fmt, size=(1600, 1200), mode="RGB"):
    buffer = io.BytesIO()
    Image.effect_noise(size, 60).convert(mode).save(buffer, format=fmt)
    return buffer.getvalue()


def test_portadas_webp_y_enormes_se_normalizan(tmp_path):
    output = tmp_path / "cover.jpg"
    assert library_artwork._store_image(_image("WEBP"), output)
    with Image.open(output) as image:
        assert image.format == "JPEG" and max(image.size) == library_artwork.MAX_COVER_PX
    assert not library_artwork._store_image(b"\xff\xd8" + b"0" * 4000, output)


def test_solo_se_descargan_imagenes_de_catalogos():
    allowed = library_artwork._is_catalog_image
    assert allowed("https://cdn-images.dzcdn.net/images/cover/x.jpg")
    assert allowed("https://is1-ssl.mzstatic.com/image/x.jpg")
    for url in ("file:///etc/passwd", "http://127.0.0.1:8000/api", "https://dzcdn.net.malo.example/x", ""):
        assert not allowed(url)


def test_miniatura_se_renueva_con_la_portada(monkeypatch, tmp_path):
    monkeypatch.setattr(library_artwork, "COVERS_DIR", tmp_path)
    song, cover = tmp_path / "Tema.mp3", tmp_path / "cover.jpg"
    cover.write_bytes(_image("JPEG", (900, 900)))
    thumb = library_artwork.thumbnail(song, cover, 80)
    with Image.open(thumb) as image:
        assert image.size == (96, 96)
    before = thumb.stat().st_mtime_ns
    import os
    os.utime(cover, ns=(before + 10**9, before + 10**9))
    assert library_artwork.thumbnail(song, cover, 80).stat().st_mtime_ns != before
    assert library_artwork.thumbnail(song, cover, 5000) == cover


def test_un_ffprobe_por_archivo_y_se_recuerda(monkeypatch, tmp_path):
    song = tmp_path / "Tema.mp3"
    song.write_bytes(b"x")
    calls = []

    def fake(path):
        calls.append(path)
        return {"duration": 61.0, "title": "T", "artist": "A"}

    monkeypatch.setattr(media_probe, "_run_ffprobe", fake)
    assert media_probe.duration(song) == 61.0
    assert media_probe.probe(song)["title"] == "T"
    assert len(calls) == 1
    song.write_bytes(b"xx")
    media_probe.probe(song)
    assert len(calls) == 2


def test_forma_de_onda_refleja_el_volumen():
    quiet, loud = np.full(4000, 500, np.int16), np.full(4000, 20000, np.int16)
    peaks = waveform._peaks(np.concatenate([quiet, loud]), 100)
    assert len(peaks) == 100
    assert max(peaks) == 100 and max(peaks[:49]) < 10
    assert waveform._peaks(np.array([], np.int16)) == []


def test_demucs_informa_y_se_puede_parar():
    import sys
    script = "import sys,time\nfor i in (10,60):\n sys.stdout.write(f'\\r {i}%|##| x'); sys.stdout.flush(); time.sleep(.1)"
    seen = []
    vocal_separator._run_demucs([sys.executable, "-c", script], lambda phase, pct: seen.append(pct))
    assert seen == [10, 60]

    class Stop(BaseException):
        pass

    def stop(phase, pct):
        raise Stop()

    with pytest.raises(Stop):
        vocal_separator._run_demucs(
            [sys.executable, "-c", script.replace("time.sleep(.1)", "time.sleep(30)")], stop)
    with pytest.raises(RuntimeError):
        vocal_separator._run_demucs([sys.executable, "-c", "raise SystemExit('mal')"])
