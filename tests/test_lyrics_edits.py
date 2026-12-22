import json
import os

import pytest

import lyrics_export
import lyrics_sync
from app.routers import songs


def _word(text, start, end):
    return {"text": text, "start": start, "end": end, "synced": True, "manual": False,
            "auto_refined": False, "timing_repaired": False, "confidence": 0.9}


@pytest.fixture
def song(tmp_path, monkeypatch):
    """Una canción sincronizada de verdad en una biblioteca temporal."""
    audio = tmp_path / "Tema.mp3"
    audio.write_bytes(b"audio")
    lyrics = tmp_path / "Tema.txt"
    lyrics.write_text("Hola mundo\nadios luna\n", encoding="utf-8")
    cache = tmp_path / "Tema.sync.json"
    stanzas = [[
        {"text": "Hola mundo", "start": 1.0, "end": 2.0,
         "words": [_word("Hola", 1.0, 1.4), _word("mundo", 1.5, 2.0)]},
        {"text": "adios luna", "start": 3.0, "end": 4.0,
         "words": [_word("adios", 3.0, 3.4), _word("luna", 3.5, 4.0)]},
    ]]
    cache.write_text(json.dumps({
        "cache_version": lyrics_sync.CACHE_VERSION, "duration": 5.0, "stanzas": stanzas,
        "audio_signature": lyrics_sync._audio_signature(str(audio)),
        "lyrics_signature": lyrics_sync._lyrics_signature(str(lyrics)),
        "quality": lyrics_sync.quality_from_stanzas(stanzas),
    }), encoding="utf-8")
    monkeypatch.setattr(songs, "find_song", lambda stem: audio)
    monkeypatch.setattr(songs, "lyrics_path_for", lambda stem: lyrics)
    monkeypatch.setattr(songs, "sync_cache_path_for", lambda stem: cache)
    return audio, lyrics, cache


def _save(texto):
    return songs.api_guardar_letra("Tema", songs.LetraRequest(texto=texto))


def _current(song):
    audio, lyrics, cache = song
    data = json.loads(cache.read_text(encoding="utf-8"))
    return data, lyrics_sync.sync_cache_is_current(data, str(audio), str(lyrics))


def test_guardar_sin_cambios_conserva_el_karaoke(song):
    result = _save("Hola mundo\nadios luna")
    assert result["sin_cambios"] and result["sync_conservada"]
    assert _current(song)[1]


def test_corregir_una_errata_conserva_los_tiempos(song):
    result = _save("¡Hola, mundo!\n\nAdiós lunas")
    assert result["sync_conservada"] and not result["cache_invalidada"]
    data, current = _current(song)
    assert current
    assert [[line["text"] for line in stanza] for stanza in data["stanzas"]] == [
        ["¡Hola, mundo!"], ["Adiós lunas"]]
    assert data["stanzas"][1][0]["words"][1]["text"] == "lunas"
    assert data["stanzas"][1][0]["start"] == 3.0


def test_anadir_palabras_invalida_la_sincronizacion(song):
    result = _save("Hola mundo nuevo\nadios luna")
    assert result["cache_invalidada"]
    assert not song[2].exists()
    assert song[1].read_text(encoding="utf-8") == "Hola mundo nuevo\nadios luna\n"


def test_letra_vacia_no_borra_la_existente(song):
    with pytest.raises(songs.HTTPException) as error:
        _save("   \n ")
    assert error.value.status_code == 400
    assert song[1].read_text(encoding="utf-8").startswith("Hola")


def test_mover_el_proyecto_no_invalida(song, tmp_path):
    audio, lyrics, cache = song
    other = tmp_path / "otra carpeta"
    other.mkdir()
    for path in (audio, lyrics):
        stat = path.stat()
        copy = other / path.name
        copy.write_bytes(path.read_bytes())
        os.utime(copy, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    data = json.loads(cache.read_text(encoding="utf-8"))
    assert lyrics_sync.sync_cache_is_current(data, str(other / "Tema.mp3"), str(other / "Tema.txt"))
    (other / "Tema.mp3").write_bytes(b"otro audio")
    assert not lyrics_sync.sync_cache_is_current(data, str(other / "Tema.mp3"), str(other / "Tema.txt"))


def test_exportar_formatos(song):
    stanzas = json.loads(song[2].read_text(encoding="utf-8"))["stanzas"]
    lrc = lyrics_export.export_lyrics(stanzas, "lrc", "Tema", "Artista")
    assert lrc.splitlines() == ["[ti:Tema]", "[ar:Artista]", "[00:01.00]Hola mundo", "[00:03.00]adios luna"]
    assert "<00:01.50> mundo" in lyrics_export.export_lyrics(stanzas, "elrc")
    srt = lyrics_export.export_lyrics(stanzas, "srt")
    # El subtítulo nunca pisa al siguiente.
    assert srt.startswith("1\n00:00:01,000 --> 00:00:03,000\nHola mundo\n\n2\n")
    assert lyrics_export.export_lyrics(stanzas, "vtt").startswith("WEBVTT\n\n00:00:01.000 -->")
    with pytest.raises(ValueError):
        lyrics_export.export_lyrics([], "srt")
