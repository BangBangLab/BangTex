# BangTex

[简体中文](README.md) · **English**

BangTex is an independent fork of [XeTeX 0.999992](https://github.com/TeX-Live/xetex/commit/bc89c789954895be24c4ca0a042a5d5a184db566) that shortens the wait between editing a `.tex` file and seeing the PDF. It retains XeTeX’s Unicode, OpenType, Graphite and macro interfaces and runs alongside your system XeLaTeX. You can try `bangtex` on an existing document without splitting out the preamble.

[Build and installation](INSTALL) · [Benchmarks and regression tests](benchmarks/README.md) · [Optimization notes](benchmarks/profiling/phase13.md) · [Origins and licensing](NOTICE.md)

## What changed from XeTeX

| Stage | What BangTex does | Why it helps |
|---|---|---|
| Startup | Allocates physical pages for the control sequence hash table on demand. On Linux, repeated Unicode table entries can share pages until a write triggers a private copy. | Loading a format writes less data and uses less peak memory. |
| Format loading | Bundles zlib-ng with runtime SIMD selection. On multicore Linux, an explicit absolute `-fmt` path allows decompression to start during the first file lookup. | A worker can overlap decompression with indexing and restoring TeX tables. Macro expansion and typesetting keep their original order. |
| File lookup | Kpathsea reads `ls-R` in blocks. On supported x86-64 CPUs it uses AVX2 to find line endings 32 bytes at a time. | Reduces repeated scans while retaining lookup order for duplicate names. |
| Macro expansion | Copies ordinary tokens in batches and tracks the tail and length of [macro arguments](benchmarks/profiling/macro-args.md) and longer definitions. | The engine can recycle a cached list in one step when its last reference goes away. |
| Fonts and text | Skips Fontconfig enumeration for file-based fonts and caches glyph advances and [eligible short shaping runs](benchmarks/profiling/native-text-cache.md) per font instance. | Reduces startup work and repeated font queries. |

## Measured against the original XeTeX

Across these six projects, **build time fell by 18.69% to 48.89% and peak memory use dropped by about 141 MiB**. For example, the four-pass Tsinghua thesis build took 5.94 seconds, down from 8.62 seconds.

We compared [the original XeTeX build](benchmarks/BUILD-ORIGINAL.md) and the regular BangTex build on Linux x86-64 with an AMD EPYC 7763. Both used GCC `-O2`, their own matching gzip formats, and the same packages, fonts and `xdvipdfmx`. Both produced a PDF on every pass. Preamble caching, persistent processes and optional font lookup policies were off.

| Project | TeX passes | XeTeX | BangTex | Time saved |
|---|---:|---:|---:|---:|
| One-page startup | 1 | 616.4 ms | 315.0 ms | 48.89% |
| Macro expansion stress test | 1 | 2116.9 ms | 1721.2 ms | 18.69% |
| IEEE paper | 2 | 1354.3 ms | 717.1 ms | 47.05% |
| Multilingual math | 2 | 2231.1 ms | 1287.6 ms | 42.29% |
| AMS guide | 3 | 3111.6 ms | 1918.7 ms | 38.34% |
| Tsinghua thesis | 4 | 8621.2 ms | 5939.5 ms | 31.11% |

Each project ran on two logical CPUs. After a warmup, we alternated the order of the two engines for six pairs and checked inputs and outputs on every run. The table shows median wall time for the full build, excluding format generation. We compared median peak RSS per project using the highest per-step RSS in each build, then took the median saving across the six projects. Different projects ran concurrently. Results depend on the document, hardware and system load. See the [individual measurements](benchmarks/profiling/phase13-data.json) and [test methodology](benchmarks/README.md).

In a separate [comparison with the previous BangTex build](benchmarks/profiling/phase13.md), the median reduction in build time across ten projects was 10.32% for the LLVM release build and 8.71% for the regular GCC build.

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

- The [full regression run](benchmarks/profiling/phase13.md) covered 77 projects and 482 pages, checking page dimensions, text, rendered pixels and auxiliary files. [Edit and undo tests](benchmarks/profiling/phase12-edits.md) also compared final PDFs, links and auxiliary files across 22 states. See the reports for test coverage and [known Graphite line-breaking issues](benchmarks/profiling/native-text-locale.md).
- After editing the source, rebuild with `./build.sh --make --parallel` and run the native tests with `make -C build/bangtex-obj/texk/web2c check`. [INSTALL](INSTALL) also covers the optional Clang, ThinLTO, PGO and BOLT build.
- The upstream [`xetex.web`](source/texk/web2c/xetexdir/xetex.web) stays intact. Engine changes live in [`.ch` change files and C/C++ sources](source/texk/web2c/xetexdir/). The [development notes](TODO.md) cover additional experiments and approaches we ruled out.

BangTex 0.1.0 is independently maintained. XeTeX and TeX Live do not publish or endorse this fork. [COPYING](source/texk/web2c/xetexdir/COPYING) preserves the original XeTeX notice. Individual components retain their respective licenses. See [NOTICE.md](NOTICE.md) for attribution and redistribution terms.
