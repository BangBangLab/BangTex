"""Linux ownership regression: blocked font name lookup must release the mapped face.

Run with a symbol-free BangTex Linux build using the bundled FreeType 2.5.5:
python3 benchmarks/profiling/fontface_check.py --engine build/bangtex
Requires strace, fontconfig, fontTools and an FT build using mmap.
"""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen


def make_font(path):
    font = FontBuilder(1024, isTTF=True)
    font.setupGlyphOrder([".notdef", "A"])
    font.setupCharacterMap({65: "A"})
    pen = TTGlyphPen(None)
    empty = pen.glyph()
    pen.moveTo((0, 0))
    pen.lineTo((200, 500))
    pen.lineTo((400, 0))
    pen.closePath()
    font.setupGlyf({".notdef": empty, "A": pen.glyph()})
    font.setupHorizontalMetrics({g: (500, 0) for g in (".notdef", "A")})
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupNameTable({"familyName": "Probe Family", "styleName": "Regular",
                         "fullName": "Probe Family Regular", "psName": "ProbePS"})
    # 2.5.5's sfnt_get_ps_name recognizes only the Windows and Mac records.
    names = font.font["name"]
    names.removeNames(nameID=6)
    names.setName("ProbePS", 6, 0, 4, 0)
    font.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    font.setupPost()
    font.save(path)


def check(engine, job):
    fonts = job / "fonts"
    fonts.mkdir()
    font = fonts / "probe.ttf"
    make_font(font)
    root = ET.Element("fontconfig")
    ET.SubElement(root, "dir").text = str(fonts)
    ET.SubElement(root, "cachedir").text = str(job / "cache")
    config = job / "fonts.conf"
    ET.ElementTree(root).write(config, encoding="utf-8")
    env = {**os.environ, "FONTCONFIG_FILE": str(config)}
    subprocess.run(["fc-cache", str(fonts)], env=env, check=True)
    source = (r"\catcode123=1 \catcode125=2 \suppressfontnotfounderror=1 "
              r'\font\probe="Probe Family" \immediate\write16{FONTRESULT:\fontname\probe}\end')
    run = subprocess.run(["strace", "-yy", "-e", "trace=mmap,munmap", "-o", "trace", str(engine),
                          "-ini", "-etex", "-no-pdf", "-no-mktex=tfm", "-no-shell-escape",
                          "-interaction=nonstopmode", source], cwd=job, env=env,
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
                         check=True)
    if "FONTRESULT:nullfont" not in run.stdout:
        raise ValueError("fixture did not exercise a rejected font")
    active = set()
    opens = 0
    for line in (job / "trace").read_text().splitlines():
        if line.startswith("mmap(") and f"<{font}>" in line:
            m = re.search(r" = (0x[0-9a-f]+)$", line)
            if m:
                active.add(m[1])
                opens += 1
        m = re.fullmatch(r"munmap\((0x[0-9a-f]+), \d+\)\s+= 0", line)
        if m:
            active.discard(m[1])
    if not opens:
        raise ValueError("no fixture file was mapped; inconclusive")
    print(f"{opens} fixture mappings, {len(active)} still mapped at exit")
    return not active


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        raise SystemExit(0 if check(Path(os.path.abspath(args.engine)), Path(directory)) else 1)
