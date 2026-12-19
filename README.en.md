# BangTex

[简体中文](README.md) · **English**

BangTex is an independent fork of [XeTeX 0.999992](https://github.com/TeX-Live/xetex/commit/bc89c789954895be24c4ca0a042a5d5a184db566) that shortens the wait between editing a `.tex` file and seeing the PDF. It retains XeTeX’s Unicode, OpenType, Graphite and macro interfaces and runs alongside your system XeLaTeX. You can try `bangtex` on an existing document without splitting out the preamble.

[Build and installation](INSTALL) · [Benchmarks and regression tests](benchmarks/README.md) · [Optimization notes](benchmarks/profiling/phase12.md) · [Origins and licensing](NOTICE.md)

## What changed from XeTeX

| Stage | What BangTex does | Why it helps |
|---|---|---|
| Startup | Allocates physical pages for the control sequence hash table on demand. On Linux, repeated Unicode table entries can share pages until a write triggers a private copy. | Loading a format writes less data and uses less peak memory. |
| Format loading | Bundles zlib-ng with runtime SIMD selection. On multicore Linux, a worker can decompress large gzip formats in the background. | The main thread can restore TeX tables at the same time. Macro expansion and typesetting keep their original execution order. |
| File lookup | Kpathsea reads the `ls-R` filename database in blocks and allocates index entries in batches, preserving lookup order for duplicate names. | Indexing large TeX Live installations at startup takes fewer allocations and calculations. |
| Macro expansion | Tracks the tail and length of each [macro argument](benchmarks/profiling/macro-args.md) and copies ordinary tokens inside groups in batches. | Returning from a macro can recycle the entire argument list without traversing it again. |
| Fonts and text | Caches glyph advances, [reuses eligible short shaping runs](benchmarks/profiling/native-text-cache.md) within a font instance and avoids temporary glyph allocations. | Repeated text and long paragraphs require fewer font queries, shaping calls and copies. |

## Measured against the original XeTeX

Across these six projects, **build time fell by 12.99% to 37.85% and peak memory use dropped by about 131 MiB**. For example, the four-pass Tsinghua thesis build took 6.62 seconds, down from 8.52 seconds.

We compared [the original XeTeX build](benchmarks/BUILD-ORIGINAL.md) and the regular BangTex build on Linux x86-64 with an AMD EPYC 7763. Both used GCC `-O2`, their own matching gzip formats, and the same packages, fonts and `xdvipdfmx`. Both produced a PDF on every pass. Preamble caching, persistent processes and optional font lookup policies were off.

| Project | TeX passes | XeTeX | BangTex | Time saved |
|---|---:|---:|---:|---:|
| One-page startup | 1 | 607.7 ms | 377.7 ms | 37.85% |
| Macro expansion stress test | 1 | 2096.4 ms | 1824.0 ms | 12.99% |
| IEEE paper | 2 | 1303.4 ms | 821.1 ms | 37.00% |
| Multilingual math | 2 | 2202.4 ms | 1563.9 ms | 28.99% |
| AMS guide | 3 | 3066.2 ms | 2090.9 ms | 31.81% |
| Tsinghua thesis | 4 | 8523.1 ms | 6617.7 ms | 22.36% |

Each project ran on two logical CPUs. After a warmup, we alternated the order of the two engines for six pairs and checked inputs and outputs on every run. The table shows median wall time for the full build, excluding format generation. For memory, we compared the median of the highest per-step RSS in each build. Different projects ran concurrently. Results depend on the document, hardware and system load. See the [individual measurements](benchmarks/profiling/xetex-vs-bangtex.json) and [test methodology](benchmarks/README.md).

## Build your first PDF on Linux

Install C and C++ compilers, GNU Make, pkg-config, Autoconf, Automake, Libtool, Flex, Bison, Texinfo and the Fontconfig development headers. TeX Live supplies `xelatex.ini`, packages, fonts and `xdvipdfmx`. Run these commands from the repository root on Debian or Ubuntu with the system TeX Live installation.

```bash
./build.sh --parallel
./build/bangtex --version

export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
engine="$PWD/build/bangtex"
mkdir -p build/formats build/demo
(cd build/formats && "$engine" -ini -etex -progname=xelatex \
  -jobname=xelatex -interaction=nonstopmode -halt-on-error xelatex.ini)

"$engine" -fmt="$PWD/build/formats/xelatex.fmt" -no-shell-escape \
  -halt-on-error -output-directory=build/demo benchmarks/synthetic/startup-page/main.tex
```

Open `build/demo/main.pdf`. You should see one page that reads “Startup control.” To compile your own document, replace the input in the last command with your main file and adjust the output directory as needed. Formats depend on the engine version. Generate a private format and keep the system `xelatex.fmt` intact. For other TeX Live installations, locate the configuration directories with `kpsewhich -all texmf.cnf`.

## Speed up repeated builds

The [multi-pass helper](tools/bangtex-multipass) runs a fixed number of TeX passes and can schedule BibTeX after specific passes. By default, intermediate passes write XDV and the last pass produces the PDF. Add `--pdf-every-pass` if the document reads intermediate PDFs.

The [bilingual example](benchmarks/profiling/preamble-example) uses Python 3, Latin Modern Math and Fandol Song. Run it in the same shell as above. The first build caches the static preamble. The second should print `preamble cache hit`. Both builds typeset the body and update cross-references. Open `$job/main.pdf` to see the result.

```bash
job=$(mktemp -d)
cache=$(mktemp -d)
cp benchmarks/profiling/preamble-example/* "$job/"
for run in 1 2; do
  tools/bangtex-multipass --engine ./build/bangtex \
    --format build/formats/xelatex.fmt --passes 2 \
    --preamble-config "$job/bangtex.json" \
    --preamble-cache "$cache" "$job/main.tex"
done
```

| Use case | Optional feature |
|---|---|
| Packages and font settings rarely change | The [preamble cache](benchmarks/profiling/phase11.md) supports runtime auditing and checks files, fonts and search paths before reuse. Use a private cache only with trusted, static preambles. |
| Frequent previews in an editor | On Linux, [`--zygote DIR`](benchmarks/profiling/phase10.md) keeps a parent process with the format and font configuration loaded. Each build runs in a separate child process. |
| Papers with a fixed build sequence | On multicore Linux, [`--prestart-pdf`](benchmarks/profiling/pdf-prestart.md) starts the PDF driver early and [`--preload-bibtex-index`](benchmarks/profiling/bibtex-index.md) starts loading the filename index ahead of BibTeX. These options require a stable, standard TeX Live setup and keep all scheduled passes. |
| Repeated probes for missing font metrics | `XETEX_CACHE_FAILED_TFM=1` avoids retrying failed generation of the same file in one process. `BANGTEX_PROBE_INSTALLED_TFM_ONLY=1` restricts [quiet probes](benchmarks/profiling/installed-tfm.md) to installed files. Keep the defaults if your project relies on retries or automatic generation. |

## Verification and development

- The [full regression run](benchmarks/profiling/phase12-results.md) covered 77 projects and 482 pages, checking page dimensions, text, rendered pixels and auxiliary files. [Edit and undo tests](benchmarks/profiling/phase12-edits.md) also compared final PDFs, links and auxiliary files across 22 states. See the reports for test coverage and [known Graphite line-breaking issues](benchmarks/profiling/native-text-locale.md).
- After editing the source, rebuild with `./build.sh --make --parallel` and run the native tests with `make -C build/bangtex-obj/texk/web2c check`. [INSTALL](INSTALL) also covers the optional Clang, ThinLTO, PGO and BOLT build.
- The upstream [`xetex.web`](source/texk/web2c/xetexdir/xetex.web) stays intact. Engine changes live in [`.ch` change files and C/C++ sources](source/texk/web2c/xetexdir/). The [development notes](TODO.md) cover additional experiments and approaches we ruled out.

BangTex 0.1.0 is independently maintained. XeTeX and TeX Live do not publish or endorse this fork. [COPYING](source/texk/web2c/xetexdir/COPYING) preserves the original XeTeX notice. Individual components retain their respective licenses. See [NOTICE.md](NOTICE.md) for attribution and redistribution terms.
