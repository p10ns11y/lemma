# zerolang as a machine-code cross-check

This note is research only. It records what [vercel-labs/zerolang](https://github.com/vercel-labs/zerolang) can check about machine code, and how Lemma could compare a `cc` binary with a zerolang program for the same small corpus job.

Sources were read on 1 January 2027:

- zerolang `main` at `78d0fda69b087a2f87240e9c5c28d02d09eb9e96`
- release [`v0.21.1`](https://github.com/vercel-labs/zerolang/releases/tag/v0.21.1)
- published docs at [zerolang.ai/docs](https://zerolang.ai/docs) and [`/llms.txt`](https://zerolang.ai/llms.txt) <!-- pre-push-allow -->
- Lemma `main` at `e935cb2`

Unknowns stay marked **Unknown**. A later code change is out of scope here.

## Why this is on the table

Lemma compiles to C. `cc` builds the binary. [Issue #11](https://github.com/p10ns11y/lemma/issues/11) proposes a Diverse Double-Compiling check: stage-0 may be Python or Rust, and the other implementation stays as a parity and DDC tool. Wheeler's chapter 4 says that check requires the two builds to produce the same result when run. Identical executables are outside that requirement ([`docs/reading/wheeler-ddc-chapter4.md`](reading/wheeler-ddc-chapter4.md), section 4.4).

zerolang is a different kind of second look. It does not compile Lemma. It checks and runs machine-code bytes that someone authored, or that a foreign ELF already contains ([README](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/README.md), [docs overview](https://zerolang.ai/docs)). <!-- pre-push-allow -->

The Lemma README currently lists "zerolang with `zero prove` for memory and termination" as a next backend. That sentence is a plan, not a measured result.

## 1. What zerolang can and cannot prove

### What it is

zerolang is a set of tools and conventions for writing machine code. It is not a programming language, and `zero` does not compile, assemble, or rewrite instructions ([README](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/README.md), [docs overview](https://zerolang.ai/docs), [`AGENTS.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/AGENTS.md)). <!-- pre-push-allow -->

Native targets today are Linux `x86_64` and Linux `aarch64` static ELF64, plus WebAssembly targets ([docs overview](https://zerolang.ai/docs), [`skills/zerolang/references/targets.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/skills/zerolang/references/targets.md)). The default leaf target is `linux-x86_64`. The getting-started page still walks through an AArch64 starter project ([getting started](https://zerolang.ai/docs/getting-started)). <!-- pre-push-allow -->

A leaf is a small pure routine. A whole program is a static ELF64 image. Those are different checks ([verifier](https://zerolang.ai/docs/verifier), [`docs/artifact-contract.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/artifact-contract.md)). <!-- pre-push-allow -->

### What a passing check can claim

| Claim | Tool | Source |
| --- | --- | --- |
| Two in-process decoders agree on instruction bounds, lengths, opcode classes, and registers | `zero verify-leaf`, project verify | [README](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/README.md), [ISA and decoders](https://zerolang.ai/docs/verifier/isa-and-decoders) | <!-- pre-push-allow -->
| Control flow is a reducible graph; every used byte is reachable; jumps land on instruction starts | `verifyStructure` | [CFG, bounds, and loop proofs](https://zerolang.ai/docs/verifier/proof-core) | <!-- pre-push-allow -->
| Natural loops meet five termination conditions | same | same page |
| Leaf memory stays inside the declared buffer and stack window | same | same page; [verifier](https://zerolang.ai/docs/verifier) | <!-- pre-push-allow -->
| A whole static ELF64 image matches its project ranges, `W^X` layout, and declared syscalls | `zero verify --project`, `zero verify-elf` | [`docs/artifact-contract.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/artifact-contract.md) §2; [verify-elf](https://zerolang.ai/docs/cli/verifier-and-catalog) | <!-- pre-push-allow -->
| A routine meets a `zerolang-spec-v1` postcondition, if every SMT condition discharges | `zero prove` | [proving routines](https://zerolang.ai/docs/prove) | <!-- pre-push-allow -->
| Public tests match stdout, stderr, and exit | `zero test`, `zero run-elf` | [tests](https://zerolang.ai/docs/program-format/tests); [whole programs](https://zerolang.ai/docs/runtime/whole-programs) | <!-- pre-push-allow -->

The assurance model splits those claims across seven axes: control flow, spatial memory, allocation liveness, syscalls, functional postconditions, constant-time timing, and secret erasure ([`docs/assurance-model.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/assurance-model.md)). A functional claim needs the first four axes to be non-empty.

Static verification fails closed. A fact the verifier cannot prove is a rejection ([`docs/artifact-contract.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/artifact-contract.md); [verifier](https://zerolang.ai/docs/verifier)). <!-- pre-push-allow -->

The verifier page is explicit about one split: **functional correctness is not proved statically**. Tests, hidden oracles, and traces check behavior at runtime ([verifier](https://zerolang.ai/docs/verifier), "Static versus runtime proof boundary"). <!-- pre-push-allow -->

### What it cannot prove

| Limit | Why | Source |
| --- | --- | --- |
| It does not prove that Lemma source matches a binary | zerolang never reads `.lm` files. A spec is a separate `spec.json` written for one routine | [proving routines](https://zerolang.ai/docs/prove) | <!-- pre-push-allow -->
| It does not prove the author's intent | People review `intent.md`. Other reviewers audit artifacts against that text. `zero` checks bytes against the spec and runs tests | [README](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/README.md) |
| It does not treat a `cc` binary as a zerolang project | A v1 project image is static, position-independent, with no `PT_INTERP`, no dynamic section, and zero load-time relocations | [`docs/artifact-contract.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/artifact-contract.md) §2 |
| `inspect-elf` is not whole-image verification | The report always carries `whole_image_verified: false` | [inspect-elf](https://zerolang.ai/docs/cli/verifier-and-catalog) | <!-- pre-push-allow -->
| Leaf profiles refuse calls, syscalls, and oversized routines | Default x86-64 leaf cap is 128 bytes. A direct call needs a pinned call-target table | [verifier](https://zerolang.ai/docs/verifier); [verify-leaf](https://zerolang.ai/docs/cli/verifier-and-catalog) | <!-- pre-push-allow -->
| `zero prove` refuses unmodeled instructions | On `linux-x86_64`: `syscall`, widening `mul`/`imul`, signed `idiv`, `lock` atomics, floating point, and some vector forms. Loops need explicit invariants and ranking measures | [proving routines](https://zerolang.ai/docs/prove), "Current limits" | <!-- pre-push-allow -->
| Side-channel proofs do not attest the CPU | Receipts record `cpu_timing_mode_attested: false` | [proving routines](https://zerolang.ai/docs/prove); [docs overview](https://zerolang.ai/docs) | <!-- pre-push-allow -->
| Transient execution is outside the model | Assumption ledger example: `speculation_unmodeled` | [`docs/assurance-model.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/assurance-model.md) |
| A HOL4/CakeML checker is optional and separate | `mechanized_certified` needs a pinned compiled checker. The C LRAT helper is only `kernel_checked` | [`formal/hol4/README.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/formal/hol4/README.md) |
| Published benchmark scorecards | The docs say the automated runner is not in the repository tree, so no measured scorecard is published there | [benchmarks](https://zerolang.ai/docs/benchmarks) | <!-- pre-push-allow -->

**Unknown:** whether `zero prove` can discharge a spec for any current Lemma corpus binary without rewriting that binary as a zerolang project. The prove docs require authored routine bytes, a spec, and usually a static verifier profile first.

**Unknown:** the exact size cap of every extended profile. The verifier table lists 128 bytes for both default leaf profiles. The project-commands page lists 128 bytes for `zerolang-leaf-v1`, 256 bytes for `zerolang-leaf-arm64-v1`, and 4,096 bytes for `zerolang-func-v2` ([project commands](https://zerolang.ai/docs/cli/project-commands)). Those two pages disagree on the AArch64 leaf cap. <!-- pre-push-allow -->

## 2. How to compare Lemma → C → `cc` with zerolang

Do not start by asking whether the two instruction streams are equal. Wheeler already says two correct compilers need not emit the same bytes. Compare **observable results** first, then ask which instruction-level claims each side can support.

### Two pipelines

```text
Lemma path                         zerolang path
---------                          -------------
range_sum.lm                       intent.md  (same job in prose)
    |                                  |
verify + emit C                    authored .hex or catalog bytes
    |                                  |
cc                                 zero verify / zero prove
    |                                  |
hosted ELF                         static ELF or leaf
    |                                  |
run, capture stdout                zero run-elf / zero test
```

Lemma's `range_sum` is:

```text
module range_sum

fn main() -> i32
    let total: i32 = ∑ i ∈ 0..100000, 1
    print(total)
    return 0
```

The hand-written C twin and the emitted C both add `1` one hundred thousand times, trap on `i32` overflow, print the total, and return 0 ([`bench/corpus/range_sum.lm`](../bench/corpus/range_sum.lm), [`bench/corpus/range_sum.c`](../bench/corpus/range_sum.c), `src/lemma/emit.py`). The expected stdout is `100000` followed by a newline.

A zerolang twin for the same job is a whole program, not a leaf. The leaf ABI is `(buf, len) -> integer` with no `print` ([program format](https://zerolang.ai/docs/program-format)). The v1 envelope can call one leaf, print the returned integer, and exit ([`docs/artifact-contract.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/artifact-contract.md)). `examples/seq` is a nearby whole-program shape: a static PIE that prints a number sequence with direct Linux syscalls ([`examples/seq/intent.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/examples/seq/intent.md)). <!-- pre-push-allow -->

`zero prove` can then check a **leaf** that returns the sum, if that leaf stays inside a modeled profile and has loop hints. Printing stays outside that leaf.

### Worked sketch for `range_sum`

These commands are a sketch. This research note does not add them to CI.

1. Build the Lemma program and keep the C:

```sh
work=$(mktemp -d)
./lemma build bench/corpus/range_sum.lm -o "$work/range_sum" --emit-c "$work/range_sum.c"
"$work/range_sum"
```

2. Record the host result. On this research machine the binary printed `100000`.

3. Inspect the `cc` image without treating inspection as a proof:

```sh
zero inspect-elf --elf "$work/range_sum"
zero symbols --elf "$work/range_sum" --match main
```

4. Try leaf verification of `main`. Expect a refusal on today's hosted binary. Record the refusal code.

5. Author a zerolang project whose `intent.md` states the same job: print `100000` and a newline, trap or refuse on `i32` overflow, exit 0. Check it with `zero verify --project` and `zero test --project`.

6. Compare only the public results: stdout, stderr, and exit status.

7. If a later proof is wanted, split the sum into a leaf that returns the `i32` total, write `spec.json` for that leaf, and run `zero prove`. Keep `print` in the envelope or in a separate authored range.

### What this machine measured

These runs used Lemma `e935cb2`, `cc` as Ubuntu clang 18.1.3, and zerolang `v0.21.1` on Linux `x86_64`. They are observations, not a CI result.

| Step | Result |
| --- | --- |
| `./lemma build bench/corpus/range_sum.lm` | Host run printed `100000` |
| Default `cc` image | ELF64 `ET_DYN`, dynamically linked, interpreter `/lib64/ld-linux-x86-64.so.2`, `NEEDED` `libc.so.6` |
| Emitted `main` | 135 bytes, 35 decoded instructions, calls `lm_trap` and `printf@plt` |
| `zero inspect-elf` on that image | `ok: true`, `whole_image_verified: false`, `binary_class: dynamic-pie`, leaf audit `none-verified` |
| `zero verify-leaf --elf … --symbol main` | Refused: `capacity-overflow`, "leaf is 135 bytes; the v1 maximum is 128" |
| Same symbol with `--abi sysv --profile zerolang-func-v2` | Refused: `edge-out-of-range`, "direct call requires a pinned call-target table" |
| `zero run-elf --elf …` with no project | Refused: `no-project` |
| `zero run-elf --unverified` in default `strict` mode | Refused: `elf-relocation` |
| `zero run-elf --unverified --elf-mode dynamic-pie` | Ran, exit 0, stdout hex `3130303030300a` (`100000\n`), `"verified": false` |
| `cc -static` rebuild of the emitted C | Host run printed `100000`. `inspect-elf` classed it `static-exec`. Default `strict` `run-elf` still refused `elf-relocation` because the image still has `.rela.plt`. `--elf-mode static-pie --unverified` ran and printed `100000`, still `"verified": false` |
| Static `main` under `verify-leaf` | Same call-table refusal as the dynamic image |
| CI `verify-leaf --symbol main` on the `cc` binary (x86_64 runner) | Refused: `elf-reloc-unsupported`, "unsupported linux-x86_64 relocation type 5" (`R_X86_64_COPY`). `inspect-elf` gives the same refusal. The report step records it and exits 0 |
| `verify-leaf --elf` on a `cc -c` object | Refused: `elf-type`, "e_type 1 is neither ET_EXEC nor ET_DYN". The object report extracts function bytes and runs `verify-leaf --hex` |
| Checked-in x86-64 byte-sum leaf from [`targets.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/skills/zerolang/references/targets.md) | `zero verify-leaf` accepted it: 25 bytes, profile `zerolang-leaf-v1` |

The published `run-elf` flag table lists `--elf-mode` as `strict` or `static-pie` ([host execution](https://zerolang.ai/docs/cli/host-execution)). The `v0.21.1` binary also accepted `dynamic-pie` on this machine. Treat that flag as observed CLI behavior until the docs list it. <!-- pre-push-allow -->

`inspect-elf` recommended `runtime-libc` for the dynamic image. The dynamic image also ran under the default syscall profile on this machine. **Unknown:** which syscall set a later CI job should pin.

## 3. What can be checked automatically

### Output equivalence on the corpus

This is the check that fits today's Lemma binaries.

For each program in [`bench/corpus`](../bench/corpus):

1. Build with `./lemma build`.
2. Run the binary on the host, or under `zero run-elf --unverified` with an ELF mode that admits the image.
3. Compare stdout, stderr, and exit with the hand-written C twin, and later with a zerolang twin.

Current corpus jobs and the results already named in the Lemma README or sources:

| Program | What a first check can compare |
| --- | --- |
| `hello` | stdout `hello` |
| `calc` | stdout `42`, `40`, `true` |
| `range_sum` | stdout `100000` |
| `shapes` | stdout `14`, `true`, `true` |
| `mix_points` | stdout `36294824` at `-O0` and `-O2` ([bench.md](bench.md)) |

A mismatch is a real failure. A match does **not** prove that `cc` compiled the Lemma semantics. It only shows that these binaries agreed on these runs.

`mix_points` is a poor first zerolang twin: 1,500,000 struct steps, well past leaf caps. Start with `hello` or `range_sum`.

### Instruction-level claims

These can be automatic, with a narrower subject than "the Lemma binary is verified":

| Check | Automatic today? | Notes |
| --- | --- | --- |
| Dual-decode and leaf verify of a **zerolang-authored** `range_sum` leaf | Yes, if the leaf stays in profile | This checks the twin, not `cc` output |
| `zero prove` of that leaf against a written spec | Yes, if the solver, hints, and modeled instructions cooperate | Needs Z3 or Bitwuzla on `PATH` ([install](https://zerolang.ai/docs/install)) | <!-- pre-push-allow -->
| `inspect-elf` of the Lemma `cc` binary | Yes | Hardening and symbol facts only; `whole_image_verified` stays false |
| `verify-leaf` of `main` from today's `cc` image | The command runs; acceptance is not expected | Observed refusals above |
| `verify-elf` of the Lemma `cc` binary as a zerolang project | No, not without a matching static project image | Artifact contract §2; observed `PT_INTERP` / relocation refusals |
| Bit-identical machine code from `cc` and zerolang | No | Different producers; DDC does not ask for this |

Instruction-level comparison of `cc` output against zerolang output is the wrong first equality. A useful later check is: extract a relocation-free, call-free slice if one exists, or rewrite the hot computation as a leaf and prove **that** leaf.

### Platform limits

Lemma CI today uses `ubuntu-latest` ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)). The README bench jobs record Linux `x86_64`.

Current zerolang targets include Linux `x86_64` as well as Linux `aarch64`. On Linux `x86_64`, `v0.21.1` reported native `guest-exec` for x86-64 profiles and the built-in AArch64 emulator for `linux-aarch64` profiles (`zero host-features`). Prebuilt releases ship `guest-exec-linux-x64` only. Linux `aarch64` `guest-exec` is a source build ([install](https://zerolang.ai/docs/install), [docs overview](https://zerolang.ai/docs)). <!-- pre-push-allow -->

That leaves three ways to involve AArch64:

| Option | What it buys | Cost |
| --- | --- | --- |
| Stay on current `x86_64` runners; check x86-64 Lemma binaries and x86-64 zerolang twins | Matches today's CI and today's default `cc` | Lowest. Public-repo standard runners are free ([GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)) |
| Stay on `x86_64`; verify and run **AArch64 zerolang** images on the built-in emulator | AArch64 proofs and runs without an ARM machine | Emulator time. **Unknown:** measured slowdown of that emulator on the Lemma corpus |
| Cross-compile Lemma C with an `aarch64` `cc`, then run under the zerolang emulator or `qemu-user` | An AArch64 Lemma binary on an `x86_64` runner | Extra toolchain. This research machine had neither `aarch64-linux-gnu-gcc` nor `qemu-aarch64`. QEMU user-mode slowdown for Lemma is **Unknown**. One Debian 13 report measured about 3.9× to 8.0× on small user-mode tests; that is not a Lemma number ([hvr.biz, 21 Oct 2026](https://hvr.biz/articles/topic.php?slug=binfmt-misc-qemu-user-arm64-on-x86-debian)) |
| Add GitHub ARM64 Linux runners (`ubuntu-24.04-arm` and kin) | Native AArch64 `cc` and native AArch64 zerolang runs | Public repos: standard ARM64 runners are free, 4 vCPU / 16 GB. Private repos: 2 vCPU / 8 GB at [$0.005/min](https://docs.github.com/en/billing/reference/actions-runner-pricing), versus $0.006/min for 2-core x64. `p10ns11y/lemma` is public today |

Native AArch64 execution of Lemma binaries still needs an AArch64 `cc` or a cross compiler. Lemma's build looks up `cc` or `gcc` on the host ([`src/lemma/build.py`](../src/lemma/build.py)). A freestanding static target is still planned ([overview.md](overview.md)).

**Unknown:** whether GitHub's `ubuntu-latest` image will keep reporting `x86_64` after a future image change. The workflow file does not pin the architecture.

## 4. Recommended next step

Keep the first follow-up on the current `x86_64` CI runners. Do not add an ARM64 job until an x86-64 output check exists.

A later **code** PR, separate from this note, would contain:

1. A pinned zerolang `v0.21.1` (or a later named release) install, with `CHECKSUMS.txt` verification.
2. A script that builds each corpus program with `./lemma build`, runs it, and records stdout, stderr, and exit.
3. The same script running `zero inspect-elf` on each Lemma binary and storing `whole_image_verified` plus the refusal codes from `verify-leaf --symbol main`.
4. One checked-in zerolang project for `range_sum` or `hello`, authored as zerolang bytes, with `intent.md`, `project.json`, and `tests/public.json`.
5. A compare step: Lemma host output, hand-written C output, and zerolang project output must match.
6. No change to the Lemma compiler, and no claim that `cc` output is zerolang-verified.

Leave `zero prove` of a sum leaf, static or freestanding Lemma binaries, and an AArch64 runner for a later slice, after the output check is boring and green.

## 5. Unlinked-object leaf report

CI job `zerolang` now also builds every bench corpus program that has both a `.lm` file and a hand-written `.c` twin, keeps the emitted C, and compiles that C with `cc -c` for three report profiles: the bench O0 flags, the bench O2 flags, and a `leaf` profile. The leaf profile uses the bench O2 flags plus `-fno-inline`. When the compiler accepts them, it also adds `-fno-inline-small-functions` and `-fkeep-static-functions`. The leaf compile reads a report-only copy of the emitted C that marks each static helper `noinline` and `used`, so `lm_` helpers stay separate functions. At O2 those helpers are static and `cc` inlines or removes them. The default emitter output is unchanged. The linked binary is not the subject of this step. Linking adds `R_X86_64_COPY` (relocation type 5), which `verify-leaf --elf` refuses as `elf-reloc-unsupported`.

`zero verify-leaf --elf` on a `cc -c` object refuses `elf-type`: `e_type 1` is neither `ET_EXEC` nor `ET_DYN`. The report therefore takes each defined function's bytes from that unlinked object and runs `zero verify-leaf --hex` on those bytes. The per-function table (program, profile, function, result, refusal code) is written to the `zerolang-report` artifact and to the job summary. Leaf `objdump` listings sit beside that table. A row refused with `edge-out-of-range` is labeled `calls out (relocation)` when the out-of-range jump or call targets an unresolved relocation in that object; the raw refusal code stays in its own column. A refusal never fails the job.

In the leaf profile, `lm_math_add` and `lm_math_sub` from `calc` are accepted.

An accepted function is the only positive claim this report makes. Acceptance covers only the leaf functions zerolang checks. A refused row is a leaf-profile result, not a proof that the function is unsafe. An accepted row would still not verify the Lemma program, the emitted C, or the linked `cc` binary. zerolang verifies only the authored machine code in `zerolang/range_sum`.

This report is the leaf table. A later `lemma check-bin` can sit beside it and inspect the linked image for writable-and-executable segments, imports, raw syscall instructions, and the bounds-trap or stack-protector sites the emitter promises. That later check is out of scope here.

## Sources

Lemma: [`README.md`](../README.md), [`docs/overview.md`](overview.md), [`docs/bench.md`](bench.md), [`docs/REFERENCE.md`](REFERENCE.md), [`src/lemma/build.py`](../src/lemma/build.py), [`src/lemma/emit.py`](../src/lemma/emit.py), [`bench/corpus/range_sum.lm`](../bench/corpus/range_sum.lm), [`bench/corpus/range_sum.c`](../bench/corpus/range_sum.c), [`.github/workflows/ci.yml`](../.github/workflows/ci.yml), [`docs/reading/wheeler-ddc-chapter4.md`](reading/wheeler-ddc-chapter4.md), [issue #11](https://github.com/p10ns11y/lemma/issues/11), [issue #2](https://github.com/p10ns11y/lemma/issues/2).

zerolang: [README](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/README.md), [`AGENTS.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/AGENTS.md), [`docs/artifact-contract.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/artifact-contract.md), [`docs/assurance-model.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/docs/assurance-model.md), the repository benchmark protocol behind [benchmarks](https://zerolang.ai/docs/benchmarks), [`formal/hol4/README.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/formal/hol4/README.md), [`skills/zerolang/references/targets.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/skills/zerolang/references/targets.md), [`examples/seq/intent.md`](https://github.com/vercel-labs/zerolang/blob/78d0fda69b087a2f87240e9c5c28d02d09eb9e96/examples/seq/intent.md), [docs overview](https://zerolang.ai/docs), [install](https://zerolang.ai/docs/install), [getting started](https://zerolang.ai/docs/getting-started), [program format](https://zerolang.ai/docs/program-format), [verifier](https://zerolang.ai/docs/verifier), [prove](https://zerolang.ai/docs/prove), [host execution](https://zerolang.ai/docs/cli/host-execution), [verify-elf and inspect-elf](https://zerolang.ai/docs/cli/verifier-and-catalog), [whole programs](https://zerolang.ai/docs/runtime/whole-programs), [benchmarks](https://zerolang.ai/docs/benchmarks), [release v0.21.1](https://github.com/vercel-labs/zerolang/releases/tag/v0.21.1). <!-- pre-push-allow -->

Runners: [GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners), [Actions runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing).
