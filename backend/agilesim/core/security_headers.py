"""Security headers on every response (NFR-05; the warnings of the OWASP ZAP baseline scan).

The API gets the headers that suit any response. The pages of the frontend also get a Content
Security Policy: scripts, data and frames only from the site itself, styles and fonts also from
Google Fonts (``index.html`` loads them). nginx of Docker Compose sends the same values for the
pages it serves (``frontend/nginx.conf``); keep both in step.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

COMMON_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
PAGE_CSP = (
    "default-src 'self'; script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)
# Only the all-in-one site runs behind HTTPS (Render); browsers ignore the header over HTTP.
HSTS = "max-age=31536000"


class SecurityHeaders:
    """Pure ASGI middleware; a header the application set itself is left as it is.

    ``page_headers`` go only to paths outside ``api_prefix``: the API documentation pages load
    their scripts from a CDN, so the API keeps no page policy.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        page_headers: dict[str, str] | None = None,
        api_prefix: str = "/api",
    ) -> None:
        self._app = app
        self._page_headers = page_headers or {}
        self._api_prefix = api_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path: str = scope["path"]
        is_page = path != self._api_prefix and not path.startswith(self._api_prefix + "/")
        extra = self._page_headers if is_page else {}

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in {**COMMON_HEADERS, **extra}.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self._app(scope, receive, send_with_headers)
