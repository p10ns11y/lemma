"""Load a .lm file, its .lmi file, and the modules it imports."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lemma.ast import Diagnostic, LocatedError, ModulePair, Program, Span
from lemma.parse import parse


@dataclass
class LoadResult:
    program: Program | None
    diagnostics: list[Diagnostic]
    sources: dict[str, str]


def load_program(entry: str) -> LoadResult:
    loader = Loader()
    loader.load_file(Path(entry), need_interface=False, use_span=None)
    if loader.diagnostics:
        return LoadResult(None, loader.diagnostics, loader.sources)
    stem = Path(entry).stem
    return LoadResult(Program(stem, loader.modules), [], loader.sources)


class Loader:
    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []
        self.sources: dict[str, str] = {}
        self.modules: dict[str, ModulePair] = {}
        self.stack: list[str] = []

    def load_file(self, path: Path, need_interface: bool, use_span: Span | None) -> None:
        display = normalize(path)
        stem = path.stem
        if stem in self.stack:
            self._fail(use_span, display, f"import cycle on module {stem}")
            return
        if stem in self.modules:
            return
        if path.suffix != ".lm":
            self._fail(use_span, display, "expected a .lm source file")
            return
        text = self._read(path, display, use_span)
        if text is None:
            return
        try:
            source = parse(text, display, interface=False)
        except LocatedError as err:
            self.diagnostics.append(err.diagnostic)
            return
        interface_path = path.with_suffix(".lmi")
        interface_display = normalize(interface_path)
        interface = None
        if interface_path.is_file():
            interface_text = self._read(interface_path, interface_display, None)
            if interface_text is None:
                return
            try:
                interface = parse(interface_text, interface_display, interface=True)
            except LocatedError as err:
                self.diagnostics.append(err.diagnostic)
                return
        elif need_interface:
            self._fail(
                use_span,
                display,
                f"module {stem} needs an interface file {interface_display}",
            )
            return
        self.stack.append(stem)
        loaded: set[str] = set()
        for used, span in source.uses:
            if used in loaded:
                continue
            loaded.add(used)
            self.load_file(path.parent / f"{used}.lm", True, span)
        self.stack.pop()
        self.modules[stem] = ModulePair(source, interface)

    def _read(self, path: Path, display: str, use_span: Span | None) -> str | None:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            self._fail(use_span, display, f"cannot read {display}")
            return None
        self.sources[display] = text
        return text

    def _fail(self, span: Span | None, display: str, message: str) -> None:
        if span is None:
            self.diagnostics.append(Diagnostic(display, 1, 1, message))
            return
        self.diagnostics.append(Diagnostic(span.path, span.line, span.column, message))


def normalize(path: Path) -> str:
    text = path.as_posix()
    if text.startswith("./"):
        return text[2:]
    return text
