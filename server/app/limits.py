"""Limits enforcement (DES-22 "Limits") — task C5.

One pure-ASGI middleware enforcing, in order:

1. Request body cap: 64 KB by default; a per-route override
   registry (register_body_limit) declares larger caps, e.g.
   the Phase B import endpoint's 5 MB. Over-cap requests get
   413 {"error": "payload_too_large", "detail": ...}.
2. Auth lockout: 5 consecutive failed sign-in attempts from
   one IP lock the sign-in surface for 15 minutes. A failed
   attempt is a provider callback (Google or GitHub) that
   ends in refusal, observed from its response: 400/401 (bad
   callback), 403 (unverified email), or a redirect to
   /?error=not_invited (allowlist denial). A successful
   callback (any other redirect) resets the counter.
   Provider/upstream 502s are not sign-in failures and are
   not counted. While locked, /login and the provider
   login/callback paths get 429; /auth/logout and the API
   are unaffected.
3. Rate limits (token buckets): /api/* at 300 req/min keyed
   by user id (unauthenticated requests keyed by IP), and
   /auth/* plus /login at 10 req/min keyed by IP. Over-limit
   requests get 429 {"error": "rate_limited", "detail": ...}
   with a Retry-After header.

IMPORTANT (DES-22): all state here is in-process memory for
a single uvicorn worker. It resets on restart and is NOT a
distributed limiter; do not scale the service horizontally
on the assumption that these limits are shared.

Wiring (coordinator, in app/main.py, right after the app is
created):

    from .limits import install_limits
    install_limits(app)

install_limits accepts the same keyword overrides as
LimitsMiddleware (used by tests to shrink the thresholds).
"""

import math
import time
from http.cookies import SimpleCookie

from starlette.responses import JSONResponse

# DES-22 limits table values.
API_LIMIT = 300            # requests per window per user
API_WINDOW = 60.0          # seconds
AUTH_LIMIT = 10            # requests per window per IP
AUTH_WINDOW = 60.0         # seconds
BODY_LIMIT = 64 * 1024     # bytes
IMPORT_BODY_LIMIT = 5 * 1024 * 1024  # bytes, POST /api/import
LOCKOUT_THRESHOLD = 5      # consecutive failures
LOCKOUT_SECONDS = 15 * 60  # 15 minutes

_BODY_METHODS = ("POST", "PUT", "PATCH", "DELETE")
_CALLBACK_PATHS = ("/auth/google/callback", "/auth/github/callback")
_SIGNIN_PREFIXES = ("/auth/google/", "/auth/github/")
_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_SWEEP_THRESHOLD = 4096


# -- per-route body-cap overrides ----------------------------------------
# Keyed by (method, path). The Phase B import endpoint
# declares its 5 MB exception by calling register_body_limit
# at import time (or the coordinator passes body_overrides
# to install_limits).

_body_overrides = {}


def register_body_limit(method, path, limit_bytes):
    _body_overrides[(method.upper(), path)] = int(limit_bytes)


def body_limit_for(method, path, default):
    return _body_overrides.get((method.upper(), path), default)


# -- token bucket ----------------------------------------------------------

class TokenBucketLimiter:
    """Per-key token buckets: capacity `limit`, refilling at
    limit/window per second. check() consumes one token and
    returns (allowed, retry_after_seconds)."""

    def __init__(self, limit, window, now=None):
        self.limit = float(limit)
        self.window = float(window)
        self.rate = float(limit) / float(window)
        self._now = now or time.monotonic
        self._buckets = {}  # key -> [tokens, last_refill_ts]

    def check(self, key):
        now = self._now()
        entry = self._buckets.get(key)
        if entry is None:
            if len(self._buckets) > _SWEEP_THRESHOLD:
                self._sweep(now)
            entry = [self.limit, now]
            self._buckets[key] = entry
        tokens, last = entry
        tokens = min(self.limit, tokens + (now - last) * self.rate)
        if tokens >= 1.0:
            entry[0] = tokens - 1.0
            entry[1] = now
            return True, 0
        entry[0] = tokens
        entry[1] = now
        return False, max(1, math.ceil((1.0 - tokens) / self.rate))

    def _sweep(self, now):
        # Drop buckets that have been idle long enough to be
        # full again; they are indistinguishable from new keys.
        stale = [
            key for key, (tokens, last) in self._buckets.items()
            if now - last > self.window
        ]
        for key in stale:
            del self._buckets[key]


# -- auth lockout ------------------------------------------------------------

class LockoutTracker:
    """Consecutive-failure lockout per IP (DES-22: 5
    consecutive failures -> 15 min)."""

    def __init__(self, threshold=LOCKOUT_THRESHOLD,
                 lock_seconds=LOCKOUT_SECONDS, now=None):
        self.threshold = int(threshold)
        self.lock_seconds = float(lock_seconds)
        self._now = now or time.monotonic
        self._state = {}  # ip -> [consecutive_failures, locked_until|None]

    def locked_retry_after(self, ip):
        """Seconds remaining on the lock, or None."""
        entry = self._state.get(ip)
        if entry is None or entry[1] is None:
            return None
        remaining = entry[1] - self._now()
        if remaining <= 0:
            del self._state[ip]
            return None
        return max(1, math.ceil(remaining))

    def record_failure(self, ip):
        entry = self._state.setdefault(ip, [0, None])
        if entry[1] is not None and entry[1] <= self._now():
            entry[0], entry[1] = 0, None  # expired lock: start over
        entry[0] += 1
        if entry[0] >= self.threshold:
            entry[1] = self._now() + self.lock_seconds

    def record_success(self, ip):
        self._state.pop(ip, None)


# -- request helpers ---------------------------------------------------------

def _client_ip(scope):
    client = scope.get("client")
    return client[0] if client else ""


def _header(scope, name):
    target = name.encode("latin-1").lower()
    for key, value in scope.get("headers", []):
        if key.lower() == target:
            return value.decode("latin-1")
    return None


def _is_auth_path(path):
    return path == "/login" or path.startswith("/auth/")


def _is_signin_path(path):
    # The lockout guards sign-in attempts only; /auth/logout
    # is not an attempt and stays available while locked.
    return path == "/login" or path.startswith(_SIGNIN_PREFIXES)


def default_user_resolver(scope):
    """Resolve the session cookie to a user id string via the
    auth workstream's session service; None when there is no
    live session. Any failure (no cookie, unknown token, DB
    not wired yet) resolves to None, i.e. the IP bucket."""
    cookie_header = _header(scope, "cookie")
    if not cookie_header:
        return None
    try:
        from .auth import sessions as session_service

        jar = SimpleCookie()
        jar.load(cookie_header)
        morsel = jar.get(session_service.COOKIE_NAME)
        if morsel is None:
            return None
        session = session_service.get_session(morsel.value)
        if session is None:
            return None
        return str(session["user_id"])
    except Exception:
        return None


def _limited(detail, retry_after):
    return JSONResponse(
        {"error": "rate_limited", "detail": detail},
        status_code=429,
        headers={"Retry-After": str(int(retry_after))},
    )


# -- the middleware ------------------------------------------------------------

_active = None


def get_active():
    """The most recently constructed LimitsMiddleware (the
    service runs one instance), for diagnostics/tests."""
    return _active


class LimitsMiddleware:
    """Pure-ASGI limits middleware; see the module docstring.
    Thresholds are constructor parameters so tests can shrink
    them; production wiring uses the DES-22 defaults."""

    def __init__(
        self,
        app,
        api_limit=API_LIMIT,
        api_window=API_WINDOW,
        auth_limit=AUTH_LIMIT,
        auth_window=AUTH_WINDOW,
        body_limit=BODY_LIMIT,
        body_overrides=None,
        lockout_threshold=LOCKOUT_THRESHOLD,
        lockout_seconds=LOCKOUT_SECONDS,
        user_resolver=None,
        now=None,
    ):
        global _active
        self.app = app
        self.body_limit = int(body_limit)
        self._body_overrides = dict(body_overrides or {})
        self.api_limiter = TokenBucketLimiter(api_limit, api_window, now)
        self.auth_limiter = TokenBucketLimiter(auth_limit, auth_window, now)
        self.lockout = LockoutTracker(lockout_threshold, lockout_seconds, now)
        self.user_resolver = user_resolver or default_user_resolver
        _active = self

    # -- body cap --

    def _cap_for(self, method, path):
        if (method, path) in self._body_overrides:
            return self._body_overrides[(method, path)]
        return body_limit_for(method, path, self.body_limit)

    async def _read_capped_body(self, receive, cap):
        """Buffer the request body up to cap+1 bytes. Returns
        (body, too_large). Buffering is bounded by the cap
        (5 MB at most, for the import override), which is
        acceptable at this service's scale."""
        chunks = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return b"", False
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > cap:
                return b"", True
            chunks.append(chunk)
            if not message.get("more_body", False):
                return b"".join(chunks), False

    # -- main entry --

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        ip = _client_ip(scope)

        # 1. Body cap.
        if method in _BODY_METHODS:
            cap = self._cap_for(method, path)
            content_length = _header(scope, "content-length")
            too_large = False
            if content_length is not None:
                try:
                    too_large = int(content_length) > cap
                except ValueError:
                    too_large = False
            if too_large:
                response = JSONResponse(
                    {
                        "error": "payload_too_large",
                        "detail": "request body exceeds %d bytes" % cap,
                    },
                    status_code=413,
                )
                await response(scope, receive, send)
                return
            body, too_large = await self._read_capped_body(receive, cap)
            if too_large:
                response = JSONResponse(
                    {
                        "error": "payload_too_large",
                        "detail": "request body exceeds %d bytes" % cap,
                    },
                    status_code=413,
                )
                await response(scope, receive, send)
                return

            replayed = {"done": False}

            async def replay_receive():
                if not replayed["done"]:
                    replayed["done"] = True
                    return {
                        "type": "http.request",
                        "body": body,
                        "more_body": False,
                    }
                return {"type": "http.disconnect"}

            receive = replay_receive

        # 2. Auth lockout (sign-in surface only).
        if _is_signin_path(path):
            retry = self.lockout.locked_retry_after(ip)
            if retry is not None:
                response = _limited(
                    "too many failed sign-in attempts; "
                    "sign-in is temporarily locked",
                    retry,
                )
                await response(scope, receive, send)
                return

        # 3. Rate buckets.
        if _is_auth_path(path):
            allowed, retry = self.auth_limiter.check("ip:" + ip)
            if not allowed:
                response = _limited(
                    "auth rate limit exceeded (%d requests per minute)"
                    % int(self.auth_limiter.limit),
                    retry,
                )
                await response(scope, receive, send)
                return
        elif path.startswith("/api/"):
            user_id = self.user_resolver(scope)
            key = "user:" + user_id if user_id else "ip:" + ip
            allowed, retry = self.api_limiter.check(key)
            if not allowed:
                response = _limited(
                    "API rate limit exceeded (%d requests per minute)"
                    % int(self.api_limiter.limit),
                    retry,
                )
                await response(scope, receive, send)
                return

        # 4. Downstream, watching callback outcomes so the
        # lockout can count failures / reset on success.
        if path in _CALLBACK_PATHS:
            async def send_and_observe(message):
                if message["type"] == "http.response.start":
                    self._observe_callback(ip, message)
                await send(message)

            await self.app(scope, receive, send_and_observe)
            return
        await self.app(scope, receive, send)

    def _observe_callback(self, ip, message):
        status = message["status"]
        if status in (400, 401, 403):
            # Bad callback (400/401) or unverified email (403).
            self.lockout.record_failure(ip)
        elif status in _REDIRECT_STATUSES:
            location = ""
            for key, value in message.get("headers", []):
                if key.lower() == b"location":
                    location = value.decode("latin-1")
                    break
            if "error=not_invited" in location:
                # Allowlist denial.
                self.lockout.record_failure(ip)
            else:
                # A signed-in redirect: the flow succeeded.
                self.lockout.record_success(ip)
        # 5xx (token exchange, JWKS, provider API) is an
        # upstream failure, not a sign-in failure: not counted,
        # and it does not reset the consecutive counter.


def install_limits(app, **kwargs):
    """Register LimitsMiddleware on a FastAPI app with the
    DES-22 defaults (or test overrides passed as kwargs)."""
    app.add_middleware(LimitsMiddleware, **kwargs)
