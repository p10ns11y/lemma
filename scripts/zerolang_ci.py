#!/usr/bin/env python3
"""CI helpers for the zerolang range_sum cross-check.

`report` records inspect-elf and verify-leaf facts and always exits 0.
`compare` builds the three range_sum programs and fails if outputs differ.
zerolang verifies only the authored machine code in zerolang/range_sum.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".zerolang-work"
REPORT_DIR = WORK / "report"
ZERO = ROOT / ".zerolang-bin" / "zero"
PROJECT = ROOT / "zerolang" / "range_sum"


def run(command: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def load_json(text: str) -> object:
    text = text.strip()
    if not text:
        return {"ok": False, "code": "empty-output"}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"ok": False, "code": "invalid-json", "raw": text}


def ensure_cc() -> str:
    compiler = "cc" if shutil_which("cc") else "gcc" if shutil_which("gcc") else ""
    if not compiler:
        raise SystemExit("error: C compiler not found")
    return compiler


def shutil_which(name: str) -> str | None:
    from shutil import which

    return which(name)


def build_lemma(output: Path) -> None:
    proc = run([str(ROOT / "lemma"), "build", "bench/corpus/range_sum.lm", "-o", str(output)])
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit("error: lemma build failed")


def capture_host(binary: Path) -> dict[str, object]:
    proc = subprocess.run([str(binary)], capture_output=True, check=False)
    return {
        "stdout": proc.stdout.decode("utf-8", "replace"),
        "stderr": proc.stderr.decode("utf-8", "replace"),
        "exit": proc.returncode,
        "stdout_hex": proc.stdout.hex(),
        "stderr_hex": proc.stderr.hex(),
    }


def report() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    summary_lines = [
        "## zerolang inspect-elf and verify-leaf report",
        "",
        "This report never fails the job. zerolang verifies only the authored machine code in `zerolang/range_sum`. Lemma and `cc` output are not zerolang-verified.",
        "",
    ]
    payload: dict[str, object] = {
        "note": "zerolang verifies only the authored machine code. Lemma and cc binaries are inspected, not verified.",
        "inspect_elf": None,
        "verify_leaf_main": None,
        "errors": [],
    }
    try:
        if not ZERO.is_file():
            raise RuntimeError(f"missing {ZERO}")
        binary = WORK / "lemma_range_sum"
        WORK.mkdir(parents=True, exist_ok=True)
        build_lemma(binary)
        inspect = run([str(ZERO), "inspect-elf", "--elf", str(binary), "--compact"])
        inspect_json = load_json(inspect.stdout)
        payload["inspect_elf"] = {
            "exit": inspect.returncode,
            "report": inspect_json,
        }
        write_json(REPORT_DIR / "inspect-elf.json", payload["inspect_elf"])
        leaf = run(
            [
                str(ZERO),
                "verify-leaf",
                "--elf",
                str(binary),
                "--symbol",
                "main",
                "--compact",
            ]
        )
        leaf_json = load_json(leaf.stdout)
        payload["verify_leaf_main"] = {
            "exit": leaf.returncode,
            "report": leaf_json,
        }
        write_json(REPORT_DIR / "verify-leaf-main.json", payload["verify_leaf_main"])
        inspect_ok = isinstance(inspect_json, dict)
        whole = inspect_json.get("whole_image_verified") if inspect_ok else None
        binary_class = inspect_json.get("binary_class") if inspect_ok else None
        leaf_code = leaf_json.get("code") if isinstance(leaf_json, dict) else None
        leaf_ok = leaf_json.get("ok") if isinstance(leaf_json, dict) else None
        summary_lines.extend(
            [
                f"- inspect-elf exit: {inspect.returncode}",
                f"- inspect-elf whole_image_verified: {whole}",
                f"- inspect-elf binary_class: {binary_class}",
                f"- verify-leaf main exit: {leaf.returncode}",
                f"- verify-leaf main ok: {leaf_ok}",
                f"- verify-leaf main code: {leaf_code}",
                "",
            ]
        )
    except (Exception, SystemExit) as err:  # report must never fail the job
        payload["errors"].append(str(err))
        summary_lines.extend([f"- report error: {err}", ""])
    write_json(REPORT_DIR / "report.json", payload)
    summary = "\n".join(summary_lines)
    (REPORT_DIR / "summary.md").write_text(summary, encoding="utf-8")
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write(summary)
            if not summary.endswith("\n"):
                handle.write("\n")
    print(summary)
    return 0


def compare() -> int:
    ensure_cc()
    if not ZERO.is_file():
        print(f"error: missing {ZERO}", file=sys.stderr)
        return 1
    WORK.mkdir(parents=True, exist_ok=True)
    lemma_bin = WORK / "lemma_range_sum"
    c_bin = WORK / "c_range_sum"
    build_lemma(lemma_bin)
    compiler = ensure_cc()
    built = run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-Wno-unused-variable",
            "-Wno-unused-parameter",
            "-o",
            str(c_bin),
            str(ROOT / "bench/corpus/range_sum.c"),
        ]
    )
    if built.returncode != 0:
        sys.stderr.write(built.stderr)
        print("error: hand-written C build failed", file=sys.stderr)
        return 1

    verified = run([str(ZERO), "verify", "--project", str(PROJECT), "--compact"])
    if verified.returncode != 0:
        sys.stderr.write(verified.stdout)
        sys.stderr.write(verified.stderr)
        print("error: authored zerolang project failed verify", file=sys.stderr)
        return 1

    ran = run(
        [
            str(ZERO),
            "run-elf",
            "--elf",
            str(PROJECT / "app"),
            "--project",
            str(PROJECT),
            "--compact",
        ]
    )
    run_json = load_json(ran.stdout)
    if ran.returncode != 0 or not isinstance(run_json, dict) or not run_json.get("ok"):
        sys.stderr.write(ran.stdout)
        sys.stderr.write(ran.stderr)
        print("error: authored zerolang project failed to run", file=sys.stderr)
        return 1

    zerolang_out = {
        "stdout": bytes.fromhex(str(run_json.get("stdout") or "")).decode("utf-8", "replace"),
        "stderr": bytes.fromhex(str(run_json.get("stderr") or "")).decode("utf-8", "replace"),
        "exit": run_json.get("exit"),
        "stdout_hex": run_json.get("stdout") or "",
        "stderr_hex": run_json.get("stderr") or "",
        "verified": run_json.get("verified"),
    }
    lemma_out = capture_host(lemma_bin)
    c_out = capture_host(c_bin)
    outputs = {
        "lemma": lemma_out,
        "handwritten_c": c_out,
        "zerolang": zerolang_out,
        "note": "zerolang verifies only the authored machine code. Matching outputs do not verify the Lemma or cc binaries.",
    }
    write_json(WORK / "outputs.json", outputs)
    print("lemma:", repr(lemma_out["stdout"]), "exit", lemma_out["exit"])
    print("handwritten_c:", repr(c_out["stdout"]), "exit", c_out["exit"])
    print("zerolang:", repr(zerolang_out["stdout"]), "exit", zerolang_out["exit"])

    keys = ("stdout", "stderr", "exit")
    mismatch = False
    for key in keys:
        values = {name: outputs[name][key] for name in ("lemma", "handwritten_c", "zerolang")}
        if len(set(values.values())) != 1:
            mismatch = True
            print(f"error: {key} mismatch: {values}", file=sys.stderr)
    if lemma_out["stdout"] != "100000\n" or lemma_out["exit"] != 0:
        mismatch = True
        print("error: lemma range_sum output is not 100000 followed by a newline", file=sys.stderr)
    return 1 if mismatch else 0


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in {"report", "compare"}:
        print("usage: scripts/zerolang_ci.py report|compare", file=sys.stderr)
        return 2
    if argv[1] == "report":
        return report()
    return compare()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
