"""Notation symbols that `lemma latex` can print, one command each."""

from __future__ import annotations

# One source symbol maps to one KaTeX command. The later importer reads this table back.
SYMBOL_LATEX = {
    "⊕": r"\oplus",
    "⋆": r"\star",
    "◇": r"\diamond",
    "⊗": r"\otimes",
    "⊙": r"\odot",
    "⊖": r"\ominus",
    "⊘": r"\oslash",
    "∘": r"\circ",
    "•": r"\bullet",
    "⊎": r"\uplus",
    "⊓": r"\sqcap",
    "⊔": r"\sqcup",
    "△": r"\triangle",
    "†": r"\dagger",
    "‡": r"\ddagger",
    "⊛": r"\circledast",
    "∑": r"\sum",
    "∏": r"\prod",
    "∀": r"\forall",
    "∃": r"\exists",
    "∈": r"\in",
}
