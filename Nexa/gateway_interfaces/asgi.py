"""ASGI 3 HTTP gateway adapter for NXserver."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from ..nxserver import Request

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


class asyncSGI:
    """An ASGI 3 application callable for an NXserver application.

    This is Nexa's ASGI protocol adapter, separate from async NXSGI.
    """

    def __init__(self, application: Any) -> None:
        self.application = application

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        scope_type = scope.get("type")
        if scope_type == "lifespan":
            await self._handle_lifespan(receive, send)
            return
        if scope_type != "http":
            raise TypeError(f"Unsupported ASGI scope type: {scope_type!r}")

        try:
            body = await self._read_body(receive)
        except ValueError as exc:
            await send({
                "type": "http.response.start",
                "status": 413,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")],
            })
            await send({
                "type": "http.response.body",
                "body": str(exc).encode("utf-8"),
                "more_body": False,
            })
            return
        request = self._build_request(scope, body)
        result = await asyncio.to_thread(self.application._process_request, request)

        body_bytes, status, raw_headers = result
        headers = [(name.encode("latin-1"), value.encode("latin-1"))
                   for name, value in raw_headers]
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": headers,
        })
        await send({
            "type": "http.response.body",
            "body": b"" if request.method == "HEAD" else body_bytes,
            "more_body": False,
        })

    async def _handle_lifespan(
        self,
        receive: Receive,
        send: Send,
    ) -> None:
        while True:
            message = await receive()
            message_type = message.get("type")
            if message_type == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message_type == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _read_body(self, receive: Receive) -> bytes:
        chunks = bytearray()
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                raise TypeError(
                    f"Expected http.request, got {message.get('type')!r}"
                )
            chunks.extend(message.get("body", b""))
            if len(chunks) > self.application.max_body_size:
                raise ValueError(
                    f"Request body size exceeds the maximum allowed "
                    f"({self.application.max_body_size} bytes)."
                )
            if not message.get("more_body", False):
                return bytes(chunks)

    def _build_request(self, scope: Scope, body: bytes) -> Request:
        headers: dict[str, str] = {}
        for raw_name, raw_value in scope.get("headers", []):
            name = raw_name.decode("latin-1").lower()
            value = raw_value.decode("latin-1")
            title_name = "-".join(part.capitalize() for part in name.split("-"))
            headers[title_name] = value

        query = scope.get("query_string", b"")
        if isinstance(query, bytes):
            query_string = query.decode("ascii", errors="replace")
        else:
            query_string = str(query)
        path = str(scope.get("path", "/"))
        url = f"{path}?{query_string}" if query_string else path
        method = str(scope.get("method", "GET")).upper()
        client = scope.get("client")
        remote_addr = client[0] if isinstance(client, (list, tuple)) else ""
        server = scope.get("server")
        server_name = server[0] if isinstance(server, (list, tuple)) else ""
        server_port = (
            str(server[1])
            if isinstance(server, (list, tuple)) and len(server) > 1
            else ""
        )

        return Request(
            method=method,
            path=path,
            url=url,
            query_string=query_string,
            headers=headers,
            body_bytes=body,
            remote_addr=remote_addr,
            max_body_size=self.application.max_body_size,
            server_name=server_name,
            server_port=server_port,
        )

