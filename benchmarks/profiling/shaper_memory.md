# Shaper ownership: memory regression

The [fixture](shaper_memory.tex) measures five OpenType words in a box 150,000
times, discarding the previous box. Only the last box ships. This isolates
growth from retained pages, and is a stress test, not a prediction for a
typical document.

Using GNU time, the [ABBA report](shaper_memory.json) shows median maximum
resident set size **242,348 to 219,690 KiB** for XeTeX alone. Conversion from
XDV to PDF runs afterward; all four PDF/sidecar fingerprints match.
Separate, shorter runs under GCC LeakSanitizer attribute 1,284 direct leaks
(3,852 requested bytes) to stacks containing both `strdup` and `layoutChars`
on the prior build and none on the candidate. Those allocation counts cover
256 iterations, not the full RSS run. They do not imply a leak-free process.

Run in the repository root on Linux with GNU time, symbolized binaries and the
same package/font tree. The baseline must exhibit the old leak. Omitting
`--lsan` runs only the uninstrumented RSS and layout checks.

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
python3 -B benchmarks/profiling/shaper_memory.py \
  --before build/perf/combined/xetex --after build/round3/shaper/xetex \
  --format build/original/fmt/xelatex.fmt --lsan "$(gcc -print-file-name=liblsan.so)" \
  --output benchmarks/results/shaper-memory-local.json
```
