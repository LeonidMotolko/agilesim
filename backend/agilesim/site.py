"""One process for the whole product: the API under ``/api`` and the built frontend at ``/``.

Hosts that run a single web service use this (the ``Dockerfile`` in the repository root starts
it). It gives the browser the same address layout as the nginx of Docker Compose: ``/api/...``
reaches the API, every other path belongs to the single-page app. Compose keeps nginx and the
API apart and does not use this module.

    uvicorn --factory agilesim.site:create_site
"""

from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from agilesim.config import get_settings
from agilesim.core.security_headers import HSTS, PAGE_CSP, SecurityHeaders
from agilesim.live.listener import live_lifespan
from agilesim.main import app as api_app

ASSETS = "assets/"
NEVER_CHANGES = "public, max-age=31536000, immutable"
ALWAYS_ASK = "no-cache"


class SinglePageFiles(StaticFiles):
    """Static files of a single-page app: unknown paths open ``index.html``.

    Hashed bundle files (``assets/``) never change under the same name, so browsers may keep
    them; the page itself is never cached, otherwise a browser keeps asking for the bundle files
    of the previous release.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            # A missing bundle file is a real 404; a missing page is a route of the app.
            if error.status_code != 404 or path.startswith(ASSETS):
                raise
            response = await super().get_response("index.html", scope)
        response.headers["Cache-Control"] = NEVER_CHANGES if path.startswith(ASSETS) else ALWAYS_ASK
        return response


def build_site(api: FastAPI, directory: Path) -> FastAPI:
    """The API mounted at ``/api`` and the frontend files served from ``directory`` at ``/``.

    Starlette runs the lifespan of the outer app only, never of a mounted one, so the site
    starts the live listener of the process itself (the API's lifespan would do it otherwise).
    """
    site = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=live_lifespan)
    site.add_middleware(
        SecurityHeaders,
        page_headers={"Content-Security-Policy": PAGE_CSP, "Strict-Transport-Security": HSTS},
    )
    site.mount("/api", api)
    site.mount("/", SinglePageFiles(directory=directory, html=True))
    return site


def create_site() -> FastAPI:
    directory = get_settings().static_dir
    if directory is None:
        msg = "AGILESIM_STATIC_DIR must point to the built frontend"
        raise RuntimeError(msg)
    return build_site(api_app, directory)
