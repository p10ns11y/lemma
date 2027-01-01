# check-bin

`./lemma check-bin <binary>` inspects a linked ELF x86-64 binary and exits non-zero with one line per violation.

It fails when a `PT_LOAD` segment is both writable and executable, when an undefined dynamic symbol is missing from [`config/check-bin-allowlist.toml`](../config/check-bin-allowlist.toml), or when an executable section contains a decoded `syscall`, `sysenter`, or `int 0x80` instruction. The emitter generates `lm_idx_*` helpers that call `abort` on an out-of-bounds slice index. If a binary defines those helpers, each one must still call `abort`. The emitter does not pass `-fstack-protector*`, so `check-bin` does not require `__stack_chk_fail`.

CI builds every bench corpus program and runs `check-bin` on each binary. That step is required: a corpus failure fails the job.

`check-bin` does not prove that the binary matches the Lemma source, that `cc` compiled the emitted C correctly, or that the program is free of other machine-code faults.
