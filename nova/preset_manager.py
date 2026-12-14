"""Preset discovery and project scaffolding for Nova.

Presets are real directories under ``nova/presets/``.  Each one carries a
``preset.toml`` metadata file; the metadata is the only source of preset
names and descriptions, so adding a preset never requires editing the CLI.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any, Optional

PRESETS_DIR = Path(__file__).resolve().parent / "presets"
DEFAULT_PRESET = "basic"
METADATA_FILE = "preset.toml"
PROJECT_NAME_PLACEHOLDER = "{{PROJECT_NAME}}"
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_REQUIRED_FIELDS = ("name", "version", "description", "type", "entry")


class PresetError(Exception):
    """A preset is missing, invalid, or cannot be used for scaffolding."""


def _check_name(name: str) -> str:
    """Reject names that could escape the presets directory."""
    if not isinstance(name, str) or not _NAME_RE.match(name) or name in (".", ".."):
        raise PresetError(f"invalid preset name: {name!r}")
    if ".." in name:
        raise PresetError(f"invalid preset name: {name!r}")
    return name


def preset_directory(name: str) -> Path:
    """Return the directory for *name*, guaranteeing it stays inside presets/."""
    name = _check_name(name)
    base = PRESETS_DIR.resolve()
    candidate = (base / name).resolve()
    if candidate != base and base not in candidate.parents:
        raise PresetError(f"invalid preset name: {name!r}")
    if not candidate.is_dir():
        raise PresetError(f"unknown preset: {name!r}")
    return candidate


def load_preset_metadata(name: str) -> dict[str, Any]:
    """Load and validate ``preset.toml`` for *name*."""
    directory = preset_directory(name)
    metadata_path = directory / METADATA_FILE
    if not metadata_path.is_file():
        raise PresetError(f"preset {name!r} has no {METADATA_FILE}")
    try:
        with metadata_path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PresetError(f"cannot read preset metadata for {name!r}: {exc}") from exc

    meta = data.get("preset")
    if not isinstance(meta, dict):
        raise PresetError(f"preset {name!r} metadata is missing the [preset] table")
    for field in _REQUIRED_FIELDS:
        value = meta.get(field)
        if not isinstance(value, str) or not value.strip():
            raise PresetError(
                f"preset {name!r} metadata is missing a valid {field!r} field"
            )
    if meta["name"] != name:
        raise PresetError(
            f"preset {name!r} metadata declares the name {meta['name']!r}"
        )

    entry = Path(meta["entry"])
    if entry.is_absolute() or ".." in entry.parts:
        raise PresetError(f"preset {name!r} has an unsafe entry point: {meta['entry']!r}")
    if not (directory / entry).is_file():
        raise PresetError(
            f"preset {name!r} entry point does not exist: {meta['entry']!r}"
        )
    return meta


def validate_preset(name: str) -> bool:
    """Validate *name* and return True, raising :class:`PresetError` on failure."""
    load_preset_metadata(name)
    return True


def get_preset(name: str) -> dict[str, Any]:
    """Return the metadata for the preset called *name*."""
    return load_preset_metadata(name)


def list_presets() -> list[dict[str, Any]]:
    """Return metadata for every valid installed preset, sorted by name."""
    presets: list[dict[str, Any]] = []
    if not PRESETS_DIR.is_dir():
        return presets
    for child in sorted(PRESETS_DIR.iterdir(), key=lambda path: path.name):
        if not child.is_dir() or not (child / METADATA_FILE).is_file():
            continue
        try:
            presets.append(load_preset_metadata(child.name))
        except PresetError:
            # Invalid presets are not presented as usable options.
            continue
    return presets


def show_preset_info(name: str) -> str:
    """Return a human-readable description of a preset."""
    meta = load_preset_metadata(name)
    lines = [
        f"Preset: {meta['name']}",
        f"Version: {meta['version']}",
        f"Type: {meta['type']}",
        f"Description: {meta['description']}",
        f"Entry point: {meta['entry']}",
    ]
    if meta.get("requires"):
        lines.append(f"Requires: {meta['requires']}")
    return "\n".join(lines)


def _iter_preset_files(directory: Path):
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(directory)
        if relative.name == METADATA_FILE:
            continue
        if "__pycache__" in relative.parts:
            continue
        yield path, relative


def _render_file(source: Path, project_name: str) -> bytes:
    raw = source.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw
    return text.replace(PROJECT_NAME_PLACEHOLDER, project_name).encode("utf-8")


def create_project(
    name: str,
    preset: str = DEFAULT_PRESET,
    destination: Optional[Path | str] = None,
    *,
    allow_existing: bool = False,
) -> list[Path]:
    """Create a project from *preset* in *destination*.

    ``destination`` must not exist (or must be an empty directory) unless
    ``allow_existing`` is true, in which case existing files are preserved and
    only missing preset files are written.  Preset metadata is never copied.
    """
    metadata = load_preset_metadata(preset)
    directory = preset_directory(preset)

    target_root = Path(destination if destination is not None else Path.cwd()).resolve()

    if target_root.exists():
        if not target_root.is_dir():
            raise PresetError(f"destination is not a directory: {target_root}")
        contents = list(target_root.iterdir())
        if contents and not allow_existing:
            raise PresetError(
                f"destination already exists and is not empty: {target_root}"
            )
    else:
        target_root.mkdir(parents=True)

    created: list[Path] = []
    for source, relative in _iter_preset_files(directory):
        target = (target_root / relative).resolve()
        if target_root != target and target_root not in target.parents:
            raise PresetError(f"refusing to write outside the project: {relative}")
        if target.exists():
            if allow_existing:
                continue
            raise PresetError(f"refusing to overwrite existing file: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_render_file(source, name))
        created.append(target)

    expected_entry = target_root / metadata["entry"]
    if not expected_entry.is_file():
        raise PresetError(
            f"preset {preset!r} did not create its entry point: {metadata['entry']!r}"
        )
    return created
