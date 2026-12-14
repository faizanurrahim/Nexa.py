"""Abstract syntax tree nodes for NXLang."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Node:
    line: int = 1
    column: int = 1


@dataclass
class Program(Node):
    body: list["Statement"] = field(default_factory=list)


@dataclass
class Statement(Node):
    pass


@dataclass
class IncludeStatement(Statement):
    """``include <name> as alias`` or ``include <<name>> as alias``."""

    module: str = ""
    alias: str = ""
    internal: bool = False


@dataclass
class UnlessHandler(Node):
    """``unless ERR as e { ... }`` attached to the preceding ``do`` block."""

    error_type: str = "ERR"
    alias: str = "e"
    body: list[Statement] = field(default_factory=list)


@dataclass
class DoBlock(Statement):
    body: list[Statement] = field(default_factory=list)
    handlers: list[UnlessHandler] = field(default_factory=list)


@dataclass
class ThrowStatement(Statement):
    """``throw(ERR("message"))``."""

    expression: Optional["Expression"] = None


@dataclass
class ReturnStatement(Statement):
    """``return`` or ``return expression``."""

    expression: Optional["Expression"] = None


@dataclass
class IfStatement(Statement):
    condition: Optional["Expression"] = None
    body: list[Statement] = field(default_factory=list)
    else_body: list[Statement] = field(default_factory=list)


@dataclass
class FunctionDecl(Statement):
    """A function declaration.

    ``kind`` is one of ``fn`` (ordinary), ``alpha`` (decorator),
    ``beta`` (decorated function), ``gamma`` (external method) or
    ``method`` (method declared inside a class body).
    """

    kind: str = "fn"
    name: str = ""
    params: list[str] = field(default_factory=list)
    body: list[Statement] = field(default_factory=list)
    decorators: list["Expression"] = field(default_factory=list)
    attach_to: Optional[str] = None


@dataclass
class ClassDecl(Statement):
    name: str = ""
    params: list[str] = field(default_factory=list)
    init_body: list[Statement] = field(default_factory=list)
    body: list[Statement] = field(default_factory=list)


@dataclass
class AssignStatement(Statement):
    target: Optional["Expression"] = None
    value: Optional["Expression"] = None


@dataclass
class PassStatement(Statement):
    pass


class Expression(Node):
    pass


@dataclass
class Literal(Expression):
    value: Any = None


@dataclass
class Identifier(Expression):
    name: str = ""


@dataclass
class Attribute(Expression):
    """``target.name`` (without a call)."""

    target: Optional[Expression] = None
    name: str = ""


@dataclass
class Subscript(Expression):
    """``target[index]``."""

    target: Optional[Expression] = None
    index: Optional[Expression] = None


@dataclass
class Call(Expression):
    """A call of any expression, e.g. ``f(x)`` or ``obj.method(x, key=v)``."""

    callee: Optional[Expression] = None
    arguments: list[Expression] = field(default_factory=list)
    keywords: list[tuple[str, Expression]] = field(default_factory=list)


@dataclass
class BinaryOp(Expression):
    operator: str = ""
    left: Optional[Expression] = None
    right: Optional[Expression] = None


@dataclass
class Comparison(Expression):
    """A chained comparison such as ``a < b <= c``."""

    first: Optional[Expression] = None
    pairs: list[tuple[str, Expression]] = field(default_factory=list)


@dataclass
class UnaryOp(Expression):
    operator: str = ""
    operand: Optional[Expression] = None


@dataclass
class ListLiteral(Expression):
    items: list[Expression] = field(default_factory=list)


@dataclass
class ExpressionStatement(Statement):
    expression: Optional[Expression] = None
