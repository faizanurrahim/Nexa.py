"""Recursive-descent parser for NXLang."""

from __future__ import annotations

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
    PassStatement,
    Program,
    ReturnStatement,
    Statement,
    Subscript,
    ThrowStatement,
    UnaryOp,
    UnlessHandler,
)
from .errors import SyntaxERR
from .lexer import Token

_COMPARISONS = ("==", "!=", "<", ">", "<=", ">=")


class Parser:
    """Parse a token stream into a :class:`Program`."""

    def __init__(self, tokens: list[Token], filename: str = "<nx>") -> None:
        self.tokens = tokens
        self.filename = filename
        self.pos = 0

    # -- token helpers --------------------------------------------------------
    def _peek(self, offset: int = 0) -> Token:
        index = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[index]

    def _advance(self) -> Token:
        token = self._peek()
        if token.kind != "EOF":
            self.pos += 1
        return token

    def _at(self, kind: str, value: str | None = None) -> bool:
        token = self._peek()
        if token.kind != kind:
            return False
        return value is None or token.value == value

    def _match(self, kind: str, value: str | None = None) -> Token | None:
        if self._at(kind, value):
            return self._advance()
        return None

    def _expect(self, kind: str, value: str | None = None, what: str | None = None) -> Token:
        token = self._peek()
        if self._at(kind, value):
            return self._advance()
        expected = what or (f"{kind} {value!r}" if value is not None else kind)
        found = "end of file" if token.kind == "EOF" else f"{token.kind} {token.value!r}"
        raise SyntaxERR(
            f"Expected {expected}, found {found}",
            filename=self.filename,
            line=token.line,
            column=token.column,
        )

    def _skip_separators(self) -> None:
        while self._at("NEWLINE") or self._at("OP", ";"):
            self._advance()

    def _syntax_error(self, message: str, token: Token) -> SyntaxERR:
        return SyntaxERR(
            message,
            filename=self.filename,
            line=token.line,
            column=token.column,
        )

    # -- grammar --------------------------------------------------------------
    def parse(self) -> Program:
        body: list[Statement] = []
        self._skip_separators()
        while not self._at("EOF"):
            body.append(self._statement())
            self._skip_separators()
        return Program(body=body)

    def _statement(self) -> Statement:
        token = self._peek()
        if token.kind == "IDENT":
            word = token.value
            if word == "include":
                return self._include()
            if word == "do":
                return self._do_block()
            if word == "throw":
                return self._throw()
            if word == "fn":
                return self._function_decl("fn", self._advance())
            if word in ("alpha", "beta", "gamma"):
                keyword = self._advance()
                self._expect("IDENT", "fn", what=f"'fn' after '{word}'")
                return self._function_decl(word, keyword)
            if word == "class":
                return self._class_decl()
            if word == "return":
                return self._return_statement()
            if word == "if":
                return self._if_statement()
            if word == "pass":
                keyword = self._advance()
                self._end_statement()
                return PassStatement(line=keyword.line, column=keyword.column)

        expression = self._expression()
        if self._match("OP", "="):
            if not isinstance(expression, (Identifier, Attribute, Subscript)):
                raise self._syntax_error(
                    "Assignment target must be a name or an attribute", token
                )
            value = self._expression()
            self._end_statement()
            return AssignStatement(
                target=expression,
                value=value,
                line=token.line,
                column=token.column,
            )

        self._end_statement()
        return ExpressionStatement(
            expression=expression, line=token.line, column=token.column
        )

    def _end_statement(self) -> None:
        if self._at("NEWLINE") or self._at("OP", ";") or self._at("EOF") or self._at("OP", "}"):
            return
        token = self._peek()
        raise self._syntax_error(f"Unexpected {token.value!r} after statement", token)

    def _braced_block(self, what: str = "block") -> list[Statement]:
        self._expect("OP", "{", what=f"'{{' to open the {what}")
        body = self._block()
        self._expect("OP", "}", what=f"'}}' to close the {what}")
        return body

    def _block(self) -> list[Statement]:
        body: list[Statement] = []
        self._skip_separators()
        while not self._at("OP", "}") and not self._at("EOF"):
            body.append(self._statement())
            self._skip_separators()
        return body

    def _include(self) -> IncludeStatement:
        keyword = self._advance()  # include
        internal = False
        if self._match("OP", "<<"):
            internal = True
            closing = ">>"
        elif self._match("OP", "<"):
            closing = ">"
        else:
            token = self._peek()
            raise self._syntax_error(
                "Expected '<module>' or '<<module>>' after 'include'", token
            )

        name_parts: list[str] = []
        while not self._at("OP", closing):
            token = self._peek()
            if token.kind == "IDENT" or (
                token.kind == "OP" and token.value == "."
            ):
                name_parts.append(self._advance().value)
                continue
            raise self._syntax_error(
                f"Expected a module name or {closing!r}, found {token.value!r}",
                token,
            )
        self._expect("OP", closing)

        if not name_parts:
            raise self._syntax_error("Empty module name in include statement", keyword)

        self._expect("IDENT", "as", what="'as' and an alias")
        alias = self._expect("IDENT", what="an alias after 'as'")
        self._end_statement()
        return IncludeStatement(
            module="".join(name_parts),
            alias=alias.value,
            internal=internal,
            line=keyword.line,
            column=keyword.column,
        )

    def _do_block(self) -> DoBlock:
        keyword = self._advance()  # do
        body = self._braced_block("do block")
        handlers: list[UnlessHandler] = []

        # `unless` blocks belong to the most recent `do` block.
        while True:
            self._skip_separators()
            if not self._at("IDENT", "unless"):
                break
            handlers.append(self._unless_handler())

        return DoBlock(body=body, handlers=handlers, line=keyword.line, column=keyword.column)

    def _unless_handler(self) -> UnlessHandler:
        keyword = self._advance()  # unless
        error_token = self._expect("IDENT", what="an error type after 'unless'")
        self._expect("IDENT", "as", what="'as' and an alias")
        alias = self._expect("IDENT", what="an alias after 'as'")
        body = self._braced_block("unless block")
        return UnlessHandler(
            error_type=error_token.value,
            alias=alias.value,
            body=body,
            line=keyword.line,
            column=keyword.column,
        )

    def _throw(self) -> ThrowStatement:
        keyword = self._advance()  # throw
        self._expect("OP", "(", what="'(' after 'throw'")
        expression = self._expression()
        self._expect("OP", ")", what="')' to close throw()")
        self._end_statement()
        return ThrowStatement(
            expression=expression, line=keyword.line, column=keyword.column
        )

    def _return_statement(self) -> ReturnStatement:
        keyword = self._advance()  # return
        if (
            self._at("NEWLINE")
            or self._at("OP", ";")
            or self._at("EOF")
            or self._at("OP", "}")
        ):
            self._end_statement()
            return ReturnStatement(expression=None, line=keyword.line, column=keyword.column)
        expression = self._expression()
        self._end_statement()
        return ReturnStatement(
            expression=expression, line=keyword.line, column=keyword.column
        )

    def _if_statement(self) -> IfStatement:
        keyword = self._advance()  # if
        if self._match("OP", "("):
            condition = self._expression()
            self._expect("OP", ")", what="')' to close the if condition")
        else:
            condition = self._expression()
        body = self._braced_block("if block")

        else_body: list[Statement] = []
        self._skip_separators()
        if self._at("IDENT", "else"):
            self._advance()
            self._skip_separators()
            if self._at("IDENT", "if"):
                nested = self._if_statement()
                else_body = [nested]
            else:
                else_body = self._braced_block("else block")

        return IfStatement(
            condition=condition,
            body=body,
            else_body=else_body,
            line=keyword.line,
            column=keyword.column,
        )

    # -- functions and classes ------------------------------------------------
    def _parameters(self) -> list[str]:
        self._expect("OP", "(", what="'(' to open the parameter list")
        params: list[str] = []
        if not self._at("OP", ")"):
            while True:
                token = self._expect("IDENT", what="a parameter name")
                params.append(token.value)
                if not self._match("OP", ","):
                    break
        self._expect("OP", ")", what="')' to close the parameter list")
        return params

    def _decorator_expression(self) -> Expression:
        token = self._expect("IDENT", what="a decorator name")
        expression: Expression = Identifier(
            name=token.value, line=token.line, column=token.column
        )
        if self._match("OP", "."):
            attribute = self._expect("IDENT", what="an attribute name after '.'")
            expression = Attribute(
                target=expression,
                name=attribute.value,
                line=token.line,
                column=token.column,
            )
        if self._match("OP", "("):
            arguments, keywords = self._call_arguments()
            expression = Call(
                callee=expression,
                arguments=arguments,
                keywords=keywords,
                line=token.line,
                column=token.column,
            )
        return expression

    def _decorator_list(self) -> list[Expression]:
        decorators: list[Expression] = []
        while True:
            decorators.append(self._decorator_expression())
            if not self._match("OP", ","):
                return decorators

    def _function_decl(self, kind: str, keyword: Token) -> FunctionDecl:
        name_token = self._expect("IDENT", what="a function name")
        params: list[str] = []
        decorators: list[Expression] = []
        attach_to: str | None = None

        if kind == "gamma":
            self._expect(
                "OP",
                ":",
                what=f"':' and the class name for gamma function {name_token.value!r}",
            )
            target = self._expect("IDENT", what="a class name after ':'")
            attach_to = target.value
            params = self._parameters()
        else:
            if self._at("OP", "("):
                params = self._parameters()
            if self._match("OP", ":"):
                decorators = self._decorator_list()
                if not params and self._at("OP", "("):
                    params = self._parameters()

        if kind == "gamma" and self._match("OP", ":"):
            decorators = self._decorator_list()

        body = self._braced_block(f"{kind} function {name_token.value!r}")
        return FunctionDecl(
            kind=kind,
            name=name_token.value,
            params=params,
            body=body,
            decorators=decorators,
            attach_to=attach_to,
            line=keyword.line,
            column=keyword.column,
        )

    def _class_decl(self) -> ClassDecl:
        keyword = self._advance()  # class
        name_token = self._expect("IDENT", what="a class name")
        params: list[str] = []
        if self._at("OP", "("):
            params = self._parameters()
        init_body = self._braced_block("class initializer")
        self._skip_separators()
        class_body = self._class_body()
        return ClassDecl(
            name=name_token.value,
            params=params,
            init_body=init_body,
            body=class_body,
            line=keyword.line,
            column=keyword.column,
        )

    def _class_body(self) -> list[Statement]:
        self._expect("OP", "{", what="'{' to open the class body")
        body: list[Statement] = []
        self._skip_separators()
        while not self._at("OP", "}") and not self._at("EOF"):
            if self._at("IDENT", "fn"):
                body.append(self._function_decl("method", self._advance()))
            else:
                body.append(self._statement())
            self._skip_separators()
        self._expect("OP", "}", what="'}' to close the class body")
        return body

    # -- expressions ----------------------------------------------------------
    def _expression(self) -> Expression:
        return self._comparison()

    def _comparison(self) -> Expression:
        expression = self._additive()
        pairs: list[tuple[str, Expression]] = []
        while (
            self._peek().kind == "OP" and self._peek().value in _COMPARISONS
        ) or self._at("IDENT", "in"):
            operator = self._advance().value
            pairs.append((operator, self._additive()))
        if not pairs:
            return expression
        if len(pairs) == 1:
            operator, right = pairs[0]
            return BinaryOp(
                operator=operator,
                left=expression,
                right=right,
                line=expression.line,
                column=expression.column,
            )
        return Comparison(
            first=expression,
            pairs=pairs,
            line=expression.line,
            column=expression.column,
        )

    def _additive(self) -> Expression:
        expression = self._multiplicative()
        while self._at("OP", "+") or self._at("OP", "-"):
            operator = self._advance().value
            right = self._multiplicative()
            expression = BinaryOp(
                operator=operator,
                left=expression,
                right=right,
                line=expression.line,
                column=expression.column,
            )
        return expression

    def _multiplicative(self) -> Expression:
        expression = self._unary()
        while (
            self._at("OP", "*")
            or self._at("OP", "/")
            or self._at("OP", "%")
            or self._at("OP", "@")
        ):
            operator = self._advance().value
            right = self._unary()
            expression = BinaryOp(
                operator=operator,
                left=expression,
                right=right,
                line=expression.line,
                column=expression.column,
            )
        return expression

    def _unary(self) -> Expression:
        if (
            self._at("OP", "!")
            or self._at("OP", "-")
            or self._at("OP", "+")
            or self._at("OP", "~")
        ):
            operator = self._advance()
            operand = self._unary()
            return UnaryOp(
                operator=operator.value,
                operand=operand,
                line=operator.line,
                column=operator.column,
            )
        return self._power()

    def _power(self) -> Expression:
        expression = self._postfix()
        if self._match("OP", "**"):
            right = self._unary()
            return BinaryOp(
                operator="**",
                left=expression,
                right=right,
                line=expression.line,
                column=expression.column,
            )
        return expression

    def _postfix(self) -> Expression:
        expression = self._primary()
        while True:
            if self._match("OP", "."):
                attribute = self._expect("IDENT", what="an attribute name after '.'")
                expression = Attribute(
                    target=expression,
                    name=attribute.value,
                    line=expression.line,
                    column=expression.column,
                )
                continue
            if self._match("OP", "("):
                arguments, keywords = self._call_arguments()
                expression = Call(
                    callee=expression,
                    arguments=arguments,
                    keywords=keywords,
                    line=expression.line,
                    column=expression.column,
                )
                continue
            if self._match("OP", "["):
                index = self._expression()
                self._expect("OP", "]", what="']' to close the subscript")
                expression = Subscript(
                    target=expression,
                    index=index,
                    line=expression.line,
                    column=expression.column,
                )
                continue
            break
        return expression

    def _primary(self) -> Expression:
        token = self._peek()

        if token.kind == "STRING":
            self._advance()
            return Literal(value=token.value, line=token.line, column=token.column)

        if token.kind == "NUMBER":
            self._advance()
            value = float(token.value) if "." in token.value else int(token.value)
            return Literal(value=value, line=token.line, column=token.column)

        if token.kind == "IDENT":
            self._advance()
            return Identifier(name=token.value, line=token.line, column=token.column)

        if token.kind == "OP" and token.value == "(":
            self._advance()
            expression = self._expression()
            self._expect("OP", ")", what="')' to close the expression")
            return expression

        if token.kind == "OP" and token.value == "[":
            return self._list_literal()

        found = "end of file" if token.kind == "EOF" else repr(token.value)
        raise self._syntax_error(f"Expected an expression, found {found}", token)

    def _list_literal(self) -> ListLiteral:
        token = self._advance()  # [
        items: list[Expression] = []
        if not self._at("OP", "]"):
            while True:
                items.append(self._expression())
                if not self._match("OP", ","):
                    break
        self._expect("OP", "]", what="']' to close the list")
        return ListLiteral(items=items, line=token.line, column=token.column)

    def _call_arguments(self) -> tuple[list[Expression], list[tuple[str, Expression]]]:
        """Parse a parenthesised argument list (the '(' is already consumed).

        Supports positional arguments followed by ``name=value`` keyword
        arguments.  A positional argument may not follow a keyword argument.
        """
        arguments: list[Expression] = []
        keywords: list[tuple[str, Expression]] = []
        if not self._at("OP", ")"):
            while True:
                if self._at("IDENT") and self._peek(1).kind == "OP" and self._peek(1).value == "=":
                    name = self._advance().value
                    self._advance()  # =
                    if any(existing == name for existing, _ in keywords):
                        raise self._syntax_error(
                            f"Duplicate keyword argument {name!r}", self._peek()
                        )
                    keywords.append((name, self._expression()))
                else:
                    if keywords:
                        raise self._syntax_error(
                            "Positional argument follows keyword argument",
                            self._peek(),
                        )
                    arguments.append(self._expression())
                if not self._match("OP", ","):
                    break
        self._expect("OP", ")", what="')' to close the call")
        return arguments, keywords
