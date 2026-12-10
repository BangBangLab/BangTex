# Upstream workload sources

These are unmodified TeX Live documents, not synthetic rewrites or arXiv
submissions. They include complete manuals, worked examples, a conference
manuscript starter, and presentation slides. They were selected for distinct
typesetting workloads, not as a representative sample of all scientific papers.

`cases.json` is the source lock: `source_dir` is relative to the TeX Live
documentation tree. Every source and project-local asset has a SHA-256 of
its **decompressed** bytes. No third-party source or prebuilt PDF is copied
into this repository. Each project retains its original license; consult the
package documentation tree. The TeX macros and fonts used at runtime come
from the host installation and are not locked by this manifest.

## Getting the matching sources

The reference installation is Ubuntu 24.04, TeX Live 2023, distribution
packages version `2023.20240207-1`. The eight packages in the table supply
the *inputs*, not necessarily all runtime dependencies.

| Input package | Case IDs |
| --- | --- |
| `texlive-latex-base-doc` | `ams-guide`, `ams-testmath`, `class-design`, `pagestyle` |
| `texlive-latex-recommended` | `legal-contract` |
| `texlive-latex-recommended-doc` | `line-numbering` |
| `texlive-latex-extra-doc` | `exam-table`, `persian-dropcap`, `homework-cn`, `europass`, `calc-tables` |
| `texlive-games` | `chess-lecture` |
| `texlive-pictures-doc` | `log-plot` |
| `texlive-publishers-doc` | `ieee-paper` |
| `texlive-xetex` | `zb-review` |

The runner resolves `/usr/share/doc/texlive-doc` on Debian-family systems,
then `$(kpsewhich -var-value=TEXMFDIST)/doc` elsewhere. For a separate
reference tree, set `XETEX_BENCH_TEXDOC` to the directory containing
`latex/` and `xelatex/`. For example, on an apt installation with the Noble
archive configured, you can extract the AMS inputs without installing
documentation system-wide:

```sh
apt download texlive-latex-base-doc=2023.20240207-1
dpkg-deb -x texlive-latex-base-doc_2023.20240207-1_all.deb ./reference
export XETEX_BENCH_TEXDOC="$PWD/reference/usr/share/doc/texlive-doc"
```

Extract the other packages into the same directory for the full suite. Newer
TeX Live documentation can also be used **when the hashes match**. The runner
accepts either plain files or the Debian-packaged `.gz` versions. It never
fetches missing sources or substitutes newer files.

Use a full XeLaTeX installation for the widest coverage: in particular, the
Persian workload uses FreeSerif, bidi and babel; the Chinese workload uses the
homework class and CJK fonts. None of these cases requires network access,
BibTeX, Biber, shell escape, or TeX source changes during benchmarking.
