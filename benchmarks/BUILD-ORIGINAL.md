# Building the original XeTeX baseline

The measured engine is this repository's commit
`bc89c789954895be24c4ca0a042a5d5a184db566` (XeTeX 0.999992).
Its version banner says "TeX Live 2015/dev" because this snapshot also
contains older Web2C infrastructure. The PDF driver, fonts and LaTeX packages
come from the host installation, **not** a historical full TeX Live release.

## Build

On Ubuntu 24.04 the build needs a C/C++ toolchain, GNU make, pkg-config,
Fontconfig development headers, autoconf, automake, libtool, m4, flex, bison
and texinfo. Run in Bash from the repository root. Start with a new, empty
build directory; the example uses the same path as the benchmark run.

```bash
rev=bc89c789954895be24c4ca0a042a5d5a184db566
out="$PWD/build/original"
mkdir -p "$out/src" "$out/fmt"
git archive "$rev" | tar -x -C "$out/src"

# Register a zlib C type in the Pascal-to-C translator (see below).
sed -i '/^@define const false;$/a @define type gzFile;' \
  "$out/src/source/texk/web2c/web2c/common.defines"
(
  cd "$out/src" || exit 1
  export ac_cv_header_stdc=yes
  export CFLAGS='-O2 -g -fcommon' CXXFLAGS='-O2 -g -std=gnu++11'
  export JOBS_IF_PARALLEL=24 MAX_LOAD_IF_PARALLEL=256
  ./source/autogen.sh && ./build.sh --parallel --nostrip
)
engine="$out/src/build/texk/web2c/xetex"
ln -s "$(command -v xdvipdfmx)" "$(dirname "$engine")/xdvipdfmx"
"$engine" --version
```

The vendor zlib configure script checks the historical `ac_cv_header_stdc`
cache variable, which Autoconf 2.71 no longer sets. On this C toolchain the
standard headers exist. Commit `92face07` removed the `gzFile` translator
declaration from `xetex.defines`; the accompanying ChangeLog says it moved
to `common.defines`, but this checkout does not contain that insertion.
Restoring the single declaration in the extracted tree enables translation;
it does not change generated TeX semantics, the WEB source, or C/C++ engine
algorithms. Without it Web2C stops at "gzFile (not in symbol table)".

The build retained bundled ICU 55.1, HarfBuzz 1.1.3, FreeType 2.5.5,
Graphite2 1.3.5, Poppler 0.32.0, libpng 1.6.16 and zlib 1.2.8. The system
Fontconfig is 2.15.0. The release build keeps debugging symbols for profiling;
it is not the unoptimized `--debug` build.

## Generate and use the matching format

This example shares Ubuntu's installed TeX Live 2023 macro tree with the
system reference. It does **not** load the system engine's format. Adjust
`TEXMFCNF` on other distributions (see `kpsewhich -all texmf.cnf`).

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
(
  cd "$out/fmt" || exit 1
  SOURCE_DATE_EPOCH=1609459200 FORCE_SOURCE_DATE=1 TZ=UTC LC_ALL=C \
    "$engine" -ini -progname=xelatex -etex -jobname=xelatex \
    -interaction=nonstopmode -halt-on-error xelatex.ini
)
python3 -B benchmarks/bench.py run --engine "$engine" \
  --format "$out/fmt/xelatex.fmt" --output benchmarks/results/original.json
```

The measured binary SHA-256 was
`cabeca3ad96f4788983c5f1175fdadce1987c100d976e5bd3a67f195c0458901`;
its format was `fd087d56fb9ac791171f0944fb1acdd3498442a5fa011d76b2a204b4928a835e`.
These identify this build, not portable reproducible-build targets: paths,
toolchain, macro tree, and format-generation environment matter.

For a candidate build, use the same Build recipe with
`rev=$(git rev-parse HEAD)` and a **new** output directory such as
`out="$PWD/build/candidate"`. Keep the original build intact. These two
cache patches do not change the format layout, so use the original format
when comparing this branch to the unmodified engine.

## Historical tests

The new `xetex-write-order.test` is registered for future builds. To check
it against the already archived binary without replacing any engine sources:

```bash
srcdir="$PWD/source/texk/web2c"
(cd "$out/src/build/texk/web2c" && env srcdir="$srcdir" "$srcdir/xetexdir/xetex-write-order.test")
```

It passed against the measured binary.

Run the three engine-specific Automake tests without building unrelated
engines from the stripped TeX Live tree. The snapshot omits the lean plain
format that the bug73 fixture needs; it exists on the repository's historical
`origin/test-cases` branch. Restore that test input only (not engine code):

```bash
git archive 41e674fc source/texk/web2c/tests/basic.tex | tar -x -C "$out/src"
make -C "$out/src/build/texk/web2c" check-TESTS \
  TESTS='xetexdir/xetex.test xetexdir/xetex-filedump.test xetexdir/xetex-bug73.test'
```

`xetex.test` and `xetex-bug73.test` pass. On this x86-64 build
`xetex-filedump.test` fails in
`source/texk/web2c/lib/texmfmp.c`: a high-bit input byte is converted from
signed `char` directly to unsigned int; `snprintf("%.2X", ...)` therefore
requires more than two hex digits and the bounds check aborts. This is an
observed baseline failure, not a change made by the benchmark.
