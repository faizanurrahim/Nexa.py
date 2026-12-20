"""Built-in and extensible Tsonify data types."""

from __future__ import annotations

import builtins
import decimal as _decimal
import math
import re
import urllib.parse
import uuid as _uuid
from typing import ClassVar

from .errors import TemplateError, ValidationError


class DATAtype:
    """Base class for types usable in Tsonify templates.

    Custom types declare their accepted built-in types in ``__called__`` and
    may add constraints in ``__validate__``.
    """

    _registry: ClassVar[dict[str, type["DATAtype"]]] = {}
    _builtin_types: ClassVar[set[type["DATAtype"]]] = set()
    opt: ClassVar[builtins.bool] = False

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        name = cls.__name__
        DATAtype._registry[name] = cls

    def __init__(self) -> None:
        try:
            defaults = self.__called__()
        except Exception as exc:
            raise TemplateError(
                f"Could not initialize Tsonify data type {type(self).__name__!r}: {exc}"
            ) from exc

        if not isinstance(defaults, builtins.tuple):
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

    def __called__(self) -> builtins.tuple[type["DATAtype"], ...]:
        """Return the built-in types accepted by this type."""
        return self.defaults()

    def defaults(
        self, *types: type["DATAtype"]
    ) -> builtins.tuple[type["DATAtype"], ...]:
        """Declare the built-in types that values of this type may contain."""
        if builtins.any(
            not isinstance(data_type, builtins.type)
            or data_type not in self._builtin_types
            for data_type in types
        ):
            raise TemplateError("defaults() accepts built-in Tsonify data type classes.")
        return builtins.tuple(types)

    def __validate__(self, value: object) -> builtins.bool:
        """Apply additional custom validation after the default types pass."""
        return True

    def validate(self, value: object) -> builtins.bool:
        """Check the default types and then this type's custom validator."""
        if value is None:
            if type(self) not in self._builtin_types:
                if not self._default_types or not builtins.any(
                    default_type().validate(None) for default_type in self._default_types
                ):
                    return False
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
    if isinstance(value, builtins.list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, builtins.dict):
        return all(
            isinstance(key, builtins.str) and _is_json_value(item)
            for key, item in value.items()
        )
    return False


class any(DATAtype):
    """Any JSON-compatible value, including arrays, objects, and null."""

    def __validate__(self, value: object) -> builtins.bool:
        return _is_json_value(value)


class null(DATAtype):
    """The JSON null value."""

    def __validate__(self, value: object) -> builtins.bool:
        return value is None


class dict(DATAtype):
    """A JSON-compatible dictionary with string keys."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.dict) and _is_json_value(value)


class list(DATAtype):
    """A JSON array or Python list."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.list) or (
            isinstance(value, builtins.tuple)
            and all(_is_json_value(item) for item in value)
        )


class tuple(DATAtype):
    """A JSON array or Python tuple."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, (builtins.list, builtins.tuple)) and all(
            _is_json_value(item) for item in value
        )


class bytes(DATAtype):
    """An immutable byte string."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.bytes)


class number(DATAtype):
    """A finite JSON number, integer or float, or Decimal."""

    def __validate__(self, value: object) -> builtins.bool:
        if isinstance(value, builtins.bool):
            return False
        if isinstance(value, _decimal.Decimal):
            return value.is_finite()
        if isinstance(value, builtins.int):
            return True
        return isinstance(value, builtins.float) and math.isfinite(value)


class decimal(DATAtype):
    """A finite Decimal, integer, or finite float value."""

    def __validate__(self, value: object) -> builtins.bool:
        if isinstance(value, _decimal.Decimal):
            return value.is_finite()
        if isinstance(value, builtins.bool):
            return False
        if isinstance(value, builtins.int):
            return True
        return isinstance(value, builtins.float) and math.isfinite(value)


class positive(DATAtype):
    """A positive finite number."""

    def __validate__(self, value: object) -> builtins.bool:
        if isinstance(value, builtins.bool):
            return False
        if isinstance(value, _decimal.Decimal):
            return value.is_finite() and value > 0
        if isinstance(value, (builtins.int, builtins.float)):
            return math.isfinite(builtins.float(value)) and value > 0
        return False


class negative(DATAtype):
    """A negative finite number."""

    def __validate__(self, value: object) -> builtins.bool:
        if isinstance(value, builtins.bool):
            return False
        if isinstance(value, _decimal.Decimal):
            return value.is_finite() and value < 0
        if isinstance(value, (builtins.int, builtins.float)):
            return math.isfinite(builtins.float(value)) and value < 0
        return False


class uint(DATAtype):
    """A non-negative integer; booleans are rejected."""

    def __validate__(self, value: object) -> builtins.bool:
        return (
            isinstance(value, builtins.int)
            and not isinstance(value, builtins.bool)
            and value >= 0
        )


class email(DATAtype):
    """A simple validated email address."""

    def __validate__(self, value: object) -> builtins.bool:
        if not isinstance(value, builtins.str):
            return False
        if len(value) > 254 or builtins.any(
            character.isspace() for character in value
        ):
            return False
        if value.count("@") != 1:
            return False
        local, domain = value.rsplit("@", 1)
        return builtins.bool(
            local and domain and "." in domain and not domain.startswith(".")
        )


class url(DATAtype):
    """An absolute HTTP or HTTPS URL."""

    def __validate__(self, value: object) -> builtins.bool:
        if not isinstance(value, builtins.str):
            return False
        parsed = urllib.parse.urlparse(value)
        return parsed.scheme in {"http", "https"} and builtins.bool(parsed.netloc)


class uuid(DATAtype):
    """A UUID string or uuid.UUID value."""

    def __validate__(self, value: object) -> builtins.bool:
        if isinstance(value, _uuid.UUID):
            return True
        if not isinstance(value, builtins.str):
            return False
        try:
            _uuid.UUID(value)
            return True
        except (ValueError, AttributeError, TypeError):
            return False


class slug(DATAtype):
    """A lowercase URL slug containing letters, digits, and hyphens."""

    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.str) and re.fullmatch(
            r"[a-z0-9]+(?:-[a-z0-9]+)*", value
        ) is not None


class alpha(DATAtype):
    """A string containing only alphabetic characters."""

    def __validate__(self, value: object) -> builtins.bool:
        return (
            isinstance(value, builtins.str)
            and builtins.bool(value)
            and value.isalpha()
        )


class alnum(DATAtype):
    """A non-empty string containing only alphanumeric characters."""

    def __validate__(self, value: object) -> builtins.bool:
        return (
            isinstance(value, builtins.str)
            and builtins.bool(value)
            and value.isalnum()
        )


class digit(DATAtype):
    """A non-empty string containing only digit characters."""

    def __validate__(self, value: object) -> builtins.bool:
        return (
            isinstance(value, builtins.str)
            and builtins.bool(value)
            and value.isdigit()
        )


class lower(DATAtype):
    """A string with lowercase alphabetic content."""

    def __validate__(self, value: object) -> builtins.bool:
        return (
            isinstance(value, builtins.str)
            and builtins.bool(value)
            and builtins.any(character.islower() for character in value)
            and value == value.lower()
        )


class upper(DATAtype):
    """A string with uppercase alphabetic content."""

    def __validate__(self, value: object) -> builtins.bool:
        return (
            isinstance(value, builtins.str)
            and builtins.bool(value)
            and builtins.any(character.isupper() for character in value)
            and value == value.upper()
        )


class liststr(DATAtype):
    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.list) and all(
            isinstance(item, builtins.str) for item in value
        )


class listint(DATAtype):
    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.list) and all(
            isinstance(item, builtins.int) and not isinstance(item, builtins.bool)
            for item in value
        )


class listfloat(DATAtype):
    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.list) and all(
            isinstance(item, builtins.float) and math.isfinite(item)
            for item in value
        )


class listbool(DATAtype):
    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.list) and all(
            isinstance(item, builtins.bool) for item in value
        )


class listany(DATAtype):
    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.list) and all(_is_json_value(item) for item in value)


class dictstr(DATAtype):
    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.dict) and all(
            isinstance(key, builtins.str) and isinstance(item, builtins.str)
            for key, item in value.items()
        )


class dictint(DATAtype):
    def __validate__(self, value: object) -> builtins.bool:
        return isinstance(value, builtins.dict) and all(
            isinstance(key, builtins.str)
            and isinstance(item, builtins.int)
            and not isinstance(item, builtins.bool)
            for key, item in value.items()
        )


class optstr(DATAtype):
    """A string or null."""
    opt = True

    def __validate__(self, value: object) -> builtins.bool:
        return value is None or isinstance(value, builtins.str)


class optint(DATAtype):
    """An integer or null."""
    opt = True

    def __validate__(self, value: object) -> builtins.bool:
        return value is None or (
            isinstance(value, builtins.int) and not isinstance(value, builtins.bool)
        )


class optfloat(DATAtype):
    """A finite float or null."""
    opt = True

    def __validate__(self, value: object) -> builtins.bool:
        return value is None or (
            isinstance(value, builtins.float) and math.isfinite(value)
        )


class optbool(DATAtype):
    """A boolean or null."""
    opt = True

    def __validate__(self, value: object) -> builtins.bool:
        return value is None or isinstance(value, builtins.bool)


class optany(DATAtype):
    """Any JSON-compatible value, including null."""
    opt = True

    def __validate__(self, value: object) -> builtins.bool:
        return _is_json_value(value)


DATAtype._builtin_types.update(
    {
        string, integer, float, bool, any, list, tuple, null, dict, bytes,
        number, decimal, positive, negative, uint, email, url, uuid, slug,
        alpha, alnum, digit, lower, upper, liststr, listint, listfloat,
        listbool, listany, dictstr, dictint, optstr, optint, optfloat,
        optbool, optany,
    }
)

_BUILTIN_ALIASES: dict[str, type[DATAtype]] = {
    "str": string,
    "int": integer,
    "float": float,
    "bool": bool,
    "any": any,
    "null": null,
    "dict": dict,
    "list": list,
    "tuple": tuple,
    "bytes": bytes,
    "number": number,
    "decimal": decimal,
    "positive": positive,
    "negative": negative,
    "uint": uint,
    "email": email,
    "url": url,
    "uuid": uuid,
    "slug": slug,
    "alpha": alpha,
    "alnum": alnum,
    "digit": digit,
    "lower": lower,
    "upper": upper,
    "liststr": liststr,
    "listint": listint,
    "listfloat": listfloat,
    "listbool": listbool,
    "listany": listany,
    "dictstr": dictstr,
    "dictint": dictint,
    "optstr": optstr,
    "optint": optint,
    "optfloat": optfloat,
    "optbool": optbool,
    "optany": optany,
}


def resolve_type(name: str) -> type[DATAtype] | None:
    """Resolve a built-in alias or registered custom type name."""
    registered = DATAtype._registry.get(name)
    if registered is not None and registered not in DATAtype._builtin_types:
        return registered
    return _BUILTIN_ALIASES.get(name) or registered


boolean = bool
float_type = float
any_type = any
dictionary = dict
null_type = null
opt_string = optstr
opt_integer = optint
opt_float = optfloat
opt_boolean = optbool
opt_any = optany

__all__ = [
    "DATAtype",
    "string",
    "integer",
    "float",
    "bool",
    "any",
    "null",
    "dict",
    "list",
    "tuple",
    "bytes",
    "number",
    "decimal",
    "positive",
    "negative",
    "uint",
    "email",
    "url",
    "uuid",
    "slug",
    "alpha",
    "alnum",
    "digit",
    "lower",
    "upper",
    "liststr",
    "listint",
    "listfloat",
    "listbool",
    "listany",
    "dictstr",
    "dictint",
    "optstr",
    "optint",
    "optfloat",
    "optbool",
    "optany",
    "boolean",
    "float_type",
    "any_type",
    "dictionary",
    "null_type",
    "opt_string",
    "opt_integer",
    "opt_float",
    "opt_boolean",
    "opt_any",
]