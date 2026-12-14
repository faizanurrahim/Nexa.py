"""Execution context shared by the runtime and Python-backed NXLang modules.

Keeping these context variables in a separate module avoids import cycles
between :mod:`Nexa.nxlang.runtime` and helpers such as ``basiclib``.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .runtime import Runtime, Scope


current_runtime: ContextVar[Optional["Runtime"]] = ContextVar(
    "nxlang_runtime", default=None
)
current_scope: ContextVar[Optional["Scope"]] = ContextVar(
    "nxlang_scope", default=None
)
current_filename: ContextVar[str] = ContextVar("nxlang_filename", default="<nx>")
