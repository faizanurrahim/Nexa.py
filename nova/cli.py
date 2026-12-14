"""Nova command-line interface.

Implemented with the Python standard library's :mod:`argparse`.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from . import __version__
from .commands import (
    CommandError,
    build_command_argv,
    project_env,
    run_command,
)
from .env import create_venv, find_nexa_source, is_valid_venv
from .preset_manager import (
    DEFAULT_PRESET,
    PresetError,
    create_project,
    get_preset,
    list_presets,
    show_preset_info,
)
from .project import (
    add_nexa_dependency,
    add_python_dependency,
    ensure_layout,
    find_project_root,
    load_config,
    nexa_dependencies,
    nova_dir,
    project_scripts,
    python_dependencies,
    remove_dependency,
    runtime_dir,
    venv_python,
    write_config,
)


def _echo(message: str = "", *, err: bool = False) -> None:
    print(message, file=sys.stderr if err else sys.stdout)


def _project_root_or_none() -> Optional[Path]:
    root = find_project_root()
    if root is None:
        _echo("Nova error: nexa.toml not found. Run 'nova init' first.", err=True)
        return None
    return root


def _nexa_version_from_config(cfg: dict) -> str:
    project = cfg.get("project", {}) or {}
    return str(project.get("nexa") or project.get("requires_nexa") or "1.0.1")


def _print_preset_list() -> None:
    presets = list_presets()
    if not presets:
        _echo("No presets installed.")
        return
    _echo("Available presets:")
    for meta in presets:
        marker = " (default)" if meta["name"] == DEFAULT_PRESET else ""
        _echo(f"  {meta['name']:<10} {meta['description']}{marker}")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    """Initialize a project from a preset."""
    if args.list_presets:
        _print_preset_list()
        return 0

    preset = args.preset or DEFAULT_PRESET
    root = Path.cwd().resolve()
    project_name = args.name_option or args.name or root.name

    try:
        get_preset(preset)
    except PresetError as exc:
        _echo(f"Nova error: {exc}", err=True)
        _echo("Run 'nova presets' to list the available presets.", err=True)
        return 1

    if args.name:
        # A positional name always creates a new project directory.
        destination = root / args.name
        try:
            create_project(project_name, preset, destination)
        except PresetError as exc:
            _echo(f"Nova error: {exc}", err=True)
            return 1
        root = destination.resolve()
    elif (root / "nexa.toml").is_file():
        # Preserve the previous behaviour: never rewrite an existing project.
        _echo("nexa.toml already exists; leaving it unchanged.")
    else:
        try:
            create_project(project_name, preset, root, allow_existing=True)
        except PresetError as exc:
            _echo(f"Nova error: {exc}", err=True)
            return 1

    ensure_layout(root)
    try:
        create_venv(root)
    except Exception as exc:  # noqa: BLE001 - surfaced to the user
        _echo(f"Nova error: failed to create virtual environment: {exc}", err=True)
        return 1

    _echo(f"Initialized Nexa project in {root}")
    _echo(f"Preset: {preset}")
    _echo(f"Runtime resources: {root / '.nova' / 'nexa'}")
    return 0


def cmd_presets(args: argparse.Namespace) -> int:
    """List all installed presets."""
    _print_preset_list()
    return 0


def cmd_preset(args: argparse.Namespace) -> int:
    """Show information about one preset."""
    try:
        _echo(show_preset_info(args.preset_name))
    except PresetError as exc:
        _echo(f"Nova error: {exc}", err=True)
        return 1
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    """Install dependencies into the project-local environment."""
    root = _project_root_or_none()
    if root is None:
        return 1
    cfg = load_config(root)
    ensure_layout(root)
    try:
        create_venv(root)
    except Exception as exc:  # noqa: BLE001 - surfaced to the user
        _echo(f"Nova error: failed to create virtual environment: {exc}", err=True)
        return 1
    py = venv_python(root)

    # Install Nexa.py itself first.
    nexa_src = find_nexa_source()
    version = _nexa_version_from_config(cfg)
    _echo("Installing Nexa.py...")
    if nexa_src:
        subprocess.run(
            [str(py), "-m", "pip", "install", "-e", nexa_src],
            check=True,
            cwd=str(root),
        )
    else:
        subprocess.run(
            [str(py), "-m", "pip", "install", f"Nexa.py=={version}"],
            check=True,
            cwd=str(root),
        )

    package = args.package
    if package:
        if args.nexa_dep:
            add_nexa_dependency(cfg, package)
            write_config(root, cfg)
            rd = runtime_dir(root)
            subprocess.run(
                [str(py), "-m", "pip", "install", "--target", str(rd / "LIB"), package],
                check=True,
                cwd=str(root),
            )
            _echo(f"Installed Nexa dependency {package} into .nova/nexa/LIB")
        else:
            add_python_dependency(cfg, package)
            write_config(root, cfg)
            subprocess.run(
                [str(py), "-m", "pip", "install", package],
                check=True,
                cwd=str(root),
            )
            _echo(f"Installed {package}")
        return 0

    # Install all declared dependencies.
    for name, constraint in python_dependencies(cfg):
        spec = name if constraint in (None, "", "latest") else f"{name}{constraint}"
        _echo(f"Installing {name}...")
        subprocess.run(
            [str(py), "-m", "pip", "install", spec],
            check=True,
            cwd=str(root),
        )

    rd = runtime_dir(root)
    for name, constraint in nexa_dependencies(cfg):
        spec = name if constraint in (None, "", "latest") else f"{name}{constraint}"
        _echo(f"Installing Nexa dependency {name}...")
        subprocess.run(
            [str(py), "-m", "pip", "install", "--target", str(rd / "LIB"), spec],
            check=True,
            cwd=str(root),
        )

    _echo("Installation complete.")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    """Update project dependencies."""
    root = _project_root_or_none()
    if root is None:
        return 1
    cfg = load_config(root)
    py = venv_python(root)
    if not py.is_file():
        _echo("No virtual environment. Run 'nova install'.", err=True)
        return 1
    subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], check=False)
    deps = [name for name, _constraint in python_dependencies(cfg)]
    if deps:
        subprocess.run([str(py), "-m", "pip", "install", "--upgrade", *deps], check=False)
    _echo("Dependencies updated.")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    """Remove a dependency."""
    root = _project_root_or_none()
    if root is None:
        return 1
    cfg = load_config(root)
    py = venv_python(root)
    if py.is_file():
        subprocess.run([str(py), "-m", "pip", "uninstall", "-y", args.package], check=False)
    if remove_dependency(cfg, args.package):
        write_config(root, cfg)
    _echo(f"Removed {args.package}.")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    """List installed dependencies."""
    root = _project_root_or_none()
    if root is None:
        return 1
    py = venv_python(root)
    if not py.is_file():
        _echo("No virtual environment. Run 'nova install'.", err=True)
        return 1
    subprocess.run([str(py), "-m", "pip", "list"], check=False)
    return 0


def _strip_separator(values: list[str]) -> list[str]:
    if values and values[0] == "--":
        return values[1:]
    return values


def cmd_run(args: argparse.Namespace) -> int:
    """Run a project script using the project environment."""
    root = _project_root_or_none()
    if root is None:
        return 1
    cfg = load_config(root)
    scripts = project_scripts(cfg)
    extra = _strip_separator(list(args.args or []))

    if args.script in scripts:
        try:
            return run_command(root, scripts[args.script], extra)
        except CommandError as exc:
            _echo(f"Nova error: {exc}", err=True)
            return 127

    # Not a configured script: preserve the direct file behaviour.
    path = Path(args.script)
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        _echo(
            f"Script not found: {args.script!r} (no project script entry and no such file)",
            err=True,
        )
        return 1
    py = venv_python(root)
    if not py.is_file():
        _echo("No virtual environment. Run 'nova install'.", err=True)
        return 1
    env = project_env(root)
    try:
        argv = build_command_argv([str(path), *extra], root, env)
    except CommandError as exc:
        _echo(f"Nova error: {exc}", err=True)
        return 127
    result = subprocess.run(argv, cwd=str(root), env=env)
    return result.returncode


def cmd_exec(args: argparse.Namespace) -> int:
    """Execute a command in the project environment."""
    command = _strip_separator(list(args.command or []))
    if not command:
        _echo("No command provided.", err=True)
        return 1
    root = _project_root_or_none()
    if root is None:
        return 1
    py = venv_python(root)
    if not py.is_file():
        _echo("No virtual environment. Run 'nova install'.", err=True)
        return 1

    rd = runtime_dir(root)
    env = {**os.environ}
    env["PYTHONPATH"] = os.pathsep.join(
        [str(rd / "LIB"), str(root), os.environ.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)
    env["PATH"] = os.pathsep.join([str(rd / "BIN"), os.environ.get("PATH", "")])
    result = subprocess.run(command, cwd=str(root), env=env)
    return result.returncode


def cmd_doctor(args: argparse.Namespace) -> int:
    """Diagnose the project environment."""
    root = find_project_root()
    checks: list[tuple[str, bool, str]] = []

    checks.append(("Python version", True, sys.version.split()[0]))
    if root is None:
        _echo("Nova doctor: no nexa.toml found.", err=True)
        return 1
    checks.append(("nexa.toml", True, str(root / "nexa.toml")))
    try:
        cfg = load_config(root)
        checks.append(("config valid", True, "ok"))
    except Exception as exc:  # noqa: BLE001 - reported as a failed check
        checks.append(("config valid", False, str(exc)))
        cfg = {}

    nd = nova_dir(root)
    checks.append((".nova directory", nd.is_dir(), str(nd)))
    rd = runtime_dir(root)
    checks.append(("runtime dir", rd.is_dir(), str(rd)))
    for sub in ("main.nxnexa", "netstat"):
        path = rd / sub
        checks.append((f"runtime file {sub}", path.is_file(), str(path)))

    py = venv_python(root)
    checks.append(("venv python", py.is_file(), str(py)))
    venv_ok = is_valid_venv(root)
    checks.append(("venv valid", venv_ok, "yes" if venv_ok else "no"))

    if py.is_file():
        try:
            res = subprocess.run(
                [str(py), "-m", "pip", "--version"],
                capture_output=True,
                text=True,
                cwd=str(root),
            )
            if res.returncode == 0:
                checks.append(("pip available", True, res.stdout.strip()))
            else:
                checks.append(("pip available", False, res.stderr.strip()))
        except Exception as exc:  # noqa: BLE001 - reported as a failed check
            checks.append(("pip available", False, str(exc)))
        try:
            res = subprocess.run(
                [
                    str(py),
                    "-c",
                    "import Nexa; print(Nexa.__version__ if hasattr(Nexa,'__version__') else 'ok')",
                ],
                capture_output=True,
                text=True,
                cwd=str(root),
            )
            if res.returncode == 0:
                checks.append(("Nexa importable", True, res.stdout.strip()))
                required = _nexa_version_from_config(cfg)
                installed = res.stdout.strip()
                if installed and installed != required and installed != "ok":
                    checks.append(
                        (
                            "Nexa version",
                            False,
                            f"installed {installed}, required {required}",
                        )
                    )
                else:
                    checks.append(("Nexa version", True, required))
            else:
                checks.append(("Nexa importable", False, res.stderr.strip()))
        except Exception as exc:  # noqa: BLE001 - reported as a failed check
            checks.append(("Nexa importable", False, str(exc)))

    deps = [name for name, _constraint in python_dependencies(cfg)]
    checks.append(("declared dependencies", True, ", ".join(deps) if deps else "(none)"))

    if py.is_file() and venv_ok:
        try:
            res = subprocess.run(
                [str(py), "-m", "pip", "check"],
                capture_output=True,
                text=True,
                cwd=str(root),
            )
            if res.returncode == 0:
                checks.append(("dependency check", True, "no conflicts"))
            else:
                detail = (res.stdout + res.stderr).strip()
                checks.append(("dependency check", False, detail or "conflicts found"))
        except Exception as exc:  # noqa: BLE001 - reported as a failed check
            checks.append(("dependency check", False, str(exc)))

    ok = True
    for name, good, detail in checks:
        status = "OK" if good else "FAIL"
        _echo(f"  [{status}] {name}: {detail}")
        if not good:
            ok = False
    if ok:
        _echo("All checks passed.")
    else:
        _echo("Some checks failed.")
    return 0 if ok else 1


def cmd_clean(args: argparse.Namespace) -> int:
    """Remove generated files that are safe to regenerate."""
    root = _project_root_or_none()
    if root is None:
        return 1
    temp = nova_dir(root) / "temp"
    if temp.is_dir():
        for child in temp.iterdir():
            if child.is_file() or child.is_symlink():
                child.unlink()
            elif child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
    for pycache in root.rglob("__pycache__"):
        if pycache.is_dir():
            shutil.rmtree(pycache, ignore_errors=True)
    _echo("Cleaned generated files.")
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the ``nova`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="nova",
        description="Nova — package and project manager for the Nexa ecosystem.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"Nova {__version__}",
        help="Show version.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    init_parser = subparsers.add_parser(
        "init", help="Initialize a new Nexa project from a preset."
    )
    init_parser.add_argument(
        "name",
        nargs="?",
        default=None,
        help="Create a new project directory with this name.",
    )
    init_parser.add_argument(
        "-n",
        "--name",
        dest="name_option",
        default=None,
        help="Project name recorded in nexa.toml.",
    )
    init_parser.add_argument(
        "-p",
        "--preset",
        default=None,
        help=f"Preset to use (default: {DEFAULT_PRESET}).",
    )
    init_parser.add_argument(
        "--list-presets",
        action="store_true",
        help="List available presets without creating a project.",
    )
    init_parser.set_defaults(handler=cmd_init)

    presets_parser = subparsers.add_parser(
        "presets", help="List all installed presets."
    )
    presets_parser.set_defaults(handler=cmd_presets)

    preset_parser = subparsers.add_parser(
        "preset", help="Inspect a preset."
    )
    preset_sub = preset_parser.add_subparsers(dest="preset_command", metavar="ACTION")
    info_parser = preset_sub.add_parser("info", help="Show detailed preset information.")
    info_parser.add_argument("preset_name", help="Preset name.")
    info_parser.set_defaults(handler=cmd_preset)
    preset_parser.set_defaults(handler=lambda args: _preset_usage(preset_parser))

    install_parser = subparsers.add_parser(
        "install", help="Install dependencies into the project-local environment."
    )
    install_parser.add_argument(
        "package", nargs="?", default=None, help="Package to install (PyPI name)."
    )
    install_parser.add_argument(
        "--nexa",
        dest="nexa_dep",
        action="store_true",
        help="Install as a Nexa dependency into .nova/nexa/LIB.",
    )
    install_parser.set_defaults(handler=cmd_install)

    update_parser = subparsers.add_parser(
        "update", help="Update project dependencies."
    )
    update_parser.set_defaults(handler=cmd_update)

    remove_parser = subparsers.add_parser("remove", help="Remove a dependency.")
    remove_parser.add_argument("package", help="Package to remove.")
    remove_parser.set_defaults(handler=cmd_remove)

    list_parser = subparsers.add_parser("list", help="List installed dependencies.")
    list_parser.set_defaults(handler=cmd_list)

    run_parser = subparsers.add_parser(
        "run", help="Run a project script using the project environment."
    )
    run_parser.add_argument(
        "script",
        nargs="?",
        default="main.py",
        help="Project script name, or a file to run.",
    )
    run_parser.add_argument(
        "args",
        nargs=argparse.REMAINDER,
        help="Extra arguments passed to the command.",
    )
    run_parser.set_defaults(handler=cmd_run)

    exec_parser = subparsers.add_parser(
        "exec", help="Execute a command in the project environment."
    )
    exec_parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="Command and arguments to execute.",
    )
    exec_parser.set_defaults(handler=cmd_exec)

    doctor_parser = subparsers.add_parser(
        "doctor", help="Diagnose the project environment."
    )
    doctor_parser.set_defaults(handler=cmd_doctor)

    clean_parser = subparsers.add_parser(
        "clean", help="Remove generated files that are safe to regenerate."
    )
    clean_parser.set_defaults(handler=cmd_clean)

    return parser


def _preset_usage(parser: argparse.ArgumentParser) -> int:
    parser.print_help()
    return 1


def main(argv: Optional[list[str]] = None) -> int:
    """Entry point for the Nova CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    return args.handler(args)


def app(argv: Optional[list[str]] = None):
    """Console-script entry point (``nova = nova.cli:app``)."""
    raise SystemExit(main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
