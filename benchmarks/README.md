# XeLaTeX performance and layout benchmarks

Measure the time to compile **one document**, serially, then check what it
produced. This is not a test of build.sh parallelism or documents per hour.
Use the [repository baseline](baselines/repo-bc89c789-linux.json) for engine
changes. See [build instructions](BUILD-ORIGINAL.md) and the
[original engine performance analysis](PERFORMANCE.md). For the fork, see
[BangTex 0.1.0 results and reproduction commands](BANGTEX-RESULTS.md). The older
[system report](baselines/system-tl2023-linux.json) is a separate reference for
27 cases using XeTeX 0.999995, not the repository engine.

## Phase 0 regression profiles

The default is still the original 33 projects. Use `--profile full` for
77 projects, `--profile quick` for 14 smoke tests and `--profile stress` for
four generated workloads. See the [runbook](PHASE0.md) for the new checks,
dependencies, failure artifacts and [measured results](PHASE0-RESULTS.md).

## Phase 1 profiling

The [Phase 1 report and reproduction commands](profiling/phase1.md) cover
CPU attribution, per-pass process timing, traced dependencies, worker-count
estimates and paired measurements of format reuse. The diagnostic build
lives outside the release engine.

## Phase 2 format I/O and token experiments

The [Phase 2 results](profiling/phase2.md) include stream fault tests, cache
construction and hit costs, and the isolated token experiment. See the
[ownership notes](profiling/phase2-ownership.md) and [INSTALL](../INSTALL)
for the optional multipass format cache and the focused Web2C check.

## Startup and repeated compilation

The [Phase 3 report](profiling/phase3.md) covers optional gzip prefetch.
The [Phase 4 report](profiling/phase4.md) compares filename database startup,
PDF driver policies, verified format reuse and experimental precompiled
preambles. It includes initial costs, edit histories and reproduction steps.
See [INSTALL](../INSTALL) for the [two-pass example](profiling/preamble-example).

## Configuration tests and edit histories

[Phase 5](profiling/phase5.md) describes paired trials, the regression matrix
and how to repeat them on another host. [Phase 6](profiling/phase6.md)
contains full edit histories, the isolated interpreter probe and an offline
replay of candidate chapter boundaries. No document prefix is skipped.

## Reviewed class initialization

[Phase 7](profiling/phase7.md) covers per-pass PDF generation, ordered
BibTeX jobs, and two opt-in class profiles. See the [working examples](profiling/phase7-examples)
and [INSTALL](../INSTALL) for the exact declarations and fallback behavior.
The [measurements](profiling/phase7-report.json) compare identical pass
counts and PDF policies, including validation and rebuild costs.

[Phase 8](profiling/phase8.md) measures the cost of preamble checks under
single- and dual-CPU affinity. It also exercises process snapshots and
file replay for five fixed edit histories in an isolated Linux build.
The released engine continues to process the full document body.

## TexBang thesis benchmark

The [XJTU graduate thesis benchmark](profiling/texbang-xjtu.md) compares the
ordinary build, the previous PGO executable and a fresh PGO build using
TexBang's sandbox and compile scheduler. It checks the first build, chapter
edit, bibliography convergence and cached preview against the same project.

## Legacy workloads

| Corpus | Projects | What they exercise |
| --- | ---: | --- |
| [TeX Live documents](upstream/README.md) | 15 | AMS manuals and math examples, IEEE two-column sample, Beamer overlays, PGFPlots, Persian and Chinese text, a contract, CV, exam, and illustrated zbMATH guide |
| [Synthetic projects](synthetic/README.md) | 18 | Startup control, macro and token state, shaping and ligature isolation, Chinese/Japanese/Korean text, output routine feedback, ordered I/O, math, images, references and BibTeX |

The upstream corpus uses original sources, not downloaded PDFs. Inputs are
resolved offline from TeX Live documentation; the manifest pins decompressed
sources and local assets by SHA-256. See the upstream README for exact source
packages and alternate documentation roots. Synthetic projects are stored here.
These are selected workloads, not a statistical sample of research papers.

## Reference measurements

The original 27 **system-reference** cases (320 final pages) gave identical
output across one warmup and three measured builds on an AMD EPYC 7763.
Representative system PDF-mode medians:

| Case | Pages | XeLaTeX passes | Seconds |
| --- | ---: | ---: | ---: |
| Mixed Hebrew, Arabic and Latin text | 18 | 1 | 0.79 |
| Macro expansion stress | 1 | 1 | 2.14 |
| AMS user guide | 39 | 3 | 2.91 |
| Beamer chess lecture | 34 | 2 | 14.98 |
| Chinese homework example | 3 | 2 | 58.78 |

The Chinese example probes unavailable Source Han fonts on this host.
Investigate font lookup separately before attributing its time to shaping.
The Spreadtab manual was excluded because it prints random values; the
Calctab manual replaced it in a separate run with the same protocol.

## Run

Use Linux or another Unix system with Python 3.9+, a full XeLaTeX installation
(including formats, macro packages, fonts, BibTeX and xdvipdfmx), Fontconfig and
Poppler's pdfinfo, pdftotext and pdftoppm. No Python packages are needed.
From the repository root:

```sh
python3 benchmarks/bench.py list
python3 benchmarks/bench.py run --case shipout-order --repeats 1 --warmups 0 --output benchmarks/results/smoke.json
python3 -B -m unittest discover -s benchmarks
```

For engine development, first measure the **unmodified repository build**.
Then measure the patch on the same idle machine, using the same build options,
TeX tree, fonts, driver, and a format compatible with each binary. For example:

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
export XETEX_TEST_ENGINE="$PWD/build/original/src/build/texk/web2c/xetex"
export XETEX_TEST_FORMAT="$PWD/build/original/fmt/xelatex.fmt"
python3 -B -m unittest -v benchmarks.test_engine
python3 benchmarks/bench.py run --engine "$XETEX_TEST_ENGINE" \
  --format "$XETEX_TEST_FORMAT" --output benchmarks/results/local.json
python3 benchmarks/bench.py compare benchmarks/baselines/repo-bc89c789-linux.json benchmarks/results/local.json
```

Repeat with the patched executable and a new output path, then use `compare`.
Do not assume the system .fmt is readable by an older engine. The original
engine expects xdvipdfmx beside its executable; use the same driver as the
split-mode runner finds on PATH. Use `--case ID` on both commands for a subset, or
`run --suite synthetic` when the upstream documentation is not installed.
Use `--artifacts benchmarks/results/inspect` to retain the final (or failed)
job for each case, including PDF and TeX log. Reports and artifact directories
are never overwritten.

## Measurement protocol

- Default: one warmup and three measured runs per case. Each starts with fresh
  inputs and no auxiliary files; all prescribed passes within a run share the
  working directory. No shell escape. TeX date, time zone and locale are fixed.
  OS file and font caches are **not** flushed: this is a warm-cache protocol.
- In `pdf` mode the reported median is elapsed time across all required
  XeLaTeX passes and any BibTeX step. It includes normal piped PDF conversion.
  JSON retains each sample, pass times, and child user/system CPU time.
  Copying, hashing and PDF inspection are outside the timed region.
- Use `--mode split` to diagnose stages: every pass writes XDV via `-no-pdf`
  and then runs xdvipdfmx separately. These serial stage timings are **not**
  the wall time of the default pipeline. Compare only like modes. For speed
  claims inspect run-to-run spread, increase repeats, and alternate builds;
  a faster single run is not a meaningful threshold.

## Correctness protocol

Every run, including warmups, must agree on page count, page size and rotation,
per-page extracted text and 96 DPI RGB pixel hashes, and selected auxiliary
files. Synthetic cases additionally check known answers (e.g. a kerning delta,
line count, resolved citations or the exact order of delayed writes).
`compare` identifies differing pages/files and returns nonzero on mismatch.
Different source/recipe hashes or missing cases invalidate a full comparison.

The separate `test_engine` checks also dump and reload a minimal format,
verify missing-input and undefined-command diagnostics and use pdftohtml to
resolve actual forward/backward PDF link destinations in a dedicated fixture.
The legacy oracle ignores PDF metadata. Matching it does not prove hyperlink targets,
accessibility structure, warnings, or subpixel vector geometry are identical.
An unchanged upstream reference is an observed output, not proof it is correct.
Keep Poppler, runtime packages and fonts fixed: the report records tool versions,
format/engine hashes and a font inventory signature, not a complete lock of all
transitive dependencies. Inspect the saved logs for font substitution and
warnings. Only run trusted TeX inputs; disabling shell escape is not a sandbox.
