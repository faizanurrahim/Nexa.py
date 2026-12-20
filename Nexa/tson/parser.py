"""Tsonify template compilation and request-data validation."""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass
from typing import Any

from .errors import TemplateError, ValidationError
from .types import DATAtype, resolve_type

_FIELD_PATTERN = re.compile(
    r"\{<(?P<type>[A-Za-z_][A-Za-z0-9_]*(?::[A-Za-z_][A-Za-z0-9_]*)*)>"
    r"(?::%(?P<variable>[A-Za-z_][A-Za-z0-9_]*)%)?\}"
)


@dataclass(frozen=True)
class _Field:
    key: str
    variable: str | None
    data_type: DATAtype
    optional: bool


class TsonData:
    """Read-only attribute-accessible values extracted by Tsonify."""

    __slots__ = ("_values",)

    def __init__(self, values: dict[str, Any]) -> None:
        object.__setattr__(self, "_values", dict(values))

    def __getattr__(self, name: str) -> Any:
        try:
            return self._values[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __getitem__(self, name: str) -> Any:
        return self._values[name]

    def to_dict(self) -> dict[str, Any]:
        """Return a shallow dictionary copy of the extracted values."""
        return dict(self._values)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("TsonData values are read-only.")


class Tsonify:
    """Compile a dictionary template and validate JSON-compatible input."""

    def __init__(self, template: object) -> None:
        if not isinstance(template, dict):
            raise TemplateError("A Tsonify template must be a dictionary.")

        fields: list[_Field] = []
        variables: set[str] = set()
        for key, specification in template.items():
            if not isinstance(key, str):
                raise TemplateError("Tsonify template field names must be strings.")
            if not isinstance(specification, str):
                raise TemplateError(
                    f"Template field {key!r} must use '{{<TYPE>:%VARIABLE%}}' syntax."
                )
            match = _FIELD_PATTERN.fullmatch(specification)
            if match is None:
                raise TemplateError(
                    f"Invalid template for field {key!r}; expected "
                    "'{<TYPE>:%VARIABLE%}'."
                )

            type_expression = match.group("type")
            type_parts = type_expression.split(":")
            optional = False
            if len(type_parts) == 2:
                if type_parts[0] == "opt":
                    optional = True
                    type_name = type_parts[1]
                elif type_parts[1] == "opt":
                    optional = False
                    type_name = type_parts[0]
                else:
                    raise TemplateError(
                        f"Invalid Tsonify datatype modifier in field {key!r}; "
                        "'opt' must be the first or second datatype component."
                    )
            elif len(type_parts) == 1:
                type_name = type_parts[0]
            else:
                raise TemplateError(
                    f"Invalid Tsonify datatype expression {type_expression!r} "
                    f"for field {key!r}."
                )

            data_type = resolve_type(type_name)
            if data_type is None:
                raise TemplateError(f"Unknown Tsonify data type {type_name!r}.")
            variable = match.group("variable")
            if variable is not None:
                if keyword.iskeyword(variable) or variable.startswith("_"):
                    raise TemplateError(
                        f"Extracted variable {variable!r} must be a public Python identifier."
                    )
                if variable in variables:
                    raise TemplateError(
                        f"Extracted variable {variable!r} is declared more than once."
                    )
                variables.add(variable)

            try:
                type_instance = data_type()
            except TemplateError:
                raise
            except Exception as exc:
                raise TemplateError(
                    f"Could not initialize Tsonify data type {type_name!r}: {exc}"
                ) from exc
            if len(type_parts) == 1:
                optional = bool(getattr(data_type, "opt", False))
            fields.append(_Field(key, variable, type_instance, optional))

        self._fields = tuple(fields)

    def validate(self, payload: object) -> TsonData:
        """Validate *payload* and return the extracted values."""
        if not isinstance(payload, dict):
            raise ValidationError("The JSON request body must be an object.")

        extracted: dict[str, Any] = {}
        for field in self._fields:
            if field.key not in payload:
                if field.optional:
                    continue
                raise ValidationError(f"Missing required field {field.key!r}.")
            value = payload[field.key]
            try:
                valid = field.data_type.validate(value)
            except ValidationError:
                raise
            except Exception as exc:
                raise ValidationError(
                    f"Validation for field {field.key!r} failed: {exc}"
                ) from exc
            if not valid:
                raise ValidationError(
                    f"Field {field.key!r} must be of type "
                    f"{type(field.data_type).__name__}."
                )
            if field.variable is not None:
                extracted[field.variable] = value
        return TsonData(extracted)


def parse(template: object, payload: object) -> TsonData:
    """Compile *template*, validate *payload*, and return extracted values."""
    return Tsonify(template).validate(payload)


__all__ = ["Tsonify", "TsonData", "parse"]
