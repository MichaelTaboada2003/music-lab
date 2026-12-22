import tempfile
from pathlib import Path
import pytest

from library_metadata import _clean, split_artists
from library_artwork import _match_score, _normalize_tokens, search_catalog_covers


def test_clean_metadata_noise():
    assert _clean("Volando Remix (Video Oficial)") == "Volando Remix"
    assert _clean("Gata Negra De La Maldad (Video Oficial)") == "Gata Negra De La Maldad"
    assert _clean("Inmortal [Official Video]") == "Inmortal"
    assert _clean("Moscow Mule (Video Oficial) ｜ Un Verano Sin Ti") == "Moscow Mule"
    assert _clean("Volverte A Ver (Audio)") == "Volverte A Ver"
    assert _clean("Cancion (En Vivo)") == "Cancion"
    assert _clean("Tema (Remasterizado)") == "Tema"


def test_split_artists():
    assert split_artists("Mora x Bad Bunny x Sech") == ["Mora", "Bad Bunny", "Sech"]
    assert split_artists("Bad Bunny (ft Bomba Estéreo)") == ["Bad Bunny", "Bomba Estéreo"]
    assert split_artists("Kanye West ft. Pusha T, Chief Keef") == ["Kanye West", "Pusha T", "Chief Keef"]
    assert split_artists("Tainy, Álvaro Díaz") == ["Tainy", "Álvaro Díaz"]


def test_match_score_rejection():
    # Volando Remix vs Volando (Remix) -> Coincidencia alta
    score_match = _match_score("Volando Remix", "Mora x Bad Bunny x Sech", "Volando (Remix)", "Mora")
    assert score_match >= 0.7

    # Volando Remix vs LA CANCIÓN (OASIS) -> Debe dar 0.0 y ser descartado inmediatamente
    score_wrong = _match_score("Volando Remix", "Mora x Bad Bunny x Sech", "LA CANCIÓN", "J Balvin & Bad Bunny")
    assert score_wrong == 0.0


def test_search_catalog_covers_relevance():
    candidates = search_catalog_covers("Volando Remix", "Mora x Bad Bunny x Sech", limit=5)
    assert len(candidates) > 0
    # El primer candidato debe ser Volando (Remix) y nunca OASIS o LA CANCIÓN
    top = candidates[0]
    assert "volando" in top["title"].lower()
    for cand in candidates:
        assert cand["title"].lower() != "la canción"
        assert cand["album"].lower() != "oasis"


def test_match_score_penaliza_mismo_titulo_de_otro_artista():
    from library_artwork import _match_score
    bueno = _match_score("LA DROGA", "BAD BUNNY", "LA DROGA", "Bad Bunny")
    otro = _match_score("LA DROGA", "BAD BUNNY", "La Droga", "Charlie Chimi")
    assert bueno == 1.0
    assert otro < 0.45


def test_match_score_penaliza_palabras_extra_del_candidato():
    from library_artwork import _match_score
    exacto = _match_score("La Droga", "", "La Droga", "X")
    extra = _match_score("La Droga", "", "La Droga (Adicto A Ti)", "X")
    assert exacto > extra


def test_nombre_todo_mayusculas_se_lee_artista_titulo():
    from library_metadata import _infer_from_filename
    assert _infer_from_filename(
        "BAD BUNNY - LA DROGA ｜ EL ÚLTIMO TOUR DEL MUNDO [Visualizer]"
    ) == ("LA DROGA", "BAD BUNNY")
    assert _infer_from_filename("MOJABI GHOST - Tainy, Bad Bunny") == ("MOJABI GHOST", "Tainy, Bad Bunny")


def test_clip_info_detecta_recortes_sin_lanzar_ffprobe(monkeypatch, tmp_path):
    import library_metadata

    def boom(*args, **kwargs):
        raise AssertionError("clip_info no debe invocar ffprobe")

    monkeypatch.setattr(library_metadata.media_probe.subprocess, "run", boom)
    monkeypatch.setattr(library_metadata, "_METADATA_PATH", tmp_path / "meta.json")
    assert library_metadata.clip_info(tmp_path / "Tema (recorte).mp3") == (True, "")
    assert library_metadata.clip_info(tmp_path / "Tema (recorte) (2).mp3")[0] is True
    assert library_metadata.clip_info(tmp_path / "Tema.mp3") == (False, "")
    library_metadata.mark_as_clip("Otro", "Tema")
    assert library_metadata.clip_info(tmp_path / "Otro.mp3") == (True, "Tema")


def test_clean_restaura_caracteres_de_ytdlp_y_quita_official():
    # yt-dlp guarda "Lo Siento BB:/" como "Lo Siento BB：⧸" y Deezer no encontraba nada.
    assert _clean("Lo Siento BB：⧸ (Official)") == "Lo Siento BB:/"
    assert _clean("Tema (Letra)") == "Tema"
    assert _clean("Tema (Official Lyric Video)") == "Tema"
    assert _clean("Tema (Official Music Video) [HD]") == "Tema"
    # Lo que distingue a la canción se conserva.
    assert _clean("Volando (Remix)") == "Volando (Remix)"
    assert _clean("Tema (feat. Sech)") == "Tema (feat. Sech)"
    assert _clean("Con Calma (Con Calma)") == "Con Calma (Con Calma)"


def test_relevance_acepta_titulo_y_artista_invertidos():
    from library_artwork import _relevance
    # "Que No Se Enteren  - Silvestre Dangond" se lee al revés desde el nombre.
    invertido = _relevance("Silvestre Dangond", "Que No Se Enteren", "Que No Se enteren", "Silvestre Dangond")
    directo = _relevance("Que No Se Enteren", "Silvestre Dangond", "Que No Se enteren", "Silvestre Dangond")
    assert invertido >= 0.45
    assert directo > invertido
    # La lectura invertida no abre la puerta a canciones ajenas.
    assert _relevance("Silvestre Dangond", "Que No Se Enteren", "Otra Cosa", "Silvestre Dangond") < 0.45


def _fake_catalog(monkeypatch, responde):
    """Sustituye la red: Deezer devuelve ``responde(query)``; iTunes nunca encuentra nada."""
    import io
    import json as _json
    from urllib.parse import parse_qs, urlparse
    import library_artwork

    consultas = []

    def fake_urlopen(request, timeout=None):
        url = urlparse(request.full_url)
        if "deezer" in url.netloc:
            q = parse_qs(url.query)["q"][0]
            consultas.append(q)
            return io.BytesIO(_json.dumps({"data": responde(q)}).encode())
        return io.BytesIO(b'{"results": []}')

    monkeypatch.setattr(library_artwork, "urlopen", fake_urlopen)
    return consultas


def test_busqueda_reintenta_sin_parentesis_si_no_hay_resultados(monkeypatch):
    hit = {
        "title": "Lo Siento BB:/", "artist": {"name": "Tainy"}, "rank": 1,
        "album": {"title": "Lo Siento BB:/", "cover_xl": "https://x/cover.jpg"},
    }
    # Como Deezer: una palabra que no está en la canción deja la búsqueda vacía.
    consultas = _fake_catalog(monkeypatch, lambda q: [] if "Teaser" in q else [hit])
    candidatos = search_catalog_covers("Lo Siento BB:/ (Teaser)", "Tainy, Bad Bunny")
    assert [c["cover_url"] for c in candidatos] == ["https://x/cover.jpg"]
    assert "Lo Siento BB:/ (Teaser) Tainy" in consultas[:2]
    assert "Lo Siento BB:/ Tainy" in consultas


def test_busqueda_con_resultados_no_lanza_segunda_ronda(monkeypatch):
    hit = {
        "title": "Tema", "artist": {"name": "Artista"}, "rank": 1,
        "album": {"title": "Tema", "cover_xl": "https://x/tema.jpg"},
    }
    consultas = _fake_catalog(monkeypatch, lambda q: [hit])
    assert search_catalog_covers("Tema", "Artista")
    assert consultas == ["Tema Artista"]


def test_sin_portada_se_vuelve_a_buscar_pasado_un_dia(monkeypatch, tmp_path):
    import library_artwork

    canciones = tmp_path / "canciones"
    covers = tmp_path / ".covers"
    canciones.mkdir()
    covers.mkdir()
    song = canciones / "Artista - Tema.mp3"
    song.write_bytes(b"audio")
    monkeypatch.setattr(library_artwork, "CANCIONES_DIR", canciones)
    monkeypatch.setattr(library_artwork, "COVERS_DIR", covers)
    monkeypatch.setattr(library_artwork, "_CACHE_PATH", covers / "index.json")
    monkeypatch.setattr(library_artwork, "_extract_embedded", lambda s, o: False)

    reloj = [1_000_000.0]
    monkeypatch.setattr(library_artwork.time, "time", lambda: reloj[0])
    catalogo = {"hay": False, "busquedas": 0}

    def fake_catalog(s, output):
        catalogo["busquedas"] += 1
        if catalogo["hay"]:
            output.write_bytes(b"\xff\xd8" + b"0" * 2048)
        return catalogo["hay"]

    monkeypatch.setattr(library_artwork, "_download_catalog_artwork", fake_catalog)

    assert library_artwork.resolve_cover(song) is None
    # El fallo se recuerda: navegar no repite peticiones.
    assert library_artwork.resolve_cover(song) is None
    assert catalogo["busquedas"] == 1

    # Al día siguiente el catálogo ya responde (o volvió la red): se reintenta.
    catalogo["hay"] = True
    reloj[0] += library_artwork._MISSING_RETRY_S + 1
    cover = library_artwork.resolve_cover(song)
    assert cover is not None and cover.is_file()
    assert catalogo["busquedas"] == 2
