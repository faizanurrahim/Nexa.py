"""Project layout and configuration helpers for Nova."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any, Dict, Iterable, Optional


NOVA_DIR = ".nova"
NEXA_RUNTIME = "nexa"


def find_project_root(start: Optional[Path] = None) -> Optional[Path]:
    """Walk up from *start* looking for a ``nexa.toml`` file."""
    cur = (start or Path.cwd()).resolve()
    for candidate in [cur, *cur.parents]:
        if (candidate / "nexa.toml").is_file():
            return candidate
    return None


def nova_dir(project_root: Path) -> Path:
    return project_root / NOVA_DIR


def runtime_dir(project_root: Path) -> Path:
    return project_root / NOVA_DIR / NEXA_RUNTIME


def venv_dir(project_root: Path) -> Path:
    return project_root / NOVA_DIR / "venv"


def venv_python(project_root: Path) -> Path:
    venv = venv_dir(project_root)
    if _is_windows():
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def _is_windows() -> bool:
    import sys

    return sys.platform.startswith("win")


def load_config(project_root: Path) -> Dict[str, Any]:
    path = project_root / "nexa.toml"
    if not path.is_file():
        raise FileNotFoundError(f"nexa.toml not found in {project_root}")
    with path.open("rb") as f:
        return tomllib.load(f)


def _toml_string(value: Any) -> str:
    # JSON string escaping is valid for TOML basic strings.
    return json.dumps(str(value))


def project_scripts(config: Dict[str, Any]) -> Dict[str, str]:
    """Return project scripts from both supported configuration styles.

    Nova understands the legacy ``[scripts]`` table and the Nexa-native
    ``[tool.nova.projectscripts]`` table.  When the same name exists in both,
    the Nexa-native table wins.
    """
    scripts: Dict[str, str] = {}
    for name, command in (config.get("scripts", {}) or {}).items():
        scripts[str(name)] = str(command)
    tool = config.get("tool", {}) or {}
    nova = tool.get("nova", {}) if isinstance(tool, dict) else {}
    projectscripts = (nova or {}).get("projectscripts", {}) or {}
    for name, command in projectscripts.items():
        scripts[str(name)] = str(command)
    return scripts


def _as_requirements(value: Any) -> list[tuple[str, str]]:
    """Normalise a dependency container into ``(name, constraint)`` pairs."""
    if isinstance(value, dict):
        return [(str(name), str(constraint)) for name, constraint in value.items()]
    if isinstance(value, list):
        return [(str(name), "latest") for name in value]
    return []


def python_dependencies(config: Dict[str, Any]) -> list[tuple[str, str]]:
    """Return Python dependencies from either supported config style."""
    deps = config.get("dependencies", {}) or {}
    if isinstance(deps, dict) and ("pydeps" in deps or "nxdeps" in deps):
        return _as_requirements(deps.get("pydeps", []))
    return _as_requirements(deps)


def nexa_dependencies(config: Dict[str, Any]) -> list[tuple[str, str]]:
    """Return Nexa/NXLang dependencies from either supported config style."""
    deps = config.get("dependencies", {}) or {}
    if isinstance(deps, dict) and ("pydeps" in deps or "nxdeps" in deps):
        return _as_requirements(deps.get("nxdeps", []))
    legacy = config.get("nexa.dependencies", config.get("nexa_dependencies", {}))
    return _as_requirements(legacy or {})


def add_python_dependency(config: Dict[str, Any], package: str, constraint: str = "latest") -> None:
    """Add *package* to the config without changing its style."""
    deps = config.setdefault("dependencies", {})
    if isinstance(deps, dict) and ("pydeps" in deps or "nxdeps" in deps):
        pydeps = deps.setdefault("pydeps", [])
        if package not in pydeps:
            pydeps.append(package)
        return
    deps[package] = constraint


def add_nexa_dependency(config: Dict[str, Any], package: str, constraint: str = "latest") -> None:
    """Add *package* to the Nexa/NXLang dependency section."""
    deps = config.setdefault("dependencies", {})
    if isinstance(deps, dict) and ("pydeps" in deps or "nxdeps" in deps):
        nxdeps = deps.setdefault("nxdeps", [])
        if package not in nxdeps:
            nxdeps.append(package)
        return
    nexa_deps = config.setdefault("nexa.dependencies", {})
    nexa_deps[package] = constraint


def remove_dependency(config: Dict[str, Any], package: str) -> bool:
    """Remove *package* from every dependency section. Returns True if changed."""
    changed = False
    deps = config.get("dependencies", {}) or {}
    if isinstance(deps, dict) and ("pydeps" in deps or "nxdeps" in deps):
        for key in ("pydeps", "nxdeps"):
            values = deps.get(key) or []
            if package in values:
                deps[key] = [value for value in values if value != package]
                changed = True
    elif isinstance(deps, dict) and package in deps:
        del deps[package]
        changed = True
    for key in ("nexa.dependencies", "nexa_dependencies"):
        nexa_deps = config.get(key, {}) or {}
        if isinstance(nexa_deps, dict) and package in nexa_deps:
            del nexa_deps[package]
            changed = True
    return changed


def _write_array(lines: list[str], key: str, values: Iterable[Any]) -> None:
    rendered = ", ".join(_toml_string(value) for value in values)
    lines.append(f"{key} = [{rendered}]")
    lines.append("")


def write_config(project_root: Path, config: Dict[str, Any]) -> None:
    """Write *config* back to ``nexa.toml``.

    Both the legacy Nova/``[scripts]`` layout and the Nexa-native
    ``[tool.nova.projectscripts]`` / ``pydeps`` / ``nxdeps`` layout are
    preserved.
    """
    lines: list[str] = []

    project = config.get("project", {}) or {}
    lines.append("[project]")
    for key in ("name", "version", "requires_nexa", "nexa", "description"):
        if key in project:
            lines.append(f"{key} = {_toml_string(project[key])}")
    lines.append("")

    deps = config.get("dependencies", {}) or {}
    lines.append("[dependencies]")
    if isinstance(deps, dict) and ("pydeps" in deps or "nxdeps" in deps):
        _write_array(lines, "pydeps", deps.get("pydeps", []) or [])
        _write_array(lines, "nxdeps", deps.get("nxdeps", []) or [])
    else:
        for name, constraint in deps.items():
            lines.append(f"{name} = {_toml_string(constraint)}")
        lines.append("")

    nexa_deps = config.get("nexa.dependencies", config.get("nexa_dependencies", {})) or {}
    if nexa_deps and not (
        isinstance(deps, dict) and ("pydeps" in deps or "nxdeps" in deps)
    ):
        lines.append("[nexa.dependencies]")
        for name, constraint in nexa_deps.items():
            lines.append(f"{name} = {_toml_string(constraint)}")
        lines.append("")

    scripts = config.get("scripts", {}) or {}
    if scripts:
        lines.append("[scripts]")
        for name, cmd in scripts.items():
            lines.append(f"{name} = {_toml_string(cmd)}")
        lines.append("")

    tool = config.get("tool", {}) or {}
    nova = tool.get("nova", {}) if isinstance(tool, dict) else {}
    projectscripts = (nova or {}).get("projectscripts", {}) or {}
    if projectscripts:
        lines.append("[tool.nova.projectscripts]")
        for name, cmd in projectscripts.items():
            lines.append(f"{name} = {_toml_string(cmd)}")
        lines.append("")

    files = (project.get("files") or {}) if isinstance(project, dict) else {}
    if files:
        lines.append("[project.files]")
        for key in ("include", "exclude"):
            if key in files:
                _write_array(lines, key, files[key])

    (project_root / "nexa.toml").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def ensure_layout(project_root: Path) -> None:
    """Create the ``.nova/`` layout and runtime files if missing."""
    nd = nova_dir(project_root)
    nd.mkdir(parents=True, exist_ok=True)
    # venv itself is created by env.create_venv; do not leave an empty dir here.
    rd = runtime_dir(project_root)
    for sub in ("LIB", "BIN", "runtime", "internal"):
        (rd / sub).mkdir(parents=True, exist_ok=True)
    (nd / "envvariables").mkdir(parents=True, exist_ok=True)
    (nd / "temp").mkdir(parents=True, exist_ok=True)
    # Runtime resource files.
    (rd / "main.nxnexa").touch(exist_ok=True)
    (rd / "netstat").touch(exist_ok=True)
    (project_root / "static").mkdir(exist_ok=True)
    (project_root / "templates").mkdir(exist_ok=True)
    # Ensure BIN executable resolution marker.
    (rd / "BIN" / ".keep").touch(exist_ok=True)
    (rd / "LIB" / ".keep").touch(exist_ok=True)


DEFAULT_CONFIG = {
    "project": {
        "name": "my-project",
        "version": "1.0.0",
        "nexa": "1.0.0",
    },
    "dependencies": {},
    "nexa.dependencies": {},
    "scripts": {
        "dev": "nexa dev main.py",
        "start": "nexa run main.py",
    },
}
