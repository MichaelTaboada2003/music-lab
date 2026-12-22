"""
Endpoints y cliente OAuth2 para la sección Descubrir (Spotify Web API).

Endpoints expuestos:
  - GET /api/spotify/login                       → redirige al flow OAuth
  - GET /callback                                 → recibe el code y guarda tokens
  - GET /api/spotify/top?limit&time_range         → top tracks del usuario
  - GET /api/spotify/top-artists?limit&time_range → top artists
  - GET /api/spotify/playlists?limit              → playlists del usuario
  - GET /api/spotify/playlist/{id}/tracks         → tracks (embebidos, ver notas)

Notas de restricciones de la Web API (Nov. 2024):
  - /v1/playlists/{id}/tracks responde 403 en apps sin extended quota mode.
    Usamos /v1/playlists/{id} con `fields` que sí incluye los tracks
    embebidos y los aplanamos al shape uniforme.
  - /v1/me/playlists devuelve tracks:null; el conteo real solo se obtiene
    al pedir la playlist individual.
"""

import base64
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from ..config import SPOTIFY_CACHE, SPOTIFY_REDIRECT_URI

router = APIRouter(tags=["spotify"])


# ---------------------------------------------------------------------------
# Manejo del token cacheado en disco (spotify_auth.json)
# ---------------------------------------------------------------------------

# Dos peticiones a la vez con el token caducado no deben renovarlo dos veces:
# Spotify puede invalidar el refresh_token anterior y dejar la sesión rota.
_token_lock = threading.Lock()


def _load_token():
    try:
        data = json.loads(SPOTIFY_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _save_token(data):
    """Guarda las credenciales de forma atómica y legibles solo por el usuario."""
    partial = SPOTIFY_CACHE.with_name(f"{SPOTIFY_CACHE.name}.{secrets.token_hex(4)}.tmp")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(partial, SPOTIFY_CACHE)
    finally:
        partial.unlink(missing_ok=True)


def _token_request(fields: dict) -> dict:
    """POST al endpoint de tokens con las credenciales de la aplicación."""
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise HTTPException(500, "Faltan SPOTIFY_CLIENT_ID o SPOTIFY_CLIENT_SECRET en .env")
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    req = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=urllib.parse.urlencode(fields).encode("utf-8"),
        method="POST",
    )
    req.add_header("Authorization", f"Basic {basic}")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(req, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def _refresh_token(expired: str) -> str:
    """Renueva el access_token `expired`; si otra petición ya lo hizo, usa ese."""
    with _token_lock:
        current = _load_token() or {}
        if current.get("access_token") and current["access_token"] != expired:
            return current["access_token"]
        refresh_token = current["refresh_token"]
        new_data = _token_request({
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        })
        # Spotify solo manda refresh_token cuando lo rota.
        new_data.setdefault("refresh_token", refresh_token)
        _save_token(new_data)
        return new_data["access_token"]


_NOT_REGISTERED = (
    "Spotify rechaza tu cuenta porque no está autorizada en la aplicación. Añádela en "
    "developer.spotify.com/dashboard → tu app → Settings → User Management."
)
_FRIENDLY_ERRORS = {
    403: "Spotify no permite consultar esto con tu cuenta o aplicación.",
    404: "Spotify no encontró lo que pediste.",
    429: "Spotify recibió demasiadas peticiones. Espera un minuto y vuelve a intentarlo.",
}


def _api_request(endpoint: str, method: str = "GET", body=None):
    """Llamada autenticada a la Web API de Spotify con retry automático en
    401 (refresca token y reintenta una sola vez)."""
    token_data = _load_token()
    if not token_data or "access_token" not in token_data:
        raise HTTPException(401, "No has iniciado sesión en Spotify")

    access_token = token_data["access_token"]

    def make_req(tk):
        url = f"https://api.spotify.com/{endpoint}"
        req = urllib.request.Request(url, method=method)
        req.add_header("Authorization", f"Bearer {tk}")
        if body is not None:
            req.add_header("Content-Type", "application/json")
            req.data = json.dumps(body).encode("utf-8")
        with urllib.request.urlopen(req, timeout=12) as response:
            return json.loads(response.read().decode("utf-8"))

    def authorized_req():
        try:
            return make_req(access_token)
        except urllib.error.HTTPError as e:
            if e.code != 401 or "refresh_token" not in token_data:
                raise
        try:
            new_token = _refresh_token(access_token)
        except Exception:
            raise HTTPException(401, "Sesión expirada y no se pudo renovar.")
        # Fuera del try: un 403 con el token ya renovado no es una sesión caducada,
        # y pedir que se inicie sesión otra vez no lo arreglaría.
        return make_req(new_token)

    try:
        return authorized_req()
    except HTTPException:
        raise
    except urllib.error.HTTPError as e:
        if e.code == 403 and b"not be registered" in e.read():
            raise HTTPException(403, _NOT_REGISTERED)
        if e.code in _FRIENDLY_ERRORS:
            raise HTTPException(e.code, _FRIENDLY_ERRORS[e.code])
        raise HTTPException(502, f"Spotify respondió con un error ({e.code}).")
    except Exception as e:
        raise HTTPException(502, f"No se pudo conectar con Spotify: {e}")


# ---------------------------------------------------------------------------
# OAuth: login + callback
# ---------------------------------------------------------------------------

# El `state` liga cada vuelta de Spotify a un inicio de sesión hecho aquí: sin él,
# un enlace ajeno a /callback podía vincular la app a la cuenta de otra persona.
_STATE_TTL_SECONDS = 600
_pending_states: dict[str, float] = {}


def _new_state() -> str:
    now = time.monotonic()
    for state, expires in list(_pending_states.items()):
        if expires < now:
            _pending_states.pop(state, None)
    state = secrets.token_urlsafe(24)
    _pending_states[state] = now + _STATE_TTL_SECONDS
    return state


def _consume_state(state: str) -> bool:
    return _pending_states.pop(state, 0) >= time.monotonic()


@router.get("/api/spotify/login")
def spotify_login():
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    if not client_id:
        raise HTTPException(500, "Falta SPOTIFY_CLIENT_ID en .env")
    # user-top-read: top tracks/artists (favoritas y recap).
    # playlist-read-private: leer playlists privadas del usuario.
    # playlist-read-collaborative: leer playlists colaborativas.
    query = urllib.parse.urlencode({
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": SPOTIFY_REDIRECT_URI,
        "scope": "user-top-read playlist-read-private playlist-read-collaborative",
        "state": _new_state(),
    })
    return RedirectResponse(f"https://accounts.spotify.com/authorize?{query}")


@router.get("/callback")
def spotify_callback(code: str = "", state: str = "", error: str = ""):
    """Vuelta de Spotify. Siempre devuelve a la app, con el motivo si falló."""
    def back(outcome: str = ""):
        return RedirectResponse(f"/{'?spotify=' + outcome if outcome else ''}#view-spotify")

    if not _consume_state(state):
        return back("caducado")
    if error or not code:
        return back("denegado")
    try:
        _save_token(_token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": SPOTIFY_REDIRECT_URI,
        }))
    except Exception as exc:
        print(f"[spotify] no se pudo completar el inicio de sesión: {exc}")
        return back("error")
    return back()


# ---------------------------------------------------------------------------
# Descubrir: top tracks/artists, playlists
# ---------------------------------------------------------------------------

_TIME_RANGES = {"short_term", "medium_term", "long_term"}


def _norm_time_range(tr: str) -> str:
    """Valida y normaliza el parámetro time_range de Spotify."""
    return tr if tr in _TIME_RANGES else "long_term"


def _clamp_limit(limit: int) -> int:
    """La Web API solo acepta de 1 a 50 elementos por página."""
    return max(1, min(50, limit))


@router.get("/api/spotify/top")
def api_spotify_top(limit: int = 20, time_range: str = "long_term"):
    """Top tracks. time_range: short_term (4 semanas) | medium_term (6 meses) | long_term (años)."""
    tr = _norm_time_range(time_range)
    return _api_request(f"v1/me/top/tracks?time_range={tr}&limit={_clamp_limit(limit)}")


@router.get("/api/spotify/top-artists")
def api_spotify_top_artists(limit: int = 10, time_range: str = "long_term"):
    tr = _norm_time_range(time_range)
    return _api_request(f"v1/me/top/artists?time_range={tr}&limit={_clamp_limit(limit)}")


@router.get("/api/spotify/playlists")
def api_spotify_playlists(limit: int = 50):
    """Playlists del usuario (propias y guardadas)."""
    return _api_request(f"v1/me/playlists?limit={_clamp_limit(limit)}")


@router.get("/api/spotify/playlist/{playlist_id}/tracks")
def api_spotify_playlist_tracks(playlist_id: str):
    """Canciones de una playlist. El endpoint dedicado /v1/playlists/{id}/tracks
    devuelve 403 en apps sin extended quota mode (restricción de la Web API
    de nov. 2024). Usamos /v1/playlists/{id} que sí incluye las canciones
    embebidas bajo un paginador anidado (items.items[].item), y las
    aplanamos al shape uniforme {items: [{track: ...}]} que espera el
    frontend. Devolvemos también `total` para el header del sub-view."""
    if not re.fullmatch(r"[A-Za-z0-9]{1,64}", playlist_id):
        raise HTTPException(400, "Identificador de playlist no válido.")
    fields = "items(total,items(item(id,name,artists(name),album(images),preview_url)))"
    res = _api_request(
        f"v1/playlists/{playlist_id}?fields={urllib.parse.quote(fields)}"
    )
    paginator = res.get("items") or {}
    inner = paginator.get("items") or []
    return {
        "total": paginator.get("total") if paginator.get("total") is not None else len(inner),
        "items": [{"track": entry.get("item")} for entry in inner if entry.get("item")],
    }
