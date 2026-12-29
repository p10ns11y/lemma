"""Stable token-dump and lexer-error text shared with the Stage-0 seed."""

from __future__ import annotations

from lemma.ast import Diagnostic
from lemma.lex import Tok


def escape_lexeme(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def format_token(token: Tok) -> str:
    return (
        f"{token.kind}\t{token.line}:{token.column}\t{escape_lexeme(token.value)}"
    )


def format_token_dump(tokens: list[Tok]) -> str:
    if not tokens:
        return ""
    return "".join(f"{format_token(token)}\n" for token in tokens)


def format_lex_error(diagnostic: Diagnostic) -> str:
    return (
        f"{diagnostic.path}:{diagnostic.line}:{diagnostic.column}: "
        f"error: {diagnostic.message}"
    )
