"""
app.security
============
Protección de una app local sin contraseña: el servidor confía en quien le
habla, así que hay que asegurarse de que quien le habla es su propia interfaz
y no una web cualquiera abierta en otra pestaña.
"""

import re
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

LOCAL_ORIGIN_RE = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"
_LOCAL_ORIGIN = re.compile(LOCAL_ORIGIN_RE)
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def origin_is_trusted(origin: str | None, host: str | None) -> bool:
    """Peticiones sin Origin (curl, scripts), del propio host o de localhost."""
    if not origin:
        return True
    if _LOCAL_ORIGIN.match(origin):
        return True
    # Al abrir la app desde el móvil por la red local, Origin y Host coinciden.
    return bool(host) and urlsplit(origin).netloc == host


class LocalGuardMiddleware:
    """Rechaza escrituras de otros orígenes y añade cabeceras de respuesta.

    Es ASGI puro (no BaseHTTPMiddleware) para no intermediar el streaming de
    audio y video."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]}
        if scope["method"] not in _SAFE_METHODS and not origin_is_trusted(
            headers.get("origin"), headers.get("host")
        ):
            response = JSONResponse({"detail": "Origen no permitido."}, status_code=403)
            await response(scope, receive, send)
            return

        fresh = scope["path"].startswith("/static/")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                extra = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"same-origin"),
                ]
                if fresh:
                    # Un módulo ES antiguo no debe sobrevivir a una actualización.
                    extra.append((b"cache-control", b"no-cache"))
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, send_with_headers)
