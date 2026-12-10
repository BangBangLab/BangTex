# Synthetic XeLaTeX cases

These original projects isolate workloads that are hard to identify in a
complete document. The suite runner reads `cases.json`; each `main.tex`
also works standalone from its own directory with `xelatex -no-shell-escape
main.tex`. Build `cross-references` twice in the same directory. For
`bibtex-citations`, run XeLaTeX once, `bibtex main`, then XeLaTeX twice more;
the source database is included and uses the standard `unsrt.bst`. Build all
other projects once. Start measurements with no auxiliary files.

All counts are fixed, not randomized. For example, `font-metrics` measures
36,000 boxes but ships one page; `paragraph-breaks` produces 1,760 shaped
lines plus its explicit three-line probe. Do not weight these projects as if
each represented an equal share of a typical document.

The image inputs (`example-image-a.png`, `example-image-b.jpg` and
`example-image-a.pdf`) come from the installed TeX Live `mwe` package.
The font inputs are Latin Modern Roman, Latin Modern Math, Fandol Song,
DejaVu Sans and Padauk. Use the actual font files named in the sources;
font substitution is not an equivalent test. Padauk needs Graphite support.
Other package dependencies include `amsmath`, `unicode-math`, `fontspec`,
`xeCJK`, `hyperref` and `graphicx`. No generated source or download step is
needed. Use `kpsewhich Padauk-Regular.ttf`, for example, to diagnose a missing
input.

Some checks express TeX semantics independently of output appearance:
`shipout-order` observes a previous definition during an immediate write and
a later definition at shipout; `macro-expansion` checks an integer result.
Other expectations, including natural line breaks, page counts, and the
1.11 pt kerning difference, fingerprint the reference layout. Keep the
font files, format and package versions fixed for engine comparisons. Markers
in extracted text alone cannot validate the appearance of math, mixed scripts
or images; use the runner's rendering comparison as well.

Five additional probes guard execution-order and shaping boundaries:

| Case | Required behavior |
| --- | --- |
| `output-feedback` | Three immediate shipouts publish marks to subsequent input. A custom insertion is shipped; top/first/bottom marks survive a page without new marks. |
| `token-scope` | A nested input sees a currently active character, a global expansion captures its inner value, and an aftergroup expansion sees the restored outer state. |
| `shaping-isolation` | Interleaving two ligature settings, RTL and mixed text must not change previously observed box metrics. An explicit node boundary splits a ligature and canonically equivalent accents have equal advances in the selected font. |
| `japanese-korean` | Harano Aji Mincho (`HaranoAjiMincho-Regular.otf`) and UnBatang (`UnBatang.ttf`) contain the sampled Japanese and Korean characters and preserve their full-width advances. This checks horizontal examples, not vertical layout. |
| `stream-order` | A file written immediately and at shipout must already be readable in order, including EOF, by later input in the same run. |

These are single-engine invariants, not evidence of race freedom; when worker
counts are introduced, compare their outputs to the one-worker baseline.
