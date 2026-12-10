# Installed-only metrics for quiet probes

`BANGTEX_PROBE_INSTALLED_TFM_ONLY=1` changes the meaning of a TFM
request **only** while `\suppressfontnotfounderror` is positive. The
lookup follows its usual output-directory, filename database, font map
and filesystem paths. If nothing exists, this one request returns a
miss rather than calling an external generator. No generator setting is
changed globally or temporarily. Later normal font requests still use
the existing policy. This extension requires the bundled Kpathsea.

Font packages such as fontspec can issue quiet existence checks for a
series of alternative names. On this machine, those names were not
available and the helper kept trying to generate nonexistent metrics.
On another machine a helper may *succeed*: leave this option **unset**
if a document expects such a font to pass its quiet existence check.
It is not equivalent to globally disabling TFM generation.

In the [controlled two-pass homework run](installed-tfm.json), the
earlier `XETEX_CACHE_FAILED_TFM=1` was already active in **both**
conditions. With the same candidate binary/format, A/B then B/A:

| Policy | Elapsed seconds | Failed generator lines per build |
| --- | --- | ---: |
| Traditional quiet lookup | 46.97, 47.06 | 18 |
| Installed-only quiet lookup | 11.18, 11.03 | 0 |

All four final outputs matched the original PDF/text/sidecar oracle.
The medians (47.01 s vs 11.11 s) are not applicable to jobs which do not
encounter this path. The [discovery probe](fontfind.md) measured the
TFM generation path separately from scanning installed system fonts.

```sh
engine="$PWD/build/bangtex"
python3 -B benchmarks/profiling/patch_pair.py installed-tfm \
  --before "$engine" --after "$engine" --format build/formats/xelatex.fmt \
  --pairs 2 --output benchmarks/results/installed-tfm.json
XETEX_TFM_TEST_ENGINE="$engine" python3 -B -m unittest -v benchmarks.test_tfm_cache
```
