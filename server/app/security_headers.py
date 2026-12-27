"""Security response headers (DES-22 security checklist).

Pure-ASGI middleware that stamps a strict Content Security
Policy and the standard hardening headers onto every
response, including error and redirect responses produced
by other middleware. The V4 frontend ships JS/CSS as
separate static files specifically so script-src and
style-src can stay 'self' with no unsafe-inline.
"""


CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "worker-src 'self'; "
    "manifest-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                present = {
                    key.decode("latin-1").lower()
                    for key, _ in message.get("headers", [])
                }
                extra = [
                    (name.encode("latin-1"), value.encode("latin-1"))
                    for name, value in HEADERS.items()
                    if name not in present
                ]
                if extra:
                    message = dict(message)
                    message["headers"] = list(message.get("headers", [])) + extra
            await send(message)

        await self.app(scope, receive, send_with_headers)


def install_security_headers(app):
    """Register SecurityHeadersMiddleware on a FastAPI app.
    Called after install_limits so these headers also cover
    the limits middleware's own 413/429 responses."""
    app.add_middleware(SecurityHeadersMiddleware)
