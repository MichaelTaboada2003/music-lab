import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from fastapi import HTTPException

from app.routers import spotify


class SpotifyLoginTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache = Path(folder.name) / "spotify_auth.json"
        for patcher in (
            patch.object(spotify, "SPOTIFY_CACHE", self.cache),
            patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "id", "SPOTIFY_CLIENT_SECRET": "secreto"}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        spotify._pending_states.clear()

    def test_callback_sin_state_propio_no_pide_token(self):
        with patch.object(spotify, "_token_request") as request:
            response = spotify.spotify_callback(code="robado", state="inventado")
        request.assert_not_called()
        self.assertIn("spotify=caducado", response.headers["location"])
        self.assertFalse(self.cache.exists())

    def test_state_solo_sirve_una_vez(self):
        state = spotify._new_state()
        with patch.object(spotify, "_token_request", return_value={"access_token": "a"}):
            first = spotify.spotify_callback(code="ok", state=state)
            second = spotify.spotify_callback(code="ok", state=state)
        self.assertEqual(first.headers["location"], "/#view-spotify")
        self.assertIn("caducado", second.headers["location"])

    def test_permiso_denegado_vuelve_a_la_app(self):
        response = spotify.spotify_callback(error="access_denied", state=spotify._new_state())
        self.assertIn("denegado", response.headers["location"])

    def test_token_privado_y_sin_temporales(self):
        spotify._save_token({"access_token": "a"})
        self.assertEqual(stat.S_IMODE(self.cache.stat().st_mode), 0o600)
        self.assertEqual([p.name for p in self.cache.parent.iterdir()], [self.cache.name])

    def test_renovar_reutiliza_el_token_ya_renovado(self):
        self.cache.write_text(json.dumps({"access_token": "nuevo", "refresh_token": "r"}))
        with patch.object(spotify, "_token_request") as request:
            self.assertEqual(spotify._refresh_token("viejo"), "nuevo")
        request.assert_not_called()

    def test_renovar_conserva_refresh_token(self):
        self.cache.write_text(json.dumps({"access_token": "viejo", "refresh_token": "r"}))
        with patch.object(spotify, "_token_request", return_value={"access_token": "nuevo"}):
            self.assertEqual(spotify._refresh_token("viejo"), "nuevo")
        self.assertEqual(json.loads(self.cache.read_text())["refresh_token"], "r")

    def test_403_tras_renovar_no_se_confunde_con_sesion_caducada(self):
        self.cache.write_text(json.dumps({"access_token": "viejo", "refresh_token": "r"}))

        def urlopen(request, timeout):
            expired = request.get_header("Authorization") == "Bearer viejo"
            body = b"" if expired else b"the user may not be registered."
            raise HTTPError(request.full_url, 401 if expired else 403, "", {}, io.BytesIO(body))

        with patch.object(spotify, "_token_request", return_value={"access_token": "nuevo"}), \
                patch.object(spotify.urllib.request, "urlopen", urlopen), \
                self.assertRaises(HTTPException) as caught:
            spotify.api_spotify_top()
        self.assertEqual(caught.exception.status_code, 403)
        self.assertIn("User Management", caught.exception.detail)

    def test_cache_corrupta_es_como_no_tener_sesion(self):
        self.cache.write_text("{roto")
        with self.assertRaises(HTTPException) as caught:
            spotify.api_spotify_top()
        self.assertEqual(caught.exception.status_code, 401)

    def test_limites_e_identificador(self):
        with patch.object(spotify, "_api_request", return_value={}) as request:
            spotify.api_spotify_top(limit=9999)
            spotify.api_spotify_playlists(limit=0)
        self.assertIn("limit=50", request.call_args_list[0].args[0])
        self.assertIn("limit=1", request.call_args_list[1].args[0])
        with self.assertRaises(HTTPException):
            spotify.api_spotify_playlist_tracks("../me")


if __name__ == "__main__":
    unittest.main()
