"""Synchronous and asynchronous Nexa NXSGI gateway interfaces."""

from __future__ import annotations

import asyncio
import inspect
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from ..nxserver import Request


class NSGIERR(Exception):
    """An NXSGI protocol error."""


class NSGIRESPONSE:
    """An NXSGI response."""

    def __init__(
        self,
        status: int = 200,
        payload: Any = b"",
        headers: dict[str, str] | list[tuple[str, str]] | None = None,
    ) -> None:
        self.status = int(status)
        if payload is None:
            payload = b""
        elif isinstance(payload, str):
            payload = payload.encode("utf-8")
        elif isinstance(payload, (dict, list, tuple)):
            payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        elif not isinstance(payload, bytes):
            payload = str(payload).encode("utf-8")
        self.payload = payload
        self.body = payload
        if headers is None:
            headers = {}
        elif isinstance(headers, dict):
            headers = dict(headers)
        else:
            headers = dict(headers)
        self.headers = headers


NSGIREPONSE = NSGIRESPONSE



class NSGIREQUEST:
    """A protocol-neutral NXSGI request."""

    def __init__(
        self,
        method: str = "GET",
        path: str = "/",
        payload: Any = None,
        headers: dict[str, str] | None = None,
        response: NSGIRESPONSE | None = None,
    ) -> None:
        self.method = str(method).upper()
        self.path = path if isinstance(path, str) else "/"
        self.payload = payload
        self.headers = dict(headers or {})
        self.response = response or NSGIRESPONSE()


class NSGIREQUESTHANDLER:
    """Dispatch an NXSGI request into an application."""

    def __init__(self, request: NSGIREQUEST) -> None:
        self.request = request

    def handle_request(
        self,
        application: Any | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> NSGIRESPONSE:
        if application is None:
            raise NSGIERR("An NXSGI application is required.")
        return NSGI_gateway(application).handle(self.request)


def _payload_bytes(payload: Any) -> bytes:
    if payload is None:
        return b""
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, bytearray):
        return bytes(payload)
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return str(payload).encode("utf-8")


def _nex_request(
    application: Any,
    method: Any,
    path: Any,
    payload: Any,
    headers: dict[str, str] | None,
) -> Request:
    method_name = str(getattr(method, "method", method) if method is not None else "GET").upper()
    path_name = str(getattr(method, "path", path) if method is not None else path)
    request_payload = getattr(method, "payload", payload)
    request_headers = getattr(method, "headers", None)
    if request_headers is not None:
        headers = dict(request_headers)
    headers = dict(headers or {})
    body = _payload_bytes(request_payload)
    if len(body) > application.max_body_size:
        raise NSGIERR(
            f"Request body size ({len(body)} bytes) exceeds the "
            f"maximum allowed ({application.max_body_size} bytes)."
        )
    query_string = ""
    if "?" in path_name:
        path_name, query_string = path_name.split("?", 1)
    return Request(
        method=method_name,
        path=path_name,
        url=f"{path_name}?{query_string}" if query_string else path_name,
        query_string=query_string,
        headers=headers,
        body_bytes=body,
        remote_addr="",
        max_body_size=application.max_body_size,
    )


def _nex_response(result: tuple[bytes, int, list[tuple[str, str]]]) -> NSGIRESPONSE:
    payload, status, headers = result
    return NSGIRESPONSE(status=status, payload=payload, headers=dict(headers))


class NSGI_gateway:
    """Shared base for synchronous NXSGI gateway variants."""

    def __init__(self, application: Any) -> None:
        self.application = application
        self._response_handler: Callable[[NSGIREQUEST, NSGIRESPONSE], NSGIRESPONSE] | None = None

    def handle(self, request: NSGIREQUEST) -> NSGIRESPONSE:
        try:
            nex_request = _nex_request(
                self.application,
                request,
                request.path,
                request.payload,
                request.headers,
            )
        except NSGIERR as exc:
            return NSGIRESPONSE(
                status=413,
                payload=str(exc),
                headers={"Content-Type": "text/plain; charset=utf-8"},
            )
        result = self.application._process_request(nex_request)
        response = _nex_response(result)
        if self._response_handler is not None:
            handled = self._response_handler(request, response)
            if isinstance(handled, NSGIRESPONSE):
                return handled
        return response

    def __call__(
        self,
        request: NSGIREQUEST | str = "GET",
        path: str = "/",
        payload: Any = None,
        headers: dict[str, str] | None = None,
    ) -> NSGIRESPONSE:
        if isinstance(request, NSGIREQUEST):
            return self.handle(request)
        nx_request = NSGIREQUEST(
            method=request,
            path=path,
            payload=payload,
            headers=headers,
        )
        return self.handle(nx_request)

    def route(self, path: str, methods: list[str] | None = None, name: str | None = None):
        def decorator(handler: Callable) -> Callable:
            def wrapped(*params: Any, **kwargs: Any) -> Any:
                from ..nxserver import get_request

                nex = get_request()
                nx_request = NSGIREQUEST(
                    method=nex.method,
                    path=nex.path,
                    payload=nex.body,
                    headers=nex.headers,
                )
                signature = inspect.signature(handler)
                if len(signature.parameters) == 0:
                    result = handler()
                else:
                    result = handler(nx_request)
                if isinstance(result, NSGIRESPONSE):
                    return result.payload, result.status, result.headers
                if inspect.isawaitable(result):
                    result = asyncio.run(result)
                    if isinstance(result, NSGIRESPONSE):
                        return result.payload, result.status, result.headers
                return result

            return self.application.route(
                path, methods=methods, name=name
            )(wrapped)
        return decorator

    def get(self, path: str, name: str | None = None):
        return self.route(path, methods=["GET"], name=name)

    def post(self, path: str, name: str | None = None):
        return self.route(path, methods=["POST"], name=name)

    def put(self, path: str, name: str | None = None):
        return self.route(path, methods=["PUT"], name=name)

    def delete(self, path: str, name: str | None = None):
        return self.route(path, methods=["DELETE"], name=name)

    def patch(self, path: str, name: str | None = None):
        return self.route(path, methods=["PATCH"], name=name)

    def conn(self, request: NSGIREQUEST) -> NSGIRESPONSE:
        return self.handle(request)

    def handle_forever(
        self,
        host: str = "127.0.0.1",
        port: int = 3000,
    ) -> None:
        """Serve NXSGI requests using a standard-library HTTP server."""
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                headers = {key: value for key, value in self.headers.items()}
                nx_request = NSGIREQUEST(
                    method=self.command,
                    path=self.path,
                    payload=body,
                    headers=headers,
                )
                response = gateway.handle(nx_request)
                self.send_response(response.status)
                for name, value in response.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(response.payload)))
                self.end_headers()
                self.wfile.write(response.payload)

            do_GET = _handle
            do_POST = _handle
            do_PUT = _handle
            do_PATCH = _handle
            do_DELETE = _handle

            def log_message(self, fmt: str, *args: Any) -> None:
                return

        with ThreadingHTTPServer((host, port), Handler) as server:
            server.serve_forever()

    def response_handler(self, handler: Callable) -> Callable:
        self._response_handler = handler
        return handler


class NXSGI(NSGI_gateway):
    """Synchronous NXSGI gateway."""


class asyncNXSGI:
    """Asynchronous Nexa NXSGI gateway; not an ASGI callable."""

    def __init__(self, application: Any) -> None:
        self.application = application

    async def handle(self, request: NSGIREQUEST) -> NSGIRESPONSE:
        try:
            nex_request = _nex_request(
                self.application,
                request,
                request.path,
                request.payload,
                request.headers,
            )
        except NSGIERR as exc:
            return NSGIRESPONSE(
                status=413,
                payload=str(exc),
                headers={"Content-Type": "text/plain; charset=utf-8"},
            )
        result = await asyncio.to_thread(
            self.application._process_request,
            nex_request,
        )
        return _nex_response(result)

    async def __call__(
        self,
        request: NSGIREQUEST | str = "GET",
        path: str = "/",
        payload: Any = None,
        headers: dict[str, str] | None = None,
    ) -> NSGIRESPONSE:
        if isinstance(request, NSGIREQUEST):
            return await self.handle(request)
        return await self.handle(
            NSGIREQUEST(
                method=request,
                path=path,
                payload=payload,
                headers=headers,
            )
        )

    def route(self, path: str, methods: list[str] | None = None, name: str | None = None):
        def decorator(handler: Callable) -> Callable:
            async def wrapped(*params: Any, **kwargs: Any) -> Any:
                from ..nxserver import get_request

                nex = get_request()
                nx_request = NSGIREQUEST(
                    method=nex.method,
                    path=nex.path,
                    payload=nex.body,
                    headers=nex.headers,
                )
                signature = inspect.signature(handler)
                if len(signature.parameters) == 0:
                    result = handler()
                else:
                    result = handler(nx_request)
                if inspect.isawaitable(result):
                    result = await result
                if isinstance(result, NSGIRESPONSE):
                    return result.payload, result.status, result.headers
                return result

            return self.application.route(
                path, methods=methods, name=name
            )(wrapped)
        return decorator

    def get(self, path: str, name: str | None = None):
        return self.route(path, methods=["GET"], name=name)

    def post(self, path: str, name: str | None = None):
        return self.route(path, methods=["POST"], name=name)

    def put(self, path: str, name: str | None = None):
        return self.route(path, methods=["PUT"], name=name)

    def delete(self, path: str, name: str | None = None):
        return self.route(path, methods=["DELETE"], name=name)

    def patch(self, path: str, name: str | None = None):
        return self.route(path, methods=["PATCH"], name=name)

    async def conn(self, request: NSGIREQUEST) -> NSGIRESPONSE:
        return await self.handle(request)


class Cleint(NXSGI):
    """Deprecated misspelled compatibility alias."""


class Client(NXSGI):
    """Correctly spelled NXSGI client compatibility name."""

