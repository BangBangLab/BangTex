# Linux font-name discovery

Decision: keep the current Fontconfig matching algorithm. In these PDFs
indexing its pattern list cannot remove most of the wall time. The cost of
the entire name-discovery routine sets an upper bound on the saving.

This diagnostic links the existing BangTex objects with GNU ld wrappers
(`fontfind.mk`, `fontfind_probe.c`). It does not modify the shipping
engine. Timings are inclusive monotonic wall seconds; inner FreeType calls,
metadata construction and discovery overlap and must **not** be added.
In particular the FreeType hook counts face opens **during** name lookup,
not all face opens in the engine. The instrumented PDF binary passed the
original text, pixel and sidecar oracle on all four cases.

| Project | Passes | Wall s | Name lookup s | TFM generation path s |
| --- | ---: | ---: | ---: | ---: |
| One-line article | 1 | 0.62 | 0 (no calls) | 0 |
| File-based font metrics | 1 | 1.19 | 0 (no calls) | 0 |
| Persian drop cap | 1 | 1.24 | 0.037 | 0 |
| Chinese homework | 2 | 46.55 | 1.187 | 35.65 |

Both Chinese passes listed 3,680 patterns (~9 ms per list). Across the
two passes 13,124 FreeType face opens inside name discovery took 0.735 s.
The separate TFM path was requested 24 times and produced 18 missfont-log
entries with the existing opt-in negative cache enabled. This cost includes
waiting for external programs. It is not a Fontconfig cost.

The first fallback search does populate metadata for unvisited faces.
However, even eliminating **all** name lookup would save only 2.55% of
this document, and changing which metadata is considered can change font
selection for localized or duplicate names. The survey is one diagnostic
run per document, not an A/B performance claim or evidence about hosts with
different installed fonts.

Reproduce with an existing optimized Linux BangTex build and its format.
Set `TEXMFCNF` as in INSTALL. The linker wrappers require the bundled
static Kpathsea and FreeType libraries and a configured Web2C makefile.

```sh
root=$PWD
out="$root/build/fontfind-new"
mkdir "$out"
make -C "$root/build/bangtex-work/build/bangtex-obj/texk/web2c" -s -o Makefile \
  -f Makefile -f "$root/benchmarks/profiling/fontfind.mk" \
  PROBE_DIR="$root/benchmarks/profiling" PROBE_OUT="$out" fontfind
ln -s "$(command -v xdvipdfmx)" "$out/xdvipdfmx"
python3 -B benchmarks/profiling/fontfind.py --engine "$out/bangtex" \
  --format build/formats/xelatex.fmt --reference benchmarks/baselines/repo-bc89c789-linux.json \
  --output "$out/result.json"
```
