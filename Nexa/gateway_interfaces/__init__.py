"""Protocol gateways exposed as Nexa application clients."""

from __future__ import annotations

from typing import Any

from .asgi import asyncSGI
from .nxsgi import (
    NSGIERR,
    NSGIREPONSE,
    NSGIREQUEST,
    NSGIREQUESTHANDLER,
    NSGIRESPONSE,
    NXSGI,
    Cleint,
    Client,
    asyncNXSGI,
)
from .wsgi import WSGI


def create_gateway(gateway: Any, application: Any) -> Any:
    """Validate and construct the protocol-specific client for NXserver."""
    if gateway is None:
        gateway = WSGI

    if isinstance(gateway, str):
        normalized = gateway.strip().lower().replace("-", "").replace("_", "")
        aliases = {
            "wsgi": WSGI,
            "asgi": asyncSGI,
            "asyncsgi": asyncSGI,
            "nxsgi": NXSGI,
            "asyncnxsgi": asyncNXSGI,
        }
        gateway = aliases.get(normalized)
        if gateway is None:
            raise ValueError(
                f"Unsupported Nexa gateway {gateway!r}. "
                "Choose WSGI, asyncSGI, NXSGI, or asyncNXSGI."
            )

    if gateway in (WSGI, asyncSGI, NXSGI, asyncNXSGI):
        return gateway(application)

    if isinstance(gateway, type) and hasattr(gateway, "__call__"):
        try:
            instance = gateway(application)
        except Exception as exc:
            raise TypeError(
                f"Gateway {gateway.__name__!r} could not be initialized."
            ) from exc
        return instance

    if callable(gateway):
        try:
            return gateway(application)
        except Exception as exc:
            raise TypeError(
                "Gateway values must be WSGI, asyncSGI, NXSGI, asyncNXSGI, "
                "or a compatible gateway class."
            ) from exc

    raise TypeError(
        f"Unsupported gateway value {gateway!r}. "
        "Choose WSGI, asyncSGI, NXSGI, or asyncNXSGI."
    )


__all__ = [
    "WSGI",
    "asyncSGI",
    "NXSGI",
    "asyncNXSGI",
    "NSGIERR",
    "NSGIREPONSE",
    "NSGIRESPONSE",
    "NSGIREQUEST",
    "NSGIREQUESTHANDLER",
    "Client",
    "Cleint",
    "create_gateway",
]
