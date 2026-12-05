import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .errors import (
    MazaApiError,
    MazaAuthError,
    MazaRateLimitError,
    MazaTransportError,
    MazaValidationError,
)


@dataclass
class HttpResponse:
    status: int
    headers: dict
    body: bytes

    def json(self):
        return json.loads(self.body.decode("utf-8")) if self.body else None


Transport = Callable[[str, str, dict, bytes | None, float], HttpResponse]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects but never forward Authorization across origins."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        old_origin = (old.scheme, old.hostname, old.port)
        new_origin = (new.scheme, new.hostname, new.port)
        if old_origin != new_origin:
            for header_map in (redirected.headers, redirected.unredirected_hdrs):
                for key in list(header_map):
                    if key.lower() == "authorization":
                        header_map.pop(key, None)
        return redirected


class UrllibTransport:
    def __init__(self, follow_redirects: bool = False):
        handler = _SafeRedirectHandler() if follow_redirects else _NoRedirectHandler()
        self._opener = urllib.request.build_opener(handler)

    def __call__(self, method, url, headers, body, timeout):
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return HttpResponse(response.status, dict(response.headers), response.read())
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                exc.close()
                raise MazaTransportError(
                    f"{method} {url} redirect refused; refusing to forward credentials"
                ) from exc
            return HttpResponse(exc.code, dict(exc.headers or {}), exc.read())
        except MazaTransportError:
            raise
        except Exception as exc:
            raise MazaTransportError(f"{method} {url} transport failed: {exc}") from exc


class HttpClient:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        timeout: float = 15.0,
        retries: int = 2,
        transport: Transport | None = None,
        follow_redirects: bool = False,
        allow_insecure_http: bool = False,
    ):
        if not base_url or not base_url.startswith(("http://", "https://")):
            raise MazaValidationError("base_url must be an http(s) URL")
        parsed = urllib.parse.urlsplit(base_url)
        host = parsed.hostname or ""
        loopback = host in ("localhost", "127.0.0.1", "::1")
        if parsed.scheme == "http" and not loopback and not allow_insecure_http:
            raise MazaValidationError(
                "https is required for non-loopback base URLs; "
                "set allow_insecure_http to override"
            )
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.retries = retries
        self.transport = transport or UrllibTransport(follow_redirects=follow_redirects)

    def request_with_status(
        self,
        method: str,
        path: str,
        body=None,
        auth: bool | None = None,
        headers: dict | None = None,
    ) -> tuple[int, object]:
        if auth is True and not self.token:
            raise MazaValidationError("this endpoint requires an API token")
        request_headers = dict(headers or {})
        if self.token and auth is True:
            request_headers["authorization"] = f"Bearer {self.token}"
        payload = None
        if body is not None:
            request_headers["content-type"] = "application/json"
            payload = json.dumps(body).encode("utf-8")
        url = f"{self.base_url}{path}"
        attempts = self.retries + 1 if method == "GET" else 1
        last_error = None

        for attempt in range(attempts):
            try:
                response = self.transport(method, url, request_headers, payload, self.timeout)
            except MazaTransportError as exc:
                last_error = exc
                if attempt >= attempts - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))
                continue
            text = response.body.decode("utf-8", errors="replace") if response.body else ""
            try:
                parsed = json.loads(text) if text else None
            except ValueError:
                parsed = text
            if response.status >= 400:
                if response.status == 401:
                    error = MazaAuthError(response.status, method, path, parsed)
                elif response.status == 429:
                    retry_after = response.headers.get("retry-after") or response.headers.get("Retry-After")
                    error = MazaRateLimitError(
                        response.status, method, path, parsed, retry_after
                    )
                else:
                    error = MazaApiError(response.status, method, path, parsed)
                if method == "GET" and response.status >= 500 and attempt < attempts - 1:
                    last_error = error
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise error
            return response.status, parsed
        raise MazaTransportError(f"{method} {path} failed: {last_error}")

    def request(self, method: str, path: str, body=None, auth: bool | None = None):
        _status, parsed = self.request_with_status(method, path, body, auth)
        return parsed
