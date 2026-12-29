//! LaTeX-style input escapes for Lemma source and interface files.

use crate::token::TokenKind;

/// One table: escape spelling after the backslash -> canonical token kind.
pub(crate) const INPUT_ESCAPES: &[(&str, TokenKind)] = &[
    ("mathbb{N}", TokenKind::Nat),
    ("Rightarrow", TokenKind::FatArrow),
    ("coloneqq", TokenKind::ColonEq),
    ("implies", TokenKind::FatArrow),
    ("exists", TokenKind::Exists),
    ("forall", TokenKind::Forall),
    ("land", TokenKind::AndAnd),
    ("lor", TokenKind::OrOr),
    ("neg", TokenKind::Bang),
    ("iff", TokenKind::Iff),
    ("Nat", TokenKind::Nat),
    ("le", TokenKind::LtEq),
    ("ge", TokenKind::GtEq),
    ("ne", TokenKind::NotEq),
    ("to", TokenKind::Arrow),
];

pub fn match_input_escape(text: &str) -> Option<&'static str> {
    for (name, _) in INPUT_ESCAPES {
        if let Some(rest) = text.strip_prefix(*name) {
            let last_is_alpha = name
                .chars()
                .last()
                .map(|ch| ch.is_ascii_alphabetic())
                .unwrap_or(false);
            let next_is_alpha = rest
                .chars()
                .next()
                .map(|ch| ch.is_ascii_alphabetic())
                .unwrap_or(false);
            if last_is_alpha && next_is_alpha {
                continue;
            }
            return Some(*name);
        }
    }
    None
}

pub fn kind_for_escape(name: &str) -> Option<TokenKind> {
    INPUT_ESCAPES
        .iter()
        .find(|(escape, _)| *escape == name)
        .map(|(_, kind)| *kind)
}

pub fn unknown_escape_spelling(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let mut index = 0usize;
    while index < chars.len() && chars[index].is_ascii_alphabetic() {
        index += 1;
    }
    if index < chars.len() && chars[index] == '{' {
        if let Some(close) = chars[index + 1..].iter().position(|ch| *ch == '}') {
            return chars[..index + 1 + close + 1].iter().collect();
        }
        return chars.iter().collect();
    }
    if index == 0 {
        if let Some(first) = chars.first() {
            return first.to_string();
        }
        return String::new();
    }
    chars[..index].iter().collect()
}
