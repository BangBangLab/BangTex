"""Materialize pristine, hash-locked TeX Live documentation in a workdir."""

import gzip
import hashlib
import os
from pathlib import Path
import subprocess


def _doc_root():
    configured = os.environ.get("XETEX_BENCH_TEXDOC")
    if configured:
        return Path(configured)
    debian = Path("/usr/share/doc/texlive-doc")
    if debian.is_dir():
        return debian
    dist = subprocess.check_output(
        ["kpsewhich", "-var-value=TEXMFDIST"], text=True
    ).strip()
    return Path(dist) / "doc"


def prepare(case, dest):
    root = _doc_root() / case["source_dir"]
    for name, expected in case["files"].items():
        source = root / name
        if source.is_file():
            data = source.read_bytes()
        elif source.with_name(source.name + ".gz").is_file():
            with gzip.open(source.with_name(source.name + ".gz"), "rb") as stream:
                data = stream.read()
        else:
            raise FileNotFoundError(
                f"{source} (or .gz) missing; install the matching TeX Live "
                "documentation or set XETEX_BENCH_TEXDOC"
            )
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise ValueError(f"source mismatch: {source}: expected {expected}, got {actual}")
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    # Adapt only the private job copy after checking pristine upstream bytes.
    main = dest / case["main"]
    if case.get("latin1"):
        text = main.read_bytes().decode("latin1")
        main.write_text(text.replace(r"\usepackage[latin1]{inputenc}", ""), encoding="utf-8")
    if case.get("preamble"):
        main.write_bytes(case["preamble"].encode() + b"\n" + main.read_bytes())
