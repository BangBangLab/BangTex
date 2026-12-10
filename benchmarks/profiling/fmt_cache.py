"""Prepare a private uncompressed copy of a trusted gzip XeTeX format."""

import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path
import tempfile
import zlib


CHUNK = 1024 * 1024


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def materialize(source, cache_dir):
    # Snapshot once: the lookup key and decoded data cannot refer to different
    # versions if the caller regenerates the source concurrently.
    data = Path(source).read_bytes()
    if not data.startswith(b"\x1f\x8b"):
        raise ValueError("expected a gzip-compressed format")
    cache_dir = Path(cache_dir).resolve()
    cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    entry = cache_dir / hashlib.sha256(data).hexdigest()
    entry.mkdir(mode=0o700, exist_ok=True)
    for candidate in entry.glob("*.fmt"):
        if not candidate.is_symlink() and candidate.is_file() and digest(candidate) == candidate.stem:
            return candidate

    with tempfile.NamedTemporaryFile(dir=entry, delete=False) as output:
        tmp = Path(output.name)
    try:
        h = hashlib.sha256()
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as src, tmp.open("wb") as dst:
            for block in iter(lambda: src.read(CHUNK), b""):
                dst.write(block)
                h.update(block)
            if not dst.tell():
                raise ValueError("empty uncompressed format")
            dst.flush()
            os.fsync(dst.fileno())
        target = entry / (h.hexdigest() + ".fmt")
        tmp.chmod(0o400)
        os.replace(tmp, target)
        return target
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="gzip format built by the intended engine")
    parser.add_argument("--cache-dir", type=Path, required=True, help="private writable cache directory")
    args = parser.parse_args()
    try:
        print(materialize(args.source, args.cache_dir))
    except (OSError, EOFError, ValueError, zlib.error) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
