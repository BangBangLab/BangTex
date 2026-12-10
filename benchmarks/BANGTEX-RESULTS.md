# BangTex 0.1.0: performance and compatibility

BangTex is a [XeTeX derivative](../NOTICE.md), not a multithreaded engine.
The reference is the [repository XeTeX 0.999992 build](baselines/repo-bc89c789-linux.json),
not the system XeLaTeX. Both release configurations were compared against
that reference on an AMD EPYC 7763 with the same TeX packages, font
inventory and PDF driver.

## End-to-end PDF times

| Workload | Original | BangTex fast | Time saved |
| --- | ---: | ---: | ---: |
| All 33 projects, sum of medians | 121.56 s | 64.02 s | 47.3% |
| Excluding the missing-font Chinese example (32 projects) | 63.04 s | 53.77 s | 14.7% |
| Chinese homework, two passes | 58.53 s | 10.25 s | 82.5% |
| Beamer chess lecture, two passes | 14.94 s | 13.89 s | 7.0% |
| AMS guide, three passes | 3.09 s | 2.49 s | 19.5% |
| One-page startup | 0.603 s | 0.473 s | 21.6% |

The [fast report](baselines/bangtex-0.1.0-linux-fast.json) uses GCC
`-O2` with interpreter PGO, the same format data prepared uncompressed,
and both opt-in TFM policies. It still converts to PDF on **every pass**.
Original and fast reports use one warmup and three measured builds per
project. Timings include all prescribed TeX/BibTeX passes and PDF conversion;
they exclude format preparation. The total gives each project one build:
it does not predict a typical user's percentage saving.

The [default check](baselines/bangtex-0.1.0-linux-default-check.json) uses
ordinary `-O2`, the compressed format and unchanged font-generation policy.
It matched all 33 cases. Its single run was for correctness, **not** a
performance estimate. Both configurations matched the original on 329 final
pages: dimensions, rotation, extracted text, 96-DPI rendered pixels and
checked auxiliary files. These checks do not imply byte-identical PDFs or
cover arbitrary TeX input. The 30 Python tests passed. Both binaries passed
three of four native engine tests; `xetex-filedump` reproduced the [known
original high-bit failure](PERFORMANCE.md).

## What made a difference

- **Font probes:** in the [instrumented Chinese job](profiling/fontfind.md),
  name discovery took 1.19 s and external TFM generation 35.65 s. With failed
  generation already cached, [installed-only quiet probes](profiling/installed-tfm.md)
  removed the remaining 18 failed helper calls (47.01 to 11.11 s).
  Neither policy is a default: a generator might succeed on retry, or a
  document might rely on generating a font during a quiet existence check.
- **Layout:** [cached glyph advances](PERFORMANCE.md) reduced the font-metrics
  case by 19.8% in a paired test. [Shaping mixed runs only once](profiling/bidi_runs.md)
  halved measured layout calls in the stress case; the 18-page mixed document
  saved about 1.6%. The [printable-ASCII shortcut](profiling/ascii.md) bypasses
  ICU direction analysis only when LTR is known. Two independent fixes release
  [shaper names](profiling/shaper_memory.md) and [nameless font faces](profiling/fontface_check.md);
  neither is counted as a throughput result.
- **Repeated builds:** a [private plain format](profiling/fmt.md) avoids
  decompression on each pass. [Interpreter PGO](profiling/pgo.md) benefited
  macro-heavy documents. Separately, the optional [multi-pass helper](../INSTALL)
  reduced the AMS guide from 2.946 to 2.481 s and BibTeX citations from
  1.951 to 1.559 s in [paired tests](profiling/multipass-results.json).
  It needs a known pass count and must not be used when intermediate PDFs or
  per-pass driver side effects matter. Its savings are **not** in the table.

## Where we stopped

The [O3/PGO holdouts](profiling/bangflags.md) did not justify a larger
interpreter over O2/PGO. A [letterspacing shortcut](profiling/spacing-stress.json)
also failed to separate from noise. We retained Fontconfig's matching
algorithm: its entire cost was small compared with failed helper calls.
An [optimistic parallel-shaping model](profiling/bidi_parallel.md) found
only 2.47% of first-pass engine time recoverable by overlapping runs
**within one node** on the mixed document, zero on the Persian and CJK
examples, and 11.8% on deliberate stress. This does not rule out
parallelism across nodes; it does not justify adding workers here.

## Reproduce

Use [INSTALL](../INSTALL) for the ordinary build and private format, and
the [PGO recipe](profiling/bangflags.md) for the trained binary. From the
fork root on the benchmark host:

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
# Ordinary compilation; no font policy switches needed.
build/bangtex -fmt="$PWD/build/formats/xelatex.fmt" paper.tex

# Prepare once, then reuse this path for subsequent builds.
fmt=$(python3 benchmarks/profiling/fmt_cache.py build/formats/xelatex.fmt --cache-dir build/formats-cache)
XETEX_CACHE_FAILED_TFM=1 BANGTEX_PROBE_INSTALLED_TFM_ONLY=1 \
  build/bangtex-pgo/bangtex -fmt="$fmt" paper.tex

# Full fast sweep with the same options, writing a new report.
XETEX_CACHE_FAILED_TFM=1 BANGTEX_PROBE_INSTALLED_TFM_ONLY=1 \
  python3 benchmarks/bench.py run --engine build/bangtex-pgo/bangtex \
  --format "$fmt" --output benchmarks/results/local-fast.json
python3 benchmarks/bench.py compare benchmarks/baselines/repo-bc89c789-linux.json \
  benchmarks/results/local-fast.json
```

The expected format-hash warning compares the compressed file with its
uncompressed content; no format protocol change is involved. For a default
check, leave both font options unset and supply the ordinary binary and
compressed format. See the [corpus and protocol](README.md) for data dependencies.
