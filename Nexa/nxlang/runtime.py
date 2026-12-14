"""Tree-walking NXLang runtime for NXLang Base."""

from __future__ import annotations

import sys
from typing import Any, Callable, Iterable, Optional, TextIO

from .ast import (
    AssignStatement,
    Attribute,
    BinaryOp,
    Call,
    ClassDecl,
    Comparison,
    DoBlock,
    Expression,
    ExpressionStatement,
    FunctionDecl,
    Identifier,
    IfStatement,
    IncludeStatement,
    ListLiteral,
    Literal,
    Node,
    PassStatement,
    Program,
    ReturnStatement,
    Statement,
    Subscript,
    ThrowStatement,
    UnaryOp,
)
from .context import current_filename, current_runtime, current_scope
from .errors import ERR, ERROR_TYPES, NameERR, RuntimeERR, TypeERR, resolve_error_type
from .modules import Module, ModuleRegistry, set_current_args

_MISSING = object()


class _ReturnSignal(Exception):
    """Internal control-flow signal raised by ``return``."""

    def __init__(self, value: Any = None) -> None:
        super().__init__()
        self.value = value


class Scope:
    """A lexical scope backed by a parent scope."""

    def __init__(
        self,
        parent: Optional["Scope"] = None,
        initial: Optional[dict[str, Any]] = None,
    ) -> None:
        self.parent = parent
        self.values: dict[str, Any] = dict(initial or {})

    def define(self, name: str, value: Any) -> None:
        self.values[name] = value

    def assign(self, name: str, value: Any) -> None:
        """Assign in the current scope (function bodies stay local)."""
        self.values[name] = value

    def get(self, name: str) -> Any:
        scope: Optional[Scope] = self
        while scope is not None:
            if name in scope.values:
                return scope.values[name]
            scope = scope.parent
        raise KeyError(name)

    def __contains__(self, name: str) -> bool:
        try:
            self.get(name)
        except KeyError:
            return False
        return True


class NXFunction:
    """A user-defined NXLang function."""

    def __init__(
        self,
        runtime: "Runtime",
        name: str,
        params: list[str],
        body: list[Statement],
        closure: Scope,
        filename: str,
        kind: str = "fn",
    ) -> None:
        self.runtime = runtime
        self.name = name
        self.params = list(params)
        self.body = body
        self.closure = closure
        self.filename = filename
        self.kind = kind
        self.static = False
        self.tools: set[str] = set()

    def invoke(
        self,
        arguments: list[Any],
        *,
        keywords: Optional[dict[str, Any]] = None,
        filename: str,
        line: Optional[int] = None,
        column: Optional[int] = None,
    ) -> Any:
        keywords = keywords or {}
        if len(arguments) > len(self.params):
            raise TypeERR(
                f"{self.name}() takes {len(self.params)} argument(s) "
                f"but {len(arguments)} were given",
                filename=filename,
                line=line,
                column=column,
            )
        values = dict(zip(self.params, arguments))
        for name, value in keywords.items():
            if name not in self.params:
                raise TypeERR(
                    f"{self.name}() got an unexpected keyword argument {name!r}",
                    filename=filename,
                    line=line,
                    column=column,
                )
            if name in values:
                raise TypeERR(
                    f"{self.name}() got multiple values for argument {name!r}",
                    filename=filename,
                    line=line,
                    column=column,
                )
            values[name] = value
        missing = [name for name in self.params if name not in values]
        if missing:
            raise TypeERR(
                f"{self.name}() missing argument(s): {', '.join(missing)}",
                filename=filename,
                line=line,
                column=column,
            )
        scope = Scope(self.closure)
        for name in self.params:
            scope.define(name, values[name])
        try:
            self.runtime._exec_block(self.body, scope, self.filename)
        except _ReturnSignal as signal:
            return signal.value
        return None

    def __repr__(self) -> str:
        return f"<{self.kind} {self.name}>"


class BoundMethod:
    """A method bound to an instance (or to a class for ``classmethod``)."""

    def __init__(self, receiver: Any, function: NXFunction) -> None:
        self.receiver = receiver
        self.function = function

    def invoke(
        self,
        arguments: list[Any],
        *,
        keywords: Optional[dict[str, Any]] = None,
        filename: str,
        line: Optional[int] = None,
        column: Optional[int] = None,
    ) -> Any:
        return self.function.invoke(
            [self.receiver, *arguments],
            keywords=keywords,
            filename=filename,
            line=line,
            column=column,
        )


class NXClass:
    """A class declared with the two-block syntax."""

    def __init__(
        self,
        runtime: "Runtime",
        name: str,
        params: list[str],
        init_body: list[Statement],
        closure: Scope,
        filename: str,
    ) -> None:
        self.runtime = runtime
        self.name = name
        self.params = list(params)
        self.init_body = init_body
        self.closure = closure
        self.filename = filename
        self.members: dict[str, Any] = {}

    def instantiate(
        self,
        arguments: list[Any],
        *,
        keywords: Optional[dict[str, Any]] = None,
        filename: str,
        line: Optional[int] = None,
        column: Optional[int] = None,
    ) -> "NXInstance":
        params = self.params[1:] if self.params else []
        keywords = keywords or {}
        expected = len(params)
        if len(arguments) > expected:
            raise TypeERR(
                f"{self.name}() takes {expected} constructor argument(s) "
                f"but {len(arguments)} were given",
                filename=filename,
                line=line,
                column=column,
            )
        values = dict(zip(params, arguments))
        for name, value in keywords.items():
            if name not in params:
                raise TypeERR(
                    f"{self.name}() got an unexpected keyword argument {name!r}",
                    filename=filename,
                    line=line,
                    column=column,
                )
            if name in values:
                raise TypeERR(
                    f"{self.name}() got multiple values for argument {name!r}",
                    filename=filename,
                    line=line,
                    column=column,
                )
            values[name] = value
        missing = [name for name in params if name not in values]
        if missing:
            raise TypeERR(
                f"{self.name}() missing argument(s): {', '.join(missing)}",
                filename=filename,
                line=line,
                column=column,
            )
        instance = NXInstance(self)
        scope = Scope(self.closure)
        if self.params:
            scope.define(self.params[0], instance)
            for name in params:
                scope.define(name, values[name])
        self.runtime._exec_block(self.init_body, scope, self.filename)
        return instance

    def __repr__(self) -> str:
        return f"<class {self.name}>"


class NXInstance:
    """An instance of :class:`NXClass`."""

    def __init__(self, cls: NXClass) -> None:
        self.cls = cls
        self.attributes: dict[str, Any] = {}

    def get_attribute(self, name: str) -> Any:
        return self.cls.runtime._instance_attribute(
            self, name, self.cls.filename, Node()
        )

    def __int__(self) -> int:
        if "value" in self.attributes:
            return int(self.attributes["value"])
        raise TypeError(f"{self!r} has no numeric 'value' attribute")

    def __repr__(self) -> str:
        return f"<{self.cls.name} instance>"


class ClassTool:
    """A class-method tool exported by ``classtools``.

    Tools are generic: the parser only sees an ordinary decorator
    expression, and the runtime dispatches on the tool name.  New tools can
    be registered at runtime without parser changes.
    """

    def __init__(self, runtime: "Runtime", name: str) -> None:
        self.runtime = runtime
        self.name = name

    def apply(
        self,
        function: Any,
        extra: Iterable[Any],
        *,
        filename: str,
        line: Optional[int] = None,
        column: Optional[int] = None,
    ) -> Any:
        implementation = self.runtime.class_tools.get(self.name)
        if implementation is None:
            raise NameERR(
                f"Unknown class tool {self.name!r} "
                f"(known tools: {', '.join(sorted(self.runtime.class_tools))})",
                filename=filename,
                line=line,
                column=column,
            )
        return implementation(
            function,
            list(extra),
            filename=filename,
            line=line,
            column=column,
        )

    def __repr__(self) -> str:
        return f"<class tool {self.name}>"


# Arity of the method that carries each tool: (minimum, maximum).  ``None``
# means "not validated here" because the tool has special rules.
_TOOL_ARITY: dict[str, Optional[tuple[int, Optional[int]]]] = {
    "staticmethod": None,
    "classmethod": (1, None),
    "property": None,
    "add": (2, 2),
    "sub": (2, 2),
    "mul": (2, 2),
    "div": (2, 2),
    "mod": (2, 2),
    "pow": (2, 2),
    "matmul": (2, 2),
    "eq": (2, 2),
    "ne": (2, 2),
    "lt": (2, 2),
    "le": (2, 2),
    "gt": (2, 2),
    "ge": (2, 2),
    "neg": (1, 1),
    "pos": (1, 1),
    "invert": (1, 1),
    "int": (1, 1),
    "str": (1, 1),
    "bool": (1, 1),
    "getitem": (2, 2),
    "setitem": (3, 3),
    "contains": (2, 2),
    "len": (1, 1),
    "call": (1, None),
    "iter": (1, 1),
    "next": (1, 1),
    "repr": (1, 1),
    "hash": (1, 1),
}

_BINARY_TOOLS = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "/": "div",
    "%": "mod",
    "**": "pow",
    "@": "matmul",
}

_COMPARISON_TOOLS = {
    "==": "eq",
    "!=": "ne",
    "<": "lt",
    "<=": "le",
    ">": "gt",
    ">=": "ge",
}

_UNARY_TOOLS = {"-": "neg", "+": "pos", "~": "invert"}


class Runtime:
    """Execute NXLang statements against a module registry."""

    def __init__(
        self,
        modules: Optional[ModuleRegistry] = None,
        stream: Optional[TextIO] = None,
    ) -> None:
        self.modules = modules if modules is not None else ModuleRegistry.with_defaults()
        self.stream: TextIO = stream if stream is not None else sys.stdout
        self.args: list[str] = []
        self.environments: dict[str, Any] = {}
        self.class_tools: dict[str, Callable[..., Any]] = {
            name: self._make_tool_registration(name) for name in _TOOL_ARITY
        }
        self.globals: dict[str, Any] = {
            "None": None,
            "True": True,
            "False": False,
            "print": self._builtin_print,
            "args": [],
            "int": self._builtin_int,
            "str": self._builtin_str,
            "bool": self._builtin_bool,
            "len": self._builtin_len,
            "repr": self._builtin_repr,
            "hash": self._builtin_hash,
            "iter": self._builtin_iter,
            "next": self._builtin_next,
            "classtool": self._builtin_classtool,
            "exec": self._builtin_exec,
        }
        self.globals.update(ERROR_TYPES)

    # -- entry points ---------------------------------------------------------
    def execute(
        self,
        program: Program,
        *,
        filename: str = "<nx>",
        args: Iterable[str] = (),
    ) -> None:
        self.execute_program(program, filename=filename, args=args)

    def execute_program(
        self,
        program: Program,
        *,
        filename: str = "<nx>",
        args: Iterable[str] = (),
        scope: Optional[Scope] = None,
    ) -> Any:
        """Execute *program*, returning the value of a top-level ``return``.

        A caller may pass an existing *scope*; new programs executed by
        ``basic.run`` use a child of the calling scope so variables defined
        by the caller remain visible.  ``args`` populate the ``args`` name in
        the execution scope.
        """
        target = scope if scope is not None else Scope(initial=self.globals)
        argument_list = [str(value) for value in args]
        target.define("args", argument_list)
        self.args = argument_list
        set_current_args(argument_list)

        runtime_token = current_runtime.set(self)
        filename_token = current_filename.set(filename)
        try:
            self._exec_block(program.body, target, filename)
        except _ReturnSignal as signal:
            return signal.value
        finally:
            current_filename.reset(filename_token)
            current_runtime.reset(runtime_token)
        return None

    def execute_module(self, program: Program, *, filename: str) -> dict[str, Any]:
        """Execute a module and return its top-level names as exports."""
        scope = Scope(initial=self.globals)
        runtime_token = current_runtime.set(self)
        filename_token = current_filename.set(filename)
        try:
            self._exec_block(program.body, scope, filename)
        finally:
            current_filename.reset(filename_token)
            current_runtime.reset(runtime_token)
        return {
            name: value
            for name, value in scope.values.items()
            if name not in self.globals or value is not self.globals[name]
        }

    # -- builtins -------------------------------------------------------------
    def _display(self, value: Any) -> str:
        """Format a value for ``print``, honouring a ``str`` class tool."""
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "str", [], filename="<builtin>")
            if result is not _MISSING:
                return str(result)
        return str(value)

    def _builtin_print(self, *values: Any, sep: str = " ", end: str = "\n") -> None:
        self.stream.write(sep.join(self._display(value) for value in values) + end)

    def _builtin_int(self, value: Any = 0, base: int = 10) -> int:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "int", [], filename="<builtin>")
            if result is not _MISSING:
                return int(result)
        try:
            if isinstance(value, str):
                return int(value, base)
            return int(value)
        except (TypeError, ValueError) as exc:
            raise TypeERR(f"int() cannot convert {value!r} to an integer: {exc}") from None

    def _builtin_str(self, value: Any = "") -> str:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "str", [], filename="<builtin>")
            if result is not _MISSING:
                return str(result)
        return str(value)

    def _builtin_bool(self, value: Any = False) -> bool:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "bool", [], filename="<builtin>")
            if result is not _MISSING:
                return bool(result)
        return bool(value)

    def _builtin_len(self, value: Any) -> int:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "len", [], filename="<builtin>")
            if result is not _MISSING:
                return int(result)
        try:
            return len(value)
        except TypeError as exc:
            raise TypeERR(f"len() failed: {exc}") from None

    def _builtin_repr(self, value: Any) -> str:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "repr", [], filename="<builtin>")
            if result is not _MISSING:
                return str(result)
        return repr(value)

    def _builtin_hash(self, value: Any) -> int:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "hash", [], filename="<builtin>")
            if result is not _MISSING:
                return int(result)
        try:
            return hash(value)
        except TypeError as exc:
            raise TypeERR(f"hash() failed: {exc}") from None

    def _builtin_iter(self, value: Any) -> Any:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "iter", [], filename="<builtin>")
            if result is not _MISSING:
                return result
        try:
            return iter(value)
        except TypeError as exc:
            raise TypeERR(f"iter() failed: {exc}") from None

    def _builtin_next(self, value: Any, default: Any = _MISSING) -> Any:
        if isinstance(value, NXInstance):
            arguments = [] if default is _MISSING else [default]
            result = self._call_tool(value, "next", arguments, filename="<builtin>")
            if result is not _MISSING:
                return result
        try:
            if default is _MISSING:
                return next(value)
            return next(value, default)
        except TypeError as exc:
            raise TypeERR(f"next() failed: {exc}") from None

    def _builtin_classtool(self, name: str) -> ClassTool:
        if not isinstance(name, str):
            raise TypeERR("classtool() requires a tool name string")
        return ClassTool(self, name)

    def _builtin_exec(
        self,
        source: Any,
        filename: str = "<nx-exec>",
        env: Any = "nx",
    ) -> Any:
        """Execute NX or Python source in an explicitly selected environment."""
        if not isinstance(source, str):
            raise TypeERR("exec() requires source code as a string")
        if not isinstance(filename, str):
            raise TypeERR("exec() filename must be a string")

        env_name = self.resolve_environment_name(env)
        if env_name != "nx":
            if env_name not in ("py", "python"):
                raise TypeERR(
                    f"Unknown environment {env_name!r} (mounted: "
                    f"{', '.join(sorted(self.environments)) or 'none'})"
                )
            from .pyenv import run_python

            result = run_python(source, args=self.args, filename=filename)
            if result.stdout:
                self.stream.write(result.stdout)
            if result.returncode != 0:
                message = result.stderr.strip() or "Python execution failed"
                from .errors import EnvironmentERR

                raise EnvironmentERR(message, filename=filename)
            return result

        from .compiler import compile_source

        compiled = compile_source(source, filename)
        caller = current_scope.get()
        scope = Scope(caller) if caller is not None else None
        return self.execute_program(compiled.program, filename=filename, scope=scope)

    def resolve_environment_name(self, env: Any) -> str:
        """Resolve an environment name or mounted environment object."""
        if env is None:
            return "nx"
        if isinstance(env, str):
            return env
        name = getattr(env, "name", None)
        if isinstance(name, str) and name:
            return name
        raise TypeERR(
            "Environment must be a name string or a mounted environment object"
        )

    # -- class tools ----------------------------------------------------------
    def register_class_tool(self, name: str, implementation: Callable[..., Any]) -> None:
        """Register a class tool implementation (no parser changes needed)."""
        self.class_tools[name] = implementation

    def _make_tool_registration(self, tool: str) -> Callable[..., Any]:
        """Return the decorator implementation that validates and marks a tool."""

        def register(
            function: Any,
            extra: list[Any],
            *,
            filename: str,
            line: Optional[int] = None,
            column: Optional[int] = None,
        ) -> Any:
            if extra:
                raise TypeERR(
                    f"{tool} does not accept arguments",
                    filename=filename,
                    line=line,
                    column=column,
                )
            if not isinstance(function, NXFunction):
                raise TypeERR(
                    f"{tool} can only be applied to an NXLang function",
                    filename=filename,
                    line=line,
                    column=column,
                )

            count = len(function.params)
            expected: Optional[tuple[str, int, Optional[int]]] = None
            if tool == "property":
                if function.name.endswith("_setter"):
                    expected = ("property setter", 2, 2)
                else:
                    expected = ("property getter", 1, 1)
            else:
                arity = _TOOL_ARITY.get(tool)
                if arity is not None:
                    expected = (tool, arity[0], arity[1])
            if expected is not None:
                label, minimum, maximum = expected
                if count < minimum or (maximum is not None and count > maximum):
                    if maximum is None:
                        wanted = f"at least {minimum}"
                    elif minimum == maximum:
                        wanted = str(minimum)
                    else:
                        wanted = f"{minimum} to {maximum}"
                    raise TypeERR(
                        f"{label} {function.name}() must take {wanted} "
                        f"parameter(s) (got {count})",
                        filename=filename,
                        line=line,
                        column=column,
                    )

            if tool == "staticmethod":
                function.static = True
            function.tools.add(tool)
            return function

        return register

    def _tool_member(self, instance: "NXInstance", tool: str) -> Optional[NXFunction]:
        """Find the method on *instance* that implements *tool*."""
        for value in instance.cls.members.values():
            if isinstance(value, NXFunction) and tool in value.tools:
                return value
        return None

    def _call_tool(
        self,
        instance: "NXInstance",
        tool: str,
        arguments: list[Any],
        *,
        keywords: Optional[dict[str, Any]] = None,
        filename: str,
        line: Optional[int] = None,
        column: Optional[int] = None,
    ) -> Any:
        """Invoke *tool* on *instance*, or return ``_MISSING`` if absent."""
        function = self._tool_member(instance, tool)
        if function is None:
            return _MISSING
        return BoundMethod(instance, function).invoke(
            arguments,
            keywords=keywords,
            filename=filename,
            line=line,
            column=column,
        )

    # -- statements -----------------------------------------------------------
    def _exec_block(self, body: list[Statement], scope: Scope, filename: str) -> None:
        for statement in body:
            self._exec_statement(statement, scope, filename)

    def _exec_statement(
        self, statement: Statement, scope: Scope, filename: str
    ) -> None:
        if isinstance(statement, IncludeStatement):
            scope.define(
                statement.alias,
                self.modules.resolve(
                    statement.module,
                    internal=statement.internal,
                    filename=filename,
                    line=statement.line,
                    column=statement.column,
                    runtime=self,
                ),
            )
            return

        if isinstance(statement, DoBlock):
            self._exec_do(statement, scope, filename)
            return

        if isinstance(statement, ThrowStatement):
            value = (
                self._eval(statement.expression, scope, filename)
                if statement.expression is not None
                else None
            )
            if not isinstance(value, ERR):
                raise TypeERR(
                    'throw() requires an NXLang error object, e.g. throw(ERR("message"))',
                    filename=filename,
                    line=statement.line,
                    column=statement.column,
                )
            raise value.with_location(filename, statement.line, statement.column)

        if isinstance(statement, ExpressionStatement):
            if statement.expression is not None:
                self._eval(statement.expression, scope, filename)
            return

        if isinstance(statement, AssignStatement):
            value = self._eval(statement.value, scope, filename)
            self._assign(statement.target, value, scope, filename)
            return

        if isinstance(statement, ReturnStatement):
            value = (
                self._eval(statement.expression, scope, filename)
                if statement.expression is not None
                else None
            )
            raise _ReturnSignal(value)

        if isinstance(statement, IfStatement):
            condition = self._eval(statement.condition, scope, filename)
            branch = statement.body if condition else statement.else_body
            self._exec_block(branch, scope, filename)
            return

        if isinstance(statement, PassStatement):
            return

        if isinstance(statement, FunctionDecl):
            self._declare_function(statement, scope, filename)
            return

        if isinstance(statement, ClassDecl):
            scope.define(statement.name, self._declare_class(statement, scope, filename))
            return

        raise RuntimeERR(
            f"Unsupported statement: {type(statement).__name__}",
            filename=filename,
            line=statement.line,
            column=statement.column,
        )

    def _exec_do(self, statement: DoBlock, scope: Scope, filename: str) -> None:
        """Run a ``do`` block, dispatching raised errors to ``unless`` handlers.

        Handlers are matched in source order by error type, including
        inheritance: ``unless ERR`` catches ``SyntaxERR`` because
        ``SyntaxERR`` is an ``ERR``.  The first matching handler wins.  An
        error with no matching handler propagates to the caller.
        """
        try:
            self._exec_block(statement.body, scope, filename)
        except ERR as exc:
            for handler in statement.handlers:
                try:
                    error_type = resolve_error_type(handler.error_type)
                except NameERR as err:
                    raise err.with_location(
                        filename, handler.line, handler.column
                    ) from None
                if isinstance(exc, error_type):
                    handler_scope = Scope(scope)
                    handler_scope.define(handler.alias, exc)
                    self._exec_block(handler.body, handler_scope, filename)
                    return
            raise

    # -- declarations ---------------------------------------------------------
    def _make_function(
        self,
        declaration: FunctionDecl,
        scope: Scope,
        filename: str,
        *,
        kind: Optional[str] = None,
    ) -> NXFunction:
        function = NXFunction(
            self,
            declaration.name,
            declaration.params,
            declaration.body,
            scope,
            filename,
            kind=kind or declaration.kind,
        )
        if declaration.decorators:
            function = self._apply_decorators(
                function,
                declaration.decorators,
                scope,
                filename,
                declaration,
            )
        return function

    def _declare_function(
        self, declaration: FunctionDecl, scope: Scope, filename: str
    ) -> None:
        if declaration.kind == "gamma":
            try:
                target = scope.get(declaration.attach_to or "")
            except KeyError:
                raise NameERR(
                    f"Undefined class {declaration.attach_to!r} for gamma function "
                    f"{declaration.name!r}",
                    filename=filename,
                    line=declaration.line,
                    column=declaration.column,
                ) from None
            if not isinstance(target, NXClass):
                raise TypeERR(
                    f"{declaration.attach_to!r} is not a class",
                    filename=filename,
                    line=declaration.line,
                    column=declaration.column,
                )
            function = self._make_function(declaration, scope, filename)
            target.members[declaration.name] = function
            return

        function = self._make_function(declaration, scope, filename)
        scope.define(declaration.name, function)

    def _declare_class(
        self, declaration: ClassDecl, scope: Scope, filename: str
    ) -> NXClass:
        cls = NXClass(
            self,
            declaration.name,
            declaration.params,
            declaration.init_body,
            scope,
            filename,
        )
        class_scope = Scope(scope)
        for statement in declaration.body:
            if isinstance(statement, FunctionDecl):
                function = self._make_function(
                    statement, class_scope, filename, kind="method"
                )
                cls.members[statement.name] = function
            elif isinstance(statement, PassStatement):
                continue
            elif isinstance(statement, AssignStatement) and isinstance(
                statement.target, Identifier
            ):
                cls.members[statement.target.name] = self._eval(
                    statement.value, class_scope, filename
                )
            else:
                raise RuntimeERR(
                    "Only assignments and fn declarations are allowed in a class body",
                    filename=filename,
                    line=statement.line,
                    column=statement.column,
                )
        return cls

    def _apply_decorators(
        self,
        function: Any,
        decorators: list[Expression],
        scope: Scope,
        filename: str,
        declaration: FunctionDecl,
    ) -> Any:
        """Apply decorators bottom-up (the last listed decorator runs first)."""
        result = function
        for decorator in reversed(decorators):
            result = self._apply_decorator(result, decorator, scope, filename, declaration)
        return result

    def _apply_decorator(
        self,
        function: Any,
        decorator: Expression,
        scope: Scope,
        filename: str,
        declaration: FunctionDecl,
    ) -> Any:
        extra: list[Any] = []
        extra_keywords: dict[str, Any] = {}
        if isinstance(decorator, Call):
            target = self._eval(decorator.callee, scope, filename)
            extra = [self._eval(arg, scope, filename) for arg in decorator.arguments]
            extra_keywords = {
                name: self._eval(value, scope, filename)
                for name, value in decorator.keywords
            }
        else:
            target = self._eval(decorator, scope, filename)

        if isinstance(target, ClassTool):
            return target.apply(
                function,
                extra,
                filename=filename,
                line=declaration.line,
                column=declaration.column,
            )

        if isinstance(target, NXFunction):
            return target.invoke(
                [function, *extra],
                keywords=extra_keywords,
                filename=filename,
                line=declaration.line,
                column=declaration.column,
            )

        if callable(target):
            try:
                return target(function, *extra, **extra_keywords)
            except ERR:
                raise
            except TypeError as exc:
                raise TypeERR(
                    f"Invalid decorator: {exc}",
                    filename=filename,
                    line=declaration.line,
                    column=declaration.column,
                ) from None

        raise TypeERR(
            "Decorator is not callable",
            filename=filename,
            line=declaration.line,
            column=declaration.column,
        )

    # -- assignment and attributes -------------------------------------------
    def _assign(
        self, target: Optional[Expression], value: Any, scope: Scope, filename: str
    ) -> None:
        if isinstance(target, Identifier):
            scope.assign(target.name, value)
            return
        if isinstance(target, Attribute):
            owner = self._eval(target.target, scope, filename)
            self._set_attribute(owner, target.name, value, filename, target)
            return
        if isinstance(target, Subscript):
            owner = self._eval(target.target, scope, filename)
            index = self._eval(target.index, scope, filename)
            self._setitem(owner, index, value, filename, target)
            return
        raise TypeERR(
            "Assignment target must be a name or an attribute",
            filename=filename,
            line=target.line if target is not None else None,
            column=target.column if target is not None else None,
        )

    def _instance_attribute(
        self, instance: "NXInstance", name: str, filename: str, node: Node
    ) -> Any:
        member = instance.cls.members.get(name)
        if (
            isinstance(member, NXFunction)
            and "property" in member.tools
        ):
            if name.endswith("_setter"):
                raise KeyError(name)
            return BoundMethod(instance, member).invoke(
                [], filename=filename, line=node.line, column=node.column
            )
        if name in instance.attributes:
            return instance.attributes[name]
        if member is None:
            raise KeyError(name)
        if not isinstance(member, NXFunction):
            return member
        if "classmethod" in member.tools:
            return BoundMethod(instance.cls, member)
        if member.static:
            return member
        return BoundMethod(instance, member)

    def _class_attribute(self, cls: "NXClass", member: Any) -> Any:
        if isinstance(member, NXFunction) and "classmethod" in member.tools:
            return BoundMethod(cls, member)
        return member

    def _set_instance_attribute(
        self,
        instance: "NXInstance",
        name: str,
        value: Any,
        filename: str,
        node: Node,
    ) -> None:
        setter = instance.cls.members.get(f"{name}_setter")
        if isinstance(setter, NXFunction) and "property" in setter.tools:
            BoundMethod(instance, setter).invoke(
                [value], filename=filename, line=node.line, column=node.column
            )
            return
        member = instance.cls.members.get(name)
        if isinstance(member, NXFunction) and "property" in member.tools:
            raise TypeERR(
                f"Property {name!r} on {instance.cls.name!r} has no setter",
                filename=filename,
                line=node.line,
                column=node.column,
            )
        instance.attributes[name] = value

    def _getitem(
        self, owner: Any, index: Any, filename: str, node: Node
    ) -> Any:
        if isinstance(owner, NXInstance):
            result = self._call_tool(
                owner,
                "getitem",
                [index],
                filename=filename,
                line=node.line,
                column=node.column,
            )
            if result is not _MISSING:
                return result
        try:
            return owner[index]
        except (TypeError, KeyError, IndexError) as exc:
            raise TypeERR(
                f"Cannot index {owner!r}: {exc}",
                filename=filename,
                line=node.line,
                column=node.column,
            ) from None

    def _setitem(
        self,
        owner: Any,
        index: Any,
        value: Any,
        filename: str,
        node: Node,
    ) -> None:
        if isinstance(owner, NXInstance):
            result = self._call_tool(
                owner,
                "setitem",
                [index, value],
                filename=filename,
                line=node.line,
                column=node.column,
            )
            if result is not _MISSING:
                return
        try:
            owner[index] = value
        except (TypeError, KeyError, IndexError) as exc:
            raise TypeERR(
                f"Cannot assign item on {owner!r}: {exc}",
                filename=filename,
                line=node.line,
                column=node.column,
            ) from None

    def _get_attribute(
        self, owner: Any, name: str, filename: str, node: Node
    ) -> Any:
        if isinstance(owner, NXInstance):
            try:
                return self._instance_attribute(owner, name, filename, node)
            except KeyError:
                pass
        elif isinstance(owner, NXClass):
            if name in owner.members:
                return self._class_attribute(owner, owner.members[name])
        elif isinstance(owner, Module):
            value = owner.get(name, _MISSING)
            if value is not _MISSING:
                return value
            source_name = self._expression_name(node) or f"{owner.name}.{name}"
            raise NameERR(
                f"Undefined name {source_name!r}",
                filename=filename,
                line=node.line,
                column=node.column,
            )
        elif isinstance(owner, dict):
            if name in owner:
                return owner[name]
        else:
            try:
                return getattr(owner, name)
            except AttributeError:
                pass

        if isinstance(owner, NXInstance):
            label = owner.cls.name
        elif isinstance(owner, NXClass):
            label = owner.name
        else:
            label = owner
        raise NameERR(
            f"Undefined attribute {name!r} on {label!r}",
            filename=filename,
            line=node.line,
            column=node.column,
        )

    def _expression_name(self, node: Optional[Expression]) -> Optional[str]:
        if isinstance(node, Identifier):
            return node.name
        if isinstance(node, Attribute):
            owner = self._expression_name(node.target)
            return f"{owner}.{node.name}" if owner else None
        return None

    def _set_attribute(
        self, owner: Any, name: str, value: Any, filename: str, node: Node
    ) -> None:
        if isinstance(owner, NXInstance):
            self._set_instance_attribute(owner, name, value, filename, node)
            return
        if isinstance(owner, NXClass):
            owner.members[name] = value
            return
        raise TypeERR(
            f"Cannot assign attribute {name!r} on {type(owner).__name__}",
            filename=filename,
            line=node.line,
            column=node.column,
        )

    # -- expressions ----------------------------------------------------------
    def _eval(
        self, expression: Optional[Expression], scope: Scope, filename: str
    ) -> Any:
        if expression is None:
            return None

        if isinstance(expression, Literal):
            return expression.value

        if isinstance(expression, ListLiteral):
            return [self._eval(item, scope, filename) for item in expression.items]

        if isinstance(expression, Identifier):
            try:
                return scope.get(expression.name)
            except KeyError:
                raise NameERR(
                    f"Undefined name {expression.name!r}",
                    filename=filename,
                    line=expression.line,
                    column=expression.column,
                ) from None

        if isinstance(expression, Attribute):
            owner = self._eval(expression.target, scope, filename)
            return self._get_attribute(owner, expression.name, filename, expression)

        if isinstance(expression, Subscript):
            owner = self._eval(expression.target, scope, filename)
            index = self._eval(expression.index, scope, filename)
            return self._getitem(owner, index, filename, expression)

        if isinstance(expression, Call):
            callee = self._eval(expression.callee, scope, filename)
            arguments = [
                self._eval(argument, scope, filename)
                for argument in expression.arguments
            ]
            keywords = {
                name: self._eval(value, scope, filename)
                for name, value in expression.keywords
            }
            scope_token = current_scope.set(scope)
            try:
                return self._invoke(
                    callee, arguments, filename, expression, keywords=keywords
                )
            finally:
                current_scope.reset(scope_token)

        if isinstance(expression, BinaryOp):
            left = self._eval(expression.left, scope, filename)
            right = self._eval(expression.right, scope, filename)
            return self._binary(expression, left, right, filename)

        if isinstance(expression, Comparison):
            left = self._eval(expression.first, scope, filename)
            for operator, right_node in expression.pairs:
                right = self._eval(right_node, scope, filename)
                pair = BinaryOp(
                    operator=operator,
                    left=expression.first,
                    right=right_node,
                    line=expression.line,
                    column=expression.column,
                )
                result = self._binary(pair, left, right, filename)
                if not self._truthy(result):
                    return False
                left = right
            return True

        if isinstance(expression, UnaryOp):
            operand = self._eval(expression.operand, scope, filename)
            if expression.operator == "!":
                return not self._truthy(operand)
            tool = _UNARY_TOOLS.get(expression.operator)
            if tool is not None:
                if isinstance(operand, NXInstance):
                    result = self._call_tool(
                        operand,
                        tool,
                        [],
                        filename=filename,
                        line=expression.line,
                        column=expression.column,
                    )
                    if result is not _MISSING:
                        return result
                    raise self._operator_error(
                        operand, expression.operator, tool, filename, expression
                    )
                try:
                    if expression.operator == "-":
                        return -operand
                    if expression.operator == "+":
                        return +operand
                    return ~operand
                except TypeError as exc:
                    raise TypeERR(
                        f"Operator {expression.operator!r} failed: {exc}",
                        filename=filename,
                        line=expression.line,
                        column=expression.column,
                    ) from None
            raise RuntimeERR(
                f"Unsupported unary operator {expression.operator!r}",
                filename=filename,
                line=expression.line,
                column=expression.column,
            )

        raise RuntimeERR(
            f"Unsupported expression: {type(expression).__name__}",
            filename=filename,
            line=expression.line,
            column=expression.column,
        )

    def _invoke(
        self,
        callee: Any,
        arguments: list[Any],
        filename: str,
        node: Node,
        *,
        keywords: Optional[dict[str, Any]] = None,
    ) -> Any:
        keywords = keywords or {}
        if isinstance(callee, (NXFunction, BoundMethod)):
            return callee.invoke(
                arguments,
                keywords=keywords,
                filename=filename,
                line=node.line,
                column=node.column,
            )

        if isinstance(callee, NXClass):
            return callee.instantiate(
                arguments,
                keywords=keywords,
                filename=filename,
                line=node.line,
                column=node.column,
            )

        if isinstance(callee, NXInstance):
            result = self._call_tool(
                callee,
                "call",
                arguments,
                keywords=keywords,
                filename=filename,
                line=node.line,
                column=node.column,
            )
            if result is not _MISSING:
                return result
            raise TypeERR(
                f"{callee!r} is not callable (no method uses ct.call)",
                filename=filename,
                line=node.line,
                column=node.column,
            )

        if callable(callee):
            try:
                return callee(*arguments, **keywords)
            except ERR:
                raise
            except TypeError as exc:
                raise TypeERR(
                    str(exc),
                    filename=filename,
                    line=node.line,
                    column=node.column,
                ) from None
            except ValueError as exc:
                raise TypeERR(
                    str(exc),
                    filename=filename,
                    line=node.line,
                    column=node.column,
                ) from None

        raise TypeERR(
            f"{callee!r} is not callable",
            filename=filename,
            line=node.line,
            column=node.column,
        )

    def _truthy(self, value: Any) -> bool:
        if isinstance(value, NXInstance):
            result = self._call_tool(value, "bool", [], filename="<builtin>")
            if result is not _MISSING:
                return bool(result)
        return bool(value)

    def _operator_error(
        self,
        instance: "NXInstance",
        operator: str,
        tool: str,
        filename: str,
        node: Node,
    ) -> TypeERR:
        return TypeERR(
            f"Type {instance.cls.name!r} does not support operator "
            f"{operator!r}: no method uses ct.{tool}",
            filename=filename,
            line=node.line,
            column=node.column,
        )

    def _binary(
        self, expression: BinaryOp, left: Any, right: Any, filename: str
    ) -> Any:
        operator = expression.operator
        line, column = expression.line, expression.column

        tool = _BINARY_TOOLS.get(operator)
        if tool is not None:
            if isinstance(left, NXInstance):
                result = self._call_tool(
                    left,
                    tool,
                    [right],
                    filename=filename,
                    line=line,
                    column=column,
                )
                if result is not _MISSING:
                    return result
                raise self._operator_error(left, operator, tool, filename, expression)
            if isinstance(right, NXInstance):
                result = self._call_tool(
                    right,
                    tool,
                    [left],
                    filename=filename,
                    line=line,
                    column=column,
                )
                if result is not _MISSING:
                    return result
                raise self._operator_error(right, operator, tool, filename, expression)

        if operator == "in":
            if isinstance(right, NXInstance):
                result = self._call_tool(
                    right,
                    "contains",
                    [left],
                    filename=filename,
                    line=line,
                    column=column,
                )
                if result is not _MISSING:
                    return result
                raise self._operator_error(right, operator, "contains", filename, expression)
            try:
                return left in right
            except TypeError as exc:
                raise TypeERR(
                    f"Operator 'in' failed: {exc}",
                    filename=filename,
                    line=line,
                    column=column,
                ) from None

        tool = _COMPARISON_TOOLS.get(operator)
        if tool is not None:
            if isinstance(left, NXInstance):
                result = self._call_tool(
                    left,
                    tool,
                    [right],
                    filename=filename,
                    line=line,
                    column=column,
                )
                if result is not _MISSING:
                    return result
            if isinstance(right, NXInstance) and operator in ("==", "!="):
                result = self._call_tool(
                    right,
                    tool,
                    [left],
                    filename=filename,
                    line=line,
                    column=column,
                )
                if result is not _MISSING:
                    return result
            if isinstance(left, NXInstance) or isinstance(right, NXInstance):
                if operator not in ("==", "!="):
                    target = left if isinstance(left, NXInstance) else right
                    raise self._operator_error(
                        target, operator, tool, filename, expression
                    )
                return left == right

        try:
            if operator == "+":
                return left + right
            if operator == "-":
                return left - right
            if operator == "*":
                return left * right
            if operator == "/":
                return left / right
            if operator == "%":
                return left % right
            if operator == "**":
                return left**right
            if operator == "@":
                return left @ right
            if operator == "==":
                return left == right
            if operator == "!=":
                return left != right
            if operator == "<":
                return left < right
            if operator == ">":
                return left > right
            if operator == "<=":
                return left <= right
            if operator == ">=":
                return left >= right
        except ERR:
            raise
        except (TypeError, ZeroDivisionError) as exc:
            raise TypeERR(
                f"Operator {operator!r} failed: {exc}",
                filename=filename,
                line=line,
                column=column,
            ) from None

        raise RuntimeERR(
            f"Unsupported operator {operator!r}",
            filename=filename,
            line=line,
            column=column,
        )
