# Repository Guidelines

## Project Structure

BangTex is derived from XeTeX; see `NOTICE.md` for attribution. The engine lives in `source/texk/web2c/xetexdir/`: the upstream `xetex.web` and its `.ch` change files define the TeX engine, while C and C++ implement fonts, text layout, and image support. Keep the upstream WEB file intact; change its behavior through change files, not generated C. Bundled dependencies are in `source/libs/`; the upstream reference manual is in `manual/`.

## Build and Run

Run these commands from the repository root. A native build needs C and C++ compilers and GNU Make. On Linux, install the Fontconfig development headers as well.

- `./source/autogen.sh`: generate `source/configure` and build files for a fresh checkout. This step needs `pkg-config` and GNU Autotools.
- `./build.sh --parallel`: configure and build the native engine in `build/`.
- `./build.sh --make --parallel`: rebuild after source edits, reusing the existing configuration.
- `./build/bangtex --version`: verify the fork identity. Follow `INSTALL` to generate its private XeLaTeX format.

## Coding Style

Match indentation and naming in the file you edit. For example, `XeTeXFontInst.cpp` uses four-space indentation and an `m_` prefix for member fields. Follow `source/README.7coding` for portable C: declare variables before statements, use `/* ... */` comments, and mark file-local functions `static`.

## Regression Tests

Run `make -C build/bangtex-obj/texk/web2c check` after building. For an engine regression, follow `xetexdir/xetex-filedump.test`: add a minimal `.tex` input and expected `.log` under `xetexdir/tests/`, then register the `xetex-<case>.test` shell script and its fixtures in `xetexdir/am/xetex.am`. These paths are relative to `source/texk/web2c/`.

## Commits and Pull Requests

Use short imperative subjects, as in `Add timer primitives to XeTeX`. For TeX Live syncs, include the upstream date and revision when known. In a pull request, describe the behavior change, link the relevant issue, and report which checks passed. For a typesetting change, include a minimal TeX example showing the expected output.
