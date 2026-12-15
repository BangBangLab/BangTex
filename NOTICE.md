# BangTex: origin and licensing

BangTex is an independent, modified distribution of the **XeTeX typesetting
engine**. It is not an official release of XeTeX, TeX Live, e-TeX or Donald
E. Knuth's TeX. The upstream names identify the software from which BangTex
was derived; they do not imply endorsement.

## Provenance

- Upstream: [TeX-Live/xetex](https://github.com/TeX-Live/xetex), XeTeX
  **0.999992**, commit
  [`bc89c789954895be24c4ca0a042a5d5a184db566`](https://github.com/TeX-Live/xetex/commit/bc89c789954895be24c4ca0a042a5d5a184db566).
- Local fork point: `434f9f896d29b2cde23f15557eee0fee11797812` on
  `perf/xetex`. Changes since the upstream snapshot include an opt-in
  missing-TFM cache, a glyph advance cache, a shaper-name lifetime fix, and
  tools for regression testing, format preparation and profile-guided builds.
- The [original engine analysis](benchmarks/PERFORMANCE.md) and
  [BangTex release report](benchmarks/BANGTEX-RESULTS.md) describe the
  downstream work. Their results are not claims made by upstream.

The separate full Web2C build restores tools, engines, tests and libraries
from TeX Live r39133. See the [source inventory and license links](source/WEB2C-SOURCES.md)
and the [upstream checksums](source/texlive-39133.sha256). The additions
include GNU MP, GNU MPFR, Cairo, Pixman, Lua, LuaJIT, Xpdf, zziplib and
ptexenc. The tree also carries [GPL v3](source/libs/licenses/GPL-3) and
[LGPL v3](source/libs/licenses/LGPL-3). BangTex's private format reader,
its optional background decompressor and the downstream fixes are local
changes.

## Copyright and redistribution

The original [XeTeX COPYING notice](COPYING) remains in force for the XeTeX
changes and additions it covers. It credits SIL International, Jonathan Kew,
Han The Thanh, Khaled Hosny and Jiang Jiang. Retain the full copyright and
permission notice and warranty disclaimer. Do not use the copyright holders'
names to promote BangTex without the written authorization specified there.

There is no single license for this whole source tree. This notice does not
replace any license or relicense upstream code:

- The [engine WEB source](source/texk/web2c/xetexdir/xetex.web) preserves
  the TeX and e-TeX attribution and naming notices. Keep the upstream master
  WEB files intact and express changes through change files. Identify
  modified builds as BangTex.
- The [Web2C manual](source/texk/web2c/doc/web2c.texi) describes the GPL
  terms for its executables and the separate terms of individual sources.
  The [Kpathsea library](source/texk/kpathsea/tex-make.c) includes code
  under the GNU Lesser General Public License version 2.1 or later. Full
  texts of [GPL v2](source/libs/poppler/poppler-0.32.0/COPYING) and
  [LGPL v2.1](source/libs/teckit/TECkit-2.5.4/license/License_LGPLv21.txt)
  are included in the tree.
- Bundled libraries retain their own terms, including
  [zlib-ng 2.3.3](source/libs/zlib/zlib-ng-2.3.3/LICENSE.md) (zlib License,
  replacing the upstream bundled zlib 1.2.8 in zlib-compat mode),
  [FreeType](source/libs/freetype2/freetype-2.5.5/docs/LICENSE.TXT),
  [Graphite2](source/libs/graphite2/graphite2-src/COPYING),
  [ICU](source/libs/icu/icu-55.1/license.html) and
  [Poppler](source/libs/poppler/poppler-0.32.0/COPYING). See each component
  and individual file for its actual terms.

When distributing a build, include the applicable notices and full license
texts for the components actually shipped. Provide the corresponding source
and build scripts, including downstream changes, and satisfy any relinking
requirements under the applicable GPL/LGPL terms. A link to the unchanged
upstream repository is not a substitute for the source of a modified build.
