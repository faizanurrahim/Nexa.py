"""Built-in and extensible Tsonify data types."""

from __future__ import annotations

import builtins
import math
from typing import ClassVar

from .errors import TemplateError, ValidationError


class DATAtype:
    """Base class for types usable in Tsonify templates.

    Custom types declare their accepted built-in types in ``__called__`` and
    may add constraints in ``__validate__``.
    """

    _registry: ClassVar[dict[str, type["DATAtype"]]] = {}
    _builtin_types: ClassVar[set[type["DATAtype"]]] = set()

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        name = cls.__name__
        existing = DATAtype._registry.get(name)
        if existing is not None and existing is not cls:
            raise TypeError(f"A Tsonify data type named {name!r} is already registered.")
        DATAtype._registry[name] = cls

    def __init__(self) -> None:
        try:
            defaults = self.__called__()
        except Exception as exc:
            raise TemplateError(
                f"Could not initialize Tsonify data type {type(self).__name__!r}: {exc}"
            ) from exc

        if not isinstance(defaults, tuple):
            raise TemplateError(
                f"{type(self).__name__}.__called__() must return defaults(...)."
            )
        if builtins.any(
            default_type not in self._builtin_types for default_type in defaults
        ):
            raise TemplateError(
                f"{type(self).__name__}.__called__() may only declare built-in "
                "Tsonify data types with defaults(...)."
            )
        self._default_types = defaults

    def __called__(self) -> tuple[type["DATAtype"], ...]:
        """Return the built-in types accepted by this type."""
        return self.defaults()

    def defaults(self, *types: type["DATAtype"]) -> tuple[type["DATAtype"], ...]:
        """Declare the built-in types that values of this type may contain."""
        if builtins.any(
            not isinstance(data_type, builtins.type)
            or data_type not in self._builtin_types
            for data_type in types
        ):
            raise TemplateError("defaults() accepts built-in Tsonify data type classes.")
        return tuple(types)

    def __validate__(self, value: object) -> builtins.bool:
        """Apply additional custom validation after the default types pass."""
        return True

    def validate(self, value: object) -> builtins.bool:
        """Check the default types and then this type's custom validator."""
        if self._default_types and not builtins.any(
            data_type().validate(value) for data_type in self._default_types
        ):
            return False
        try:
            return self.__validate__(value) is True
        except Exception as exc:
            raise ValidationError(
                f"Custom validation for {type(self).__name__!r} failed: {exc}"
            ) from exc


class string(DATAtype):
    """A string value."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.str)


class integer(DATAtype):
    """An integer value; booleans are not integers for Tsonify."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.int) and not isinstance(value, builtins.bool)


class float(DATAtype):
    """A finite JSON floating-point value (integer and boolean values are excluded)."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.float) and math.isfinite(value)


class bool(DATAtype):
    """A JSON boolean value."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.bool)


def _is_json_value(value: object) -> builtins.bool:
    if value is None or isinstance(value, (builtins.str, builtins.bool)):
        return True
    if isinstance(value, builtins.int):
        return not isinstance(value, builtins.bool)
    if isinstance(value, builtins.float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(key, builtins.str) and _is_json_value(item)
            for key, item in value.items()
        )
    return False


class any(DATAtype):
    """Any JSON-compatible value, including arrays, objects, and null."""

    def __validate__(self, value: object) -> builtins.bool:
        return _is_json_value(value)


DATAtype._builtin_types.update({string, integer, float, bool, any})

_BUILTIN_ALIASES: dict[str, type[DATAtype]] = {
    "str": string,
    "int": integer,
    "float": float,
    "bool": bool,
    "any": any,
}


def resolve_type(name: str) -> type[DATAtype] | None:
    """Resolve a built-in alias or registered custom type name."""
    return _BUILTIN_ALIASES.get(name) or DATAtype._registry.get(name)


boolean = bool
float_type = float
any_type = any

__all__ = [
    "DATAtype",
    "string",
    "integer",
    "float",
    "bool",
    "any",
    "boolean",
    "float_type",
    "any_type",
]