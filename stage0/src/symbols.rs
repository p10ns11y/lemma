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
    ("∑", "\\sum"),
    ("∏", "\\prod"),
    ("∀", "\\forall"),
    ("∃", "\\exists"),
    ("∈", "\\in"),
];

pub fn is_notation_symbol(symbol: &str) -> bool {
    SYMBOL_LATEX.iter().any(|(entry, _)| *entry == symbol)
}
