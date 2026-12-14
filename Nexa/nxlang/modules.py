"""NXLang module resolution.

NXLang has two module namespaces:

* regular modules — ``include <base_compiler> as bc``
* Nexa-internal modules — ``include <<_request_handler>> as rh``

Regular modules may be registered in Python or shipped as native ``.nx``
files in ``Nexa/nxlang/modules``.  Internal modules are resolved through this
registry only; they are never resolved as ordinary Python imports.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from .errors import ImportERR, ModuleERR
from .interlib import bootstrap_exports

_current_args: ContextVar[tuple[str, ...]] = ContextVar("nxlang_args", default=())
_MODULES_DIR = Path(__file__).resolve().parent / "modules"


def set_current_args(values: Iterable[str]) -> None:
    """Record the program arguments for modules such as ``arglib``."""
    _current_args.set(tuple(str(value) for value in values))


def _arglib_parse() -> list[str]:
    """Return the arguments passed to the running program."""
    return list(_current_args.get())


def _arglib_arg(name: str) -> bool:
    """Return True when *name* appears in the program arguments."""
    return str(name) in _current_args.get()


@dataclass
class Module:
    """A resolvable NXLang module."""

    name: str
    internal: bool = False
    exports: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.exports.get(key, default)

    def __repr__(self) -> str:
        left, right = ("<<", ">>") if self.internal else ("<", ">")
        return f"{left}{self.name}{right}"


class ModuleRegistry:
    """Separate registries for regular and Nexa-internal modules."""

    def __init__(self, modules_dir: Optional[Path] = None) -> None:
        self._regular: dict[str, Module] = {}
        self._internal: dict[str, Module] = {}
        self.modules_dir = Path(modules_dir) if modules_dir is not None else _MODULES_DIR

    # -- registration ---------------------------------------------------------
    def register(
        self,
        name: str,
        *,
        internal: bool = False,
        exports: Optional[dict[str, Any]] = None,
    ) -> Module:
        module = Module(name=name, internal=internal, exports=dict(exports or {}))
        (self._internal if internal else self._regular)[name] = module
        return module

    def unregister(self, name: str, *, internal: bool = False) -> None:
        (self._internal if internal else self._regular).pop(name, None)

    def _native_modules(self) -> list[str]:
        if not self.modules_dir.is_dir():
            return []
        return sorted(path.stem for path in self.modules_dir.glob("*.nx"))

    def available(self, *, internal: bool = False) -> list[str]:
        if internal:
            return sorted(self._internal)
        return sorted(set(self._regular) | set(self._native_modules()))

    def native_module_path(self, name: str) -> Optional[Path]:
        """Return the ``.nx`` path for *name*, if one exists."""
        if not name or "/" in name or "\\" in name or name.startswith("."):
            return None
        path = self.modules_dir / f"{name}.nx"
        return path if path.is_file() else None

    # -- resolution -----------------------------------------------------------
    def resolve(
        self,
        name: str,
        *,
        internal: bool = False,
        filename: Optional[str] = None,
        line: Optional[int] = None,
        column: Optional[int] = None,
        runtime: Any = None,
    ) -> Module:
        module = (self._internal if internal else self._regular).get(name)
        if module is not None:
            return module

        if not internal:
            path = self.native_module_path(name)
            if path is not None:
                return self._load_native_module(name, path, runtime=runtime)

        kind = "internal" if internal else "regular"
        listing = ", ".join(self.available(internal=internal)) or "none"
        message = (
            f"Cannot resolve {kind} NXLang module {name!r} "
            f"(available {kind} modules: {listing})"
        )
        error = ModuleERR if internal else ImportERR
        raise error(message, filename=filename, line=line, column=column)

    def _load_native_module(
        self, name: str, path: Path, *, runtime: Any = None
    ) -> Module:
        """Compile and execute a native ``.nx`` module in an isolated scope."""
        # Local imports avoid a runtime <-> modules import cycle.
        from .compiler import compile_source
        from .runtime import Runtime

        source = path.read_text(encoding="utf-8")
        filename = str(path)
        runner = runtime if runtime is not None else Runtime(modules=self)
        compiled = compile_source(source, filename)
        exports = runner.execute_module(compiled.program, filename=filename)
        return self.register(name, exports=exports)

    @classmethod
    def with_defaults(cls) -> "ModuleRegistry":
        registry = cls()
        registry.register("base_compiler", exports={"kind": "compiler"})
        registry.register("relib", exports={"kind": "library"})
        registry.register(
            "arglib",
            exports={"parse": _arglib_parse, "Arg": _arglib_arg},
        )
        registry.register("_cur_com_compiler", internal=True, exports={"kind": "compiler"})
        registry.register("_request_handler", internal=True, exports={"kind": "request"})
        registry.register(
            "_inter_lib_bootstrap",
            internal=True,
            exports=bootstrap_exports(),
        )
        registry.register("__edit_init__", internal=True, exports={"kind": "bootstrap"})
        return registry


def default_registry() -> ModuleRegistry:
    """Return a registry pre-populated with the NXLang Base modules."""
    return ModuleRegistry.with_defaults()
