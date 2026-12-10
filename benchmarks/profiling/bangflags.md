# BangTex interpreter optimization level

This experiment tests the **additional** effect of `-O3` relative to `-O2`
when both interpreter builds already use GCC PGO. The two generated translation
units (`xetex0.c`, `xetexini.c`) each inherit the configured build flags,
with the selected optimization level appended for **both** training and
profile use. Every other object and static library is identical. No LTO,
`-march=native` or architecture-specific flags were added.

Both builds relink the configured BangTex objects without modification and
require the resulting control binary to match the supplied executable hash
exactly. Each optimization level trains its own two `.gcda` files on the
same four fixed inputs: macro-expansion, ams-guide, mixed-bidi and
column-floats. GCC treats missing profiles and coverage mismatches as errors.
Held-out jobs are the two-pass Beamer chess lecture, the three-pass ExSheets
grading table and the single-page startup control. Neither training nor
decision-making uses these holdouts to select new training examples.

## Reproduction

Run from this repository in Bash. Supply the path to your completed Web2C
build, private BangTex format and a successful reference report generated
with that format. The local historical golden also works when the format hash
matches exactly. Work directories and output report must not already exist.

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
opts=(--web2c build/bangtex-work/build/bangtex-obj/texk/web2c
      --control build/bangtex --fmt build/formats/xelatex.fmt
      --baseline benchmarks/results/bangtex-0.1.0-33.json)
python3 -B benchmarks/profiling/pgo.py build "${opts[@]}" --opt-level 2 --work build/bangtex-flags/o2
python3 -B benchmarks/profiling/pgo.py build "${opts[@]}" --opt-level 3 --work build/bangtex-flags/o3
python3 -B benchmarks/profiling/pgo.py compare "${opts[@]}" --compare-pgo build/bangtex-flags/o2 \
  --work build/bangtex-flags/o3 --pairs 4 --output benchmarks/results/bangflags-holdout.json
```

The candidates in these work directories are named `bangtex` and have an
adjacent PDF driver. Benchmark times cover the **entire** ordinary PDF
workflow, including all passes. Each sample must reproduce the reference
output fingerprint. A/B and B/A order alternate to reduce ordering bias.

## Decision

Retain the `-O2`/PGO candidate. The [four-pair test](bangflags-holdout.json)
matched the reference on all 24 builds. Median end-to-end seconds:

| Held-out project | O2/PGO | O3/PGO | Time reduction |
| --- | ---: | ---: | ---: |
| Chess lecture | 14.093 | 14.074 | 0.13% |
| Grading table | 4.314 | 4.271 | 1.00% |
| Startup page | 0.608 | 0.600 | 1.28% (8 ms) |

The longest job's medians differ by only 19 ms, far below the within-build
spread. The other medians slightly favor O3, but do not justify a global
change. GNU `size` reports 31,408 more bytes in its text column for O3/PGO.
The standard candidate is `build/bangtex-flags/o2/bangtex`. No default
compiler flags were changed, and the private format is not rebuilt.
