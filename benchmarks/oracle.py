"""Same-toolchain output oracle for XeLaTeX workloads.

Run outside the timed region. Text layout, page geometry, 96-DPI RGB pixels
and TeX sidecars are compared, not PDF serialization, metadata, link targets
or accessibility structure. Raster hashes require matching Poppler and fonts;
they cannot rule out differences below raster resolution.
"""

import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path


DPI = 96
SIDECARS = {".aux", ".toc", ".out", ".lof", ".lot", ".nav", ".snm", ".bbl", ".idx"}


class OracleError(ValueError):
    """The artifact is unreadable or a corpus assertion failed."""


def _run(*args):
    proc = subprocess.run(args, capture_output=True, env={**os.environ, "LC_ALL": "C"})
    if proc.returncode:
        raise OracleError(f"{args[0]} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def _geometry(pdf):
    info = _run("pdfinfo", "-f", "1", "-l", "2147483647", str(pdf)).decode(errors="replace")
    count = re.search(r"^Pages:\s+(\d+)$", info, re.M)
    if not count or int(count[1]) < 1:
        raise OracleError(f"pdfinfo returned no pages for {pdf}")
    sizes = re.findall(r"^Page\s+(\d+) size:\s+([\d.]+) x ([\d.]+) pts", info, re.M)
    rotations = dict(re.findall(r"^Page\s+(\d+) rot:\s+(\d+)$", info, re.M))
    numbers = [str(n) for n in range(1, int(count[1]) + 1)]
    if [n for n, _, _ in sizes] != numbers or sorted(rotations, key=int) != numbers:
        raise OracleError("incomplete page geometry from pdfinfo")
    return [{"size_pt": [float(x), float(y)], "rotation": int(rotations[n])}
            for n, x, y in sizes]


def _pixels(stream, pages):
    # pdftoppm without an output prefix emits concatenated binary P6 frames.
    for page in pages:
        if stream.readline(32) != b"P6\n":
            raise OracleError("pdftoppm did not return an RGB frame")
        size = re.fullmatch(rb"(\d+) (\d+)\n", stream.readline(64))
        if not size or stream.readline(32) != b"255\n":
            raise OracleError("invalid RGB frame header from pdftoppm")
        width, height = map(int, size.groups())
        if min(width, height) <= 0:
            raise OracleError("empty RGB frame from pdftoppm")
        page["size_px"] = [width, height]
        digest = hashlib.sha256()
        remaining = width * height * 3
        while remaining:
            data = stream.read(min(remaining, 256 * 1024))
            if not data:
                raise OracleError("truncated RGB frame from pdftoppm")
            digest.update(data)
            remaining -= len(data)
        page["pixel_sha256"] = digest.hexdigest()
    if stream.read(1):
        raise OracleError("extra RGB frames from pdftoppm")


def _render(pdf, pages):
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(["pdftoppm", "-r", str(DPI), str(pdf)],
                              stdout=subprocess.PIPE, stderr=errors) as proc:
            try:
                with proc.stdout as stream:
                    _pixels(stream, pages)
            except BaseException:
                proc.kill()
                raise
            if proc.wait():
                errors.seek(0)
                raise OracleError(f"pdftoppm failed: {errors.read().decode(errors='replace')}")


def fingerprint(pdf: Path, case: dict) -> dict:
    """Fingerprint final-pass output; raise OracleError on assertion failures.

    expect_text matches substrings after folding whitespace (hashes retain
    whitespace). expect_files checks literal UTF-8 substrings. Fingerprint
    common job sidecars and explicitly asserted files except volatile logs.
    """
    pdf = Path(pdf).resolve(strict=True)
    pages = _geometry(pdf)
    if "expect_pages" in case and len(pages) != case["expect_pages"]:
        raise OracleError(f"expected {case['expect_pages']} pages, got {len(pages)}")

    text = _run("pdftotext", "-enc", "UTF-8", "-eol", "unix", "-layout", str(pdf), "-")
    parts = text.split(b"\f")
    if parts.pop() or len(parts) != len(pages):
        raise OracleError("page breaks from pdftotext disagree with pdfinfo")
    for page, part in zip(pages, parts):
        page["text_sha256"] = hashlib.sha256(part).hexdigest()
    visible = " ".join(text.decode("utf-8").split())
    for marker in case.get("expect_text", []):
        if " ".join(marker.split()) not in visible:
            raise OracleError(f"expected text not found in {pdf.name}: {marker!r}")

    sidecars = {pdf.with_suffix(s) for s in SIDECARS if pdf.with_suffix(s).is_file()}
    for name, markers in case.get("expect_files", {}).items():
        path = (pdf.parent / name).resolve()
        if not path.is_relative_to(pdf.parent) or not path.is_file():
            raise OracleError(f"expected local output not found: {name}")
        data = path.read_text(encoding="utf-8", errors="replace")
        for marker in markers:
            if marker not in data:
                raise OracleError(f"expected {name} to contain {marker!r}")
        if path.suffix != ".log":
            sidecars.add(path)
    side_digests = {str(path.relative_to(pdf.parent)):
                    hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                    for path in sorted(sidecars)}
    _render(pdf, pages)
    return {"schema": 1, "raster_dpi": DPI, "pages": len(pages),
            "page_fingerprints": pages, "sidecars": side_digests}
