"""Fact log filled by the Python emitter while it writes C."""

from __future__ import annotations


class FactLog:
    def __init__(self) -> None:
        self.sections: list[str] = []
        self.symbols: list[str] = []
        self.funcs: dict[str, dict[str, int | bool]] = {}
        self.calls: set[tuple[str, str]] = set()
        self.literals: list[tuple[str, int, bool]] = []
        self.loops: list[tuple[str, bool]] = []
        self.current: str | None = None
        self.func_lines = 0
        self.max_depth = 0

    def section(self, name: str) -> None:
        self.sections.append(name)

    def symbol(self, name: str) -> None:
        if name not in self.symbols:
            self.symbols.append(name)

    def begin_func(self, name: str) -> None:
        self.current = name
        self.func_lines = 0
        self.max_depth = 0
        self.symbol(name)
        self.funcs[name] = {
            "lines": 0,
            "depth": 0,
            "goto": False,
            "stack": 0,
            "indirect": False,
        }

    def note_line(self, depth: int) -> None:
        if self.current is None:
            return
        self.func_lines += 1
        self.max_depth = max(self.max_depth, depth)

    def end_func(self) -> None:
        if self.current is None:
            return
        previous = self.funcs[self.current]
        self.funcs[self.current] = {
            "lines": self.func_lines,
            "depth": self.max_depth,
            "goto": bool(previous["goto"]),
            "stack": int(previous["stack"]),
            "indirect": bool(previous["indirect"]),
        }
        self.current = None

    def call(self, callee: str) -> None:
        if self.current is None:
            return
        self.symbol(callee)
        if callee not in self.funcs:
            self.funcs[callee] = {
                "lines": 0,
                "depth": 0,
                "goto": False,
                "stack": 0,
                "indirect": False,
            }
        self.calls.add((self.current, callee))

    def literal(self, value: int, named: bool = False) -> None:
        owner = self.current if self.current is not None else "file"
        self.literals.append((owner, value, named))

    def loop(self, bounded: bool) -> None:
        owner = self.current if self.current is not None else "file"
        self.loops.append((f"{owner}_{len(self.loops)}", bounded))

    def mark_goto(self) -> None:
        if self.current is None:
            return
        self.funcs[self.current]["goto"] = True

    def add_stack(self, nbytes: int) -> None:
        if self.current is None:
            return
        self.funcs[self.current]["stack"] = int(self.funcs[self.current]["stack"]) + nbytes

    def mark_indirect(self) -> None:
        if self.current is None:
            return
        self.funcs[self.current]["indirect"] = True
