"""Opt-in snapshots of a trusted, declarative XeLaTeX preamble.

The project asserts that its class, packages and fonts are safe to dump.
The declaration checks below deliberately accept only a small TeX subset.
They cannot establish purity of arbitrary TeX packages.
"""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import NamedTuple

from bangtex_format_cache import digest


GUARD = r"\ifdefined\BangTexPreambleLoaded\expandafter\endinput\fi"
NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
OPTIONS = r"(?:\[[A-Za-z0-9 .,_=+-]+\])?"
DECLARATION = re.compile(
    rf"\\documentclass{OPTIONS}\{{(?:article|book|report)\}}"
    rf"|\\usepackage{OPTIONS}\{{[A-Za-z0-9,-]+\}}"
    rf"|\\(?:set(?:main|sans|mono|math|CJKmain)font|newfontfamily\\[A-Za-z]+)"
    rf"{OPTIONS}\{{[A-Za-z0-9_. -]+\}}{OPTIONS}"
    r"|\\newcount\\[A-Za-z]+"
    r"|\\newcommand\{\\[A-Za-z]+\}\{[\w .,-]*\}"
)
PACKAGES = {"amsmath", "amssymb", "booktabs", "fontspec", "geometry", "graphicx",
            "unicode-math", "xcolor", "xeCJK"}
AUXILIARY = {
    ".aux", ".toc", ".out", ".idx", ".bbl", ".blg", ".bcf", ".lof", ".lot",
    ".nav", ".snm", ".ind", ".vrb", ".xdv", ".pdf", ".log", ".fls",
    ".ilg", ".fdb_latexmk", ".toe", ".synctex", ".dvi",
    ".glo", ".gls", ".glg", ".acn", ".acr", ".alg",
}
AUXILIARY_COMPOUND = (".run.xml", ".synctex.gz", ".synctex(busy)")
DIAGNOSTIC_RE = re.compile(rb"Warning:|Missing character:|^! |^.*:\d+: |^BT:", re.M)


def is_auxiliary(path):
    lower = os.fspath(path).lower()
    return os.path.splitext(lower)[1] in AUXILIARY or lower.endswith(AUXILIARY_COMPOUND)


class Profile(NamedTuple):
    statements: tuple
    inputs: str
    misses: str
    restore: str = ""


# The reviewed class loads xcolor. Its initial \special is on the contribution
# list, which is discarded by \dump. Recreate it once, after the original
# startup tokens, restoring \everyjob itself before those tokens run.
RESTORE_COLOR = r"""\long\def\BangTexPreambleLoaded#1{\everyjob{\everyjob{#1}#1\csname set@color\endcsname}}
\expandafter\BangTexPreambleLoaded\expandafter{\the\everyjob}
"""
PROFILES = {
    "thu-master-fandol": Profile(
        (r"\PassOptionsToClass{fontset=fandol}{thuthesis}\AtBeginDocument{\xeCJKsetup{AutoFallBack=true}"
         r"\setCJKfallbackfamilyfont{\CJKrmdefault}{HaranoAjiMincho-Regular.otf}}",
         r"\documentclass[degree=master]{thuthesis}"),
        "1e1751ad84fcceeb19bba223a807da1b498aa6a3f3841d4c80fd16c3baad65fa",
        "8438466bb423e115660d903106e51fc1e0ca5736a2d94d81f06616d38ada669f",
        RESTORE_COLOR),
    "scrartcl": Profile(
        (r"\documentclass{scrartcl}",),
        "19f08a78145c242e8ef590bb60cb190ceed14272f05609bc9e3dfe0f06f4cd2f",
        "c19e0ed9cd1a06bdb928c77f8e931dcd9ed3160f0546d0feeea53b55d5b59920"),
}


def checksum(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def statements(path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            line = line.strip()
            if "^^" in line:
                raise ValueError("TeX character escapes are not supported")
            if line and not line.startswith("%"):
                yield line


def configuration(doc, config):
    spec = json.loads(config.read_bytes())
    if (not isinstance(spec, dict) or spec.get("static") is not True
            or spec.keys() - {"static", "preamble", "dependencies", "profile"}):
        raise ValueError("expected a reviewed static preamble configuration")
    name, extra = spec.get("preamble"), spec.get("dependencies", [])
    if (not isinstance(name, str) or not re.fullmatch(NAME + r"\.tex", name)
            or not isinstance(extra, list) or any(not isinstance(s, str) for s in extra)):
        raise ValueError("expected a local preamble.tex and a dependency list")
    if next(statements(doc), None) != r"\input{" + name + "}":
        raise ValueError("main file must start with the configured preamble input")
    root = doc.parent
    files = {}
    for item in [name, *extra]:
        path = (root / item).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file() or is_auxiliary(path):
            raise ValueError(f"not a static project dependency: {item}")
        files[item] = digest(path)
    lines = statements(root / name)
    if next(lines, None) != GUARD:
        raise ValueError("missing preamble guard")
    if "profile" in spec:
        label = spec["profile"]
        if not isinstance(label, str) or label not in PROFILES:
            raise ValueError("unreviewed preamble profile")
        if tuple(lines) != PROFILES[label].statements:
            raise ValueError("declarations differ from the reviewed profile")
        return name, files, label
    for line in lines:
        if not DECLARATION.fullmatch(line) or "BangTexPreambleLoaded" in line:
            raise ValueError("unsupported preamble declaration")
        if line.startswith(r"\usepackage") and not set(line.split("{")[1][:-1].split(",")) <= PACKAGES:
            raise ValueError("unreviewed package")
    return name, files, None


def start_check(worker, check, path):
    """Defer to the caller when a separate reader cannot be started."""
    try:
        if worker is not None and len(os.sched_getaffinity(0)) > 1:
            return worker.submit(check, path).result
    except (AttributeError, OSError, RuntimeError):
        pass
    return lambda: check(path)


def font_inventory(root):
    return subprocess.check_output(
        ["fc-list", "--format=%{file}:%{index}:%{family}:%{style}\n"],
        cwd=root, timeout=30, stderr=subprocess.PIPE)


def font_state(root, inventory=None):
    configs = subprocess.check_output(["fc-conflist"], cwd=root, timeout=30,
                                      stderr=subprocess.PIPE).decode().splitlines()
    paths = [line[2:].split(": ", 1)[0] for line in configs if line.startswith("+ ")]
    files = [(p, digest(root / p)) for p in paths]
    fonts = inventory() if inventory else font_inventory(root)
    if not fonts or not files:
        raise ValueError("cannot verify Fontconfig state")
    normalized = b"".join(sorted(line + b"\n" for line in fonts.splitlines()))
    return hashlib.sha256(normalized).hexdigest(), files


def search_roots(stderr, root):
    # Use the actual expanded paths of this engine. Database-only trees are
    # covered by the recorded ls-R and aliases. The base format is explicit.
    paths = re.findall(rb"^kdebug:  = (.+)$", stderr, re.M)
    if not paths or len(paths) != stderr.count(b"kdebug:Search path for "):
        raise ValueError("no Kpathsea search trace")
    dirs = set()
    for search in paths:
        for part in os.fsdecode(search).split(os.pathsep):
            if part.startswith("!!"):
                continue
            path, sep, suffix = part.partition("//")
            if not path or suffix.strip("/") or "$" in path:
                raise ValueError("unsupported search path")
            dirs.add((str(root / path), bool(sep)))
    return sorted(dirs)


def directory_state(dirs):
    # Catch new higher-priority inputs, including formerly missing files.
    # Body edits keep the same names. Do not key on generated outputs.
    names = []

    def visit(path, recursive, ancestors):
        real = Path(path).resolve(strict=True)
        if real in ancestors:
            raise ValueError("cycle in a recursive search path")
        with os.scandir(path) as entries:
            for item in entries:
                if item.is_dir():
                    if recursive:
                        visit(item.path, True, ancestors | {real})
                elif not is_auxiliary(item.name):
                    names.append((item.path, os.readlink(item.path) if item.is_symlink() else None))

    for name, recursive in dirs:
        path = Path(name)
        if path.is_dir():
            visit(path, recursive, set())
    return checksum(sorted(names))


def inputs(recorder, root, temp, name, job):
    files = {}
    root_norm = Path(os.path.normpath(root))
    temp_norm = Path(os.path.normpath(temp))
    root_real = root_norm.resolve()
    header_norm = root_norm / name
    header_real = header_norm.resolve()
    for line in recorder.read_text().splitlines():
        kind, _, filename = line.partition(" ")
        path = Path(os.path.normpath(root_norm / filename))
        if kind == "OUTPUT":
            if path not in (temp_norm / (job + ".fmt"), temp_norm / (job + ".log")):
                raise ValueError("preamble wrote a project file")
        elif kind == "INPUT" and path not in (temp_norm / "seed.tex", temp_norm / "base.fmt"):
            if is_auxiliary(path) or path.is_relative_to(temp_norm):
                raise ValueError(f"unexpected preamble input: {filename}")
            in_root = path.is_relative_to(root_norm)
            if not in_root and path.exists():
                resolved = path.resolve()
                in_root = resolved.is_relative_to(root_real) and resolved != header_real
            if (in_root and path != header_norm
                    and path.suffix.lower() in (".cls", ".sty", ".tex", ".cfg", ".def")):
                raise ValueError("unreviewed local TeX input")
            if str(path) not in files:
                files[str(path)] = digest(path)
        elif kind not in ("INPUT", "PWD"):
            raise ValueError("incomplete recorder trace")
    if str(header_norm) not in files or not any(Path(f).name.lower() == "ls-r" for f in files):
        raise ValueError("engine did not record preamble and search dependencies")
    return files


def profile_inputs(files, header):
    # The project header is checked verbatim against the profile. Databases
    # and site configuration are checked by path and content on every hit.
    return checksum(sorted((Path(f).name, value) for f, value in files.items()
                           if f != str(header) and Path(f).name not in ("ls-R", "aliases", "texmf.cnf")))


def profile_misses(stderr):
    # Kpathsea debug bit 32 shows all names tried for a failed search.
    return sorted(set(os.fsdecode(s) for s in re.findall(
        rb"^kdebug:search\(\[(.+)\]\) =>$", stderr, re.M)))


def check_profile(profile, files, header, stderr):
    misses = profile_misses(stderr)
    if (profile_inputs(files, header) != profile.inputs or checksum(misses) != profile.misses):
        raise ValueError("unreviewed preamble dependency or file search")
    # Relative searches are covered by directory_state and ls-R. The pinned
    # failed absolute queries in these profiles have no spaces in their names.
    missing = sorted({name for row in misses for name in row.split() if name.startswith("/")})
    if any(os.path.lexists(name) for name in missing):
        raise ValueError("an absolute preamble query is no longer missing")
    return missing


def cached(entry, key, worker=None):
    try:
        data = json.loads((entry / "current.json").read_bytes())
        record = data["record"]
        if data["checksum"] != checksum([key, record]):
            return None
        fmt = entry / (record["format"] + ".fmt")
        if (fmt.is_symlink() or not fmt.is_file()
                or any(os.path.lexists(f) for f in record.get("missing", []))):
            return None
        snapshot = start_check(worker, digest, fmt)
        if (directory_state(record["roots"]) == record["names"]
                and all(digest(Path(f)) == value for f, value in record["inputs"].items())
                and snapshot() == record["format"]):
            return fmt
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def publish(entry, key, record, fmt):
    # Immutable format first, then one atomic pointer. Older jobs may still
    # be using a previous generation of the same project.
    target = entry / (record["format"] + ".fmt")
    with tempfile.TemporaryDirectory(dir=entry) as stage:
        blob = Path(stage) / "snapshot"
        shutil.copyfile(fmt, blob)
        blob.chmod(0o400)
        os.replace(blob, target)
        index = Path(stage) / "index"
        index.write_text(json.dumps(dict(record=record, checksum=checksum([key, record]))))
        os.replace(index, entry / "current.json")
    return target


def verify_load(engine, fmt, doc, temp):
    # A dump can succeed even when restoring a native font fails. Exercise
    # the real loader without reading the body or opening the project's aux.
    probe = temp / "verify.tex"
    probe.write_text(r"""\ifdefined\BangTexPreambleLoaded\message{BT-RESTORED}\fi
\csname @@end\endcsname
""")
    step = subprocess.run(
        [str(engine), "-progname=xelatex", "-no-shell-escape", "-no-pdf",
         "-halt-on-error", "-interaction=nonstopmode", f"-jobname={doc.stem}",
         f"-output-directory={temp}", f"-fmt={fmt}", str(probe)],
        cwd=doc.parent, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    if step.returncode or b"BT-RESTORED" not in step.stdout:
        raise ValueError("cannot restore the precompiled format")


def materialize(engine, base, doc, config, cache):
    """Return a verified private format and whether an existing entry matched."""
    doc = doc.absolute()
    root = doc.parent
    name, declared, label = configuration(doc, config)
    profile = PROFILES.get(label)
    cache = cache.resolve()
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep the engine's argv[0], job name and cwd in the key. Hash the
    # environment without writing its values into the private cache.
    env = {k: v for k, v in os.environ.items() if k not in ("_", "SHLVL", "OLDPWD", "PWD")}
    # Check the same bytes on every invocation. Overlap fc-list with config
    # and base hashes, then the snapshot hash with search and input checks.
    # Join the reader even on a miss, before any dump or document pass.
    with ThreadPoolExecutor(max_workers=1) as worker:
        inventory = start_check(worker, font_inventory, root)
        base_hash = digest(base)
        identity = [2, str(engine), digest(Path(engine)), str(base), base_hash,
                    str(doc), name, declared, env, font_state(root, inventory)]
        if profile:
            identity.extend([label, profile])
        key = checksum(identity)
        entry = cache / key
        entry.mkdir(mode=0o700, exist_ok=True)
        if entry.is_symlink():
            raise ValueError("symlinked preamble cache entry")
        hit = cached(entry, key, worker)
    if hit:
        return hit, True

    with tempfile.TemporaryDirectory(prefix="bangtex-preamble-") as directory:
        temp = Path(directory).resolve()
        seed = temp / "seed.tex"
        seed.write_text("\\input{" + name + "}\n" + (profile.restore if profile else "")
                        + "\\let\\BangTexPreambleLoaded\\relax\n\\dump\n")
        source = temp / "base.fmt"
        shutil.copyfile(base, source)
        if digest(source) != base_hash:
            raise ValueError("base format changed during preparation")
        result = subprocess.run(
            [str(engine), "-ini", "-progname=xelatex", "-no-shell-escape", "-no-pdf",
             "-halt-on-error", "-interaction=nonstopmode", "-file-line-error",
             "-recorder", "-kpathsea-debug=40" if profile else "-kpathsea-debug=8", f"-jobname={doc.stem}",
             f"-output-directory={temp}", "&" + str(source.with_suffix("")), str(seed)],
            env=dict(os.environ, BANGTEX_PLAIN_FMT="1", BANGTEX_PREAMBLE_RECORD="1"),
            cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        if result.returncode:
            raise ValueError("preamble dump failed")
        log = (temp / (doc.stem + ".log")).read_bytes()
        if DIAGNOSTIC_RE.search(log):
            raise ValueError("preamble produced diagnostics")
        files = inputs(temp / (doc.stem + ".fls"), root, temp, name, doc.stem)
        missing = check_profile(profile, files, root / name, result.stderr) if profile else []
        dirs = search_roots(result.stderr, root)
        fmt = temp / (doc.stem + ".fmt")
        before = directory_state(dirs)
        verify_load(engine, fmt, doc, temp)
        if (not fmt.stat().st_size or configuration(doc, config) != (name, declared, label)
                or any(os.path.lexists(f) for f in missing)
                or before != directory_state(dirs)
                or any(digest(Path(f)) != value for f, value in files.items())):
            raise ValueError("preamble changed during preparation")
        record = dict(format=digest(fmt), inputs=files, roots=dirs, names=before, missing=missing)
        return publish(entry, key, record, fmt), False
