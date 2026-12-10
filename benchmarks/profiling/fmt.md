# Private plain-format cache

This is an opt-in tool for an existing **trusted gzip .fmt produced by the
intended engine**. It does not change the installed format, the engine, its
format protocol, or any TeX search path. As a result, an incompatible format
remains incompatible after decompression.

From the repository root on the benchmark host:

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
engine="$PWD/build/perf/combined/xetex"
gzip_fmt="$PWD/build/original/fmt/xelatex.fmt"
plain_fmt=$(python3 benchmarks/profiling/fmt_cache.py "$gzip_fmt" --cache-dir "$PWD/build/plain-formats") || exit 1
"$engine" -progname=xelatex -fmt="$plain_fmt" -no-shell-escape your-document.tex
```

Prepare once per preview session and reuse the returned absolute path. Run
the helper again after rebuilding/replacing the source format. Its SHA-256,
not the source timestamp, selects a cache directory. The filename inside
is the SHA-256 of the uncompressed bytes. On lookup the helper verifies
the cached file; a miss or damage triggers full gzip decoding including CRC
verification, then atomic publication from a temporary file on the same
filesystem. Invalid/truncated input cannot publish a partial format. Use a
private cache root. Old versions remain available to running jobs; remove
obsolete cache directories when no job is using them.

## Experiment

On the current patched engine at `fdb31782`, the [raw trial report](fmt-trials.json)
records 4 paired rounds for each case and cache condition, alternating gzip
and plain order (32 complete document builds). Each job starts in a fresh
directory; measured elapsed time includes all prescribed XeLaTeX passes
and normal PDF conversion. All final output fingerprints match the same
engine's ordinary gzip-format reference.

| Project | Initial format pages | Gzip, s | Plain, s | Time saved |
| --- | --- | ---: | ---: | ---: |
| Minimal article, 1 pass | Warm | 0.600 | 0.471 | 21.6% |
| Minimal article, 1 pass | Cold | 0.603 | 0.491 | 18.6% |
| AMS guide, 3 passes | Warm | 2.922 | 2.537 | 13.2% |
| AMS guide, 3 passes | Cold | 2.920 | 2.555 | 12.5% |

Cold means `fsync` + `POSIX_FADV_DONTNEED` on **the selected private file
only**, checked with Linux `mincore` before the first pass: zero resident
pages in every cold sample, all resident in every warm one. Subsequent
passes are allowed to warm the format naturally. Other system caches,
storage-device caches and packages are not reset. This is not a cold boot
or a universal storage performance claim.

Plain storage uses 39.76 MB vs 11.19 MB for gzip. Preparing a new copy cost
0.173 s on this host; an integrity-checked hit cost 0.037 s (in-process
observations, not included in the table; a CLI invocation adds Python
startup). Per-compile validation would consume part of the saving;
one-off jobs may be faster with the original gzip. The tool does not
silently save machine-wide settings.

Reproduce with a PDF-mode reference report captured from the same engine,
format, packages and fonts (the script checks the binary and gzip hashes):

```bash
python3 -B -m unittest benchmarks.test_fmt_cache
python3 -B benchmarks/profiling/fmt_trials.py --engine "$engine" --format "$gzip_fmt" \
  --baseline benchmarks/results/patch-combined-33.json --output benchmarks/results/fmt-repeat.json
```
