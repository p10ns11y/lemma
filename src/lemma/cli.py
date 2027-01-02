"""Command line entry for the Lemma compiler."""

from __future__ import annotations

import argparse
import sys

from lemma.build import build_program
from lemma.escapes import emit_escapes
from lemma.fmt import emit_fmt
from lemma.latex import emit_latex
from lemma.parse_dump import dump_parse
from lemma.testrun import run_tests
from lemma.teximport import emit_load
from lemma.tokens import dump_tokens


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lemma")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="compile a .lm file to a binary")
    build.add_argument("file", help="source file (.lm)")
    build.add_argument("-o", "--output", required=True, help="output binary")
    build.add_argument(
        "--emit-c",
        metavar="PATH",
        help="keep the generated C at PATH",
    )
    tokens = sub.add_parser("tokens", help="dump tokens for a source file")
    tokens.add_argument("file", help="source or interface file")
    parse_cmd = sub.add_parser("parse", help="dump the parse tree for a source file")
    parse_cmd.add_argument("file", help="source or interface file")
    latex = sub.add_parser("latex", help="print an interface file as LaTeX")
    latex.add_argument("file", help="interface file (.lmi) or source file (.lm)")
    latex.add_argument(
        "--json",
        action="store_true",
        help="print the formulas as a JSON list",
    )
    load = sub.add_parser("load", help="import a .tex file as an interface")
    load.add_argument("file", help="LaTeX file (.tex)")
    fmt = sub.add_parser("fmt", help="rewrite a file to canonical Unicode")
    fmt.add_argument("file", help="source or interface file")
    escapes = sub.add_parser("escapes", help="list escape forms in a source file")
    escapes.add_argument("file", help="source file (.lm)")
    check_bin = sub.add_parser("check-bin", help="inspect a linked ELF x86-64 binary")
    check_bin.add_argument("binary", help="linked binary to inspect")
    check_contract = sub.add_parser(
        "check-contract",
        help="evaluate .lmi invariants over facts or a program",
    )
    check_contract.add_argument("file", help="interface file (.lmi)")
    mode = check_contract.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--facts",
        help="JSON file of domain members and fact tables",
    )
    mode.add_argument(
        "--program",
        help="program file (.lm) whose functions the invariants call",
    )
    check_contract.add_argument(
        "--config",
        help="JSON config for MiniZinc timeout and bounded testing",
    )
    bbox_facts = sub.add_parser(
        "bbox-facts",
        help="add the ancestor closure to a bbox facts file",
    )
    bbox_facts.add_argument("file", help="bbox facts JSON")
    bbox_facts.add_argument("-o", "--output", required=True, help="facts JSON to write")
    c_facts = sub.add_parser(
        "c-facts",
        help="extract C legibility facts from a .lm module",
    )
    c_facts.add_argument("file", nargs="?", help="program file (.lm)")
    c_facts.add_argument("--project", help="C project directory with compile_commands.json")
    c_facts.add_argument("--prefix", default="lm_", help="required prefix for project symbols")
    c_facts.add_argument("--allow", action="append", default=[], help="allowed external helper")
    c_facts.add_argument("--header", help="public header for the ABI check")
    c_facts.add_argument("--base-header", help="base header for the ABI bump check")
    c_facts.add_argument("-o", "--output", required=True, help="facts JSON, or a directory of profile facts")
    flow_facts = sub.add_parser(
        "flow-facts",
        help="extract check-contract facts from an XState v5 machine JSON file",
    )
    flow_facts.add_argument("file", help="XState v5 machine config (.json)")
    flow_facts.add_argument("-o", "--output", required=True, help="facts JSON to write")
    check_flow = sub.add_parser(
        "check-flow",
        help="extract flow facts and check contracts/flow.lmi",
    )
    check_flow.add_argument("file", help="XState v5 machine config (.json)")
    test_cmd = sub.add_parser("test", help="run test_* functions in .lm files")
    test_cmd.add_argument("paths", nargs="*", help="files or directories (default: .)")
    test_cmd.add_argument(
        "--filter",
        dest="filter_pattern",
        help="run tests whose path or name contains this pattern",
    )
    args = parser.parse_args(argv)
    if args.command == "build":
        return build_program(args.file, args.output, emit_c_path=args.emit_c)
    if args.command == "tokens":
        return dump_tokens(args.file)
    if args.command == "parse":
        return dump_parse(args.file)
    if args.command == "latex":
        return emit_latex(args.file, as_json=args.json)
    if args.command == "load":
        return emit_load(args.file)
    if args.command == "fmt":
        return emit_fmt(args.file)
    if args.command == "escapes":
        return emit_escapes(args.file)
    if args.command == "test":
        return run_tests(args.paths, args.filter_pattern)
    if args.command == "check-bin":
        from lemma.check_bin import run_check_bin

        return run_check_bin(args.binary)
    if args.command == "check-contract":
        if args.program:
            from lemma.check_contract_program import run_check_contract_program

            return run_check_contract_program(args.file, args.program, args.config)
        from lemma.check_contract import run_check_contract

        return run_check_contract(args.file, args.facts)
    if args.command == "bbox-facts":
        from lemma.bbox_facts import run_bbox_facts

        return run_bbox_facts(args.file, args.output)
    if args.command == "c-facts":
        if args.project:
            from lemma.c_project import run_c_facts_project

            return run_c_facts_project(
                args.project,
                args.output,
                args.prefix,
                args.allow,
                args.header,
                args.base_header,
            )
        if not args.file:
            print("error: c-facts needs a .lm file or --project", file=sys.stderr)
            return 2
        from lemma.c_facts import run_c_facts

        return run_c_facts(args.file, args.output)
    if args.command == "flow-facts":
        from lemma.flow_facts import run_flow_facts

        return run_flow_facts(args.file, args.output)
    if args.command == "check-flow":
        from lemma.flow_facts import run_check_flow

        return run_check_flow(args.file)
    return 1
