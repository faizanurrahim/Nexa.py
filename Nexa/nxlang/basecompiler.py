"""The real exports behind the ``base_compiler`` NXLang module.

Compilation itself lives in :mod:`Nexa.nxlang.compiler`; this module exposes
the small API the ``basic`` module uses and keeps ``include <base_compiler>``
backed by working code rather than a placeholder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Optional

from .compiler import CompiledProgram, compile_source
from .errors import ImportERR, TypeERR


def compile_nx(source: Any, filename: str = "<nx>") -> CompiledProgram:
    """Compile NXLang *source* without executing it."""
    if not isinstance(source, str):
        raise TypeERR("NXLang source must be a string")
    return compile_source(source, filename)


def compile_file(path: Any) -> CompiledProgram:
    """Read and compile an ``.nx`` file without executing it."""
    target = Path(str(path))
    if not target.is_file():
        raise ImportERR(f"NXLang source file not found: {target}")
    if target.suffix != ".nx":
        raise ImportERR(f"NXLang source files must use the .nx extension: {target}")
    return compile_source(target.read_text(encoding="utf-8"), target.as_posix())


def execute(
    compiled: CompiledProgram,
    runtime: Any,
    *,
    args: Optional[Iterable[str]] = None,
    scope: Any = None,
) -> Any:
    """Execute a compiled program on an existing runtime."""
    if not isinstance(compiled, CompiledProgram):
        raise TypeERR("execute() requires a CompiledProgram")
    return runtime.execute_program(
        compiled.program,
        filename=compiled.filename,
        args=tuple(args or ()),
        scope=scope,
    )


def base_compiler_exports() -> dict[str, Any]:
    return {
        "kind": "compiler",
        "compile": compile_nx,
        "compile_source": compile_nx,
        "compile_file": compile_file,
        "execute": execute,
    }
