# Interpreter-only GCC PGO

This experiment recompiles just the generated `xetex0.c` and `xetexini.c`
objects, first with `-fprofile-generate`, then with `-fprofile-use`. It inherits
the reference Makefile's C flags and links the **same** other objects and
libraries, including font shaping. It does not modify the generated C files,
the original build tree, or the project's default build flags. The driver
refuses to train if relinking the untouched objects does not exactly reproduce
the supplied control executable. Missing or mismatched profiles are errors.

For a default `./build.sh --make --parallel` build, pass `--strip` to
`pgo.py build`. This strips the temporary control before the equality check
and strips the trained binary before hashing it for `build.json`. The
supplied executable stays intact. Omit the switch for a `--nostrip` build.
See the [TexBang and XJTU benchmark](texbang-xjtu.md) for the current
release commands and an independent thesis workload.

Use a configured release build of the intended revision, GCC and GNU make.
The paths below match the local `fdb31782` build. The build subcommand needs
a new output directory. The compare step reuses that exact build and requires
a new JSON output path:

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
opts=(--web2c build/perf/tree/build/texk/web2c --control build/perf/combined/xetex
      --fmt build/original/fmt/xelatex.fmt --work build/round3-pgo)
python3 -B benchmarks/profiling/pgo.py build "${opts[@]}"
python3 -B benchmarks/profiling/pgo.py compare "${opts[@]}" --pairs 4 \
  --output benchmarks/results/pgo-holdout.json
```

The four training projects are `macro-expansion`, `ams-guide`, `mixed-bidi`
and `column-floats`. The three preselected holdouts are `chess-lecture`,
`exam-table`, and `startup-page`; none appears in the training corpus.
Training and holdout runs use each project's full pass count and check PDF
and sidecar fingerprints. Alternating A/B then B/A mitigates ordering bias;
timing covers complete PDF workflows, not only the two profiled objects.
Results describe this compiler, host, package tree, optimization level and
training mix. They do not establish a universal speedup or a default build
policy.

On this host, all 24 measured PDF workflows matched their output fingerprints.
The [raw measurements](pgo-holdout.json) give these four-pair medians:

| Held-out project | Control | PGO | Time reduction |
| --- | ---: | ---: | ---: |
| Beamer chess lecture, two passes | 14.875 s | 14.214 s | 4.44% |
| ExSheets grading table, three passes | 4.422 s | 4.321 s | 2.27% |
| Minimal article | 0.610 s | 0.610 s | No measurable change |
