"""
Sirve el HTML de la SPA con cache-busting basado en mtime, para que los
navegadores siempre recojan la última versión de js/main.js y style.css
tras un cambio.
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse, Response

from ..config import STATIC_DIR

router = APIRouter(tags=["frontend"])


@router.get("/")
def index():
    """Sirve el index inyectando ?v=<mtime> en los assets principales para
    que el navegador descargue siempre la versión más reciente sin hard-reload.
    Cubre style.css y el módulo de entrada js/main.js."""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    # Pares (ruta en HTML, ruta en disco)
    assets = [
        ("/static/style.css",     STATIC_DIR / "style.css"),
        ("/static/js/main.js",    STATIC_DIR / "js" / "main.js"),
    ]
    for href, disk_path in assets:
        if disk_path.is_file():
            version = int(disk_path.stat().st_mtime)
            html = html.replace(href, f"{href}?v={version}")
    # Los módulos se importan en cadena (main → player → api…): anunciarlos aquí
    # permite pedirlos todos a la vez en lugar de nivel a nivel.
    preload = "".join(
        f'<link rel="modulepreload" href="/static/js/{module.name}">\n'
        for module in sorted((STATIC_DIR / "js").glob("*.js")) if module.name != "main.js"
    )
    html = html.replace("</head>", f"{preload}</head>", 1)
    return HTMLResponse(
        html,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


_FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="15" fill="#0c0c0e"/>'
    '<g fill="none" stroke="#1ed760" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M26 44V17l22-4v27"/><circle cx="20" cy="44" r="6"/><circle cx="42" cy="40" r="6"/></g></svg>'
)


@router.get("/manifest.webmanifest")
def manifest():
    """Permite instalar Music Lab como aplicación desde el navegador."""
    return JSONResponse({
        "name": "Music Lab", "short_name": "Music Lab", "lang": "es",
        "start_url": "/", "display": "standalone",
        "background_color": "#0c0c0e", "theme_color": "#0c0c0e",
        "icons": [{"src": "/favicon.ico", "sizes": "any", "type": "image/svg+xml"}],
    }, media_type="application/manifest+json", headers={"Cache-Control": "max-age=86400"})


@router.get("/favicon.ico")
def favicon():
    return Response(_FAVICON, media_type="image/svg+xml", headers={"Cache-Control": "max-age=86400"})
