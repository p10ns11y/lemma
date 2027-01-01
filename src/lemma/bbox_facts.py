"""Fill the ancestor closure for contracts/bbox.lmi facts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from lemma.flow_facts import _closure
from lemma.load import normalize


class BboxFactsError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _parent_edges(elements: list[str], rows: object) -> set[tuple[str, str]]:
    if not isinstance(rows, list):
        raise BboxFactsError("parent facts must be a list")
    known = set(elements)
    edges: set[tuple[str, str]] = set()
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise BboxFactsError("parent row must be an object")
        args = row.get("args")
        value = row.get("value")
        if (
            not isinstance(args, list)
            or len(args) != 2
            or not isinstance(args[0], str)
            or not isinstance(args[1], str)
            or not isinstance(value, bool)
        ):
            raise BboxFactsError("parent row needs two element names and a bool")
        child, parent = args
        if child not in known or parent not in known:
            raise BboxFactsError(f"parent row names an unknown element: {child}, {parent}")
        pair = (child, parent)
        if pair in seen:
            raise BboxFactsError(f"duplicate parent row: {child}, {parent}")
        seen.add(pair)
        if value:
            edges.add(pair)
    expected = {(child, parent) for child in elements for parent in elements}
    if seen != expected:
        raise BboxFactsError("parent facts must list every element pair")
    return edges


def ancestor_pairs(elements: list[str], edges: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Proper ancestors, including a node that reaches itself through a cycle.

    `_closure` is the reflexive transitive closure used by flow facts. A pair
    `(child, ancestor)` is an ancestor step when some parent of `child` reaches
    `ancestor` in that closure. A tree never puts a node in its own ancestor set.
    """
    closed = _closure(elements, edges)
    found: set[tuple[str, str]] = set()
    for child, parent in edges:
        for other in elements:
            if (parent, other) in closed:
                found.add((child, other))
    return found


def close_facts(payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise BboxFactsError("facts file must be an object")
    domains = payload.get("domains")
    facts = payload.get("facts")
    if not isinstance(domains, dict) or not isinstance(facts, dict):
        raise BboxFactsError("facts file needs domains and facts")
    elements = domains.get("Element")
    if not isinstance(elements, list) or not elements or not all(isinstance(item, str) for item in elements):
        raise BboxFactsError("Element domain must be a non-empty list of names")
    names = [str(item) for item in elements]
    if len(set(names)) != len(names):
        raise BboxFactsError("Element domain repeats a name")
    edges = _parent_edges(names, facts.get("parent"))
    closed = dict(payload)
    closed_facts = dict(facts)
    closed_facts["ancestor"] = [
        {"args": [child, ancestor], "value": (child, ancestor) in ancestor_pairs(names, edges)}
        for child in names
        for ancestor in names
    ]
    closed["facts"] = closed_facts
    return closed


def run_bbox_facts(facts_path: str, output_path: str) -> int:
    display = normalize(Path(facts_path))
    try:
        payload = json.loads(Path(facts_path).read_text(encoding="utf-8"))
        closed = close_facts(payload)
    except (OSError, json.JSONDecodeError, BboxFactsError) as err:
        message = err.message if isinstance(err, BboxFactsError) else str(err)
        print(f"{display}: error: {message}", file=sys.stderr)
        return 2
    text = json.dumps(closed, indent=2) + "\n"
    try:
        Path(output_path).write_text(text, encoding="utf-8")
    except OSError:
        print(f"error: cannot write {output_path}", file=sys.stderr)
        return 2
    return 0
