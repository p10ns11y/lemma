//! Turn Lemma source into tokens. Indentation marks blocks.

use std::cmp::Ordering;

use crate::escape::{format_escape_spelling, kind_for_escape};
use crate::printable::is_printable_char;
use crate::token::{LexError, Token, TokenKind};

pub fn lex(text: &str, path: &str) -> Result<Vec<Token>, LexError> {
    let mut tokens = Vec::new();
    let mut indents = vec![0usize];
    let lines = split_lines(text);
    for (index, line) in lines.iter().enumerate() {
        let line_no = index + 1;
        if let Some(tab_at) = line.chars().position(|ch| ch == '\t') {
            return Err(LexError {
                path: path.to_string(),
                line: line_no,
                column: tab_at + 1,
                message: "tabs are not allowed".to_string(),
            });
        }
        let stripped = strip_comment(line);
        let code = rstrip_spaces(&stripped);
        if code.chars().all(|ch| ch == ' ') {
            continue;
        }
        let indent = leading_spaces(&code);
        let current = *indents.last().expect("indent stack starts with 0");
        match indent.cmp(&current) {
            Ordering::Greater => {
                tokens.push(Token {
                    kind: TokenKind::Indent,
                    lexeme: String::new(),
                    line: line_no,
                    column: indent + 1,
                });
                indents.push(indent);
            }
            Ordering::Less => {
                while indent < *indents.last().expect("indent stack starts with 0") {
                    indents.pop();
                    tokens.push(Token {
                        kind: TokenKind::Dedent,
                        lexeme: String::new(),
                        line: line_no,
                        column: indent + 1,
                    });
                }
                if indent != *indents.last().expect("indent stack starts with 0") {
                    return Err(LexError {
                        path: path.to_string(),
                        line: line_no,
                        column: indent + 1,
                        message: "indent does not match an outer block".to_string(),
                    });
                }
            }
            Ordering::Equal => {}
        }
        tokenize_line(&code, line_no, indent, path, &mut tokens)?;
        tokens.push(Token {
            kind: TokenKind::Newline,
            lexeme: String::new(),
            line: line_no,
            column: code.chars().count() + 1,
        });
    }
    let end_line = if lines.is_empty() { 1 } else { lines.len() };
    while indents.len() > 1 {
        indents.pop();
        tokens.push(Token {
            kind: TokenKind::Dedent,
            lexeme: String::new(),
            line: end_line,
            column: 1,
        });
    }
    tokens.push(Token {
        kind: TokenKind::Eof,
        lexeme: String::new(),
        line: end_line,
        column: 1,
    });
    Ok(tokens)
}

fn split_lines(text: &str) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    let mut lines = Vec::new();
    let mut start = 0usize;
    let mut index = 0usize;
    while index < chars.len() {
        let ch = chars[index];
        if is_line_break(ch) {
            lines.push(chars[start..index].iter().collect());
            if ch == '\r' && index + 1 < chars.len() && chars[index + 1] == '\n' {
                index += 1;
            }
            index += 1;
            start = index;
            continue;
        }
        index += 1;
    }
    if start < chars.len() {
        lines.push(chars[start..].iter().collect());
    }
    lines
}

fn is_line_break(ch: char) -> bool {
    matches!(
        ch,
        '\n' | '\r'
            | '\u{000b}'
            | '\u{000c}'
            | '\u{001c}'
            | '\u{001d}'
            | '\u{001e}'
            | '\u{0085}'
            | '\u{2028}'
            | '\u{2029}'
    )
}

fn strip_comment(line: &str) -> String {
    let chars: Vec<char> = line.chars().collect();
    let mut in_string = false;
    let mut index = 0usize;
    while index < chars.len() {
        let ch = chars[index];
        if in_string {
            if ch == '\\' && index + 1 < chars.len() {
                index += 2;
                continue;
            }
            if ch == '"' {
                in_string = false;
            }
            index += 1;
            continue;
        }
        if ch == '"' {
            in_string = true;
            index += 1;
            continue;
        }
        if ch == '#' {
            return chars[..index].iter().collect();
        }
        index += 1;
    }
    line.to_string()
}

fn rstrip_spaces(text: &str) -> String {
    text.trim_end_matches(' ').to_string()
}

fn leading_spaces(text: &str) -> usize {
    text.chars().take_while(|ch| *ch == ' ').count()
}

fn tokenize_line(
    code: &str,
    line_no: usize,
    start: usize,
    path: &str,
    tokens: &mut Vec<Token>,
) -> Result<(), LexError> {
    let chars: Vec<char> = code.chars().collect();
    let bounds: Vec<usize> = code
        .char_indices()
        .map(|(offset, _)| offset)
        .chain(std::iter::once(code.len()))
        .collect();
    let mut index = start;
    let length = chars.len();
    while index < length {
        let ch = chars[index];
        if ch == ' ' {
            index += 1;
            continue;
        }
        let column = index + 1;
        if ch == '"' {
            let (next, value) = scan_string(&chars, index, line_no, column, path)?;
            tokens.push(Token {
                kind: TokenKind::String,
                lexeme: value,
                line: line_no,
                column,
            });
            index = next;
            continue;
        }
        if ch.is_ascii_digit() {
            let mut end = index + 1;
            while end < length && chars[end].is_ascii_digit() {
                end += 1;
            }
            tokens.push(Token {
                kind: TokenKind::Int,
                lexeme: chars[index..end].iter().collect(),
                line: line_no,
                column,
            });
            index = end;
            continue;
        }
        if ch == '\\' {
            index = scan_input_escape(code, &bounds, index, line_no, column, path, tokens)?;
            continue;
        }
        if let Some(kind) = unicode_kind(ch) {
            tokens.push(Token {
                kind,
                lexeme: ch.to_string(),
                line: line_no,
                column,
            });
            index += 1;
            continue;
        }
        if is_ident_start(ch) {
            let mut end = index + 1;
            while end < length && is_ident_continue(chars[end]) {
                end += 1;
            }
            let text: String = chars[index..end].iter().collect();
            let kind = TokenKind::from_keyword(&text).unwrap_or(TokenKind::Ident);
            tokens.push(Token {
                kind,
                lexeme: text,
                line: line_no,
                column,
            });
            index = end;
            continue;
        }
        if index + 2 < length {
            let triple: String = chars[index..index + 3].iter().collect();
            if triple == "<=>" {
                tokens.push(Token {
                    kind: TokenKind::Iff,
                    lexeme: triple,
                    line: line_no,
                    column,
                });
                index += 3;
                continue;
            }
        }
        if index + 1 < length {
            let pair: String = chars[index..index + 2].iter().collect();
            if let Some(kind) = two_char_kind(&pair) {
                tokens.push(Token {
                    kind,
                    lexeme: pair,
                    line: line_no,
                    column,
                });
                index += 2;
                continue;
            }
        }
        if let Some(kind) = one_char_kind(ch) {
            tokens.push(Token {
                kind,
                lexeme: ch.to_string(),
                line: line_no,
                column,
            });
            index += 1;
            continue;
        }
        if is_symbol_char(ch) {
            let mut end = index + 1;
            while end < length && is_symbol_char(chars[end]) {
                end += 1;
            }
            tokens.push(Token {
                kind: TokenKind::Symbol,
                lexeme: chars[index..end].iter().collect(),
                line: line_no,
                column,
            });
            index = end;
            continue;
        }
        return Err(LexError {
            path: path.to_string(),
            line: line_no,
            column,
            message: format!("unexpected character {}", python_repr_char(ch)),
        });
    }
    Ok(())
}

fn escape_name(text: &str) -> &str {
    let mut chars = text.char_indices();
    let Some((_, first)) = chars.next() else {
        return "";
    };
    if !is_ident_start(first) {
        return "";
    }
    let mut end = first.len_utf8();
    for (offset, ch) in chars {
        if !is_ident_continue(ch) {
            break;
        }
        end = offset + ch.len_utf8();
    }
    &text[..end]
}

fn scan_input_escape(
    code: &str,
    bounds: &[usize],
    index: usize,
    line_no: usize,
    column: usize,
    path: &str,
    tokens: &mut Vec<Token>,
) -> Result<usize, LexError> {
    let next = index + 1;
    let rest = bounds
        .get(next)
        .map(|offset| &code[*offset..])
        .unwrap_or("");
    let name = if rest.starts_with("mathbb{N}") {
        "mathbb{N}"
    } else {
        escape_name(rest)
    };
    if let Some(kind) = kind_for_escape(name) {
        tokens.push(Token {
            kind,
            lexeme: format!("\\{name}"),
            line: line_no,
            column,
        });
        return Ok(next + name.chars().count());
    }
    let spelling = if name.is_empty() {
        rest.chars()
            .next()
            .map(|ch| ch.to_string())
            .unwrap_or_default()
    } else {
        name.to_string()
    };
    Err(LexError {
        path: path.to_string(),
        line: line_no,
        column,
        message: format!("unknown escape '\\{}'", format_escape_spelling(&spelling)),
    })
}

fn scan_string(
    chars: &[char],
    mut index: usize,
    line_no: usize,
    column: usize,
    path: &str,
) -> Result<(usize, String), LexError> {
    index += 1;
    let mut value = String::new();
    while index < chars.len() {
        let ch = chars[index];
        if ch == '"' {
            return Ok((index + 1, value));
        }
        if ch == '\\' {
            if index + 1 >= chars.len() {
                return Err(LexError {
                    path: path.to_string(),
                    line: line_no,
                    column,
                    message: "unterminated string".to_string(),
                });
            }
            let escape = chars[index + 1];
            let decoded = match escape {
                'n' => '\n',
                't' => '\t',
                '\\' => '\\',
                '"' => '"',
                _ => {
                    return Err(LexError {
                        path: path.to_string(),
                        line: line_no,
                        column: index + 2,
                        message: format!("unknown string escape '\\{escape}'"),
                    });
                }
            };
            value.push(decoded);
            index += 2;
            continue;
        }
        value.push(ch);
        index += 1;
    }
    Err(LexError {
        path: path.to_string(),
        line: line_no,
        column,
        message: "unterminated string".to_string(),
    })
}

fn two_char_kind(pair: &str) -> Option<TokenKind> {
    match pair {
        "->" => Some(TokenKind::Arrow),
        "==" => Some(TokenKind::EqEq),
        "!=" => Some(TokenKind::NotEq),
        "<=" => Some(TokenKind::LtEq),
        ">=" => Some(TokenKind::GtEq),
        "&&" => Some(TokenKind::AndAnd),
        "||" => Some(TokenKind::OrOr),
        "=>" => Some(TokenKind::FatArrow),
        ":=" => Some(TokenKind::ColonEq),
        ".." => Some(TokenKind::DotDot),
        _ => None,
    }
}

fn unicode_kind(ch: char) -> Option<TokenKind> {
    match ch {
        '→' => Some(TokenKind::Arrow),
        '∧' => Some(TokenKind::AndAnd),
        '∨' => Some(TokenKind::OrOr),
        '¬' => Some(TokenKind::Bang),
        '≠' => Some(TokenKind::NotEq),
        '≤' => Some(TokenKind::LtEq),
        '≥' => Some(TokenKind::GtEq),
        '⇒' => Some(TokenKind::FatArrow),
        '⇔' => Some(TokenKind::Iff),
        '≔' => Some(TokenKind::ColonEq),
        '∀' => Some(TokenKind::Forall),
        '∃' => Some(TokenKind::Exists),
        'ℕ' => Some(TokenKind::Nat),
        '∑' => Some(TokenKind::Sum),
        '∏' => Some(TokenKind::Prod),
        '∈' => Some(TokenKind::In),
        _ => None,
    }
}

fn one_char_kind(ch: char) -> Option<TokenKind> {
    match ch {
        '(' => Some(TokenKind::LParen),
        ')' => Some(TokenKind::RParen),
        ':' => Some(TokenKind::Colon),
        ',' => Some(TokenKind::Comma),
        '=' => Some(TokenKind::Eq),
        '+' => Some(TokenKind::Plus),
        '-' => Some(TokenKind::Minus),
        '*' => Some(TokenKind::Star),
        '/' => Some(TokenKind::Slash),
        '%' => Some(TokenKind::Percent),
        '!' => Some(TokenKind::Bang),
        '<' => Some(TokenKind::Lt),
        '>' => Some(TokenKind::Gt),
        '.' => Some(TokenKind::Dot),
        '[' => Some(TokenKind::LBracket),
        ']' => Some(TokenKind::RBracket),
        '{' => Some(TokenKind::LBrace),
        '}' => Some(TokenKind::RBrace),
        '?' => Some(TokenKind::Question),
        _ => None,
    }
}

fn is_ident_start(ch: char) -> bool {
    ch == '_' || (ch.is_alphabetic() && !ch.is_numeric())
}

fn is_ident_continue(ch: char) -> bool {
    ch == '_' || ch.is_alphanumeric()
}

fn is_symbol_char(ch: char) -> bool {
    if ch.is_whitespace() || ch.is_ascii_digit() || is_ident_start(ch) || is_ident_continue(ch) {
        return false;
    }
    if one_char_kind(ch).is_some() || matches!(ch, '"' | '\\' | '#') {
        return false;
    }
    if unicode_kind(ch).is_some() {
        return false;
    }
    is_printable_char(ch)
}

fn python_repr_char(ch: char) -> String {
    let quote = if ch == '\'' { '"' } else { '\'' };
    let mut out = String::new();
    out.push(quote);
    match ch {
        '\\' => out.push_str("\\\\"),
        '\t' => out.push_str("\\t"),
        '\n' => out.push_str("\\n"),
        '\r' => out.push_str("\\r"),
        c if c == quote => {
            out.push('\\');
            out.push(c);
        }
        c if is_printable_char(c) => {
            out.push(c);
        }
        c if (c as u32) < 0x100 => {
            out.push_str(&format!("\\x{:02x}", c as u32));
        }
        c if (c as u32) <= 0xffff => {
            out.push_str(&format!("\\u{:04x}", c as u32));
        }
        c => {
            out.push_str(&format!("\\U{:08x}", c as u32));
        }
    }
    out.push(quote);
    out
}

#[cfg(test)]
mod tests {
    use super::lex;
    use crate::escape::INPUT_ESCAPES;
    use crate::token::TokenKind;
    use std::time::{Duration, Instant};

    fn kinds_and_lexemes(source: &str) -> Vec<(TokenKind, String)> {
        lex(source, "pair.lm")
            .expect("pair source should lex")
            .into_iter()
            .filter(|token| {
                !matches!(
                    token.kind,
                    TokenKind::Newline | TokenKind::Eof | TokenKind::Indent | TokenKind::Dedent
                )
            })
            .map(|token| (token.kind, token.lexeme))
            .collect()
    }

    fn assert_pair(
        unicode_src: &str,
        ascii_src: &str,
        kind: TokenKind,
        unicode: &str,
        ascii: &str,
    ) {
        let unicode_tokens = kinds_and_lexemes(unicode_src);
        let ascii_tokens = kinds_and_lexemes(ascii_src);
        assert_eq!(unicode_tokens.len(), 1, "{unicode_src}");
        assert_eq!(ascii_tokens.len(), 1, "{ascii_src}");
        assert_eq!(unicode_tokens[0].0, kind);
        assert_eq!(ascii_tokens[0].0, kind);
        assert_eq!(unicode_tokens[0].1, unicode);
        assert_eq!(ascii_tokens[0].1, ascii);
    }

    fn assert_escape(escape_src: &str, kind: TokenKind, lexeme: &str) {
        let tokens = kinds_and_lexemes(escape_src);
        assert_eq!(tokens.len(), 1, "{escape_src}");
        assert_eq!(tokens[0].0, kind);
        assert_eq!(tokens[0].1, lexeme);
    }

    #[test]
    fn forall_matches_ascii() {
        assert_pair("∀", "forall", TokenKind::Forall, "∀", "forall");
        assert_escape("\\forall", TokenKind::Forall, "\\forall");
    }

    #[test]
    fn exists_matches_ascii() {
        assert_pair("∃", "exists", TokenKind::Exists, "∃", "exists");
        assert_escape("\\exists", TokenKind::Exists, "\\exists");
    }

    #[test]
    fn nat_matches_ascii() {
        assert_pair("ℕ", "Nat", TokenKind::Nat, "ℕ", "Nat");
        assert_escape("\\Nat", TokenKind::Nat, "\\Nat");
        assert_escape("\\mathbb{N}", TokenKind::Nat, "\\mathbb{N}");
    }

    #[test]
    fn and_matches_ascii() {
        assert_pair("∧", "&&", TokenKind::AndAnd, "∧", "&&");
        assert_escape("\\land", TokenKind::AndAnd, "\\land");
    }

    #[test]
    fn or_matches_ascii() {
        assert_pair("∨", "||", TokenKind::OrOr, "∨", "||");
        assert_escape("\\lor", TokenKind::OrOr, "\\lor");
    }

    #[test]
    fn not_matches_ascii() {
        assert_pair("¬", "!", TokenKind::Bang, "¬", "!");
        assert_escape("\\neg", TokenKind::Bang, "\\neg");
    }

    #[test]
    fn implies_matches_ascii() {
        assert_pair("⇒", "=>", TokenKind::FatArrow, "⇒", "=>");
        assert_escape("\\Rightarrow", TokenKind::FatArrow, "\\Rightarrow");
        assert_escape("\\implies", TokenKind::FatArrow, "\\implies");
    }

    #[test]
    fn iff_matches_ascii() {
        assert_pair("⇔", "<=>", TokenKind::Iff, "⇔", "<=>");
        assert_escape("\\iff", TokenKind::Iff, "\\iff");
    }

    #[test]
    fn le_matches_ascii() {
        assert_pair("≤", "<=", TokenKind::LtEq, "≤", "<=");
        assert_escape("\\le", TokenKind::LtEq, "\\le");
    }

    #[test]
    fn ge_matches_ascii() {
        assert_pair("≥", ">=", TokenKind::GtEq, "≥", ">=");
        assert_escape("\\ge", TokenKind::GtEq, "\\ge");
    }

    #[test]
    fn ne_matches_ascii() {
        assert_pair("≠", "!=", TokenKind::NotEq, "≠", "!=");
        assert_escape("\\ne", TokenKind::NotEq, "\\ne");
    }

    #[test]
    fn arrow_matches_ascii() {
        assert_pair("→", "->", TokenKind::Arrow, "→", "->");
        assert_escape("\\to", TokenKind::Arrow, "\\to");
    }

    #[test]
    fn define_matches_ascii() {
        assert_pair("≔", ":=", TokenKind::ColonEq, "≔", ":=");
        assert_escape("\\coloneqq", TokenKind::ColonEq, "\\coloneqq");
    }

    #[test]
    fn every_escape_in_the_table_lexes() {
        for (name, kind) in INPUT_ESCAPES {
            let source = format!("\\{name}");
            assert_escape(&source, *kind, &source);
        }
    }

    #[test]
    fn unknown_escape_is_an_error() {
        let err = lex("\\nope", "bad.lm").expect_err("unknown escape");
        assert_eq!(err.line, 1);
        assert_eq!(err.column, 1);
        assert_eq!(err.message, "unknown escape '\\nope'");
    }

    #[test]
    fn escape_name_runs_over_identifier_characters() {
        for source in ["\\forall2", "\\forall_x", "\\forallé"] {
            let err = lex(source, "bad.lm").expect_err(source);
            assert_eq!(err.line, 1, "{source}");
            assert_eq!(err.column, 1, "{source}");
            assert_eq!(
                err.message,
                format!("unknown escape '{source}'"),
                "{source}"
            );
        }
    }

    #[test]
    fn unknown_escape_prints_invisible_as_u_plus() {
        let err = lex("\\\u{200b}", "bad.lm").expect_err("invisible escape");
        assert_eq!(err.line, 1);
        assert_eq!(err.column, 1);
        assert_eq!(err.message, "unknown escape '\\U+200B'");
        let control = lex("\\\u{0001}", "bad.lm").expect_err("control escape");
        assert_eq!(control.message, "unknown escape '\\U+0001'");
    }

    #[test]
    fn exists_nat_are_two_tokens() {
        assert_eq!(
            kinds_and_lexemes("∃ℕ"),
            vec![
                (TokenKind::Exists, "∃".to_string()),
                (TokenKind::Nat, "ℕ".to_string()),
            ]
        );
    }

    #[test]
    fn many_escapes_lex_quickly() {
        let source = "\\forall ".repeat(40_000);
        let start = Instant::now();
        let tokens = lex(&source, "many.lm").expect("many escapes");
        let elapsed = start.elapsed();
        assert!(
            elapsed < Duration::from_secs(1),
            "lexing 40000 escapes took {elapsed:?}"
        );
        let foralls = tokens
            .iter()
            .filter(|token| token.kind == TokenKind::Forall)
            .count();
        assert_eq!(foralls, 40_000);
    }
}
