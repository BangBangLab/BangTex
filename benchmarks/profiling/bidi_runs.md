# Single-pass mixed-direction shaping

The previous mixed-direction code shaped every visual run to count its
glyphs, then shaped it again to get glyph IDs and positions. BangTex now
keeps each run's output until it knows the exact final storage size. The
font engine still receives the entire original input as context and the
original run offset, length and direction. New per-node temporary memory
is proportional to the visual run and glyph count, not document length.
Unidirectional text and the macOS AAT branch retain their original layout.

On a repeated word containing Latin, Hebrew, Arabic, digits and marks,
four extra measurements caused 56 additional `layoutChars` calls in the
control and 28 in the candidate (GDB breakpoints, outside the timing).
Four alternating pairs at 16,000 measurements gave **0.831 vs 0.712 s**
for the XeTeX-to-XDV stage. All XDV files are byte-identical; PDF and aux
fingerprints also match. The fixture enables letterspacing and true glyph
metrics. This is a microbenchmark, not a 14% speedup for all documents.

In the [four-project PDF comparison](bidi-corpus.json), median whole-document
time for the 18-page mixed example was 0.791 vs 0.778 s. The Persian document
(1.237 vs 1.236 s) and paragraph control (0.709 vs 0.713 s) showed no
convincing improvement. All 32 output fingerprints matched the reference.

From the repository root, with the same compatible format, drivers and
`TEXMFCNF` as the [main benchmark](../README.md), run:

```sh
python3 -B benchmarks/profiling/bidi_runs.py --before "$CONTROL" --after "$CANDIDATE" \
  --fmt build/formats/xelatex.fmt --output benchmarks/results/repeated-runs.json
python3 -B benchmarks/profiling/patch_pair.py bidi --before "$CONTROL" --after "$CANDIDATE" \
  --format build/formats/xelatex.fmt --output benchmarks/results/paired-runs.json
```

Use unstripped binaries for the GDB count. The [stress report](bidi-stress.json)
records engine, format and XDV hashes. The paired test uses fresh working
directories and checks text, placement via rendered pages, and selected sidecars.
