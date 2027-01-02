# Benchmarks

`python3 bench/run` measures a small corpus in `bench/corpus`. Each Lemma program has a hand-written C equivalent. The script records front-end time (load, `verify`, C emit), check time (`verify` alone), `cc` time, Lemma runtime, and hand-written C runtime. It builds both sides twice: once with the existing flags and no `-O` option (`-O0`), and once with those flags plus `-O2`. Check, `cc`, and runtime take the median of the run count in `bench/config.json` (31). Each front-end timing and the calibration step take the median of 5 runs in the same job. The script writes JSON plus a Markdown table for each profile.

The CI bench job keeps those absolute times in the job log, the job summary, and the tables below. Absolute times never fail the job. The only fail signals are ratios measured on the same runner in the same job: Lemma runtime over hand-written C runtime, per program and per profile (`-O0`, `-O2`), and front-end time over a fixed calibration step timed in the same job. `bench/baseline.json` stores those ratios. A ratio fails only when it grows by more than 10%, and a confirmation rerun in the same job shows the same rise. The Lemma-to-C ratio counts toward failure only when the hand-written C runtime in that run is at least `ratio_min_c_runtime_ms` in `bench/config.json` (5 ms). Below that, process start-up takes most of both runtimes, so the ratio stays in the report and never fails the job. Today only `mix_points` runs long enough to count. The front-end signal is the summed front-end time of all programs over the calibration step, per profile. Each program's front end takes under 3 ms, so its own ratio stays in the report only.

The calibration step is a deterministic integer loop with no I/O. Each of `calibration_iterations` in `bench/config.json` (500000) does `acc = (acc + i * 3) ^ (acc >> 1)` and keeps the low 32 bits. The job takes the median of 5 calibration runs. Front-end time divided by that median is the front-end ratio. A uniformly slower runner raises every absolute time together and leaves the ratios unchanged. Check, `cc`, and runtime still use 31 runs.

`bench/config.json` stores the calibration band `calibration_median_ms` with `min` 40, `max` 90, and a `reason`. `python3 bench/run --check-baseline` is the CI bench check. When the calibration median is below 40 ms or above 90 ms, that check exits 1 and prints `bad runner: calibration median X ms outside 40–90 ms`. That result is a bad runner. It is not a regression, and the job does not compare ratios against `bench/baseline.json`. `python3 bench/run` still records the tables and prints the same bad-runner line. The baseline ratios and the 10% threshold are unchanged.

The two measurements below were taken on the same runner on 2 January 2027. Machine class: Linux x86_64, 4 CPU. Times are milliseconds. The before run is the current method: one front-end median and one calibration median, each from 31 samples. The after run is the median of 5 front-end runs and the median of 5 calibration runs. Front-end totals use the five baseline programs: `calc`, `hello`, `mix_points`, `range_sum`, and `shapes`.

Before, current method. Calibration median 44.525 ms. `-O0` front-end total over calibration 0.146078. `-O2` front-end total over calibration 0.150216.

| Program | `-O0` front end (ms) | `-O0` front end / calibration | `-O2` front end (ms) | `-O2` front end / calibration |
| --- | ---: | ---: | ---: | ---: |
| calc | 1.428 | 0.032070 | 1.620 | 0.036382 |
| hello | 0.311 | 0.006986 | 0.435 | 0.009771 |
| mix_points | 1.403 | 0.031508 | 1.443 | 0.032413 |
| range_sum | 0.581 | 0.013053 | 0.537 | 0.012061 |
| shapes | 2.781 | 0.062460 | 2.653 | 0.059590 |

After, median of 5. Calibration median 44.384 ms. `-O0` front-end total over calibration 0.122156. `-O2` front-end total over calibration 0.147179. The first `-O2` total was above the 10% line; the confirmation rerun in the same job was within the baseline threshold.

| Program | `-O0` front end (ms) | `-O0` front end / calibration | `-O2` front end (ms) | `-O2` front end / calibration |
| --- | ---: | ---: | ---: | ---: |
| calc | 1.295 | 0.029178 | 1.241 | 0.027971 |
| hello | 0.219 | 0.004938 | 0.227 | 0.005126 |
| mix_points | 1.177 | 0.026521 | 1.345 | 0.030305 |
| range_sum | 0.304 | 0.006848 | 0.328 | 0.007386 |
| shapes | 2.427 | 0.054671 | 3.391 | 0.076391 |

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

`mix_points` walks 1,500,000 struct values and prints a checksum. The Lemma binary and the hand-written C twin both print `36294824` at `-O0` and at `-O2`. Range analysis now elides overflow checks that it proves cannot overflow. CI measured a `-O0` Lemma-to-C ratio of 1.296388 (run 53173931039), so `bench/baseline.json` holds 1.296388 for `mix_points` at `-O0` only. The `-O2` baseline, every other program, and the 10% threshold are unchanged. The `-O2` ratio on that run was 1.002642.

```sh
python3 bench/run
```

Why: this records compile and runtime medians for the corpus.
