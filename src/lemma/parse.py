"""Recursive-descent parser for Lemma source and interface files."""

from __future__ import annotations

import sys

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    Diagnostic,
    EnumDecl,
    EnumVariant,
    Expr,
    ExprStmt,
    Field,
    Escape,
    FieldAccess,
    Fold,
    Forever,
    Func,
    If,
    Index,
    IntLit,
    Let,
    LocatedError,
    Module,
    Name,
    NotationAtom,
    NotationDecl,
    NotationInfix,
    NotationPrefix,
    NoneLit,
    Param,
    Range,
    Return,
    Select,
    SliceLit,
    Span,
    DomainDecl,
    SpecDecl,
    SpecQuant,
    Stmt,
    StringLit,
    StructDecl,
    StructLit,
    TypeRef,
    Unary,
    While,
)
from lemma.lex import Tok, lex

LOWEST_FIRST = [
    {"<=>"},
    {"=>"},
    {"||"},
    {"&&"},
    {"==", "!=", "<", ">", "<=", ">="},
    {"+", "-"},
    {"*", "/", "%"},
]
MUL_LEVEL = len(LOWEST_FIRST) - 1
MAX_PARSE_DEPTH = 256
DEPTH_ERROR = "program is nested too deeply"
I32_MAX_DIGITS = "2147483647"
I32_MIN_MAGNITUDE_DIGITS = "2147483648"
INT_RANGE_ERROR = "integer does not fit in i32"
EXPR_START = {
    "int",
    "string",
    "true",
    "false",
    "ident",
    "(",
    "[",
    "!",
    "-",
    "symbol",
    "sum",
    "prod",
    "forall",
    "exists",
    "max",
    "min",
    "first",
    "none",
}
FOLD_OPS = {"sum", "prod", "forall", "exists", "max", "min", "first"}


class Parser:
    def __init__(self, tokens: list[Tok], path: str, interface: bool) -> None:
        self.tokens = tokens
        self.path = path
        self.interface = interface
        self.index = 0
        self.depth = 0
        self.notation_arity = _prescan_notation_arity(tokens)

    def parse_module(self) -> Module:
        module_tok = self._expect("module")
        name = self._expect_ident()
        self._expect("newline")
        uses: list[tuple[str, Span]] = []
        allow_escape = False
        if self._peek().kind == "escapes":
            if self.interface:
                self._fail(self._peek(), "escapes is only allowed in a source file")
            self._bump()
            self._expect("newline")
            allow_escape = True
        if self.interface and self._peek().kind == "use":
            self._fail(self._peek(), "an interface file cannot import a module")
        while self._peek().kind == "use":
            uses.append(self._parse_use())
        funcs: list[Func] = []
        structs: list[StructDecl] = []
        enums: list[EnumDecl] = []
        specs: list[SpecDecl] = []
        notations: list[NotationDecl] = []
        domains: list[DomainDecl] = []
        while self._peek().kind in {
            "fn",
            "struct",
            "enum",
            "axiom",
            "invariant",
            "notation",
        } or self._is_domain_decl():
            kind = self._peek().kind
            if self._is_domain_decl():
                domains.append(self._parse_domain_decl())
            elif kind == "fn":
                funcs.append(self._parse_fn())
            elif kind == "struct":
                structs.append(self._parse_struct())
            elif kind == "enum":
                enums.append(self._parse_enum())
            elif kind == "notation":
                notations.append(self._parse_notation())
            else:
                specs.append(self._parse_spec())
        if self._peek().kind == "use":
            self._fail(self._peek(), "use must come before functions")
        if self._peek().kind != "eof":
            self._fail(
                self._peek(),
                f"expected a declaration, found {self._describe(self._peek())}",
            )
        return Module(
            name.value,
            self._span(name),
            uses,
            funcs,
            self._span(module_tok),
            self.path,
            structs,
            enums,
            specs,
            notations,
            allow_escape,
            domains,
        )

    def _is_domain_decl(self) -> bool:
        tok = self._peek()
        return tok.kind == "ident" and tok.value == "domain"

    def _parse_domain_decl(self) -> DomainDecl:
        domain_tok = self._bump()
        if not self.interface:
            self._fail(domain_tok, "domain is only allowed in an interface file")
        name = self._expect_ident()
        may_be_empty = False
        tok = self._peek()
        if tok.kind == "ident" and tok.value == "may_be_empty":
            self._bump()
            may_be_empty = True
        self._expect("newline")
        return DomainDecl(
            name.value,
            self._span(domain_tok),
            self._span(name),
            may_be_empty,
        )

    def _parse_notation(self) -> NotationDecl:
        notation_tok = self._expect("notation")
        if not self.interface:
            self._fail(notation_tok, "notation is only allowed in an interface file")
        symbol = self._expect("string")
        self._expect("=>")
        target = self._expect_ident()
        self._expect("newline")
        return NotationDecl(
            symbol.value,
            target.value,
            self._span(notation_tok),
            self._span(target),
        )

    def _parse_struct(self) -> StructDecl:
        struct_tok = self._expect("struct")
        name = self._expect_ident()
        self._expect("newline")
        self._expect("indent")
        fields: list[Field] = []
        while self._peek().kind not in {"dedent", "eof"}:
            field_name = self._expect_ident()
            self._expect(":")
            field_type = self._parse_type()
            self._expect("newline")
            fields.append(Field(field_name.value, field_type, self._span(field_name)))
        if not fields:
            self._fail(self._peek(), f"struct {name.value} needs at least one field")
        self._expect("dedent")
        return StructDecl(name.value, fields, self._span(struct_tok), self._span(name))

    def _parse_enum(self) -> EnumDecl:
        enum_tok = self._expect("enum")
        name = self._expect_ident()
        self._expect("newline")
        self._expect("indent")
        variants: list[EnumVariant] = []
        while self._peek().kind not in {"dedent", "eof"}:
            variant = self._expect_ident()
            self._expect("newline")
            variants.append(EnumVariant(variant.value, self._span(variant)))
        if not variants:
            self._fail(self._peek(), f"enum {name.value} needs at least one variant")
        self._expect("dedent")
        return EnumDecl(name.value, variants, self._span(enum_tok), self._span(name))

    def _parse_spec(self) -> SpecDecl:
        kind_tok = self._bump()
        name = self._expect_ident()
        if self._peek().kind in {":", ":="}:
            self._bump()
        else:
            self._fail(
                self._peek(),
                f"expected ':' or ':=', found {self._describe(self._peek())}",
            )
        params: list[Param] = []
        quantifier = ""
        quant_tok = None
        if self._peek().kind in {"forall", "exists"} and self._lookahead(1).kind == "ident" and self._lookahead(2).kind == ":":
            quant_tok = self._bump()
            quantifier = quant_tok.kind
            params.append(self._parse_param())
            while self._peek().kind == ",":
                self._bump()
                params.append(self._parse_param())
            self._expect(".")
        if quant_tok is not None:
            self._enter_nest(quant_tok)
            try:
                body = self._parse_expr()
            finally:
                self._leave_nest()
        else:
            body = self._parse_expr()
        self._expect("newline")
        return SpecDecl(
            kind_tok.kind,
            name.value,
            params,
            body,
            self._span(kind_tok),
            self._span(name),
            quantifier,
        )

    def _parse_use(self) -> tuple[str, Span]:
        self._expect("use")
        name = self._expect_ident()
        self._expect("newline")
        return name.value, self._span(name)

    def _parse_fn(self) -> Func:
        fn_tok = self._expect("fn")
        name = self._expect_ident()
        self._expect("(")
        params = self._parse_params()
        self._expect("->")
        ret = self._parse_type()
        self._expect("newline")
        decreases: Expr | None = None
        body: list[Stmt] | None = None
        if self._peek().kind == "indent":
            if self.interface:
                self._fail(
                    self._peek(),
                    "an interface file cannot give a function a body",
                )
            indent = self._bump()
            self._enter_nest(indent)
            try:
                if self._peek().kind == "decreases":
                    self._bump()
                    decreases = self._parse_expr()
                    self._expect("newline")
                body = self._parse_stmts()
                self._expect("dedent")
            finally:
                self._leave_nest()
        elif not self.interface:
            self._fail(self._peek(), f"function {name.value} needs a body")
        return Func(
            name.value, params, ret, body, self._span(fn_tok), self._span(name), decreases
        )

    def _parse_params(self) -> list[Param]:
        params: list[Param] = []
        if self._peek().kind != ")":
            params.append(self._parse_param())
            while self._peek().kind == ",":
                self._bump()
                if self._peek().kind == ")":
                    self._fail(self._peek(), "expected a parameter")
                params.append(self._parse_param())
        self._expect(")")
        return params

    def _parse_param(self) -> Param:
        name = self._expect_ident()
        self._expect(":")
        return Param(name.value, self._parse_type(), self._span(name))

    def _parse_type(self) -> TypeRef:
        is_slice = False
        is_option = False
        if self._peek().kind == "?":
            self._bump()
            is_option = True
        if self._peek().kind == "[":
            self._bump()
            self._expect("]")
            is_slice = True
        if is_option and is_slice:
            self._fail(self._peek(), "option of a slice is not allowed")
        name = self._expect_type_name()
        if (
            self._peek().kind == "."
            and self._lookahead(1).kind in {"ident", "Nat"}
            and self._lookahead(1).line == self._peek().line
            and self._lookahead(1).column == self._peek().column + 1
        ):
            self._bump()
            member = self._expect_type_name()
            return TypeRef(
                self._type_name(member),
                self._span(member),
                is_slice=is_slice,
                module=self._type_name(name),
                is_option=is_option,
            )
        return TypeRef(
            self._type_name(name),
            self._span(name),
            is_slice=is_slice,
            is_option=is_option,
        )

    def _parse_stmts(self) -> list[Stmt]:
        stmts: list[Stmt] = []
        while self._peek().kind not in {"dedent", "eof"}:
            stmts.append(self._parse_stmt())
        if not stmts:
            self._fail(self._peek(), "expected a statement")
        return stmts

    def _parse_stmt(self) -> Stmt:
        kind = self._peek().kind
        if kind == "let":
            return self._parse_let()
        if kind == "return":
            return self._parse_return()
        if kind == "if":
            return self._parse_if()
        if kind == "while":
            return self._parse_while()
        if kind == "forever":
            return self._parse_forever()
        if kind == "escape":
            return self._parse_escape()
        if kind == "else":
            self._fail(self._peek(), "else without if")
        if kind == "ident" and self._lookahead(1).kind == "=":
            return self._parse_assign()
        expr = self._parse_expr()
        if not isinstance(expr, Call):
            self._fail(self._peek(), "expected a function call")
        self._expect("newline")
        return ExprStmt(expr, expr.span)

    def _parse_let(self) -> Let:
        self._expect("let")
        name = self._expect_ident()
        type_ref: TypeRef | None = None
        init: Expr | None = None
        if self._peek().kind == ":":
            self._bump()
            type_ref = self._parse_type()
        if self._peek().kind in {"=", ":="}:
            self._bump()
            init = self._parse_expr()
        if type_ref is None and init is None:
            self._fail(self._peek(), "let needs a type or a value")
        self._expect("newline")
        return Let(name.value, type_ref, init, self._span(name))

    def _parse_assign(self) -> Assign:
        name = self._expect_ident()
        self._expect("=")
        expr = self._parse_expr()
        self._expect("newline")
        return Assign(name.value, expr, self._span(name))

    def _parse_return(self) -> Return:
        ret_tok = self._expect("return")
        expr = self._parse_expr()
        self._expect("newline")
        return Return(expr, self._span(ret_tok))

    def _parse_if(self) -> If:
        if_tok = self._expect("if")
        cond = self._parse_expr()
        self._expect("newline")
        then_indent = self._expect("indent")
        self._enter_nest(then_indent)
        try:
            then_body = self._parse_stmts()
            self._expect("dedent")
        finally:
            self._leave_nest()
        else_body: list[Stmt] | None = None
        if self._peek().kind == "else":
            self._bump()
            self._expect("newline")
            else_indent = self._expect("indent")
            self._enter_nest(else_indent)
            try:
                else_body = self._parse_stmts()
                self._expect("dedent")
            finally:
                self._leave_nest()
        return If(cond, then_body, else_body, self._span(if_tok))

    def _parse_while(self) -> While:
        while_tok = self._expect("while")
        cond = self._parse_expr()
        self._expect("newline")
        indent = self._expect("indent")
        self._enter_nest(indent)
        try:
            body = self._parse_stmts()
            self._expect("dedent")
        finally:
            self._leave_nest()
        return While(cond, body, self._span(while_tok))

    def _parse_forever(self) -> Forever:
        tok = self._expect("forever")
        self._expect("newline")
        indent = self._expect("indent")
        self._enter_nest(indent)
        try:
            body = self._parse_stmts()
            self._expect("dedent")
        finally:
            self._leave_nest()
        return Forever(body, self._span(tok))

    def _parse_escape(self) -> Escape:
        tok = self._expect("escape")
        if self._peek().kind != "string":
            self._fail(self._peek(), "escape needs a reason string")
        reason = self._bump()
        if reason.value == "":
            self._fail(reason, "escape needs a reason string")
        if "*/" in reason.value:
            self._fail(reason, "escape reason cannot contain */")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in reason.value):
            self._fail(reason, "escape reason cannot contain a control character")
        self._expect("newline")
        indent = self._expect("indent")
        self._enter_nest(indent)
        try:
            body = self._parse_stmts()
            self._expect("dedent")
        finally:
            self._leave_nest()
        return Escape(reason.value, body, self._span(tok))

    def _parse_expr(self, level: int = 0) -> Expr:
        if level >= len(LOWEST_FIRST):
            return self._parse_unary()
        left = self._parse_expr(level + 1)
        operators = LOWEST_FIRST[level]
        while self._peek().kind in operators or (
            level == MUL_LEVEL and self._infix_notation(self._peek())
        ):
            op = self._bump()
            if op.kind == "symbol" and not self.interface:
                self._fail(op, "notation is only allowed in an interface file")
            right = self._parse_expr(level + 1)
            if op.kind == "symbol":
                left = NotationInfix(op.value, left, right, self._span(op))
            else:
                left = Binary(op.kind, left, right, self._span(op))
        return left

    def _parse_unary(self) -> Expr:
        if self._peek().kind in {"!", "-"}:
            op = self._bump()
            self._enter_nest(op)
            try:
                if op.kind == "-" and self._is_i32_min_literal(self._peek()):
                    tok = self._bump()
                    expr: Expr = IntLit(
                        self._parse_int(tok, allow_min_magnitude=True),
                        self._span(tok),
                    )
                else:
                    expr = self._parse_unary()
                return Unary(op.kind, expr, self._span(op))
            finally:
                self._leave_nest()
        if self._peek().kind == "symbol":
            op = self._bump()
            if not self.interface:
                self._fail(op, "notation is only allowed in an interface file")
            arity = self.notation_arity.get(op.value)
            if arity == 0:
                return NotationAtom(op.value, self._span(op))
            if arity == 2:
                if self._peek().kind in EXPR_START:
                    self._fail(op, f"infix notation {op.value} needs a left operand")
                return NotationAtom(op.value, self._span(op))
            if self._peek().kind in EXPR_START:
                self._enter_nest(op)
                try:
                    return NotationPrefix(op.value, self._parse_unary(), self._span(op))
                finally:
                    self._leave_nest()
            return NotationAtom(op.value, self._span(op))
        if (
            self.interface
            and self._peek().kind in {"forall", "exists"}
            and self._lookahead(1).kind == "ident"
            and self._lookahead(2).kind == ":"
        ):
            return self._parse_spec_quant()
        if self._peek().kind in FOLD_OPS:
            return self._parse_fold()
        return self._parse_postfix()

    def _parse_spec_quant(self) -> SpecQuant:
        quant_tok = self._bump()
        params = [self._parse_param()]
        while self._peek().kind == ",":
            self._bump()
            params.append(self._parse_param())
        self._expect(".")
        self._enter_nest(quant_tok)
        try:
            body = self._parse_expr()
        finally:
            self._leave_nest()
        return SpecQuant(quant_tok.kind, params, body, self._span(quant_tok))

    def _parse_fold(self) -> Fold:
        op = self._bump()
        self._enter_nest(op)
        try:
            name = self._expect_ident()
            self._expect("in")
            domain = self._parse_domain()
            self._expect(",")
            body = self._parse_expr()
            return Fold(
                op.kind, name.value, domain, body, self._span(op), self._span(name)
            )
        finally:
            self._leave_nest()

    def _parse_domain(self) -> Expr:
        start = self._parse_expr()
        if self._peek().kind == "..":
            dots = self._bump()
            end = self._parse_expr()
            return Range(start, end, self._span(dots))
        return start

    def _infix_notation(self, tok: Tok) -> bool:
        if tok.kind != "symbol":
            return False
        arity = self.notation_arity.get(tok.value)
        return arity is None or arity == 2

    def _parse_postfix(self) -> Expr:
        expr = self._parse_primary()
        while True:
            if self._peek().kind == ".":
                self._bump()
                field = self._expect_ident()
                if self._peek().kind == "(" and isinstance(expr, Name):
                    lparen = self._bump()
                    self._enter_nest(lparen)
                    try:
                        args = self._parse_args()
                    finally:
                        self._leave_nest()
                    select = Select(expr.name, field.value, self._span(field))
                    expr = Call(select, args, expr.span)
                    continue
                if self._peek().kind == "{" and isinstance(expr, Name):
                    brace = self._bump()
                    self._enter_nest(brace)
                    try:
                        fields = self._parse_struct_fields()
                    finally:
                        self._leave_nest()
                    expr = StructLit(expr.name, field.value, fields, expr.span)
                    continue
                expr = FieldAccess(expr, field.value, self._span(field))
                continue
            if self._peek().kind == "(":
                if not isinstance(expr, Name):
                    self._fail(self._peek(), "expected a function name")
                lparen = self._bump()
                self._enter_nest(lparen)
                try:
                    args = self._parse_args()
                finally:
                    self._leave_nest()
                expr = Call(expr, args, expr.span)
                continue
            if self._peek().kind == "{":
                if not isinstance(expr, Name):
                    self._fail(self._peek(), "expected a struct name")
                brace = self._bump()
                self._enter_nest(brace)
                try:
                    fields = self._parse_struct_fields()
                finally:
                    self._leave_nest()
                expr = StructLit(None, expr.name, fields, expr.span)
                continue
            if self._peek().kind == "[":
                bracket = self._bump()
                self._enter_nest(bracket)
                try:
                    index = self._parse_expr()
                    self._expect("]")
                finally:
                    self._leave_nest()
                expr = Index(expr, index, self._span(bracket))
                continue
            break
        return expr

    def _parse_struct_fields(self) -> list[tuple[str, Expr, Span]]:
        fields: list[tuple[str, Expr, Span]] = []
        if self._peek().kind != "}":
            fields.append(self._parse_struct_field())
            while self._peek().kind == ",":
                self._bump()
                if self._peek().kind == "}":
                    self._fail(self._peek(), "expected a field")
                fields.append(self._parse_struct_field())
        self._expect("}")
        return fields

    def _parse_struct_field(self) -> tuple[str, Expr, Span]:
        name = self._expect_ident()
        self._expect(":")
        value = self._parse_expr()
        return name.value, value, self._span(name)

    def _parse_args(self) -> list[Expr]:
        args: list[Expr] = []
        if self._peek().kind != ")":
            args.append(self._parse_expr())
            while self._peek().kind == ",":
                self._bump()
                if self._peek().kind == ")":
                    self._fail(self._peek(), "expected an expression")
                args.append(self._parse_expr())
        self._expect(")")
        return args

    def _parse_primary(self) -> Expr:
        tok = self._peek()
        if tok.kind == "int":
            self._bump()
            return IntLit(self._parse_int(tok), self._span(tok))
        if tok.kind == "string":
            self._bump()
            return StringLit(tok.value, self._span(tok))
        if tok.kind == "true":
            self._bump()
            return BoolLit(True, self._span(tok))
        if tok.kind == "false":
            self._bump()
            return BoolLit(False, self._span(tok))
        if tok.kind == "none":
            self._bump()
            return NoneLit(self._span(tok))
        if tok.kind == "ident":
            self._bump()
            return Name(tok.value, self._span(tok))
        if tok.kind == "symbol":
            self._bump()
            if not self.interface:
                self._fail(tok, "notation is only allowed in an interface file")
            return NotationAtom(tok.value, self._span(tok))
        if tok.kind == "(":
            self._bump()
            self._enter_nest(tok)
            try:
                expr = self._parse_expr()
                self._expect(")")
                return expr
            finally:
                self._leave_nest()
        if tok.kind == "[":
            self._bump()
            self._enter_nest(tok)
            try:
                elements: list[Expr] = []
                if self._peek().kind != "]":
                    elements.append(self._parse_expr())
                    while self._peek().kind == ",":
                        self._bump()
                        if self._peek().kind == "]":
                            self._fail(self._peek(), "expected an expression")
                        elements.append(self._parse_expr())
                self._expect("]")
                return SliceLit(elements, self._span(tok))
            finally:
                self._leave_nest()
        self._fail(tok, f"expected an expression, found {self._describe(tok)}")

    def _peek(self) -> Tok:
        return self.tokens[self.index]

    def _lookahead(self, offset: int) -> Tok:
        index = self.index + offset
        if index >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[index]

    def _bump(self) -> Tok:
        tok = self.tokens[self.index]
        if tok.kind != "eof":
            self.index += 1
        return tok

    def _expect(self, kind: str) -> Tok:
        tok = self._peek()
        if tok.kind != kind:
            self._fail(tok, f"expected {self._kind_name(kind)}, found {self._describe(tok)}")
        return self._bump()

    def _expect_ident(self) -> Tok:
        tok = self._peek()
        if tok.kind != "ident":
            self._fail(tok, f"expected a name, found {self._describe(tok)}")
        return self._bump()

    def _expect_type_name(self) -> Tok:
        tok = self._peek()
        if tok.kind not in {"ident", "Nat"}:
            self._fail(tok, f"expected a name, found {self._describe(tok)}")
        return self._bump()

    def _type_name(self, tok: Tok) -> str:
        if tok.kind == "Nat":
            return "Nat"
        return tok.value

    def _span(self, tok: Tok) -> Span:
        return Span(self.path, tok.line, tok.column)

    def _enter_nest(self, tok: Tok) -> None:
        self.depth += 1
        if self.depth > MAX_PARSE_DEPTH:
            self._fail(tok, DEPTH_ERROR)

    def _leave_nest(self) -> None:
        self.depth -= 1

    def _is_i32_min_literal(self, tok: Tok) -> bool:
        if tok.kind != "int":
            return False
        digits = tok.value.lstrip("0") or "0"
        return digits == I32_MIN_MAGNITUDE_DIGITS

    def _parse_int(self, tok: Tok, allow_min_magnitude: bool = False) -> int:
        digits = tok.value.lstrip("0") or "0"
        if allow_min_magnitude and digits == I32_MIN_MAGNITUDE_DIGITS:
            return 2147483648
        if len(digits) > len(I32_MAX_DIGITS) or (
            len(digits) == len(I32_MAX_DIGITS) and digits > I32_MAX_DIGITS
        ):
            self._fail(tok, INT_RANGE_ERROR)
        return int(digits)

    def _fail(self, tok: Tok, message: str) -> None:
        raise LocatedError(Diagnostic(self.path, tok.line, tok.column, message))

    def _kind_name(self, kind: str) -> str:
        names = {
            "newline": "newline",
            "indent": "an indented block",
            "dedent": "end of block",
            "eof": "end of file",
            "ident": "a name",
            "in": "'in'",
            "..": "'..'",
        }
        if kind in names:
            return names[kind]
        return f"'{kind}'"

    def _describe(self, tok: Tok) -> str:
        if tok.kind == "eof":
            return "end of file"
        if tok.kind == "newline":
            return "newline"
        if tok.kind == "indent":
            return "an indented block"
        if tok.kind == "dedent":
            return "end of block"
        if tok.kind == "ident":
            return f"name {tok.value}"
        if tok.kind == "int":
            return f"integer {tok.value}"
        if tok.kind == "string":
            return "string"
        if tok.kind == "symbol":
            return f"symbol {tok.value}"
        return f"'{tok.value}'"


def _prescan_notation_arity(tokens: list[Tok]) -> dict[str, int]:
    func_arity: dict[str, int] = {}
    index = 0
    while index < len(tokens):
        tok = tokens[index]
        if (
            tok.kind == "fn"
            and index + 2 < len(tokens)
            and tokens[index + 1].kind == "ident"
            and tokens[index + 2].kind == "("
        ):
            name = tokens[index + 1].value
            arity, next_index = _count_params(tokens, index + 2)
            func_arity[name] = arity
            index = next_index
            continue
        index += 1
    arities: dict[str, int] = {}
    index = 0
    while index + 3 < len(tokens):
        tok = tokens[index]
        if (
            tok.kind == "notation"
            and tokens[index + 1].kind == "string"
            and tokens[index + 2].kind == "=>"
            and tokens[index + 3].kind == "ident"
        ):
            target = tokens[index + 3].value
            if target in func_arity:
                arities[tokens[index + 1].value] = func_arity[target]
            index += 4
            continue
        index += 1
    return arities


def _count_params(tokens: list[Tok], open_index: int) -> tuple[int, int]:
    depth = 0
    commas = 0
    saw_param = False
    index = open_index
    while index < len(tokens):
        kind = tokens[index].kind
        if kind in {"newline", "eof"}:
            return 0, index
        if kind == "(":
            depth += 1
        elif kind == ")":
            depth -= 1
            if depth == 0:
                return (commas + 1 if saw_param else 0), index + 1
        elif depth == 1:
            saw_param = True
            if kind == ",":
                commas += 1
        index += 1
    return 0, index


def parse(text: str, path: str, interface: bool) -> Module:
    old_limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old_limit, 20000))
    try:
        return Parser(lex(text, path), path, interface).parse_module()
    finally:
        sys.setrecursionlimit(old_limit)
