# Printable ASCII direction analysis

With ICU's default LTR paragraph direction a nonempty native text node
made exclusively of U+0020 through U+007E can only resolve to LTR. Those
code points contain no RTL characters, directional controls, or paragraph
separators. BangTex therefore skips the disposable ICU paragraph object for
this restricted case; HarfBuzz still receives the full original string.
Other default directions, empty nodes and every nonprintable or non-ASCII
input continue through ICU.

The [isolated experiment](ascii-stress.json) compares against the preceding
single-pass mixed-layout binary. For four extra Latin boxes the number of
`ubidi_setPara` calls fell from 8 to 0. For Hebrew mixed text, a U+200E
control and a number-only box using an Arabic-script font, it remained
8 to 8. Every output was byte-identical as XDV and matched as PDF and aux.
180,000 ASCII boxes took 1.162 vs 1.122 s to XDV (-3.4%); this is the
median of four alternating pairs, not a percentage for arbitrary documents.

In the [corpus comparison](ascii-corpus.json), font-metrics took 1.195 vs
1.169 s; paragraph-breaks took 0.707 vs 0.693 s. The three-pass AMS manual
took 2.929 vs 2.918 s and mixed-bidi took 0.773 vs 0.771 s, neither a
clear whole-document speedup. All of these builds matched the PDF oracle.

```sh
python3 -B benchmarks/profiling/ascii_runs.py --before "$CONTROL" --after "$CANDIDATE" \
  --fmt build/formats/xelatex.fmt --output benchmarks/results/ascii-probes.json
python3 -B benchmarks/profiling/patch_pair.py ascii --before "$CONTROL" --after "$CANDIDATE" \
  --format build/formats/xelatex.fmt --output benchmarks/results/ascii-pair.json
```
