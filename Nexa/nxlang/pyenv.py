"""Isolated Python execution for NXLang's explicit ``py`` environment.

Python source is run in a separate, isolated interpreter (``python -I -c``)
rather than with :func:`exec` inside the Nexa process.  This keeps the Nexa
runtime free of arbitrary Python execution and leaves the user's installation
untouched.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from typing import Iterable, Optional

from .errors import EnvironmentERR

_DEFAULT_TIMEOUT = 60.0


@dataclass
class PythonResult:
    """Result of running Python source in the isolated environment."""

    returncode: int
    stdout: str
    stderr: str
    filename: str = "<python>"

    def __repr__(self) -> str:
        return f"<PythonResult returncode={self.returncode} filename={self.filename!r}>"


def run_python(
    source: str,
    *,
    args: Iterable[str] = (),
    filename: str = "<python>",
    timeout: Optional[float] = _DEFAULT_TIMEOUT,
) -> PythonResult:
    """Run *source* with an isolated Python interpreter.

    ``args`` become ``sys.argv[1:]`` for the executed code.  A non-zero exit
    status is returned to the caller (it is not raised here) so callers can
    decide how to report errors; interpreter start-up failures and timeouts
    raise :class:`EnvironmentERR`.
    """
    if not isinstance(source, str):
        raise EnvironmentERR("Python source must be a string", filename=filename)
    command = [sys.executable, "-I", "-c", source, *[str(a) for a in args]]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise EnvironmentERR(
            f"Python execution timed out after {timeout} second(s)",
            filename=filename,
        ) from None
    except OSError as exc:
        raise EnvironmentERR(
            f"Could not start the isolated Python interpreter: {exc}",
            filename=filename,
        ) from None

    return PythonResult(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        filename=filename,
    )
