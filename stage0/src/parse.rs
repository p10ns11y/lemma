//! Recursive-descent parser for Lemma source and interface files.

use std::collections::HashMap;

use crate::ast::{
    Callee, EnumDecl, EnumVariant, Expr, Field, Func, Module, NotationDecl, Param, ParseError,
    Quantifier, Span, SpecDecl, SpecKind, Stmt, StructDecl, TypeRef,
};
use crate::lex::lex;
use crate::token::{LexError, Token, TokenKind};

const LOWEST_FIRST: [&[TokenKind]; 7] = [
    &[TokenKind::Iff],
    &[TokenKind::FatArrow],
    &[TokenKind::OrOr],
    &[TokenKind::AndAnd],
    &[
        TokenKind::EqEq,
        TokenKind::NotEq,
        TokenKind::Lt,
        TokenKind::Gt,
        TokenKind::LtEq,
        TokenKind::GtEq,
    ],
    &[TokenKind::Plus, TokenKind::Minus],
    &[TokenKind::Star, TokenKind::Slash, TokenKind::Percent],
];
const MUL_LEVEL: usize = LOWEST_FIRST.len() - 1;
const MAX_PARSE_DEPTH: usize = 256;
const DEPTH_ERROR: &str = "program is nested too deeply";
const I32_MAX_DIGITS: &str = "2147483647";
const I32_MIN_MAGNITUDE_DIGITS: &str = "2147483648";
const INT_RANGE_ERROR: &str = "integer does not fit in i32";

pub fn parse(text: &str, path: &str, interface: bool) -> Result<Module, ParseError> {
    let tokens = lex(text, path).map_err(from_lex)?;
    Parser::new(tokens, path, interface).parse_module()
}

fn from_lex(error: LexError) -> ParseError {
    ParseError {
        path: error.path,
        line: error.line,
        column: error.column,
        message: error.message,
    }
}

struct Parser<'a> {
    tokens: Vec<Token>,
    path: &'a str,
    interface: bool,
    index: usize,
    depth: usize,
    notation_arity: HashMap<String, usize>,
}

impl<'a> Parser<'a> {
    fn new(tokens: Vec<Token>, path: &'a str, interface: bool) -> Self {
        let notation_arity = prescan_notation_arity(&tokens);
        Self {
            tokens,
            path,
            interface,
            index: 0,
            depth: 0,
            notation_arity,
        }
    }

    fn parse_module(&mut self) -> Result<Module, ParseError> {
        let module_tok = self.expect(TokenKind::Module)?;
        let name = self.expect_ident()?;
        self.expect(TokenKind::Newline)?;
        let mut uses = Vec::new();
        let mut allow_escape = false;
        if self.peek().kind == TokenKind::Escapes {
            if self.interface {
                return self.fail(self.peek(), "escapes is only allowed in a source file");
            }
            self.bump();
            self.expect(TokenKind::Newline)?;
            allow_escape = true;
        }
        if self.interface && self.peek().kind == TokenKind::Use {
            return self.fail(self.peek(), "an interface file cannot import a module");
        }
        while self.peek().kind == TokenKind::Use {
            uses.push(self.parse_use()?);
        }
        let mut funcs = Vec::new();
        let mut structs = Vec::new();
        let mut enums = Vec::new();
        let mut specs = Vec::new();
        let mut notations = Vec::new();
        while matches!(
            self.peek().kind,
            TokenKind::Fn
                | TokenKind::Struct
                | TokenKind::Enum
                | TokenKind::Axiom
                | TokenKind::Invariant
                | TokenKind::Notation
        ) {
            match self.peek().kind {
                TokenKind::Fn => funcs.push(self.parse_fn()?),
                TokenKind::Struct => structs.push(self.parse_struct()?),
                TokenKind::Enum => enums.push(self.parse_enum()?),
                TokenKind::Notation => notations.push(self.parse_notation()?),
                TokenKind::Axiom | TokenKind::Invariant => specs.push(self.parse_spec()?),
                other => {
                    return self.fail(
                        self.peek(),
                        &format!("expected a declaration, found {}", describe_kind(other, self.peek())),
                    );
                }
            }
        }
        if self.peek().kind == TokenKind::Use {
            return self.fail(self.peek(), "use must come before functions");
        }
        if self.peek().kind != TokenKind::Eof {
            let found = describe(self.peek());
            return self.fail(
                self.peek(),
                &format!("expected a declaration, found {found}"),
            );
        }
        Ok(Module {
            name: name.lexeme.clone(),
            name_span: self.span(&name),
            uses,
            funcs,
            span: self.span(&module_tok),
            path: self.path.to_string(),
            structs,
            enums,
            specs,
            notations,
            allow_escape,
        })
    }

    fn parse_notation(&mut self) -> Result<NotationDecl, ParseError> {
        let notation_tok = self.expect(TokenKind::Notation)?;
        if !self.interface {
            return self.fail(&notation_tok, "notation is only allowed in an interface file");
        }
        let symbol = self.expect(TokenKind::String)?;
        self.expect(TokenKind::FatArrow)?;
        let target = self.expect_ident()?;
        self.expect(TokenKind::Newline)?;
        Ok(NotationDecl {
            symbol: symbol.lexeme,
            target: target.lexeme.clone(),
            span: self.span(&notation_tok),
            target_span: self.span(&target),
        })
    }

    fn parse_struct(&mut self) -> Result<StructDecl, ParseError> {
        let struct_tok = self.expect(TokenKind::Struct)?;
        let name = self.expect_ident()?;
        self.expect(TokenKind::Newline)?;
        self.expect(TokenKind::Indent)?;
        let mut fields = Vec::new();
        while !matches!(self.peek().kind, TokenKind::Dedent | TokenKind::Eof) {
            let field_name = self.expect_ident()?;
            self.expect(TokenKind::Colon)?;
            let field_type = self.parse_type()?;
            self.expect(TokenKind::Newline)?;
            fields.push(Field {
                name: field_name.lexeme.clone(),
                ty: field_type,
                span: self.span(&field_name),
            });
        }
        if fields.is_empty() {
            return self.fail(
                self.peek(),
                &format!("struct {} needs at least one field", name.lexeme),
            );
        }
        self.expect(TokenKind::Dedent)?;
        Ok(StructDecl {
            name: name.lexeme.clone(),
            fields,
            span: self.span(&struct_tok),
            name_span: self.span(&name),
        })
    }

    fn parse_enum(&mut self) -> Result<EnumDecl, ParseError> {
        let enum_tok = self.expect(TokenKind::Enum)?;
        let name = self.expect_ident()?;
        self.expect(TokenKind::Newline)?;
        self.expect(TokenKind::Indent)?;
        let mut variants = Vec::new();
        while !matches!(self.peek().kind, TokenKind::Dedent | TokenKind::Eof) {
            let variant = self.expect_ident()?;
            self.expect(TokenKind::Newline)?;
            variants.push(EnumVariant {
                name: variant.lexeme.clone(),
                span: self.span(&variant),
            });
        }
        if variants.is_empty() {
            return self.fail(
                self.peek(),
                &format!("enum {} needs at least one variant", name.lexeme),
            );
        }
        self.expect(TokenKind::Dedent)?;
        Ok(EnumDecl {
            name: name.lexeme.clone(),
            variants,
            span: self.span(&enum_tok),
            name_span: self.span(&name),
        })
    }

    fn parse_spec(&mut self) -> Result<SpecDecl, ParseError> {
        let kind_tok = self.bump();
        let kind = match kind_tok.kind {
            TokenKind::Axiom => SpecKind::Axiom,
            TokenKind::Invariant => SpecKind::Invariant,
            _ => {
                return self.fail(&kind_tok, "expected a declaration");
            }
        };
        let name = self.expect_ident()?;
        if matches!(self.peek().kind, TokenKind::Colon | TokenKind::ColonEq) {
            self.bump();
        } else {
            let found = describe(self.peek());
            return self.fail(
                self.peek(),
                &format!("expected ':' or ':=', found {found}"),
            );
        }
        let mut params = Vec::new();
        let mut quantifier = Quantifier::None;
        let mut quant_tok = None;
        if matches!(self.peek().kind, TokenKind::Forall | TokenKind::Exists)
            && self.lookahead(1).kind == TokenKind::Ident
            && self.lookahead(2).kind == TokenKind::Colon
        {
            let tok = self.bump();
            quantifier = match tok.kind {
                TokenKind::Forall => Quantifier::Forall,
                TokenKind::Exists => Quantifier::Exists,
                _ => Quantifier::None,
            };
            params.push(self.parse_param()?);
            while self.peek().kind == TokenKind::Comma {
                self.bump();
                params.push(self.parse_param()?);
            }
            self.expect(TokenKind::Dot)?;
            quant_tok = Some(tok);
        }
        let body = if let Some(tok) = quant_tok.as_ref() {
            self.enter_nest(tok)?;
            let parsed = self.parse_expr(0);
            self.leave_nest();
            parsed?
        } else {
            self.parse_expr(0)?
        };
        self.expect(TokenKind::Newline)?;
        Ok(SpecDecl {
            kind,
            name: name.lexeme.clone(),
            params,
            body,
            span: self.span(&kind_tok),
            name_span: self.span(&name),
            quantifier,
        })
    }

    fn parse_use(&mut self) -> Result<(String, Span), ParseError> {
        self.expect(TokenKind::Use)?;
        let name = self.expect_ident()?;
        self.expect(TokenKind::Newline)?;
        Ok((name.lexeme.clone(), self.span(&name)))
    }

    fn parse_fn(&mut self) -> Result<Func, ParseError> {
        let fn_tok = self.expect(TokenKind::Fn)?;
        let name = self.expect_ident()?;
        self.expect(TokenKind::LParen)?;
        let params = self.parse_params()?;
        self.expect(TokenKind::Arrow)?;
        let ret = self.parse_type()?;
        self.expect(TokenKind::Newline)?;
        let mut decreases = None;
        let mut body = None;
        if self.peek().kind == TokenKind::Indent {
            if self.interface {
                return self.fail(self.peek(), "an interface file cannot give a function a body");
            }
            let indent = self.bump();
            self.enter_nest(&indent)?;
            if self.peek().kind == TokenKind::Decreases {
                self.bump();
                match self.parse_expr(0) {
                    Ok(expr) => decreases = Some(expr),
                    Err(err) => {
                        self.leave_nest();
                        return Err(err);
                    }
                }
                if let Err(err) = self.expect(TokenKind::Newline) {
                    self.leave_nest();
                    return Err(err);
                }
            }
            let parsed = self.parse_stmts();
            self.leave_nest();
            body = Some(parsed?);
            self.expect(TokenKind::Dedent)?;
        } else if !self.interface {
            return self.fail(
                self.peek(),
                &format!("function {} needs a body", name.lexeme),
            );
        }
        Ok(Func {
            name: name.lexeme.clone(),
            params,
            ret,
            body,
            span: self.span(&fn_tok),
            name_span: self.span(&name),
            decreases,
        })
    }

    fn parse_params(&mut self) -> Result<Vec<Param>, ParseError> {
        let mut params = Vec::new();
        if self.peek().kind != TokenKind::RParen {
            params.push(self.parse_param()?);
            while self.peek().kind == TokenKind::Comma {
                self.bump();
                if self.peek().kind == TokenKind::RParen {
                    return self.fail(self.peek(), "expected a parameter");
                }
                params.push(self.parse_param()?);
            }
        }
        self.expect(TokenKind::RParen)?;
        Ok(params)
    }

    fn parse_param(&mut self) -> Result<Param, ParseError> {
        let name = self.expect_ident()?;
        self.expect(TokenKind::Colon)?;
        Ok(Param {
            name: name.lexeme.clone(),
            ty: self.parse_type()?,
            span: self.span(&name),
        })
    }

    fn parse_type(&mut self) -> Result<TypeRef, ParseError> {
        let mut is_slice = false;
        let mut is_option = false;
        if self.peek().kind == TokenKind::Question {
            self.bump();
            is_option = true;
        }
        if self.peek().kind == TokenKind::LBracket {
            self.bump();
            self.expect(TokenKind::RBracket)?;
            is_slice = true;
        }
        if is_option && is_slice {
            return self.fail(self.peek(), "option of a slice is not allowed");
        }
        let name = self.expect_type_name()?;
        let next = self.lookahead(1);
        if self.peek().kind == TokenKind::Dot
            && matches!(next.kind, TokenKind::Ident | TokenKind::Nat)
            && next.line == self.peek().line
            && next.column == self.peek().column + 1
        {
            self.bump();
            let member = self.expect_type_name()?;
            return Ok(TypeRef {
                name: type_name(&member),
                span: self.span(&member),
                is_slice,
                module: Some(type_name(&name)),
                is_option,
            });
        }
        Ok(TypeRef {
            name: type_name(&name),
            span: self.span(&name),
            is_slice,
            module: None,
            is_option,
        })
    }

    fn parse_stmts(&mut self) -> Result<Vec<Stmt>, ParseError> {
        let mut stmts = Vec::new();
        while !matches!(self.peek().kind, TokenKind::Dedent | TokenKind::Eof) {
            stmts.push(self.parse_stmt()?);
        }
        if stmts.is_empty() {
            return self.fail(self.peek(), "expected a statement");
        }
        Ok(stmts)
    }

    fn parse_stmt(&mut self) -> Result<Stmt, ParseError> {
        match self.peek().kind {
            TokenKind::Let => self.parse_let(),
            TokenKind::Return => self.parse_return(),
            TokenKind::If => self.parse_if(),
            TokenKind::While => self.parse_while(),
            TokenKind::Forever => self.parse_forever(),
            TokenKind::Escape => self.parse_escape(),
            TokenKind::Else => self.fail(self.peek(), "else without if"),
            TokenKind::Ident if self.lookahead(1).kind == TokenKind::Eq => self.parse_assign(),
            _ => {
                let expr = self.parse_expr(0)?;
                match &expr {
                    Expr::Call { span, .. } => {
                        let span = span.clone();
                        self.expect(TokenKind::Newline)?;
                        Ok(Stmt::Expr { expr, span })
                    }
                    _ => self.fail(self.peek(), "expected a function call"),
                }
            }
        }
    }

    fn parse_let(&mut self) -> Result<Stmt, ParseError> {
        self.expect(TokenKind::Let)?;
        let name = self.expect_ident()?;
        let mut ty = None;
        let mut init = None;
        if self.peek().kind == TokenKind::Colon {
            self.bump();
            ty = Some(self.parse_type()?);
        }
        if matches!(self.peek().kind, TokenKind::Eq | TokenKind::ColonEq) {
            self.bump();
            init = Some(self.parse_expr(0)?);
        }
        if ty.is_none() && init.is_none() {
            return self.fail(self.peek(), "let needs a type or a value");
        }
        self.expect(TokenKind::Newline)?;
        Ok(Stmt::Let {
            name: name.lexeme.clone(),
            ty,
            init,
            span: self.span(&name),
        })
    }

    fn parse_assign(&mut self) -> Result<Stmt, ParseError> {
        let name = self.expect_ident()?;
        self.expect(TokenKind::Eq)?;
        let expr = self.parse_expr(0)?;
        self.expect(TokenKind::Newline)?;
        Ok(Stmt::Assign {
            name: name.lexeme.clone(),
            expr,
            span: self.span(&name),
        })
    }

    fn parse_return(&mut self) -> Result<Stmt, ParseError> {
        let ret_tok = self.expect(TokenKind::Return)?;
        let expr = self.parse_expr(0)?;
        self.expect(TokenKind::Newline)?;
        Ok(Stmt::Return {
            expr,
            span: self.span(&ret_tok),
        })
    }

    fn parse_if(&mut self) -> Result<Stmt, ParseError> {
        let if_tok = self.expect(TokenKind::If)?;
        let cond = self.parse_expr(0)?;
        self.expect(TokenKind::Newline)?;
        let then_indent = self.expect(TokenKind::Indent)?;
        self.enter_nest(&then_indent)?;
        let then_parsed = self.parse_stmts();
        self.leave_nest();
        let then_body = then_parsed?;
        self.expect(TokenKind::Dedent)?;
        let mut else_body = None;
        if self.peek().kind == TokenKind::Else {
            self.bump();
            self.expect(TokenKind::Newline)?;
            let else_indent = self.expect(TokenKind::Indent)?;
            self.enter_nest(&else_indent)?;
            let else_parsed = self.parse_stmts();
            self.leave_nest();
            else_body = Some(else_parsed?);
            self.expect(TokenKind::Dedent)?;
        }
        Ok(Stmt::If {
            cond,
            then_body,
            else_body,
            span: self.span(&if_tok),
        })
    }

    fn parse_while(&mut self) -> Result<Stmt, ParseError> {
        let while_tok = self.expect(TokenKind::While)?;
        let cond = self.parse_expr(0)?;
        self.expect(TokenKind::Newline)?;
        let indent = self.expect(TokenKind::Indent)?;
        self.enter_nest(&indent)?;
        let parsed = self.parse_stmts();
        self.leave_nest();
        let body = parsed?;
        self.expect(TokenKind::Dedent)?;
        Ok(Stmt::While {
            cond,
            body,
            span: self.span(&while_tok),
        })
    }

    fn parse_forever(&mut self) -> Result<Stmt, ParseError> {
        let tok = self.expect(TokenKind::Forever)?;
        self.expect(TokenKind::Newline)?;
        let indent = self.expect(TokenKind::Indent)?;
        self.enter_nest(&indent)?;
        let parsed = self.parse_stmts();
        self.leave_nest();
        let body = parsed?;
        self.expect(TokenKind::Dedent)?;
        Ok(Stmt::Forever {
            body,
            span: self.span(&tok),
        })
    }

    fn parse_escape(&mut self) -> Result<Stmt, ParseError> {
        let tok = self.expect(TokenKind::Escape)?;
        if self.peek().kind != TokenKind::String {
            return self.fail(self.peek(), "escape needs a reason string");
        }
        let reason = self.bump();
        if reason.lexeme.is_empty() {
            return self.fail(&reason, "escape needs a reason string");
        }
        if reason.lexeme.contains("*/") {
            return self.fail(&reason, "escape reason cannot contain */");
        }
        if reason
            .lexeme
            .chars()
            .any(|ch| (ch as u32) < 32 || ch == '\u{7f}')
        {
            return self.fail(&reason, "escape reason cannot contain a control character");
        }
        self.expect(TokenKind::Newline)?;
        let indent = self.expect(TokenKind::Indent)?;
        self.enter_nest(&indent)?;
        let parsed = self.parse_stmts();
        self.leave_nest();
        let body = parsed?;
        self.expect(TokenKind::Dedent)?;
        Ok(Stmt::Escape {
            reason: reason.lexeme,
            body,
            span: self.span(&tok),
        })
    }

    fn parse_expr(&mut self, level: usize) -> Result<Expr, ParseError> {
        if level >= LOWEST_FIRST.len() {
            return self.parse_unary();
        }
        let mut left = self.parse_expr(level + 1)?;
        let operators = LOWEST_FIRST[level];
        while operators.contains(&self.peek().kind)
            || (level == MUL_LEVEL && self.infix_notation(self.peek()))
        {
            let op = self.bump();
            if op.kind == TokenKind::Symbol && !self.interface {
                return self.fail(&op, "notation is only allowed in an interface file");
            }
            let right = self.parse_expr(level + 1)?;
            left = if op.kind == TokenKind::Symbol {
                Expr::NotationInfix {
                    symbol: op.lexeme.clone(),
                    left: Box::new(left),
                    right: Box::new(right),
                    span: self.span(&op),
                }
            } else {
                Expr::Binary {
                    op: op.kind.as_str().to_string(),
                    left: Box::new(left),
                    right: Box::new(right),
                    span: self.span(&op),
                }
            };
        }
        Ok(left)
    }

    fn parse_unary(&mut self) -> Result<Expr, ParseError> {
        if matches!(self.peek().kind, TokenKind::Bang | TokenKind::Minus) {
            let op = self.bump();
            self.enter_nest(&op)?;
            let parsed = if op.kind == TokenKind::Minus && is_i32_min_literal(self.peek()) {
                let tok = self.bump();
                Ok(Expr::IntLit {
                    value: canonical_int(&tok.lexeme),
                    span: self.span(&tok),
                })
            } else {
                self.parse_unary()
            };
            self.leave_nest();
            let expr = parsed?;
            return Ok(Expr::Unary {
                op: op.kind.as_str().to_string(),
                expr: Box::new(expr),
                span: self.span(&op),
            });
        }
        if self.peek().kind == TokenKind::Symbol {
            let op = self.bump();
            if !self.interface {
                return self.fail(&op, "notation is only allowed in an interface file");
            }
            let arity = self.notation_arity.get(&op.lexeme).copied();
            if arity == Some(0) {
                return Ok(Expr::NotationAtom {
                    symbol: op.lexeme.clone(),
                    span: self.span(&op),
                });
            }
            if arity == Some(2) {
                if expr_start(self.peek().kind) {
                    return self.fail(
                        &op,
                        &format!("infix notation {} needs a left operand", op.lexeme),
                    );
                }
                return Ok(Expr::NotationAtom {
                    symbol: op.lexeme.clone(),
                    span: self.span(&op),
                });
            }
            if expr_start(self.peek().kind) {
                self.enter_nest(&op)?;
                let parsed = self.parse_unary();
                self.leave_nest();
                let expr = parsed?;
                return Ok(Expr::NotationPrefix {
                    symbol: op.lexeme.clone(),
                    expr: Box::new(expr),
                    span: self.span(&op),
                });
            }
            return Ok(Expr::NotationAtom {
                symbol: op.lexeme.clone(),
                span: self.span(&op),
            });
        }
        if fold_op(self.peek().kind).is_some() {
            return self.parse_fold();
        }
        self.parse_postfix()
    }

    fn parse_fold(&mut self) -> Result<Expr, ParseError> {
        let op = self.bump();
        let op_name = fold_op(op.kind).expect("fold operator");
        self.enter_nest(&op)?;
        let parsed = (|| {
            let name = self.expect_ident()?;
            self.expect(TokenKind::In)?;
            let domain = self.parse_domain()?;
            self.expect(TokenKind::Comma)?;
            let body = self.parse_expr(0)?;
            Ok(Expr::Fold {
                op: op_name.to_string(),
                name: name.lexeme.clone(),
                domain: Box::new(domain),
                body: Box::new(body),
                span: self.span(&op),
                name_span: self.span(&name),
            })
        })();
        self.leave_nest();
        parsed
    }

    fn parse_domain(&mut self) -> Result<Expr, ParseError> {
        let start = self.parse_expr(0)?;
        if self.peek().kind == TokenKind::DotDot {
            let dots = self.bump();
            let end = self.parse_expr(0)?;
            return Ok(Expr::Range {
                start: Box::new(start),
                end: Box::new(end),
                span: self.span(&dots),
            });
        }
        Ok(start)
    }

    fn infix_notation(&self, tok: &Token) -> bool {
        if tok.kind != TokenKind::Symbol {
            return false;
        }
        match self.notation_arity.get(&tok.lexeme) {
            None => true,
            Some(arity) => *arity == 2,
        }
    }

    fn parse_postfix(&mut self) -> Result<Expr, ParseError> {
        let mut expr = self.parse_primary()?;
        loop {
            if self.peek().kind == TokenKind::Dot {
                self.bump();
                let field = self.expect_ident()?;
                if self.peek().kind == TokenKind::LParen {
                    if let Expr::Name { name, span } = &expr {
                        let lparen = self.bump();
                        self.enter_nest(&lparen)?;
                        let parsed = self.parse_args();
                        self.leave_nest();
                        let args = parsed?;
                        expr = Expr::Call {
                            callee: Callee::Select {
                                module: name.clone(),
                                name: field.lexeme.clone(),
                                span: self.span(&field),
                            },
                            args,
                            span: span.clone(),
                        };
                        continue;
                    }
                }
                if self.peek().kind == TokenKind::LBrace {
                    if let Expr::Name { name, span } = &expr {
                        let brace = self.bump();
                        self.enter_nest(&brace)?;
                        let parsed = self.parse_struct_fields();
                        self.leave_nest();
                        let fields = parsed?;
                        expr = Expr::StructLit {
                            module: Some(name.clone()),
                            name: field.lexeme.clone(),
                            fields,
                            span: span.clone(),
                        };
                        continue;
                    }
                }
                expr = Expr::FieldAccess {
                    target: Box::new(expr),
                    field: field.lexeme.clone(),
                    span: self.span(&field),
                };
                continue;
            }
            if self.peek().kind == TokenKind::LParen {
                let span = match &expr {
                    Expr::Name { span, .. } => span.clone(),
                    _ => return self.fail(self.peek(), "expected a function name"),
                };
                let name = match &expr {
                    Expr::Name { name, .. } => name.clone(),
                    _ => return self.fail(self.peek(), "expected a function name"),
                };
                let lparen = self.bump();
                self.enter_nest(&lparen)?;
                let parsed = self.parse_args();
                self.leave_nest();
                let args = parsed?;
                expr = Expr::Call {
                    callee: Callee::Name { name, span: span.clone() },
                    args,
                    span,
                };
                continue;
            }
            if self.peek().kind == TokenKind::LBrace {
                let (name, span) = match &expr {
                    Expr::Name { name, span } => (name.clone(), span.clone()),
                    _ => return self.fail(self.peek(), "expected a struct name"),
                };
                let brace = self.bump();
                self.enter_nest(&brace)?;
                let parsed = self.parse_struct_fields();
                self.leave_nest();
                let fields = parsed?;
                expr = Expr::StructLit {
                    module: None,
                    name,
                    fields,
                    span,
                };
                continue;
            }
            if self.peek().kind == TokenKind::LBracket {
                let bracket = self.bump();
                self.enter_nest(&bracket)?;
                let parsed = self.parse_expr(0);
                let closed = self.expect(TokenKind::RBracket);
                self.leave_nest();
                let index = parsed?;
                closed?;
                expr = Expr::Index {
                    target: Box::new(expr),
                    index: Box::new(index),
                    span: self.span(&bracket),
                };
                continue;
            }
            break;
        }
        Ok(expr)
    }

    fn parse_struct_fields(&mut self) -> Result<Vec<(String, Expr, Span)>, ParseError> {
        let mut fields = Vec::new();
        if self.peek().kind != TokenKind::RBrace {
            fields.push(self.parse_struct_field()?);
            while self.peek().kind == TokenKind::Comma {
                self.bump();
                if self.peek().kind == TokenKind::RBrace {
                    return self.fail(self.peek(), "expected a field");
                }
                fields.push(self.parse_struct_field()?);
            }
        }
        self.expect(TokenKind::RBrace)?;
        Ok(fields)
    }

    fn parse_struct_field(&mut self) -> Result<(String, Expr, Span), ParseError> {
        let name = self.expect_ident()?;
        self.expect(TokenKind::Colon)?;
        let value = self.parse_expr(0)?;
        Ok((name.lexeme.clone(), value, self.span(&name)))
    }

    fn parse_args(&mut self) -> Result<Vec<Expr>, ParseError> {
        let mut args = Vec::new();
        if self.peek().kind != TokenKind::RParen {
            args.push(self.parse_expr(0)?);
            while self.peek().kind == TokenKind::Comma {
                self.bump();
                if self.peek().kind == TokenKind::RParen {
                    return self.fail(self.peek(), "expected an expression");
                }
                args.push(self.parse_expr(0)?);
            }
        }
        self.expect(TokenKind::RParen)?;
        Ok(args)
    }

    fn parse_slice_elements(&mut self) -> Result<Vec<Expr>, ParseError> {
        let mut elements = Vec::new();
        if self.peek().kind != TokenKind::RBracket {
            elements.push(self.parse_expr(0)?);
            while self.peek().kind == TokenKind::Comma {
                self.bump();
                if self.peek().kind == TokenKind::RBracket {
                    return self.fail(self.peek(), "expected an expression");
                }
                elements.push(self.parse_expr(0)?);
            }
        }
        self.expect(TokenKind::RBracket)?;
        Ok(elements)
    }

    fn parse_primary(&mut self) -> Result<Expr, ParseError> {
        let tok = self.peek().clone();
        match tok.kind {
            TokenKind::Int => {
                self.bump();
                let value = canonical_int(&tok.lexeme);
                if !fits_i32(&value) {
                    return self.fail(&tok, INT_RANGE_ERROR);
                }
                Ok(Expr::IntLit {
                    value,
                    span: self.span(&tok),
                })
            }
            TokenKind::String => {
                self.bump();
                Ok(Expr::StringLit {
                    value: tok.lexeme.clone(),
                    span: self.span(&tok),
                })
            }
            TokenKind::True => {
                self.bump();
                Ok(Expr::BoolLit {
                    value: true,
                    span: self.span(&tok),
                })
            }
            TokenKind::False => {
                self.bump();
                Ok(Expr::BoolLit {
                    value: false,
                    span: self.span(&tok),
                })
            }
            TokenKind::NoneKw => {
                self.bump();
                Ok(Expr::NoneLit {
                    span: self.span(&tok),
                })
            }
            TokenKind::Ident => {
                self.bump();
                Ok(Expr::Name {
                    name: tok.lexeme.clone(),
                    span: self.span(&tok),
                })
            }
            TokenKind::Symbol => {
                self.bump();
                if !self.interface {
                    return self.fail(&tok, "notation is only allowed in an interface file");
                }
                Ok(Expr::NotationAtom {
                    symbol: tok.lexeme.clone(),
                    span: self.span(&tok),
                })
            }
            TokenKind::LParen => {
                self.bump();
                self.enter_nest(&tok)?;
                let parsed = self.parse_expr(0);
                let closed = self.expect(TokenKind::RParen);
                self.leave_nest();
                let expr = parsed?;
                closed?;
                Ok(expr)
            }
            TokenKind::LBracket => {
                self.bump();
                self.enter_nest(&tok)?;
                let parsed = self.parse_slice_elements();
                self.leave_nest();
                let elements = parsed?;
                Ok(Expr::SliceLit {
                    elements,
                    span: self.span(&tok),
                })
            }
            _ => {
                let found = describe(&tok);
                self.fail(&tok, &format!("expected an expression, found {found}"))
            }
        }
    }

    fn peek(&self) -> &Token {
        &self.tokens[self.index]
    }

    fn lookahead(&self, offset: usize) -> &Token {
        let index = self.index + offset;
        if index >= self.tokens.len() {
            self.tokens.last().expect("token list ends with eof")
        } else {
            &self.tokens[index]
        }
    }

    fn bump(&mut self) -> Token {
        let tok = self.tokens[self.index].clone();
        if tok.kind != TokenKind::Eof {
            self.index += 1;
        }
        tok
    }

    fn expect(&mut self, kind: TokenKind) -> Result<Token, ParseError> {
        if self.peek().kind != kind {
            let found = describe(self.peek());
            return self.fail(
                self.peek(),
                &format!("expected {}, found {found}", kind_name(kind)),
            );
        }
        Ok(self.bump())
    }

    fn expect_ident(&mut self) -> Result<Token, ParseError> {
        if self.peek().kind != TokenKind::Ident {
            let found = describe(self.peek());
            return self.fail(self.peek(), &format!("expected a name, found {found}"));
        }
        Ok(self.bump())
    }

    fn expect_type_name(&mut self) -> Result<Token, ParseError> {
        if !matches!(self.peek().kind, TokenKind::Ident | TokenKind::Nat) {
            let found = describe(self.peek());
            return self.fail(self.peek(), &format!("expected a name, found {found}"));
        }
        Ok(self.bump())
    }

    fn span(&self, tok: &Token) -> Span {
        Span {
            path: self.path.to_string(),
            line: tok.line,
            column: tok.column,
        }
    }

    fn enter_nest(&mut self, tok: &Token) -> Result<(), ParseError> {
        if self.depth + 1 > MAX_PARSE_DEPTH {
            return self.fail(tok, DEPTH_ERROR);
        }
        self.depth += 1;
        Ok(())
    }

    fn leave_nest(&mut self) {
        self.depth -= 1;
    }

    fn fail<T>(&self, tok: &Token, message: &str) -> Result<T, ParseError> {
        Err(ParseError {
            path: self.path.to_string(),
            line: tok.line,
            column: tok.column,
            message: message.to_string(),
        })
    }
}

fn expr_start(kind: TokenKind) -> bool {
    matches!(
        kind,
        TokenKind::Int
            | TokenKind::String
            | TokenKind::True
            | TokenKind::False
            | TokenKind::Ident
            | TokenKind::LParen
            | TokenKind::LBracket
            | TokenKind::Bang
            | TokenKind::Minus
            | TokenKind::Symbol
            | TokenKind::Sum
            | TokenKind::Prod
            | TokenKind::Forall
            | TokenKind::Exists
            | TokenKind::Max
            | TokenKind::Min
            | TokenKind::First
            | TokenKind::NoneKw
    )
}

fn fold_op(kind: TokenKind) -> Option<&'static str> {
    match kind {
        TokenKind::Sum => Some("sum"),
        TokenKind::Prod => Some("prod"),
        TokenKind::Forall => Some("forall"),
        TokenKind::Exists => Some("exists"),
        TokenKind::Max => Some("max"),
        TokenKind::Min => Some("min"),
        TokenKind::First => Some("first"),
        _ => None,
    }
}

fn type_name(tok: &Token) -> String {
    if tok.kind == TokenKind::Nat {
        "Nat".to_string()
    } else {
        tok.lexeme.clone()
    }
}

fn kind_name(kind: TokenKind) -> String {
    match kind {
        TokenKind::Newline => "newline".to_string(),
        TokenKind::Indent => "an indented block".to_string(),
        TokenKind::Dedent => "end of block".to_string(),
        TokenKind::Eof => "end of file".to_string(),
        TokenKind::Ident => "a name".to_string(),
        other => format!("'{}'", other.as_str()),
    }
}

fn describe(tok: &Token) -> String {
    describe_kind(tok.kind, tok)
}

fn describe_kind(kind: TokenKind, tok: &Token) -> String {
    match kind {
        TokenKind::Eof => "end of file".to_string(),
        TokenKind::Newline => "newline".to_string(),
        TokenKind::Indent => "an indented block".to_string(),
        TokenKind::Dedent => "end of block".to_string(),
        TokenKind::Ident => format!("name {}", tok.lexeme),
        TokenKind::Int => format!("integer {}", tok.lexeme),
        TokenKind::String => "string".to_string(),
        TokenKind::Symbol => format!("symbol {}", tok.lexeme),
        _ => format!("'{}'", tok.lexeme),
    }
}

fn canonical_int(digits: &str) -> String {
    let trimmed = digits.trim_start_matches('0');
    if trimmed.is_empty() {
        "0".to_string()
    } else {
        trimmed.to_string()
    }
}

fn fits_i32(digits: &str) -> bool {
    digits.len() < I32_MAX_DIGITS.len()
        || (digits.len() == I32_MAX_DIGITS.len() && digits <= I32_MAX_DIGITS)
}

fn is_i32_min_literal(tok: &Token) -> bool {
    tok.kind == TokenKind::Int && canonical_int(&tok.lexeme) == I32_MIN_MAGNITUDE_DIGITS
}

fn prescan_notation_arity(tokens: &[Token]) -> HashMap<String, usize> {
    let mut func_arity = HashMap::new();
    let mut index = 0;
    while index < tokens.len() {
        let tok = &tokens[index];
        if tok.kind == TokenKind::Fn
            && index + 2 < tokens.len()
            && tokens[index + 1].kind == TokenKind::Ident
            && tokens[index + 2].kind == TokenKind::LParen
        {
            let (arity, next_index) = count_params(tokens, index + 2);
            func_arity.insert(tokens[index + 1].lexeme.clone(), arity);
            index = next_index;
            continue;
        }
        index += 1;
    }
    let mut arities = HashMap::new();
    index = 0;
    while index + 3 < tokens.len() {
        let tok = &tokens[index];
        if tok.kind == TokenKind::Notation
            && tokens[index + 1].kind == TokenKind::String
            && tokens[index + 2].kind == TokenKind::FatArrow
            && tokens[index + 3].kind == TokenKind::Ident
        {
            let target = &tokens[index + 3].lexeme;
            if let Some(arity) = func_arity.get(target) {
                arities.insert(tokens[index + 1].lexeme.clone(), *arity);
            }
            index += 4;
            continue;
        }
        index += 1;
    }
    arities
}

fn count_params(tokens: &[Token], open_index: usize) -> (usize, usize) {
    let mut depth = 0usize;
    let mut commas = 0usize;
    let mut saw_param = false;
    let mut index = open_index;
    while index < tokens.len() {
        match tokens[index].kind {
            TokenKind::Newline | TokenKind::Eof => return (0, index),
            TokenKind::LParen => depth += 1,
            TokenKind::RParen => {
                depth -= 1;
                if depth == 0 {
                    return (if saw_param { commas + 1 } else { 0 }, index + 1);
                }
            }
            _ if depth == 1 => {
                saw_param = true;
                if tokens[index].kind == TokenKind::Comma {
                    commas += 1;
                }
            }
            _ => {}
        }
        index += 1;
    }
    (0, index)
}
