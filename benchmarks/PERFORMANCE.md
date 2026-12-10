# Original XeTeX: baseline and optimization priorities

## What was measured

The [PDF-mode report](baselines/repo-bc89c789-linux.json) is for repository
commit `bc89c789`, XeTeX 0.999992, on an AMD EPYC 7763. The snapshot's
translator was missing a type declaration; [build notes](BUILD-ORIGINAL.md)
identify the exact repair in the extracted build tree, release flags, linked
libraries and binary/format hashes. The engine algorithms were not patched.
The Ubuntu TeX Live 2023 macros, fonts and PDF driver are shared with the
system reference. This is not a recreation of an entire historical distribution.

33 projects, 329 final pages, one warmup plus three measured clean builds
each. Every project's layout and checked sidecars were stable. The 27 projects
shared with the older system report have identical input hashes **and identical
output fingerprints** across both engines. This does not establish general
compatibility. In particular the original filedump test exposes a pre-existing
high-bit byte conversion bug. The other two historical engine tests pass.

| PDF workflow | Passes | Pages | Median wall time |
| --- | ---: | ---: | ---: |
| Minimal article (`startup-page`) | 1 | 1 | 0.60 s |
| Bidi / font-metrics / macro stress | 1 each | 18 / 1 / 1 | 0.79 / 1.51 / 2.08 s |
| AMS math manual | 3 | 39 | 3.09 s |
| Beamer chess lecture | 2 | 34 | 14.94 s |
| Chinese homework | 2 | 3 | 58.53 s |

The sum of the 33 medians is 121.56 s, of which one project accounts for
48%. It is not a distribution-weighted performance index. Keep the per-project
results, repeat counts and pass counts when comparing proposed changes.

## Controlled experiments

| Single changed factor | Median end-to-end | What the result supports |
| --- | ---: | --- |
| [TFM autogeneration](profiling/original-font-probe.json), Chinese homework, two passes | 58.41 s default vs 10.96 s with `-no-mktex=tfm` | Every default build logged 24 attempts involving missing Source Han fonts; the other condition logged none. Reversing the trial order (AB/BA) preserved the difference and every output fingerprint matched. Spend effort on font discovery and failed external calls before parallelizing Chinese shaping. |
| [Format storage](profiling/original-format.json), nine-page shipout probe | 0.614 s gzip vs 0.484 s uncompressed | The same format content takes 11.19 vs 39.76 MB on disk; all eight builds matched the reference. This saves about 0.13 s per process in this warm-cache experiment, not 21% on a long paper. Test cold-cache I/O and cache invalidation before adopting a separate expanded format cache. |

Do not disable TFM generation globally: some jobs genuinely need it. An
opt-in preflight for known fonts, or a job-local negative lookup cache with
clear invalidation when search paths or generated files change, is a safer
prototype. The remaining 10.96 s is not a measurement of shaping alone.

**Branch follow-up: opt-in TFM cache.** The [paired candidate run](profiling/patch-tfm.json)
enabled only `XETEX_CACHE_FAILED_TFM=1`, never `-no-mktex=tfm`. On the
same candidate binary (A/B, B/A), missfont entries fell from 24 to 18 and
the two-pass median from 59.06 s to 46.73 s. All 33 projects matched the
original reference with the option on. This is not the 5.33x ablation above.
The FIFO retains at most 128 failed names per process (names over 1024 bytes
are not retained); normal searches can still find files created afterward.
It is off by default because a helper can fail transiently.

## Engine versus PDF conversion

The [split-stage experiment](profiling/original-split.json) used one warmup
and three measured builds on nine cases. Each pass ran XeTeX with `-no-pdf`
and then the same xdvipdfmx driver. All nine final fingerprints also match
normal piped PDF output. These are median seconds **per complete project**
for each stage; don't add them to predict the piped workflow.

| Case | XeTeX to XDV | xdvipdfmx | BibTeX |
| --- | ---: | ---: | ---: |
| Minimal article | 0.401 | 0.208 | - |
| Font metrics | 1.284 | 0.213 | - |
| 216 image placements | 0.554 | 0.227 | - |
| Cross-page citations, three passes | 1.209 | 0.650 | 0.089 |
| Illustrated zbMATH manual, three passes | 5.260 | 0.936 | - |
| Beamer chess lecture, two passes | 14.832 | 0.536 | - |

The driver has meaningful fixed cost on tiny jobs. These measurements do not
justify rewriting the driver for long macro-heavy jobs, or generalizing the
image result to high-resolution, image-heavy books.

## Inside the engine

[CPU samples](profiling/original-cpu.json) were collected from the same
optimized executable, separately from the timed builds. Three independent
first passes per case, XDV only, sampled at 250 Hz. Samples on a stack are
**inclusive and overlapping**, not a partition of wall time. The PDF driver,
subprocess CPU, blocked time and subsequent TeX passes are outside this view.

| Workload | Observation | Implication |
| --- | --- | --- |
| Chess lecture | 5,562 samples; token reader on 42% of stacks, expansion on 33%; HarfBuzz below 0.1% | Optimize token fetching and macro expansion on one thread first. Keep category codes, expansion order and output routines observable in order. |
| Macro stress | Expansion on 33%; token reader on 29% | Use this as a microbenchmark but require a gain on the real Beamer document before accepting interpreter complexity. |
| Font metrics | Native measurement 38%; HarfBuzz 32%; FreeType 24% | First test caching glyph advances (`XeTeXFontInst.cpp`) by font instance, glyph and metrics flags. A whole-run cache additionally needs direction, features and text context; never share mutable shaping buffers between workers. |
| Paragraphs | Native measurement 32%; line breaking 22% | Investigate repeated measurement around discretionary breaks. Do not sum the two percentages or defer dimensions across a TeX query such as `\prevgraf`. |
| Mixed bidi | Native measurement 10%; HarfBuzz 8% | The mixed-direction branch in `XeTeX_ext.c:2023` calls layout twice per run. Retaining the first result is a bounded experiment, not a universal speedup. |
| CJK / Unicode math | Native measurement 4% / 1% | More shaping threads alone have little leverage on these documents; macro and startup costs still matter. |
| Images | Format load 46%, path lookup 22% of first-pass engine CPU | This is not a claim about PDF image encoding. Time the external driver independently before changing image handling. |

The public API of the interpreter is not the parallelization boundary. Advance
with a threaded shaping prototype only after eliminating redundant work, and
only if realistic documents have enough **independent** runs to overlap. Use
the interleaved-font, output-feedback, token scope and stream-order fixtures
as acceptance cases; repeat the suite at different worker counts and run a
race detector once a threaded implementation exists.

## Glyph-cache follow-up

The [paired glyph experiment](profiling/patch-glyph.json) compared the
TFM-only build with the build also caching raw FreeType advances. The TFM
option was off for both. Each condition ran four times, alternating the
order, on the same format and inputs. Median PDF workflow times:

| Project | Before | After | Elapsed time reduction |
| --- | ---: | ---: | ---: |
| Font-metrics stress | 1.485 s | 1.190 s | 19.8% |
| Paragraph breaks | 0.823 s | 0.700 s | 14.9% |
| AMS math exemplars (two passes) | 1.602 s | 1.551 s | 3.2% |
| Shaping isolation | 0.740 s | 0.739 s | No clear change |
| Persian drop cap | 1.225 s | 1.228 s | No clear change |

The cache is local to each face and holds up to 256 entries. Each entry
matches the glyph ID and horizontal/vertical metric direction. The fixture
also checks zero-width advances, collisions, and isolation across faces and
point sizes. The entire 33-project corpus still matches the original oracle.
This change introduces no worker threads.

## Follow-up against fdb31782

- [Shaper lifetime](profiling/shaper_memory.md): retaining the last successful
  name instead of allocating one per run removed the confirmed direct leak.
  At 150,000 iterations the two medians differed by 22.1 MiB of peak RSS.
- [Optional format cache](profiling/fmt.md): preparing the uncompressed
  format once per preview session saved 0.11-0.13 s on the single-page
  control and 0.37-0.38 s on the three-pass manual. Only the format's
  page cache was deliberately warmed/evicted, not the entire machine.
- [Interpreter-only GCC PGO](profiling/pgo.md): four training projects,
  three disjoint holdouts. Four paired measurements each showed 4.4% less
  wall time for the chess lecture and 2.3% for the exam; no clear change
  for one-page startup. It is an optional build, not a new compiler default.

The combined build with the leak fix, PGO objects, plain format and opt-in
TFM cache matched all 33 projects (329 pages) against the previous branch
baseline. This final sweep was a correctness run, not a separate estimate of
combined speedup. All 22 Python tests passed. The historical high-bit
filedump failure is unchanged.

On the measured machine, from the repository root, prepare the format once
and reuse the printed path for subsequent jobs:

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
fmt=$(python3 benchmarks/profiling/fmt_cache.py build/original/fmt/xelatex.fmt --cache-dir build/round3/formats)
build/round3/final/xetex -progname=xelatex -fmt="$fmt" paper.tex
```
