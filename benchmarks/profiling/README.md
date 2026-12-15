# XeTeX profiling protocol

These diagnostics complement the normal, uninstrumented PDF-mode baseline.
They do not optimize or patch XeTeX. Run them **after** baseline collection,
never concurrently with another timed workload. Use the environment and
unstripped optimized binary described in [the build notes](../BUILD-ORIGINAL.md).

The [Phase 8 report](phase8.md) describes overlapping Fontconfig checks,
the Linux copy-on-write experiment and [offline verification](phase8_report.py)
against the saved Phase 6 edit histories.
The [Phase 7 report](phase7.md) covers the isolated preamble probe, two
[reviewed class examples](phase7-examples), paired multi-pass CLI timings
and offline verification of the [saved traces](phase7-traces.zip).
The [Phase 6 report](phase6.md) explains the edit histories, offline
checkpoint cost model and replay of the saved traces. The [Phase 5
report](phase5.md) lists configuration checks, per-host timing results,
and the `phase5.py` commands for fresh measurements and aggregation.
The [Phase 4 report](phase4.md) covers ls-R construction, multi-pass PDF
workflows and guarded preamble reuse, including repeatable edit checks.
The [Phase 3 report](phase3.md) covers Web2C restoration, leak and macro
regressions, sequential gzip prefetch, timing gates and reproduction.
The [Phase 2 report](phase2.md) describes the blocking byte stream and
verified format cache. The [Phase 1 analysis](phase1.md) includes disjoint
CPU samples and first-use tracing. The original XeTeX measurements below
remain unchanged.

## Observed results

The [CPU profile](original-cpu.json) is from repository revision bc89c789,
XeTeX 0.999992. Selected stack percentages of **first-pass engine CPU**:

| Workload | Samples | Observations |
| --- | ---: | --- |
| Macro expansion | 1,397 | Token reader 29%; expansion 33%; getnext alone 27% self. |
| Beamer chess lecture | 5,562 | Token reader 42%; getnext alone 34% self; shaping below 1%. |
| Paragraph breaks | 464 | Native measurement 32%; line breaking 22%; format load 40%. |
| Font metrics | 963 | Native measurement 38%; 24% of samples pass through FT_Get_Advance. |
| Mixed BiDi | 436 | Native measurement 10%; format loading 42%. |
| Chinese text | 571 | Macro calls 25%; native measurement 4%. |
| Unicode math | 668 | Token reader 25%; native measurement 1%. |
| Included images | 401 | Format loading 46%; file search 22%. PDF-time costs excluded. |

These measurements favor testing token dispatch and caching font-instance
advances before parallelizing entire paragraphs. Do not move observable TeX
assignments, writes, or `\output` execution across their serial boundary.
Less shaping work per call and a glyph advance cache remain hypotheses:
verify exact metrics under feature/size/face changes and benchmark both.

Two targeted changes to the *invocation*, not the engine, preserved the
reference fingerprints and changed elapsed PDF-mode time on this host:

- [Font generation A/B](original-font-probe.json): 58.41 s to 10.96 s on
  `homework-cn` (two passes). The default job recorded 24 failed requests
  for nine Source Han font names. Gauge opt-out or narrowly cached misses;
  do not disable automatic metric generation for all documents.
- [Format A/B](original-format.json): 0.614 s to 0.484 s on `shipout-order`
  (one pass, 4 paired rounds). Plain representation costs 39.8 MB rather
  than 11.2 MB on disk. This is a warm-cache result, not a recommendation to
  change the distributed format.

## CPU attribution

Linux `perf_event_paranoid=4` prevents perf sampling on the reference host.
Instead, `cpu.py` preloads the gperftools CPU profiler (Ubuntu 24.04 package
`libgoogle-perftools4t64`, version `2.15-3build1`) into the original binary
and symbolizes the results locally with `go tool pprof`. The profiler library
can be extracted into a temporary directory with `dpkg-deb -x`; it need not
be installed system-wide. No kernel settings or root privileges are required.

```sh
ENGINE=$PWD/build/original/src/build/texk/web2c/xetex
FMT=$PWD/build/original/fmt/xelatex.fmt
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
python3 benchmarks/profiling/cpu.py --engine "$ENGINE" --format "$FMT" \
  --libprofiler /path/to/libprofiler.so.0 --repeats 3 \
  --output benchmarks/results/original-cpu.json
```

Each sample set covers the **first XeTeX pass**, from startup through XDV
output, including format and package loading. Cases run in fresh directories.
The sample interval is 4 ms of process CPU at 250 Hz. Three profiles are
combined per case; denominators are the observed counts, not an assumed
number of ticks. These are not percentages of end-to-end PDF wall time.
The PDF driver, BibTeX, other subprocesses, and wall-clock waits are excluded.
Sampling overhead, optimized/inlined frames, and unidentified library symbols
limit precision. Flat counts identify leaf functions; inclusive counts
include their callees. Named stack groups **overlap** and must not be summed.

## Controlled comparisons

Use a successful, uninstrumented report for the **same engine**, format,
corpus, fonts and tools as `REF`. Each condition must reproduce the
reference PDF/text/sidecar fingerprint. Only the process wall time is timed.

```sh
python3 benchmarks/profiling/ablation.py missing-tfm \
  --engine "$ENGINE" --format "$FMT" --baseline "$REF" \
  --output benchmarks/results/original-tfm.json
python3 benchmarks/profiling/ablation.py format-storage \
  --engine "$ENGINE" --format "$FMT" --baseline "$REF" --repeats 4 \
  --output benchmarks/results/original-format.json
```

- **Missing TFM:** compile the unchanged Chinese homework (two passes) with
  and without automatic TFM generation. Record any failed font requests from
  `missfont.log`. Disabling generation is a diagnostic, **not** a safe engine
  default: other documents legitimately generate metrics.
- **Format storage:** load byte-identical decoded format data from gzip or a
  temporary plain `.fmt`. zlib can transparently read either. Decompression
  of the test file happens once, outside timing. Retain the storage and
  cold-cache trade-off when considering this for actual installations.

Each round starts from fresh project inputs. Conditions alternate AB/BA
across rounds; underlying OS caches remain warm. These timings assess a
specific host and document, not universal speedups.
