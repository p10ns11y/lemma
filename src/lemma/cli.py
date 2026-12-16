"""Command line entry for the Lemma compiler."""

from __future__ import annotations

import argparse

from lemma.build import build_program


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lemma")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="compile a .lm file to a binary")
    build.add_argument("file", help="source file (.lm)")
    build.add_argument("-o", "--output", required=True, help="output binary")
    args = parser.parse_args(argv)
    if args.command == "build":
        return build_program(args.file, args.output)
    return 1
