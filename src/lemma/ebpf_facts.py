"""Combine emitter C facts with check-bin import facts."""

from __future__ import annotations

from pathlib import Path

from lemma.c_facts import facts_from_program
from lemma.check_bin import imported_symbols, load_allowlist


def ebpf_facts_from(program: object, binary: Path) -> dict[str, object]:
    emitted = facts_from_program(program)
    domains = emitted["domains"]
    facts = emitted["facts"]
    if not isinstance(domains, dict) or not isinstance(facts, dict):
        raise AssertionError("c-facts payload")
    allowed = load_allowlist()
    helpers: list[str] = []
    seen: set[str] = set()
    for name in imported_symbols(binary.read_bytes()):
        if name in seen:
            continue
        seen.add(name)
        helpers.append(name)
    return {
        "domains": {
            "Func": domains["Func"],
            "Loop": domains["Loop"],
            "Helper": helpers,
        },
        "facts": {
            "bounded": facts["bounded"],
            "stack": facts["stack"],
            "chain": facts["chain"],
            "indirect": facts["indirect"],
            "reach": facts["reach"],
            "allowed": [
                {"args": [name], "value": name in allowed} for name in helpers
            ],
        },
    }
