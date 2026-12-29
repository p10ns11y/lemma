//! LaTeX-style input escapes for Lemma source and interface files.

use crate::printable::is_printable_char;
use crate::token::TokenKind;

/// One table: escape spelling after the backslash -> canonical token kind.
pub(crate) const INPUT_ESCAPES: &[(&str, TokenKind)] = &[
    ("Rightarrow", TokenKind::FatArrow),
    ("coloneqq", TokenKind::ColonEq),
    ("implies", TokenKind::FatArrow),
    ("forall", TokenKind::Forall),
    ("exists", TokenKind::Exists),
    ("land", TokenKind::AndAnd),
    ("lor", TokenKind::OrOr),
    ("neg", TokenKind::Bang),
    ("iff", TokenKind::Iff),
    ("le", TokenKind::LtEq),
    ("ge", TokenKind::GtEq),
    ("ne", TokenKind::NotEq),
    ("to", TokenKind::Arrow),
    ("Nat", TokenKind::Nat),
    ("mathbb{N}", TokenKind::Nat),
    ("sum", TokenKind::Sum),
    ("prod", TokenKind::Prod),
    ("max", TokenKind::Max),
    ("min", TokenKind::Min),
    ("in", TokenKind::In),
];

pub fn kind_for_escape(name: &str) -> Option<TokenKind> {
    INPUT_ESCAPES
        .iter()
        .find(|(escape, _)| *escape == name)
        .map(|(_, kind)| *kind)
}

pub fn format_escape_spelling(text: &str) -> String {
    let mut out = String::new();
    for ch in text.chars() {
        if is_printable_char(ch) {
            out.push(ch);
        } else {
            out.push_str(&format!("U+{:04X}", ch as u32));
        }
    }
    out
}
