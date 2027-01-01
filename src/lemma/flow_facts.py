"""Extract check-contract facts from an XState v5 machine config."""

from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from lemma.check_contract import run_check_contract
from lemma.load import normalize

ROOT = Path(__file__).resolve().parents[2]
FLOW_SPEC = ROOT / "contracts" / "flow.lmi"
ALWAYS = "always"
PASS_LINE = "structural (guards assumed possible)"
STATE_KEYS = {
    "id",
    "initial",
    "states",
    "type",
    "on",
    "always",
    "after",
    "invoke",
    "onDone",
    "entry",
    "exit",
    "meta",
    "description",
    "tags",
    "output",
    "order",
}
MACHINE_KEYS = STATE_KEYS | {
    "context",
    "version",
    "predictableActionArguments",
    "schema",
    "types",
    "schemas",
    "delays",
}
TRANSITION_KEYS = {"target", "guard", "actions", "reenter", "meta", "description"}
INVOKE_KEYS = {"id", "src", "input", "onDone", "onError", "onSnapshot"}


def _print_flow_error(display: str, err: FlowError) -> None:
    if err.message.startswith("unsupported:"):
        print(err.message, file=sys.stderr)
        return
    print(f"{display}: error: {err.message}", file=sys.stderr)


class FlowError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class Node:
    key: str
    path: str
    parent: Node | None
    config: dict[str, object]
    children: dict[str, Node] = field(default_factory=dict)
    node_id: str = ""


def run_flow_facts(machine_path: str, output_path: str) -> int:
    display = normalize(Path(machine_path))
    try:
        facts = facts_from_path(machine_path)
    except FlowError as err:
        _print_flow_error(display, err)
        return 2
    text = json.dumps(facts, indent=2, sort_keys=True) + "\n"
    try:
        Path(output_path).write_text(text, encoding="utf-8")
    except OSError:
        print(f"error: cannot write {output_path}", file=sys.stderr)
        return 2
    return 0


def run_check_flow(machine_path: str) -> int:
    display = normalize(Path(machine_path))
    try:
        facts = facts_from_path(machine_path)
    except FlowError as err:
        _print_flow_error(display, err)
        return 2
    if not FLOW_SPEC.is_file():
        print(f"error: missing {FLOW_SPEC}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="lemma-flow-") as tmp:
        facts_path = Path(tmp) / "flow.facts.json"
        facts_path.write_text(json.dumps(facts, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return run_check_contract(
            str(FLOW_SPEC),
            str(facts_path),
            success_message=PASS_LINE,
        )


def facts_from_path(machine_path: str) -> dict[str, object]:
    try:
        text = Path(machine_path).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as err:
        raise FlowError(f"cannot read machine: {err}") from err
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as err:
        raise FlowError(f"machine JSON is invalid: {err.msg}") from err
    if not isinstance(raw, dict):
        raise FlowError("machine JSON must be an object")
    return extract_facts(raw)


def extract_facts(machine: dict[str, object]) -> dict[str, object]:
    root = _build(machine)
    _reject_unsupported(root)
    ids = _index_ids(root)
    atoms = _atomic(root)
    if not atoms:
        raise FlowError("machine has no atomic states")
    initial = _entry(root)
    events = _events(root)
    states = sorted(atom.path for atom in atoms)
    event_names = sorted(events)

    initial_rows = []
    final_rows = []
    edge_true: set[tuple[str, str]] = set()
    on_true: set[tuple[str, str, str]] = set()
    unknown_true: set[tuple[str, str]] = set()

    by_path = {atom.path: atom for atom in atoms}
    for path in states:
        atom = by_path[path]
        initial_rows.append({"args": [path], "value": path == initial.path})
        final_rows.append({"args": [path], "value": atom.config.get("type") == "final"})
        for event in event_names:
            targets, unknown = _possible(atom, event, ids)
            if unknown:
                unknown_true.add((path, event))
            for target in targets:
                edge_true.add((path, target))
                on_true.add((path, event, target))

    _add_special_edges(root, ids, edge_true, on_true, unknown_true)
    reach_true = _closure(states, edge_true)
    return {
        "domains": {"State": states, "Event": event_names},
        "facts": {
            "initial": initial_rows,
            "final": final_rows,
            "edge": _bool_rows(states, states, edge_true),
            "on": _bool_rows3(states, event_names, states, on_true),
            "unknown_target": _bool_rows(states, event_names, unknown_true),
            "reach": _bool_rows(states, states, reach_true),
        },
    }


def _build(machine: dict[str, object]) -> Node:
    machine_id = machine.get("id")
    if not isinstance(machine_id, str) or machine_id == "":
        raise FlowError("machine needs a non-empty id")
    kind = machine.get("type")
    if kind == "parallel":
        raise FlowError(f"unsupported: parallel at {machine_id}")
    if kind == "history":
        raise FlowError(f"unsupported: history at {machine_id}")
    _check_keys(machine, MACHINE_KEYS, machine_id)
    root = Node(key=machine_id, path="", parent=None, config=machine, node_id=machine_id)
    _fill_children(root)
    if not root.children:
        raise FlowError("machine needs a states object")
    initial = machine.get("initial")
    if not isinstance(initial, str) or initial not in root.children:
        raise FlowError("machine initial must name a child state")
    return root


def _fill_children(node: Node) -> None:
    states = node.config.get("states")
    if states is None:
        return
    if not isinstance(states, dict):
        raise FlowError(f"states of {node.path or node.key} must be an object")
    for key, child_cfg in states.items():
        if not isinstance(key, str) or key == "" or "." in key:
            raise FlowError(f"state key {key!r} is not a single path segment")
        if not isinstance(child_cfg, dict):
            raise FlowError(f"state {key} must be an object")
        path = key if node.path == "" else f"{node.path}.{key}"
        kind = child_cfg.get("type")
        child_id = child_cfg.get("id")
        label = child_id if isinstance(child_id, str) and child_id != "" else path
        if kind == "parallel":
            raise FlowError(f"unsupported: parallel at {label}")
        if kind == "history":
            raise FlowError(f"unsupported: history at {label}")
        _check_keys(child_cfg, STATE_KEYS, path)
        if child_id is None:
            node_id = path
        elif isinstance(child_id, str) and child_id != "":
            node_id = child_id
        else:
            raise FlowError(f"state {path} id must be a non-empty string")
        child = Node(
            key=key,
            path=path,
            parent=node,
            config=child_cfg,
            node_id=node_id,
        )
        node.children[key] = child
        _fill_children(child)
    if node.children:
        initial = node.config.get("initial")
        if not isinstance(initial, str) or initial not in node.children:
            raise FlowError(f"compound state {node.path or node.key} needs initial")


def _index_ids(root: Node) -> dict[str, Node]:
    ids: dict[str, Node] = {}

    def walk(node: Node) -> None:
        if node.node_id in ids:
            raise FlowError(f"duplicate state id {node.node_id}")
        ids[node.node_id] = node
        if node.path and node.path not in ids:
            ids[node.path] = node
        for child in node.children.values():
            walk(child)

    walk(root)
    return ids


def _atomic(root: Node) -> list[Node]:
    found: list[Node] = []

    def walk(node: Node) -> None:
        if not node.children:
            if node.path:
                found.append(node)
            return
        for child in node.children.values():
            walk(child)

    walk(root)
    return found


def _entry(node: Node) -> Node:
    seen: set[str] = set()
    current = node
    while current.children:
        marker = current.path or current.key
        if marker in seen:
            raise FlowError(f"initial cycle at {marker}")
        seen.add(marker)
        initial = current.config.get("initial")
        if not isinstance(initial, str) or initial not in current.children:
            raise FlowError(f"compound state {marker} needs initial")
        current = current.children[initial]
    if current.path == "":
        raise FlowError("machine initial does not reach an atomic state")
    return current


def _events(root: Node) -> set[str]:
    events: set[str] = set()

    def walk(node: Node) -> None:
        on = node.config.get("on")
        if on is not None:
            if not isinstance(on, dict):
                raise FlowError(f"on of {node.path or node.key} must be an object")
            for event in on:
                if not isinstance(event, str) or event == "":
                    raise FlowError("event names must be non-empty strings")
                events.add(event)
        if "always" in node.config:
            events.add(ALWAYS)
        after = node.config.get("after")
        if after is not None:
            if not isinstance(after, dict):
                raise FlowError(f"after of {node.path or node.key} must be an object")
            for delay in after:
                events.add(f"after.{delay}")
        if "invoke" in node.config:
            for item in _invoke_items(node):
                if "onDone" in item:
                    events.add("invoke.onDone")
                if "onError" in item:
                    events.add("invoke.onError")
                if "onSnapshot" in item:
                    events.add("invoke.onSnapshot")
        if node.children and "onDone" in node.config:
            events.add("onDone")
        for child in node.children.values():
            walk(child)

    walk(root)
    return events


def _possible(atom: Node, event: str, ids: dict[str, Node]) -> tuple[set[str], bool]:
    targets: set[str] = set()
    unknown = False
    node: Node | None = atom
    while node is not None:
        transitions = _transitions(node, event)
        if transitions:
            blocked = False
            for target, guarded in transitions:
                resolved = _resolve_target(node, target, ids)
                if resolved is None:
                    unknown = True
                else:
                    targets.add(_entry(resolved).path)
                if not guarded:
                    blocked = True
            if blocked:
                break
        node = node.parent
    return targets, unknown


def _transitions(node: Node, event: str) -> list[tuple[str, bool]]:
    if event == ALWAYS:
        raw = node.config.get("always")
    else:
        on = node.config.get("on")
        if not isinstance(on, dict) or event not in on:
            return []
        raw = on[event]
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    found: list[tuple[str, bool]] = []
    for item in items:
        if isinstance(item, str):
            found.append((item, False))
            continue
        if not isinstance(item, dict):
            raise FlowError(f"transition on {node.path or node.key} must be a target")
        target = item.get("target")
        if not isinstance(target, str) or target == "":
            raise FlowError(f"transition on {node.path or node.key} needs a target")
        _check_keys(item, TRANSITION_KEYS, node.node_id)
        found.append((target, "guard" in item and item.get("guard") is not None))
    return found


def _resolve_target(owner: Node, target: str, ids: dict[str, Node]) -> Node | None:
    if target.startswith("#"):
        rest = target[1:]
        head, _, tail = rest.partition(".")
        node = ids.get(head)
        if node is None:
            return None
        if tail == "":
            return node
        return _walk_children(node, tail.split("."))
    if target.startswith("."):
        return _walk_children(owner, target[1:].split("."))
    start = owner.parent if owner.parent is not None else owner
    return _walk_children(start, target.split("."))


def _walk_children(start: Node, parts: list[str]) -> Node | None:
    current = start
    for part in parts:
        if part == "":
            return None
        child = current.children.get(part)
        if child is None:
            return None
        current = child
    return current


def _check_keys(config: dict[str, object], allowed: set[str], state_id: str) -> None:
    for key in config:
        if key not in allowed:
            raise FlowError(f"unsupported: {key} at {state_id}")


def _reject_unsupported(root: Node) -> None:
    def walk(node: Node) -> None:
        kind = node.config.get("type")
        if kind == "parallel":
            raise FlowError(f"unsupported: parallel at {node.node_id}")
        if kind == "history":
            raise FlowError(f"unsupported: history at {node.node_id}")
        if kind not in {None, "atomic", "compound", "final"}:
            raise FlowError(f"unsupported: {kind} at {node.node_id}")
        for child in node.children.values():
            walk(child)

    walk(root)


def _invoke_items(node: Node) -> list[dict[str, object]]:
    raw = node.config.get("invoke")
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    found: list[dict[str, object]] = []
    for item in items:
        if not isinstance(item, dict):
            raise FlowError(f"invoke of {node.node_id} must be an object")
        _check_keys(item, INVOKE_KEYS, node.node_id)
        found.append(item)
    return found


def _atomic_descendants(node: Node) -> list[Node]:
    if not node.children:
        return [node] if node.path else []
    found: list[Node] = []
    for child in node.children.values():
        found.extend(_atomic_descendants(child))
    return found


def _final_descendants(node: Node) -> list[Node]:
    return [atom for atom in _atomic_descendants(node) if atom.config.get("type") == "final"]


def _add_transition_edges(
    owner: Node,
    sources: list[Node],
    event: str,
    raw: object,
    ids: dict[str, Node],
    edge_true: set[tuple[str, str]],
    on_true: set[tuple[str, str, str]],
    unknown_true: set[tuple[str, str]],
) -> None:
    items = raw if isinstance(raw, list) else [raw]
    for item in items:
        if isinstance(item, str):
            target = item
        elif isinstance(item, dict):
            _check_keys(item, TRANSITION_KEYS, owner.node_id)
            value = item.get("target")
            if not isinstance(value, str) or value == "":
                raise FlowError(f"transition on {owner.node_id} needs a target")
            target = value
        else:
            raise FlowError(f"transition on {owner.node_id} must be a target")
        resolved = _resolve_target(owner, target, ids)
        for source in sources:
            if resolved is None:
                unknown_true.add((source.path, event))
            else:
                dest = _entry(resolved).path
                edge_true.add((source.path, dest))
                on_true.add((source.path, event, dest))


def _add_special_edges(
    root: Node,
    ids: dict[str, Node],
    edge_true: set[tuple[str, str]],
    on_true: set[tuple[str, str, str]],
    unknown_true: set[tuple[str, str]],
) -> None:
    def walk(node: Node) -> None:
        sources = _atomic_descendants(node)
        after = node.config.get("after")
        if isinstance(after, dict):
            for delay, raw in after.items():
                _add_transition_edges(
                    node,
                    sources,
                    f"after.{delay}",
                    raw,
                    ids,
                    edge_true,
                    on_true,
                    unknown_true,
                )
        for item in _invoke_items(node):
            if "onDone" in item:
                _add_transition_edges(
                    node,
                    sources,
                    "invoke.onDone",
                    item["onDone"],
                    ids,
                    edge_true,
                    on_true,
                    unknown_true,
                )
            if "onError" in item:
                _add_transition_edges(
                    node,
                    sources,
                    "invoke.onError",
                    item["onError"],
                    ids,
                    edge_true,
                    on_true,
                    unknown_true,
                )
            if "onSnapshot" in item:
                _add_transition_edges(
                    node,
                    sources,
                    "invoke.onSnapshot",
                    item["onSnapshot"],
                    ids,
                    edge_true,
                    on_true,
                    unknown_true,
                )
        if node.children and "onDone" in node.config:
            # Completion leaves from the compound state's final atomic descendants.
            _add_transition_edges(
                node,
                _final_descendants(node),
                "onDone",
                node.config["onDone"],
                ids,
                edge_true,
                on_true,
                unknown_true,
            )
        for child in node.children.values():
            walk(child)

    walk(root)


def _closure(states: list[str], edges: set[tuple[str, str]]) -> set[tuple[str, str]]:
    reach = {(state, state) for state in states}
    reach.update(edges)
    changed = True
    while changed:
        changed = False
        for left in states:
            for mid in states:
                if (left, mid) not in reach:
                    continue
                for right in states:
                    if (mid, right) in reach and (left, right) not in reach:
                        reach.add((left, right))
                        changed = True
    return reach


def _bool_rows(
    left: list[str],
    right: list[str],
    truth: set[tuple[str, str]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for a in left:
        for b in right:
            rows.append({"args": [a, b], "value": (a, b) in truth})
    return rows


def _bool_rows3(
    states: list[str],
    events: list[str],
    targets: list[str],
    truth: set[tuple[str, str, str]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for state in states:
        for event in events:
            for target in targets:
                rows.append({"args": [state, event, target], "value": (state, event, target) in truth})
    return rows
