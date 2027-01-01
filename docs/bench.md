# Benchmarks

`python3 bench/run` measures a small corpus in `bench/corpus`. Each Lemma program has a hand-written C equivalent. The script records front-end time (load, `verify`, C emit), check time (`verify` alone), `cc` time, Lemma runtime, and hand-written C runtime. It builds both sides twice: once with the existing flags and no `-O` option (`-O0`), and once with those flags plus `-O2`. It takes the median of the run count in `bench/config.json` and writes JSON plus a Markdown table for each profile.

The CI bench job keeps those absolute times in the job log, the job summary, and the tables below. Absolute times never fail the job. The only fail signals are ratios measured on the same runner in the same job: Lemma runtime over hand-written C runtime, per program and per profile (`-O0`, `-O2`), and front-end time over a fixed calibration step timed in the same job. `bench/baseline.json` stores those ratios. A ratio fails only when it grows by more than 10%, and a confirmation rerun in the same job shows the same rise. The Lemma-to-C ratio counts toward failure only when the hand-written C runtime in that run is at least `ratio_min_c_runtime_ms` in `bench/config.json` (5 ms). Below that, process start-up takes most of both runtimes, so the ratio stays in the report and never fails the job. Today only `mix_points` runs long enough to count. The front-end signal is the summed front-end time of all programs over the calibration step, per profile. Each program's front end takes under 3 ms, so its own ratio stays in the report only.

The calibration step is a deterministic integer loop with no I/O. Each of `calibration_iterations` in `bench/config.json` (500000) does `acc = (acc + i * 3) ^ (acc >> 1)` and keeps the low 32 bits. The job takes the median of the same run count used for the other timings. Front-end time divided by that median is the front-end ratio. A uniformly slower runner raises every absolute time together and leaves the ratios unchanged. The run count is 31 so each median sits on a larger sample.

`-O0` compares unoptimized code. `-O2` is closer to real builds.

The `-O0` table below is from the CI bench job on 1 January 2027. Runner: ubuntu-latest, image ubuntu-26.04 version 20261220.41.1 (Ubuntu 26.04.1 LTS). Machine class: Linux x86_64, 4 CPU. Median of 31 runs. Times are milliseconds.

| Program | Front end (ms) | Check (ms) | cc (ms) | Runtime (ms) | Hand-written C runtime (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| calc | 1.591 | 0.286 | 32.843 | 0.671 | 0.506 |
| hello | 0.383 | 0.070 | 31.015 | 0.682 | 0.496 |
| mix_points | 1.192 | 0.221 | 35.230 | 155.924 | 121.688 |
| range_sum | 0.479 | 0.088 | 31.590 | 0.792 | 0.623 |
| shapes | 2.870 | 0.529 | 35.874 | 0.649 | 0.497 |

The `-O2` table below is from the CI bench job on head `895f7f4`, 1 January 2027. Runner: ubuntu-latest, image ubuntu-26.04 version 20261220.41.1 (Ubuntu 26.04.1 LTS). Machine class: Linux x86_64, 4 CPU. Median of 31 runs. Times are milliseconds.

| Program | Front end (ms) | Check (ms) | cc (ms) | Runtime (ms) | Hand-written C runtime (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| calc | 1.415 | 0.213 | 33.078 | 0.676 | 0.583 |
| hello | 0.304 | 0.050 | 31.486 | 0.655 | 0.580 |
| mix_points | 1.055 | 0.175 | 43.431 | 77.847 | 77.199 |
| range_sum | 0.459 | 0.067 | 35.546 | 0.744 | 0.620 |
| shapes | 2.575 | 0.390 | 36.741 | 0.678 | 0.591 |

`mix_points` walks 1,500,000 struct values and prints a checksum. The Lemma binary and the hand-written C twin both print `36294824` at `-O0` and at `-O2`. At `-O0`, Lemma runtime is 155.924 ms and hand-written C runtime is 121.688 ms, a Lemma-to-C ratio of 1.281. Pull request #37 makes ordinary signed `+`, `-`, `*`, and unary `-` trap on overflow, while the hand-written C reference stays unchecked. A later change drops a check only when range analysis proves the result fits in `i32`. After inlining the checks, CI measured a `-O0` ratio of 2.03 (run 53168213027), so `bench/baseline.json` now holds 2.033382 for `mix_points` at `-O0` only. The `-O2` baseline, every other program, and the 10% threshold are unchanged. The `-O2` ratio near 1.0 is the speed bar. A follow-up removes checks that a range analysis proves cannot overflow, then lowers this baseline again. At `-O2`, Lemma runtime is 77.847 ms and hand-written C runtime is 77.199 ms, a Lemma-to-C ratio of 1.008.

```sh
python3 bench/run
```

Why: this records compile and runtime medians for the corpus.
