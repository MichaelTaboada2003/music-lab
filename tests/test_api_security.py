import asyncio
from types import SimpleNamespace

import pytest

from app import app
from app.security import origin_is_trusted


def _request(method, path, headers=None):
    """Petición ASGI directa: TestClient exige una dependencia que no usamos."""
    sent = []
    raw = {"Host": "127.0.0.1:8000", **(headers or {})}
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8000),
        "headers": [(k.lower().encode(), v.encode()) for k, v in raw.items()],
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return SimpleNamespace(
        status_code=sent[0]["status"],
        headers={k.decode().lower(): v.decode() for k, v in sent[0]["headers"]},
        text=b"".join(m.get("body", b"") for m in sent[1:]).decode(),
    )


client = SimpleNamespace(
    get=lambda path, headers=None: _request("GET", path, headers),
    post=lambda path, headers=None: _request("POST", path, headers),
    delete=lambda path, headers=None: _request("DELETE", path, headers),
)


@pytest.mark.parametrize("origin, host, trusted", [
    (None, "127.0.0.1:8000", True),
    ("http://localhost:5500", "127.0.0.1:8000", True),
    ("http://192.168.1.20:8000", "192.168.1.20:8000", True),
    ("https://malicioso.example", "127.0.0.1:8000", False),
    ("http://localhost.malicioso.example", "127.0.0.1:8000", False),
    ("null", "127.0.0.1:8000", False),
])
def test_origenes(origin, host, trusted):
    assert origin_is_trusted(origin, host) is trusted


def test_otra_web_no_puede_escribir_ni_leer():
    evil = {"Origin": "https://malicioso.example"}
    assert client.delete("/api/biblioteca/papelera", headers=evil).status_code == 403
    assert client.post("/api/job/x/cancelar", headers=evil).status_code == 403
    assert "access-control-allow-origin" not in client.get("/api/jobs", headers=evil).headers


def test_la_propia_interfaz_si_puede():
    own = {"Origin": "http://127.0.0.1:8000"}
    assert client.post("/api/job/x/cancelar", headers=own).status_code == 409
    assert client.get("/api/jobs", headers=own).headers["x-content-type-options"] == "nosniff"


def test_portada_index_anuncia_los_modulos():
    html = client.get("/").text
    assert 'rel="modulepreload" href="/static/js/player.js"' in html
