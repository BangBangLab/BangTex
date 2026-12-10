# Ceiling for parallel shaping within one native node

An isolated Linux diagnostic uses `XeTeX_ext.c` from BangTex commit
`167c6c5e`, after mixed-direction runs were changed to shape only once.
No production code links the probe. For every OT/Graphite native node it
times each `layoutChars` with monotonic wall and thread CPU clocks. Given run
durations `t[i]`, independent workers on unlimited cores could shrink that
node's layout from `sum(t)` to `max(t)`. The modeled saving is zero for
a one-run node. Sum the per-node differences and divide by **instrumented
first-pass XeTeX wall time**, not by total time spent shaping. The report
stores both clocks and untreated control times; PDF conversion is excluded.

| Document | Native nodes | Nodes with multiple runs | Largest run count | Ideal saving | Ideal engine speedup |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mixed bidi corpus case | 9,496 | 6,710 | 4 | 2.47% | 1.025x |
| Persian drop cap | 77 | 0 | 1 | 0% | 1x |
| Long bidi stress (16,000 iterations) | 16,011 | 16,001 | 7 | 11.80% | 1.134x |
| Chinese paragraphs | 17,664 | 0 | 1 | 0% | 1x |

Percentages are medians of four instrumented processes per case.
Uninstrumented and instrumented versions alternated order. All eight
executions per case produced identical XDV bytes, PDF oracle and checked
sidecars. See the [raw nanosecond measurements](bidi_parallel.json).

This is an optimistic estimate, not an achieved speedup or an exact bound on
a redesigned engine. It excludes inter-node parallelism and parallelism
within one shaping operation. It assumes no task scheduling, copying,
synchronization or result-assembly cost, and ignores resource contention.
The current mutable HarfBuzz font/buffer and FreeType face cannot simply be
used concurrently. Timing perturbs short runs, particularly the CPU counter
(its interval also contains two wall-clock reads); it can distort both the
numerator and measured process duration. Earlier gains from removing duplicate
shaping used a different baseline and cannot be added to these estimates.

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
python3 -B benchmarks/profiling/bidi_parallel.py build \
  --web2c build/bangtex-work/build/bangtex-obj/texk/web2c --work build/run-bound-new
python3 -B benchmarks/profiling/bidi_parallel.py measure \
  --control build/bangtex-opt/bidi/bangtex --fmt build/formats/xelatex.fmt \
  --work build/run-bound-new --output benchmarks/results/run-bound.json
```
