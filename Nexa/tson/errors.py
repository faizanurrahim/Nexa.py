"""Errors raised while compiling or validating a Tsonify template."""


class TsonifyError(Exception):
    """Base class for Tsonify errors."""


class TemplateError(TsonifyError):
    """The supplied Tsonify template or data type definition is invalid."""


class ValidationError(TsonifyError):
    """The request data does not satisfy its Tsonify template."""
