"""Low-level HTTP support for the NXLang ``interio`` module.

This module backs the internal NXLang module ``_inter_lib_bootstrap``.  It
uses only the Python standard library so NXLang gains HTTP support without a
third-party dependency, and it never performs work at import time: requests
are executed only when a function here is called.

The public NXLang surface is ``interio`` (``Nexa/nxlang/modules/interio.nx``),
which re-exports the functions below.  Users should not include the bootstrap
module directly.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Iterable, Mapping
from typing import Any, Optional
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from .errors import InterIOERR

_HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
_DEFAULT_TIMEOUT = 10.0
_USER_AGENT = "Nexa.py-interio/1.0"


class HTTPResponse:
    """A completed HTTP response.

    ``status``/``reason`` describe the status line, ``headers`` is a plain
    ``dict``, ``content`` is the raw ``bytes`` body, ``text`` is the decoded
    body, ``url`` is the final URL (after redirects) and ``ok`` is true for
    status codes below 400.  ``json()`` decodes the body as JSON.
    """

    def __init__(
        self,
        *,
        status: int,
        reason: str,
        headers: dict[str, str],
        content: bytes,
        url: str,
    ) -> None:
        self.status = status
        self.reason = reason
        self.headers = headers
        self.content = content
        self.url = url

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 400

    @property
    def text(self) -> str:
        encoding = _response_encoding(self.headers)
        return self.content.decode(encoding, errors="replace")

    def json(self) -> Any:
        """Decode the response body as JSON.

        Raises:
            InterIOERR: when the body is not valid JSON.
        """
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise InterIOERR(f"Response from {self.url!r} is not valid JSON: {exc}") from None

    def __repr__(self) -> str:
        return f"<HTTPResponse {self.status} {self.reason!r} url={self.url!r}>"


# ---------------------------------------------------------------------------
# Input validation and normalisation
# ---------------------------------------------------------------------------


def _normalise_method(method: Any) -> str:
    if not isinstance(method, str):
        raise InterIOERR(f"HTTP method must be a string, got {type(method).__name__}")
    upper = method.strip().upper()
    if upper not in _HTTP_METHODS:
        raise InterIOERR(
            f"Invalid HTTP method {method!r} "
            f"(supported: {', '.join(_HTTP_METHODS)})"
        )
    return upper


def _normalise_url(url: Any) -> str:
    if not isinstance(url, str) or not url.strip():
        raise InterIOERR("URL must be a non-empty string")
    candidate = url.strip()
    try:
        parts = urlparse.urlsplit(candidate)
    except ValueError as exc:
        raise InterIOERR(f"Invalid URL {candidate!r}: {exc}") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise InterIOERR(
            f"Invalid URL {candidate!r}: expected an http:// or https:// URL"
        )
    if not parts.netloc:
        raise InterIOERR(f"Invalid URL {candidate!r}: missing host")
    try:
        port = parts.port
    except ValueError as exc:
        raise InterIOERR(f"Invalid URL {candidate!r}: {exc}") from None
    if port is not None and not 0 < port < 65536:
        raise InterIOERR(f"Invalid URL {candidate!r}: port out of range")
    return candidate


def _normalise_timeout(timeout: Any) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise InterIOERR(
            f"Timeout must be a number of seconds, got {type(timeout).__name__}"
        )
    if timeout <= 0:
        raise InterIOERR(f"Timeout must be greater than zero, got {timeout!r}")
    return float(timeout)


def _pairs(value: Any, what: str) -> list[tuple[Any, Any]]:
    """Return *value* as a list of pairs, accepting mappings or iterables."""
    if value is None:
        return []
    if isinstance(value, Mapping):
        return list(value.items())
    if isinstance(value, (str, bytes)):
        raise InterIOERR(f"{what} must be a mapping or a list of pairs")
    if not isinstance(value, Iterable):
        raise InterIOERR(f"{what} must be a mapping or a list of pairs")
    pairs: list[tuple[Any, Any]] = []
    for entry in value:
        if isinstance(entry, (str, bytes)) or not isinstance(entry, Iterable):
            raise InterIOERR(f"Each entry in {what} must be a (name, value) pair")
        pair = list(entry)
        if len(pair) != 2:
            raise InterIOERR(f"Each entry in {what} must be a (name, value) pair")
        pairs.append((pair[0], pair[1]))
    return pairs


def _normalise_headers(headers: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, value in _pairs(headers, "headers"):
        if not isinstance(name, str) or not name:
            raise InterIOERR(f"Header names must be non-empty strings, got {name!r}")
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        elif not isinstance(value, str):
            value = str(value)
        if "\n" in value or "\r" in value:
            raise InterIOERR(f"Header {name!r} contains a newline")
        result[name] = value
    return result


def _normalise_params(params: Any) -> str:
    items: list[tuple[str, Any]] = []
    for name, value in _pairs(params, "params"):
        if not isinstance(name, str) or not name:
            raise InterIOERR(f"Query parameter names must be non-empty strings, got {name!r}")
        if isinstance(value, (list, tuple)):
            items.extend((name, item) for item in value)
        elif value is not None:
            items.append((name, value))
    if not items:
        return ""
    return urlparse.urlencode(items, doseq=True)


def _prepare_body(body: Any, headers: dict[str, str]) -> Optional[bytes]:
    if body is None:
        return None
    if isinstance(body, bytes):
        return body
    if isinstance(body, bytearray):
        return bytes(body)
    if isinstance(body, str):
        return body.encode("utf-8")
    if isinstance(body, Mapping) or (
        isinstance(body, (list, tuple)) and not isinstance(body, (str, bytes))
    ):
        try:
            payload = json.dumps(body)
        except (TypeError, ValueError) as exc:
            raise InterIOERR(f"Request body cannot be encoded as JSON: {exc}") from None
        if not any(name.lower() == "content-type" for name in headers):
            headers["Content-Type"] = "application/json"
        return payload.encode("utf-8")
    raise InterIOERR(
        "Unsupported request body type "
        f"{type(body).__name__}; expected None, str, bytes, dict or list"
    )


def _response_encoding(headers: Mapping[str, str]) -> str:
    content_type = ""
    for name, value in headers.items():
        if name.lower() == "content-type":
            content_type = value
            break
    for part in content_type.split(";")[1:]:
        key, _, value = part.strip().partition("=")
        if key.lower() == "charset" and value:
            return value.strip().strip("\"'")
    return "utf-8"


# ---------------------------------------------------------------------------
# Request execution
# ---------------------------------------------------------------------------


def fetch(
    method: Any = "GET",
    url: Any = None,
    headers: Any = None,
    params: Any = None,
    body: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform an HTTP request and return a completed :class:`HTTPResponse`.

    ``headers`` and ``params`` accept either a mapping or a list of
    ``(name, value)`` pairs (NXLang has no dictionary literal).  ``body`` may
    be ``None``, ``str``, ``bytes``, a mapping or a list; mappings and lists
    are sent as JSON.  HTTP error statuses such as 404 are returned as normal
    responses; only transport and input problems raise :class:`InterIOERR`.
    """
    method = _normalise_method(method)
    url = _normalise_url(url)
    headers = _normalise_headers(headers)
    query = _normalise_params(params)
    timeout = _normalise_timeout(timeout)
    data = _prepare_body(body, headers)

    if query:
        separator = "&" if urlparse.urlsplit(url).query else "?"
        url = f"{url}{separator}{query}"

    if not any(name.lower() == "user-agent" for name in headers):
        headers["User-Agent"] = _USER_AGENT

    request = urlrequest.Request(url, data=data, headers=headers, method=method)

    try:
        with urlrequest.urlopen(request, timeout=timeout) as raw:
            status = raw.status
            reason = raw.reason or ""
            response_headers = dict(raw.headers.items())
            content = raw.read()
            final_url = raw.geturl() or url
    except urlerror.HTTPError as exc:
        # A 4xx/5xx response is still a response, not a transport failure.
        status = exc.code
        reason = exc.reason or ""
        response_headers = dict(exc.headers.items()) if exc.headers else {}
        content = exc.read()
        final_url = exc.geturl() or url
    except urlerror.URLError as exc:
        cause = exc.reason
        if isinstance(cause, (socket.timeout, TimeoutError)):
            raise InterIOERR(
                f"Request to {url!r} timed out after {timeout} second(s)"
            ) from None
        raise InterIOERR(f"Connection failed for {url!r}: {cause}") from None
    except (socket.timeout, TimeoutError):
        raise InterIOERR(
            f"Request to {url!r} timed out after {timeout} second(s)"
        ) from None
    except (ValueError, OSError) as exc:
        raise InterIOERR(f"Request to {url!r} failed: {exc}") from None

    return HTTPResponse(
        status=status,
        reason=str(reason),
        headers=response_headers,
        content=content,
        url=final_url,
    )


def get(
    url: Any,
    headers: Any = None,
    params: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform a GET request."""
    return fetch("GET", url, headers, params, None, timeout)


def post(
    url: Any,
    body: Any = None,
    headers: Any = None,
    params: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform a POST request."""
    return fetch("POST", url, headers, params, body, timeout)


def put(
    url: Any,
    body: Any = None,
    headers: Any = None,
    params: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform a PUT request."""
    return fetch("PUT", url, headers, params, body, timeout)


def patch(
    url: Any,
    body: Any = None,
    headers: Any = None,
    params: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform a PATCH request."""
    return fetch("PATCH", url, headers, params, body, timeout)


def delete(
    url: Any,
    headers: Any = None,
    params: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform a DELETE request."""
    return fetch("DELETE", url, headers, params, None, timeout)


def head(
    url: Any,
    headers: Any = None,
    params: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform a HEAD request."""
    return fetch("HEAD", url, headers, params, None, timeout)


def options(
    url: Any,
    headers: Any = None,
    params: Any = None,
    timeout: Any = _DEFAULT_TIMEOUT,
) -> HTTPResponse:
    """Perform an OPTIONS request."""
    return fetch("OPTIONS", url, headers, params, None, timeout)


def bootstrap_exports() -> dict[str, Any]:
    """Return the names exported by ``_inter_lib_bootstrap``."""
    return {
        "InterIOERR": InterIOERR,
        "HTTPResponse": HTTPResponse,
        "fetch": fetch,
        "get": get,
        "post": post,
        "put": put,
        "patch": patch,
        "delete": delete,
        "head": head,
        "options": options,
    }
