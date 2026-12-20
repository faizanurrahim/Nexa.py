"""Nexa.py command-line interface.

The CLI is implemented with the Python standard library's :mod:`argparse`
module so Nexa.py does not require any third-party CLI framework.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional


class NexaError(Exception):
    """Base error class for Nexa.py."""


__version__ = "1.2.2"

PROG = "nexa"
COMMANDS = ("doctor", "info", "run", "exec", "dev", "routes")


def _echo(message: str = "", *, err: bool = False) -> None:
    print(message, file=sys.stderr if err else sys.stdout)


def get_env():
    """Initialize the Nexa environment from the current project."""
    cwd = str(Path.cwd())

    if cwd not in sys.path:
        sys.path.insert(0, cwd)

    try:
        from .env import Env
        return Env().dump()
    except ModuleNotFoundError as exc:
        raise NexaError(
            "CDE Env.NEXA ERR"
        ) from exc


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    """Verify the Nexa.py installation and environment."""
    from .log import info as _log_info

    _log_info("Running Nexa doctor checks...")

    checks: list[tuple[str, bool, str]] = []

    py_version = sys.version.split()[0]
    checks.append(("Python version", True, py_version))
    checks.append(("Nexa version", True, __version__))

    # The CLI uses only the standard library.
    checks.append(("CLI backend", True, "argparse (standard library)"))

    cache_dir = Path.home() / ".nexa" / "cache"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        test_file = cache_dir / ".doctor_test"
        test_file.write_text("ok")
        test_file.unlink()
        checks.append(("Cache directory", True, str(cache_dir)))
    except OSError as exc:
        checks.append(("Cache directory", False, str(exc)))

    config_path = Path.cwd() / "nexa.toml"
    if config_path.is_file():
        checks.append(("Project config", True, str(config_path)))
    else:
        checks.append(("Project config", True, "not present (optional)"))

    env_path = Path.cwd() / ".env.json"
    if env_path.is_file():
        checks.append(("Environment file", True, str(env_path)))
    else:
        checks.append(("Environment file", True, "not present (optional)"))

    all_ok = True
    for name, ok, detail in checks:
        status = "OK" if ok else "FAIL"
        _log_info(f"  [{status}] {name}: {detail}")
        if not ok:
            all_ok = False

    if all_ok:
        _log_info("All checks passed.")
    else:
        _log_info("Some checks failed. Review the items above.")

    return 0 if all_ok else 1


def cmd_info(args: argparse.Namespace) -> int:
    """Show Nexa.py runtime information."""
    from .log import info as _log_info

    _log_info(f"Nexa.py {__version__}")
    _log_info(f"Python {sys.version.split()[0]} ({sys.executable})")
    _log_info(f"Platform: {sys.platform}")
    _log_info(f"Working directory: {Path.cwd()}")

    _log_info("\nCommands:")
    for command in COMMANDS:
        _log_info(f"  nexa {command}")

    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Run a Nexa script or target."""
    return _execute_script(args.script, args.noenv)


def cmd_exec(args: argparse.Namespace) -> int:
    """Execute an NXLang source file or a standalone Nexa script."""
    code = _execute_nxlang(args.script, list(args.args or []))
    if code is not None:
        return code
    return _execute_script(args.script, args.noenv)


def cmd_dev(args: argparse.Namespace) -> int:
    """Run a Nexa application in development mode with DevTools."""
    from .devserver import DevError, run_dev_app, serve_with_reload

    try:
        if args.reload:
            serve_with_reload(
                args.application,
                host=args.host,
                port=args.port,
                attribute=args.app_name,
                token=args.debug_token,
            )
        else:
            run_dev_app(
                args.application,
                host=args.host,
                port=args.port,
                attribute=args.app_name,
                token=args.debug_token,
            )
    except DevError as exc:
        _echo(f"Nexa development error: {exc}", err=True)
        return 1
    except OSError as exc:
        _echo(f"Nexa development error: {exc}", err=True)
        return 1
    except KeyboardInterrupt:
        _echo("\nServer stopped.", err=True)
        return 130
    return 0


def cmd_routes(args: argparse.Namespace) -> int:
    """Load a script and print its registered routes."""
    from Nexa import NXserver

    try:
        code = _execute_script(args.script, noenv=False)
    except Exception as exc:  # noqa: BLE001 - reported to the user below
        _echo(f"Failed to load script: {exc}", err=True)
        return 1
    if code:
        return code

    _echo("\nRegistered routes:")
    _echo("-" * 60)

    import gc

    servers = [obj for obj in gc.get_objects() if isinstance(obj, NXserver)]
    if not servers:
        _echo("No server found. Make sure your script creates an NXserver.")
        return 1

    server = servers[-1]  # most recently created

    if not server.registered_routes:
        _echo("No routes registered.")
        return 0

    for path, methods, handler_name in server.registered_routes:
        _echo(f"  {path:<40} {','.join(methods):<12} {handler_name}")

    if server.registered_middleware:
        _echo("\nMiddleware:")
        _echo("-" * 60)
        for name, priority in server.registered_middleware:
            _echo(f"  {name:<40} priority={priority}")
    return 0


# ---------------------------------------------------------------------------
# Execution helpers
# ---------------------------------------------------------------------------


def _resolve_nxlang_path(script: str) -> Optional[Path]:
    """Return the ``.nx`` file for *script*, or ``None`` if it is not NXLang."""
    path = Path(script)
    if path.suffix == ".nx":
        return path if path.is_file() else None
    candidate = path.with_suffix(".nx")
    return candidate if candidate.is_file() else None


def _execute_nxlang(script: str, args: list[str]) -> Optional[int]:
    """Run *script* through NXLang when it names an ``.nx`` file.

    Returns the exit code when the script was executed as NXLang source and
    ``None`` when the caller should use the legacy script runner.
    """
    target = _resolve_nxlang_path(script)
    if target is None:
        if script.endswith(".nx"):
            _echo(f"NXLang error: source file not found: {script}", err=True)
            return 1
        return None

    from .nxlang import ERR as NXLangERR
    from .nxlang import run_file

    try:
        run_file(target, args=args)
    except NXLangERR as exc:
        _echo(f"NXLang error: {exc.format()}", err=True)
        return 1
    except KeyboardInterrupt:
        _echo("\nNXLang execution interrupted.", err=True)
        return 130
    return 0


def _execute_script(script: str, noenv: bool) -> int:
    try:
        from .NEXA.nexa_stp import AbordErr, ScriptError, Scripts

        Scripts().toexec(script, noenv=noenv)

    except AbordErr as exc:
        _echo(str(exc), err=True)
        return 130

    except ScriptError as exc:
        _echo(f"Nexa error: {exc}", err=True)
        return 1

    except KeyboardInterrupt:
        _echo("\nNexa execution interrupted.", err=True)
        return 130
    return 0


def _execute_code(code: str, noenv: bool) -> int:
    try:
        namespace = {"__name__": "__main__"}
        if not noenv:
            namespace["Metadata"] = get_env()
        exec(compile(code, "<nexa-inline>", "exec"), namespace)
    except NexaError as exc:
        _echo(str(exc), err=True)
        # Preserve the historical exit code for inline-code environment errors.
        return 0
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the ``nexa`` argument parser."""
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Nexa.py — Python development platform.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"Nexa.py {__version__}",
        help="Show the Nexa.py version.",
    )
    parser.add_argument(
        "-c",
        "--code",
        default=None,
        help="Execute code in the Nexa environment.",
    )
    parser.add_argument(
        "--noenv",
        action="store_true",
        help="Skip Nexa environment initialization.",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    doctor_parser = subparsers.add_parser(
        "doctor", help="Verify the Nexa.py installation and environment."
    )
    doctor_parser.set_defaults(handler=cmd_doctor)

    info_parser = subparsers.add_parser(
        "info", help="Show Nexa.py runtime information."
    )
    info_parser.set_defaults(handler=cmd_info)

    run_parser = subparsers.add_parser("run", help="Run a Nexa script or target.")
    run_parser.add_argument(
        "script",
        help="Script alias or filename, e.g. dev:desktop or main.nx.",
    )
    run_parser.add_argument(
        "--noenv",
        action="store_true",
        help="Skip Nexa environment initialization.",
    )
    run_parser.set_defaults(handler=cmd_run)

    exec_parser = subparsers.add_parser(
        "exec", help="Execute an NXLang source file or a standalone Nexa script."
    )
    exec_parser.add_argument(
        "script",
        help="NXLang file (main, main.nx) or Nexa script alias.",
    )
    exec_parser.add_argument(
        "args",
        nargs="*",
        help="Arguments passed to the NXLang program.",
    )
    exec_parser.add_argument(
        "--noenv",
        action="store_true",
        help="Skip Nexa environment initialization.",
    )
    exec_parser.set_defaults(handler=cmd_exec)

    dev_parser = subparsers.add_parser(
        "dev", help="Run a Nexa application in development mode with DevTools."
    )
    dev_parser.add_argument(
        "application",
        help="Python application file to run, e.g. demo.py.",
    )
    dev_parser.add_argument(
        "--host",
        "-H",
        default=None,
        help="Host to bind to (overrides the application).",
    )
    dev_parser.add_argument(
        "--port",
        "-p",
        type=int,
        default=None,
        help="Port to listen on (overrides the application).",
    )
    dev_parser.add_argument(
        "--reload",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Restart the server when Python files change (default: on).",
    )
    dev_parser.add_argument(
        "--app",
        dest="app_name",
        default=None,
        help="NXserver variable to use when the file defines several.",
    )
    dev_parser.add_argument(
        "--devtools-token",
        dest="debug_token",
        default=None,
        help="Fixed DevTools token. A secure token is generated when omitted.",
    )
    dev_parser.set_defaults(handler=cmd_dev)

    routes_parser = subparsers.add_parser(
        "routes", help="Load a script and print its registered routes."
    )
    routes_parser.add_argument(
        "script",
        help="Script alias or filename to load before listing routes.",
    )
    routes_parser.set_defaults(handler=cmd_routes)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """Entry point for the Nexa CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        if args.code is not None:
            return _execute_code(args.code, args.noenv)
        parser.print_help()
        return 0

    return args.handler(args)


def app(argv: Optional[list[str]] = None):
    """Console-script entry point (``nexa = Nexa.nexa:app``)."""
    raise SystemExit(main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
