# Restored Web2C sources

The complete Web2C build uses source files in this tree. It does not
fetch third-party code or install programs into a TeX Live distribution.
External test data, fonts and TeX programs still come from the local
installation described in [INSTALL](../INSTALL).

## Source archive

The missing engines, tools, manual pages, test fixtures, build fragments
and dependencies were recovered from [TeX Live r39133](https://github.com/TeX-Live/texlive-source/tree/be5f06b653a856a76208c72655cd8e502954b775)
(2015-12-17 UTC). This revision includes the MFLua and MFLuaJIT rules and
test names used by this Web2C tree.

| Archive | SHA-256 |
| --- | --- |
| [r39133 snapshot](https://codeload.github.com/TeX-Live/texlive-source/tar.gz/be5f06b653a856a76208c72655cd8e502954b775) | `78bf50bae0da70f8a04a28fff90dcfb37a47bc8a886bd90729853f65701ead99` |
| [Earlier manual snapshot](https://codeload.github.com/TeX-Live/texlive-source/tar.gz/4cfa9942d234e95b90667742bac30647ce00ad7b) | `26bcf3c045496e5b585498766a7025b7f39b87a59da1bdf186b6c1352638815a` |
| [zlib-ng 2.3.3 release](https://github.com/zlib-ng/zlib-ng/archive/refs/tags/2.3.3.tar.gz) | `f9c65aa9c852eb8255b636fd9f07ce1c406f061ec19a2e7d508b318ca0c907d1` |

[The manifest](texlive-39133.sha256) contains the original upstream hashes
and paths of the 4,376 files selected from r39133. To verify a separately
unpacked archive, run the following from the BangTex repository root.

~~~sh
manifest="$PWD/source/texlive-39133.sha256"
(cd "$unpacked_archive" && sha256sum --quiet -c "$manifest")
~~~

Paths are relative to the archive root, corresponding to `source/` here.
The manifest omits the existing BangTex tree and unrelated TeX Live
packages. The earlier [manual import](../benchmarks/profiling/phase2.md)
provided `texk/web2c/doc/install.texi`, `ref.txi` and the matching test
input `texk/web2c/tests/basic.tex`. All three also match r39133.

The selection includes Web2C programs and dependencies under
`texk/web2c/`, shared fixtures under `texk/tests/`, `texk/ptexenc/`,
the two missing Kpathsea Win32 source files, the library version macro,
and the library sources below. The upstream XeTeX master WEB and local
XeTeX-specific build rules were retained. Autotools regenerates the
top-level configuration scripts and headers. Two bundled Visual Studio
utilities, `msvc7/pkzip.exe` and `msvc8/zip.exe`, were excluded from
zziplib. Its archive test inputs are retained.

Five files in the manifest carry downstream edits. Lua 5.2 checks standard
C headers directly. Web2C detects threading support for the private format
reader. MetaPost invalidates the directory cache after creating an MPX.
The pmpost and upmpost sample tests resolve the external engine's format
before switching to the test configuration and remove stale MPX output.
The existing tree also includes local fixes to the zlib header check,
pTeX argument handling for ptexenc 1.3.4dev, Kpathsea and BangTex. The
[Phase 3 report](../benchmarks/profiling/phase3.md) records the checks.

## Component notices

Consult the component files for the exact scope of each license, including
exceptions, notices for imported code and rules for modified names.

| Component | Terms and notices |
| --- | --- |
| zlib-ng 2.3.3 | [zlib License](libs/zlib/zlib-ng-2.3.3/LICENSE.md) (built in `--zlib-compat --static` mode, replacing bundled zlib 1.2.8) |
| Cairo 1.14.2 | [LGPL 2.1 or MPL 1.1, with component-specific terms](libs/cairo/cairo-1.14.2/COPYING) |
| Pixman 0.32.8 | [MIT and individual notices](libs/pixman/pixman-0.32.8/COPYING) |
| GNU MP 6.0.0 | [LGPL 3 or later or GPL 2 or later](libs/gmp/gmp-6.0.0/gmp-h.in) |
| GNU MPFR 3.1.3 | [LGPL 3 or later](libs/mpfr/mpfr-3.1.3/src/mpfr.h) |
| Lua 5.2.4 | [MIT](libs/lua52/lua-5.2.4/src/lua.h) |
| LuaJIT 2.1.0-beta1 | [MIT, including Lua notices](libs/luajit/LuaJIT-2.1.0-beta1/COPYRIGHT) |
| Xpdf 3.04 | [GPL 2 or GPL 3](libs/xpdf/xpdf-3.04/README) |
| zziplib 0.13.62 | [LGPL 2 or later or MPL](libs/zziplib/zziplib-0.13.62/README) |
| ptexenc 1.3.4dev | [Modified BSD](texk/ptexenc/COPYRIGHT) |
| Web2C tools and tests | [Web2C manual](texk/web2c/doc/web2c.texi), individual WEB, CWEB, engine, test and font notices |

The trimmed GNU MP and MPFR snapshots refer to the full license texts.
Copies of [GPL 3](libs/licenses/GPL-3) and [LGPL 3](libs/licenses/LGPL-3)
were taken from the corresponding files in `/usr/share/common-licenses/`
on Ubuntu. See also [NOTICE.md](../NOTICE.md) for the existing GPL 2 and
LGPL 2.1 texts and distribution requirements.
