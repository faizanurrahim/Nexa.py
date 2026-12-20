"""Synchronous WSGI gateway adapter for NXserver."""

from __future__ import annotations

from typing import Any, Callable


class WSGI:
    """A standard synchronous WSGI 3-callable around an NXserver application."""

    def __init__(self, application: Any) -> None:
        self.application = application

    def __call__(
        self,
        environ: dict[str, Any],
        start_response: Callable[..., Any],
    ) -> list[bytes]:
        return self.application.wsgi_app(environ, start_response)

