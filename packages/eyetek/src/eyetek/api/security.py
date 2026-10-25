"""
Request security for the HTTP API and web UI.

Eyetek controls a camera and emits events that can drive a computer, so the
API must not be usable by other websites or (unless intended) other machines:

- Host check: when serving on localhost only, requests must address the
  server by a loopback name. This defeats DNS rebinding, where a malicious
  site points its own hostname at 127.0.0.1.
- Origin check: browsers send an Origin header with cross-site requests and
  with every WebSocket handshake. Only the server's own origin (and any
  explicitly allowed ones, e.g. a UI dev server) may make them. This defeats
  cross-site request forgery and cross-site WebSocket hijacking.
- Token: when set (always, for --public), every request must carry it, as
  an "Authorization: Bearer" header, a ?token= query parameter, or the
  cookie that a successful ?token= request sets for browsers.
"""

import hmac
import logging

from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit


logger = logging.getLogger(__name__)


TOKEN_COOKIE = "eyetek_token"

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

# Paths that never need the token
PUBLIC_PATHS = {"/api/v1/health"}


@dataclass
class SecurityConfig:
    token: str | None = None
    check_host: bool = True  # off when serving on the network
    allowed_origins: set = field(default_factory=set)


def _hostname(netloc):
    """Host name of a "host[:port]" string (IPv6 in brackets)."""
    try:
        return urlsplit(f"//{netloc}").hostname or ""
    except ValueError:
        return ""


def _same_origin(origin, host):
    try:
        return urlsplit(origin).netloc.lower() == host.lower()
    except ValueError:
        return False


class SecurityMiddleware:
    def __init__(self, app, config):
        self.app = app
        self.config = config

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        host = headers.get("host", "")
        config = self.config

        if config.check_host and _hostname(host) not in LOOPBACK_HOSTS:
            logger.warning("Rejected request for host %r", host)
            return await self._deny(scope, receive, send, 403, "Bad host")

        origin = headers.get("origin")
        if origin and not (
            _same_origin(origin, host) or origin in config.allowed_origins
        ):
            logger.warning("Rejected cross-origin request from %r", origin)
            return await self._deny(scope, receive, send, 403, "Bad origin")

        set_cookie = False
        if config.token and scope.get("path") not in PUBLIC_PATHS:
            supplied, from_query = self._supplied_token(scope, headers)
            if not supplied or not hmac.compare_digest(supplied, config.token):
                return await self._deny(
                    scope, receive, send, 401, "Token required"
                )
            set_cookie = from_query and scope["type"] == "http"

        if set_cookie:
            send = self._with_cookie(send, config.token)
        return await self.app(scope, receive, send)

    def _supplied_token(self, scope, headers):
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip(), False
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        if query.get("token"):
            return query["token"][0], True
        cookie = SimpleCookie(headers.get("cookie", ""))
        if TOKEN_COOKIE in cookie:
            return cookie[TOKEN_COOKIE].value, False
        return None, False

    def _with_cookie(self, send, token):
        cookie = (
            f"{TOKEN_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict"
        ).encode()

        async def wrapped(message):
            if message["type"] == "http.response.start":
                message = dict(message)
                headers = list(message.get("headers", []))
                headers.append((b"set-cookie", cookie))
                message["headers"] = headers
            await send(message)

        return wrapped

    async def _deny(self, scope, receive, send, status, detail):
        if scope["type"] == "websocket":
            # Refuse the handshake (the server answers 403)
            await receive()  # websocket.connect
            await send({"type": "websocket.close", "code": 1008})
            return
        body = ('{"detail": "%s"}' % detail).encode()
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
