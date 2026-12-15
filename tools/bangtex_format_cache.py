"""Prepare a private uncompressed copy of a trusted gzip XeTeX format."""

import gzip
import hashlib
import io
import os
from pathlib import Path
import tempfile


CHUNK = 1024 * 1024


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def entry_name(source_key, plain_hash):
    # Bind the decoded checksum to this source. A valid file copied from a
    # different cache entry must not be accepted just because its name matches.
    return hashlib.sha256(bytes.fromhex(source_key + plain_hash)).hexdigest() + ".fmt"


def materialize(source, cache_dir):
    # Snapshot once: the lookup key and decoded data cannot refer to different
    # versions if the caller regenerates the source concurrently.
    data = Path(source).read_bytes()
    if not data.startswith(b"\x1f\x8b"):
        raise ValueError("expected a gzip-compressed format")
    cache_dir = Path(cache_dir).resolve()
    cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(data).hexdigest()
    entry = cache_dir / key
    entry.mkdir(mode=0o700, exist_ok=True)
    if entry.is_symlink():
        raise ValueError("format cache entry cannot be a symlink")
    for candidate in entry.glob("*.fmt"):
        if (not candidate.is_symlink() and candidate.is_file()
                and candidate.name == entry_name(key, digest(candidate))):
            return candidate

    dst = tempfile.NamedTemporaryFile(dir=entry, delete=False)
    tmp = Path(dst.name)
    try:
        h = hashlib.sha256()
        with dst, gzip.GzipFile(fileobj=io.BytesIO(data)) as src:
            for block in iter(lambda: src.read(CHUNK), b""):
                dst.write(block)
                h.update(block)
            if not dst.tell():
                raise ValueError("empty uncompressed format")
            dst.flush()
            os.fsync(dst.fileno())
        target = entry / entry_name(key, h.hexdigest())
        tmp.chmod(0o400)
        os.replace(tmp, target)
        return target
    finally:
        tmp.unlink(missing_ok=True)
