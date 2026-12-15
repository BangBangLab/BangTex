"""Compatibility CLI for the private BangTex format cache."""

import argparse
from pathlib import Path
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from bangtex_format_cache import materialize

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="gzip format built by the intended engine")
    parser.add_argument("--cache-dir", type=Path, required=True, help="private writable cache directory")
    args = parser.parse_args()
    try:
        print(materialize(args.source, args.cache_dir))
    except (OSError, EOFError, ValueError, zlib.error) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
