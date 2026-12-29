//! Notation symbols that `lemma latex` can print, one command each.

/// One source symbol maps to one KaTeX command.
pub const SYMBOL_LATEX: &[(&str, &str)] = &[
    ("⊕", "\\oplus"),
    ("⋆", "\\star"),
    ("◇", "\\diamond"),
    ("⊗", "\\otimes"),
    ("⊙", "\\odot"),
    ("⊖", "\\ominus"),
    ("⊘", "\\oslash"),
    ("∘", "\\circ"),
    ("•", "\\bullet"),
    ("⊎", "\\uplus"),
    ("⊓", "\\sqcap"),
    ("⊔", "\\sqcup"),
    ("△", "\\triangle"),
    ("†", "\\dagger"),
    ("‡", "\\ddagger"),
    ("⊛", "\\circledast"),
];

pub fn is_notation_symbol(symbol: &str) -> bool {
    SYMBOL_LATEX.iter().any(|(entry, _)| *entry == symbol)
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;

    use super::SYMBOL_LATEX;

    #[test]
    fn notation_symbol_set_matches_python_allowlist() {
        let expected = [
            "⊕", "⋆", "◇", "⊗", "⊙", "⊖", "⊘", "∘", "•", "⊎", "⊓", "⊔", "△", "†", "‡", "⊛",
        ];
        assert_eq!(SYMBOL_LATEX.len(), 16);
        assert_eq!(expected.len(), 16);
        let mut got: Vec<&str> = SYMBOL_LATEX.iter().map(|(symbol, _)| *symbol).collect();
        let mut want = expected.to_vec();
        got.sort_unstable();
        want.sort_unstable();
        assert_eq!(got, want);
        let unique: BTreeSet<&str> = got.iter().copied().collect();
        assert_eq!(unique.len(), 16);
    }
}
