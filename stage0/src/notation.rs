//! Notation declaration and form checks used by `lemma0 parse`.

use std::collections::{HashMap, HashSet};

use crate::ast::{Expr, Module, NotationDecl, ParseError, Span};
use crate::lex::lex;
use crate::symbols::is_notation_symbol;
use crate::token::TokenKind;

pub fn check_parse_notations(module: &Module) -> Option<ParseError> {
    let mut arities = HashMap::new();
    let mut seen = HashSet::new();
    let func_arity: HashMap<&str, usize> = module
        .funcs
        .iter()
        .map(|func| (func.name.as_str(), func.params.len()))
        .collect();
    for decl in &module.notations {
        if let Some(error) = check_decl(module, decl, &seen, &func_arity, &mut arities) {
            return Some(error);
        }
        seen.insert(decl.symbol.clone());
    }
    for spec in &module.specs {
        if let Some(error) = check_expr(&spec.body, &arities) {
            return Some(error);
        }
    }
    None
}

fn check_decl(
    module: &Module,
    decl: &NotationDecl,
    seen: &HashSet<String>,
    func_arity: &HashMap<&str, usize>,
    arities: &mut HashMap<String, usize>,
) -> Option<ParseError> {
    if decl.symbol.is_empty() {
        return Some(error_at(&decl.span, "notation symbol is empty"));
    }
    if seen.contains(&decl.symbol) {
        return Some(error_at(
            &decl.span,
            &format!("notation {} is already defined", decl.symbol),
        ));
    }
    let tokens = match lex(&decl.symbol, &module.path) {
        Ok(tokens) => tokens
            .into_iter()
            .filter(|token| {
                !matches!(
                    token.kind,
                    TokenKind::Newline | TokenKind::Eof | TokenKind::Indent | TokenKind::Dedent
                )
            })
            .collect::<Vec<_>>(),
        Err(_) => Vec::new(),
    };
    if tokens.len() != 1 || tokens[0].kind != TokenKind::Symbol || tokens[0].lexeme != decl.symbol {
        return Some(error_at(
            &decl.span,
            &format!(
                "notation symbol {} is not a single operator symbol",
                decl.symbol
            ),
        ));
    }
    if !is_notation_symbol(&decl.symbol) {
        return Some(error_at(
            &decl.span,
            &format!(
                "notation symbol {} is not in the LaTeX allowlist",
                decl.symbol
            ),
        ));
    }
    let Some(arity) = func_arity.get(decl.target.as_str()).copied() else {
        return Some(error_at(
            &decl.target_span,
            &format!("unknown function {}", decl.target),
        ));
    };
    if !matches!(arity, 0..=2) {
        return Some(error_at(
            &decl.target_span,
            &format!(
                "notation {} needs a target with 0, 1, or 2 parameters, found {arity}",
                decl.symbol
            ),
        ));
    }
    arities.insert(decl.symbol.clone(), arity);
    None
}

fn check_expr(expr: &Expr, arities: &HashMap<String, usize>) -> Option<ParseError> {
    let mut stack = vec![expr];
    while let Some(node) = stack.pop() {
        match node {
            Expr::IntLit { .. }
            | Expr::BoolLit { .. }
            | Expr::StringLit { .. }
            | Expr::Name { .. }
            | Expr::NoneLit { .. } => {}
            Expr::Range { start, end, .. } => {
                stack.push(end);
                stack.push(start);
            }
            Expr::Fold { domain, body, .. } => {
                stack.push(body);
                stack.push(domain);
            }
            Expr::Unary { expr, .. } => stack.push(expr),
            Expr::Binary { left, right, .. } => {
                stack.push(right);
                stack.push(left);
            }
            Expr::Call { args, .. } => {
                for arg in args.iter().rev() {
                    stack.push(arg);
                }
            }
            Expr::FieldAccess { target, .. } => stack.push(target),
            Expr::StructLit { fields, .. } => {
                for (_, value, _) in fields.iter().rev() {
                    stack.push(value);
                }
            }
            Expr::SliceLit { elements, .. } => {
                for elem in elements.iter().rev() {
                    stack.push(elem);
                }
            }
            Expr::Index { target, index, .. } => {
                stack.push(index);
                stack.push(target);
            }
            Expr::NotationAtom { symbol, span } => {
                if let Some(error) = check_form(symbol, span, 0, arities) {
                    return Some(error);
                }
            }
            Expr::NotationPrefix { symbol, expr, span } => {
                if let Some(error) = check_form(symbol, span, 1, arities) {
                    return Some(error);
                }
                stack.push(expr);
            }
            Expr::NotationInfix {
                symbol,
                left,
                right,
                span,
            } => {
                if let Some(error) = check_form(symbol, span, 2, arities) {
                    return Some(error);
                }
                stack.push(right);
                stack.push(left);
            }
        }
    }
    None
}

fn check_form(
    symbol: &str,
    span: &Span,
    form_arity: usize,
    arities: &HashMap<String, usize>,
) -> Option<ParseError> {
    let Some(wanted) = arities.get(symbol).copied() else {
        return Some(error_at(span, &format!("unknown notation {symbol}")));
    };
    if form_arity != wanted {
        return Some(error_at(
            span,
            &format!(
                "notation {symbol} expects {}, found {}",
                parameters(wanted),
                form_name(form_arity)
            ),
        ));
    }
    None
}

fn parameters(count: usize) -> String {
    let noun = if count == 1 { "parameter" } else { "parameters" };
    format!("{count} {noun}")
}

fn form_name(arity: usize) -> &'static str {
    match arity {
        0 => "an atom",
        1 => "a prefix form",
        2 => "an infix form",
        _ => "an atom",
    }
}

fn error_at(span: &Span, message: &str) -> ParseError {
    ParseError {
        path: span.path.clone(),
        line: span.line,
        column: span.column,
        message: message.to_string(),
    }
}
