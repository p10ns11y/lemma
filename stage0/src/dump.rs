//! Stable token-dump and lexer-error text shared with the Python prototype.

use crate::ast::ParseError;
use crate::token::{LexError, Token};

pub fn escape_lexeme(value: &str) -> String {
    let mut out = String::new();
    for ch in value.chars() {
        match ch {
            '\\' => out.push_str("\\\\"),
            '\t' => out.push_str("\\t"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            other => out.push(other),
        }
    }
    out
}

pub fn format_token(token: &Token) -> String {
    format!(
        "{}\t{}:{}\t{}",
        token.kind.as_str(),
        token.line,
        token.column,
        escape_lexeme(&token.lexeme)
    )
}

pub fn format_token_dump(tokens: &[Token]) -> String {
    let mut out = String::new();
    for token in tokens {
        out.push_str(&format_token(token));
        out.push('\n');
    }
    out
}

pub fn format_lex_error(error: &LexError) -> String {
    format!(
        "{}:{}:{}: error: {}",
        error.path, error.line, error.column, error.message
    )
}

pub fn format_parse_error(error: &ParseError) -> String {
    format!(
        "{}:{}:{}: error: {}",
        error.path, error.line, error.column, error.message
    )
}
