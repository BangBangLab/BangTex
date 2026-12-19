"""Opt-in snapshots of a trusted, declarative or engine-audited XeLaTeX preamble.

The project asserts that its preamble is static. Strict declarative and
reviewed-profile modes accept fixed TeX subsets; audited mode ("audit": true)
uses BangTex's opt-in runtime auditor (BANGTEX_PREAMBLE_AUDIT) to prove the
preamble executes without unsafe side effects while preserving contribution-list
specials, re-seeding PGF's default random seed, and replaying benign warnings.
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
AUDIT_MODE = "@audit"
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
FATAL_DIAGNOSTIC_RE = re.compile(rb"Missing character:|^! |^.*:\d+: |^BT:", re.M)
WARNING_LINE_RE = re.compile(rb"Warning:", re.M)


def is_auxiliary(path):
    lower = os.fspath(path).lower()
    return os.path.splitext(lower)[1] in AUXILIARY or lower.endswith(AUXILIARY_COMPOUND)


class Profile(NamedTuple):
    statements: tuple
    inputs: str
    misses: str
    restore: str = ""


# The reviewed class loads xcolor. Its initial \special is on the contribution
# list, which is discarded by \dump when the audit hook is inactive. Recreate it
# once, after the original startup tokens, restoring \everyjob itself first.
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

# Audited seed wrapper:
# - Line 1 is a comment so LaTeX2e's startup \everyjob finishes on line 1.
# - Captures benign LaTeX2e (\GenericWarning) and expl3 (\__msg_info_aux:NNnnnnnn)
#   warnings during preamble load, restores originals before \dump, and replays
#   them via one-shot \everyjob after startup (writing to both terminal and .log).
# - Detects PGF's default time*year random seed (\pgfmath@rnd@z) and installs an
#   exact runtime re-seed hook unless the preamble explicitly called \pgfmathsetseed.
# - Cleans up all temporary \BT@... macros before \dump.
AUDIT_SEED_PREFIX = r"""% bangtex-audit-seed
\makeatletter
\newcount\BT@warn@count \BT@warn@count\z@
\def\BT@warnings{}
\def\BT@pgf@reseed{}
\expandafter\let\expandafter\BT@orig@GW\csname GenericWarning \endcsname
\expandafter\def\csname GenericWarning \endcsname#1#2{%
  \BT@orig@GW{#1}{#2}%
  \global\advance\BT@warn@count\@ne
  \begingroup
    \def\MessageBreak{^^J#1}%
    \set@display@protect
    \edef\BT@tmp{^^J#2\on@line.^^J}%
    \toks0=\expandafter{\BT@warnings}%
    \toks2=\expandafter{\BT@tmp}%
    \xdef\BT@warnings{\the\toks0 \noexpand\immediate\noexpand\write\noexpand\@unused{\noexpand\unexpanded{\the\toks2}}}%
  \endgroup
}
\ifcsname __msg_info_aux:NNnnnnnn\endcsname
  \expandafter\let\expandafter\BT@orig@lthreeinfo\csname __msg_info_aux:NNnnnnnn\endcsname
  \expandafter\let\expandafter\BT@lthreewtext\csname msg_warning_text:n\endcsname
  \long\def\BT@lthreecap#1{%
    \csname iow_term:n\endcsname{#1}%
    \begingroup
      \toks0=\expandafter{\BT@warnings}%
      \toks2={#1}%
      \xdef\BT@warnings{\the\toks0 \noexpand\immediate\noexpand\write16{\noexpand\unexpanded{\the\toks2}}}%
    \endgroup
  }%
  \expandafter\def\csname __msg_info_aux:NNnnnnnn\endcsname#1#2#3#4#5#6#7#8{%
    \ifx#2\BT@lthreewtext
      \global\advance\BT@warn@count\@ne
      \BT@orig@lthreeinfo\BT@lthreecap{#2}{#3}{#4}{#5}{#6}{#7}{#8}%
    \else
      \BT@orig@lthreeinfo{#1}{#2}{#3}{#4}{#5}{#6}{#7}{#8}%
    \fi
  }%
\fi
\makeatother
"""

AUDIT_SEED_SUFFIX = r"""
\makeatletter
\expandafter\let\csname GenericWarning \endcsname\BT@orig@GW
\ifdefined\BT@orig@lthreeinfo
  \expandafter\let\csname __msg_info_aux:NNnnnnnn\endcsname\BT@orig@lthreeinfo
\fi
\ifdefined\pgfmath@rnd@z
  \begingroup
    \count@=\time
    \multiply\count@ by\year
    \ifnum\count@=0 \count@=1 \fi
    \edef\BT@pgf@expected{\the\count@}%
    \ifx\pgfmath@rnd@z\BT@pgf@expected
      \gdef\BT@pgf@reseed{\begingroup\c@pgfmath@counta=\time\multiply\c@pgfmath@counta by\year\ifnum\c@pgfmath@counta=0 \c@pgfmath@counta=1 \fi\xdef\pgfmath@rnd@z{\the\c@pgfmath@counta}\endgroup}%
      \immediate\write\m@ne{BT-AUDIT-PGF-RESEED=1}%
    \else
      \immediate\write\m@ne{BT-AUDIT-PGF-EXPLICIT=1}%
    \fi
  \endgroup
\fi
\immediate\write\m@ne{BT-AUDIT-WARNINGS=\the\BT@warn@count}%
\ifx\BT@pgf@reseed\@empty\ifx\BT@warnings\@empty\else
  \begingroup
    \toks0=\expandafter{\the\everyjob}%
    \toks4=\expandafter{\BT@warnings}%
    \edef\BT@run@ej{\noexpand\global\noexpand\everyjob{\noexpand\everyjob{\the\toks0 }\the\toks0 \the\toks4 }}%
    \BT@run@ej
  \endgroup
\fi\else
  \begingroup
    \toks0=\expandafter{\the\everyjob}%
    \toks2=\expandafter{\BT@pgf@reseed}%
    \toks4=\expandafter{\BT@warnings}%
    \edef\BT@run@ej{\noexpand\global\noexpand\everyjob{\noexpand\everyjob{\the\toks0 }\the\toks0 \the\toks2 \the\toks4 }}%
    \BT@run@ej
  \endgroup
\fi
\let\BT@orig@GW\undefined
\let\BT@orig@lthreeinfo\undefined
\let\BT@lthreewtext\undefined
\let\BT@lthreecap\undefined
\let\BT@warnings\undefined
\let\BT@pgf@reseed\undefined
\let\BT@tmp\undefined
\let\BT@warn@count\undefined
\makeatother
\let\BangTexPreambleLoaded\relax
\dump
"""


def checksum(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def cache_environment(env):
    """Use the same request identity for in-memory and on-disk snapshots."""
    ignored = {"_", "SHLVL", "OLDPWD", "PWD", "BANGTEX_PREAMBLE_CHECK"}
    return {k: v for k, v in env.items() if k not in ignored}


def statements(path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            line = line.strip()
            if "^^" in line:
                raise ValueError("TeX character escapes are not supported")
            if line and not line.startswith("%"):
                yield line


def first_statement(path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            line = line.strip()
            if line and not line.startswith("%"):
                return line
    return None


def configuration(doc, config):
    spec = json.loads(config.read_bytes())
    if (not isinstance(spec, dict) or spec.get("static") is not True
            or spec.keys() - {"static", "preamble", "dependencies", "profile", "audit"}):
        raise ValueError("expected a reviewed static preamble configuration")
    if "profile" in spec and "audit" in spec:
        raise ValueError("profile and audit modes are mutually exclusive")
    if "audit" in spec and not isinstance(spec["audit"], bool):
        raise ValueError("audit flag must be a boolean")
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
    if spec.get("audit") is True:
        if first_statement(root / name) != GUARD:
            raise ValueError("missing preamble guard")
        return name, files, AUDIT_MODE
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


def find_validator(engine, *, env=None):
    """Locate the native bangtex-preamble-check helper unless disabled via env."""
    override = (os.environ if env is None else env).get("BANGTEX_PREAMBLE_CHECK")
    if override is not None:
        if override in ("", "0", "false", "FALSE"):
            return None
        p = Path(override)
        return p if p.is_file() and os.access(p, os.X_OK) else None
    candidates = []
    if engine:
        try:
            candidates.append(Path(engine).resolve().parent / "bangtex-preamble-check")
        except OSError:
            pass
    candidates.append(Path(__file__).resolve().parent.parent / "build" / "bangtex-preamble-check")
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def native_font_state(validator, root, *, env=None):
    raw = subprocess.check_output(
        [str(validator), "font-state"], cwd=root, env=env, timeout=30, stderr=subprocess.PIPE)
    data = json.loads(raw)
    fonts = data["fonts"]
    files = [(p, h) for p, h in data["configs"]]
    if not fonts or not files:
        raise ValueError("cannot verify Fontconfig state")
    return fonts, files


def native_hash_files(validator, paths, *, env=None):
    if not paths:
        return {}
    payload = b"".join(os.fsencode(os.fspath(p)) + b"\0" for p in paths)
    out = subprocess.check_output(
        [str(validator), "hash-files"], input=payload, env=env, timeout=30, stderr=subprocess.PIPE)
    digests = out.split(b"\0")
    if len(digests) != len(paths) + 1 or digests[-1] != b"":
        raise ValueError("unexpected hash-files output")
    return {os.fspath(p): d.decode("ascii") for p, d in zip(paths, digests[:-1])}


def native_verify_cache(validator, root, fmt, engine, base, record, *, env=None):
    parts = [
        b"R", os.fsencode(os.fspath(fmt)), record["format"].encode("ascii"),
        b"F", os.fsencode(os.fspath(engine)), record["engine_hash"].encode("ascii"),
        b"F", os.fsencode(os.fspath(base)), record["base_hash"].encode("ascii"),
    ]
    for fpath, expected in record["inputs"].items():
        parts.extend((b"F", os.fsencode(fpath), expected.encode("ascii")))
    for mpath in record.get("missing", []):
        parts.extend((b"M", os.fsencode(mpath)))
    for dpath, recursive in record["roots"]:
        parts.extend((b"D", b"1" if recursive else b"0", os.fsencode(dpath)))
    parts.extend((b"N", record["names"].encode("ascii")))
    parts.extend((b"C", record["fonts"].encode("ascii")))
    for cpath, chash in record["font_configs"]:
        parts.extend((b"G", os.fsencode(cpath), chash.encode("ascii")))
    parts.append(b"E")
    manifest = b"\0".join(parts) + b"\0"
    proc = subprocess.run(
        [str(validator), "verify-cache"],
        input=manifest, cwd=root, env=env, timeout=30, capture_output=True)
    return proc.returncode == 0 and proc.stdout == b"OK\n"


def start_check(worker, check, path, **kwargs):
    """Defer to the caller when a separate reader cannot be started."""
    try:
        if worker is not None and len(os.sched_getaffinity(0)) > 1:
            return worker.submit(check, path, **kwargs).result
    except (AttributeError, OSError, RuntimeError):
        pass
    return lambda: check(path, **kwargs)


def font_inventory(root, *, env=None):
    return subprocess.check_output(
        ["fc-list", "--format=%{file}:%{index}:%{family}:%{style}\n"],
        cwd=root, env=env, timeout=30, stderr=subprocess.PIPE)


def font_state(root, inventory=None, *, env=None):
    configs = subprocess.check_output(["fc-conflist"], cwd=root, env=env, timeout=30,
                                      stderr=subprocess.PIPE).decode().splitlines()
    paths = [line[2:].split(": ", 1)[0] for line in configs if line.startswith("+ ")]
    files = [(p, digest(root / p)) for p in paths]
    fonts = inventory() if inventory else font_inventory(root, env=env)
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


def is_disallowed_preamble_input(path, root_norm, job, *, allow_static_pdf=False):
    if not is_auxiliary(path):
        return False
    if allow_static_pdf and Path(path).suffix.lower() == ".pdf":
        resolved = Path(os.path.normpath(root_norm / path))
        return resolved == root_norm / (job + ".pdf")
    return True


def inputs(recorder, root, temp, name, job, *, allow_local_tex=False, validator=None, env=None):
    paths = []
    seen = set()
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
            if (is_disallowed_preamble_input(path, root_norm, job, allow_static_pdf=allow_local_tex)
                    or path.is_relative_to(temp_norm)):
                raise ValueError(f"unexpected preamble input: {filename}")
            if not allow_local_tex:
                in_root = path.is_relative_to(root_norm)
                if not in_root and path.exists():
                    resolved = path.resolve()
                    in_root = resolved.is_relative_to(root_real) and resolved != header_real
                if (in_root and path != header_norm
                        and path.suffix.lower() in (".cls", ".sty", ".tex", ".cfg", ".def")):
                    raise ValueError("unreviewed local TeX input")
            key = str(path)
            if key not in seen:
                seen.add(key)
                paths.append(key)
        elif kind not in ("INPUT", "PWD"):
            raise ValueError("incomplete recorder trace")
    if str(header_norm) not in seen or not any(Path(f).name.lower() == "ls-r" for f in paths):
        raise ValueError("engine did not record preamble and search dependencies")
    if validator is not None:
        return native_hash_files(validator, paths, env=env)
    return {p: digest(Path(p)) for p in paths}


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


def validate_audit(audit_path, seed_path, log_bytes, root, temp, job, files, stderr):
    """Validate runtime side-effect audit log for an audited static preamble."""
    if FATAL_DIAGNOSTIC_RE.search(log_bytes):
        raise ValueError("preamble produced errors or missing characters")
    if not audit_path.is_file():
        raise ValueError("engine did not produce preamble audit log")

    pgf_clock_safe = (b"BT-AUDIT-PGF-RESEED=1" in log_bytes
                      or b"BT-AUDIT-PGF-EXPLICIT=1" in log_bytes)
    warn_match = re.search(rb"BT-AUDIT-WARNINGS=(\d+)", log_bytes)
    captured_warnings = int(warn_match.group(1)) if warn_match else 0
    warning_occurrences = len(WARNING_LINE_RE.findall(log_bytes))
    if warning_occurrences > 0 and captured_warnings == 0:
        raise ValueError("preamble emitted uncaptured warnings")

    seed_str = str(seed_path)
    seed_real = str(seed_path.resolve())
    root_norm = Path(os.path.normpath(root))
    temp_norm = Path(os.path.normpath(temp))
    extra_missing = set()

    for raw in audit_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        ev = json.loads(raw)
        kind = ev.get("event")
        src = ev.get("file", "")
        line_no = ev.get("line", 0)

        # LaTeX2e's own startup \everyjob (\__kernel_sys_everyjob:) runs before
        # line 1 of seed.tex and re-runs identically on every format reload.
        if (kind in ("clock", "creationdate")
                and line_no <= 1
                and src in (seed_str, seed_real)):
            continue

        # AUDIT_SEED_SUFFIX checks \time and \year after \input{preamble} to
        # verify whether \pgfmath@rnd@z still holds PGF's default seed.
        if (kind == "clock"
                and src in (seed_str, seed_real)
                and line_no > AUDIT_SEED_PREFIX.count("\n") + 1):
            continue

        if kind == "contrib_special":
            continue
        if kind == "contrib_deferred_write":
            if 0 <= int(ev.get("a", -1)) <= 17:
                continue
            raise ValueError("preamble emitted deferred shell write")
        if kind == "clock":
            norm_src = src.replace("\\", "/")
            if norm_src.endswith("/pgfmathfunctions.random.code.tex") and pgf_clock_safe:
                continue
            raise ValueError(f"preamble read system clock in {src or 'input'}")
        if kind == "openin":
            opened = int(ev.get("b", 0))
            target = ev.get("path", "")
            if is_disallowed_preamble_input(target, root_norm, job, allow_static_pdf=bool(opened)):
                raise ValueError(f"preamble probed auxiliary file: {target}")
            if opened:
                resolved = Path(os.path.normpath(root_norm / target))
                if (resolved.is_relative_to(temp_norm)
                        or is_disallowed_preamble_input(resolved, root_norm, job, allow_static_pdf=True)):
                    raise ValueError(f"preamble opened disallowed input: {target}")
                if str(resolved) not in files:
                    if not resolved.is_file():
                        raise ValueError(f"cannot verify opened preamble input: {target}")
                    files[str(resolved)] = digest(resolved)
            else:
                if target.startswith("/"):
                    extra_missing.add(target)
            continue

        raise ValueError(f"unsafe preamble side effect: {kind}")

    # Track any absolute failed Kpathsea searches as missing-path assertions.
    misses = profile_misses(stderr)
    missing = sorted(
        extra_missing
        | {name for row in misses for name in row.split() if name.startswith("/")}
    )
    if any(os.path.lexists(name) for name in missing):
        raise ValueError("an absolute preamble query is no longer missing")
    return missing


def _validated_snapshot(entry, key, worker=None, *, engine=None, base=None, root=None,
                        validator=None, env=None):
    """Return the format and the exact record validated for this generation."""
    try:
        data = json.loads((entry / "current.json").read_bytes())
        record = data["record"]
        if data["checksum"] != checksum([key, record]):
            return None
        fmt = entry / (record["format"] + ".fmt")
        if fmt.is_symlink() or not fmt.is_file():
            return None
        is_v3 = {"engine_hash", "base_hash", "fonts", "font_configs"} <= record.keys()
        check_sources = is_v3 and engine is not None and base is not None
        if check_sources and validator is not None:
            if native_verify_cache(validator, root or entry, fmt, engine, base, record, env=env):
                return fmt, record
            return None

        # The Python verifier shares the input checks with legacy v2 entries.
        if any(os.path.lexists(f) for f in record.get("missing", [])):
            return None
        if check_sources:
            check_root = root or Path(base).parent
            inventory = start_check(worker, font_inventory, check_root, env=env)
            if (digest(Path(engine)) != record["engine_hash"]
                    or digest(Path(base)) != record["base_hash"]):
                inventory()
                return None
            fonts, cfgs = font_state(check_root, inventory, env=env)
            if fonts != record["fonts"] or [list(c) for c in cfgs] != record["font_configs"]:
                return None
        snapshot = start_check(worker, digest, fmt)
        if (directory_state(record["roots"]) == record["names"]
                and all(digest(Path(f)) == value for f, value in record["inputs"].items())
                and snapshot() == record["format"]):
            return fmt, record
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        pass
    return None


def cached(entry, key, worker=None, **checks):
    """Look up a verified format without exposing its private cache record."""
    result = _validated_snapshot(entry, key, worker, **checks)
    return result[0] if result else None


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


def verify_load(engine, fmt, doc, temp, *, env=None):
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
        cwd=doc.parent, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    if step.returncode or b"BT-RESTORED" not in step.stdout:
        raise ValueError("cannot restore the precompiled format")


class PreambleSnapshot(NamedTuple):
    """A verified format and the dependencies needed by a file watcher."""

    fmt: Path
    header: str
    files: tuple[Path, ...]
    roots: tuple[tuple[str, bool], ...]
    missing: tuple[str, ...]

    def matches(self, doc):
        """Check unwatched conditions without reading the document body."""
        try:
            return (next(statements(doc), None) == r"\input{" + self.header + "}"
                    and self.fmt.is_file()
                    and not any(os.path.lexists(path) for path in self.missing))
        except (OSError, ValueError):
            return False


def _source_state(engine, base, root, validator, env):
    """Overlap font discovery with reading the engine and base format."""
    with ThreadPoolExecutor(max_workers=1) as worker:
        if validator is not None:
            pending = start_check(worker, native_font_state, validator, root=root, env=env)
            hashes = native_hash_files(validator, [str(engine), str(base)], env=env)
            fonts, configs = pending()
            return hashes[str(engine)], hashes[str(base)], fonts, configs
        inventory = start_check(worker, font_inventory, root, env=env)
        base_hash = digest(base)
        engine_hash = digest(Path(engine))
        fonts, configs = font_state(root, inventory, env=env)
        return engine_hash, base_hash, fonts, configs


def _record_preamble(engine, doc, source, name, *, profile, is_audit, validator, env):
    """Dump the staged base format and collect the dependencies observed by TeX."""
    root = doc.parent
    temp = source.parent
    seed = temp / "seed.tex"
    audit_path = temp / "audit.jsonl"
    if is_audit:
        seed.write_text(
            AUDIT_SEED_PREFIX
            + "\\input{" + name + "}\n"
            + AUDIT_SEED_SUFFIX
        )
    else:
        seed.write_text(
            "\\input{" + name + "}\n"
            + (profile.restore if profile else "")
            + "\\let\\BangTexPreambleLoaded\\relax\n\\dump\n"
        )
    run_env = dict(env, BANGTEX_PLAIN_FMT="1", BANGTEX_PREAMBLE_RECORD="1")
    if is_audit:
        run_env["BANGTEX_PREAMBLE_AUDIT"] = str(audit_path)
    else:
        run_env.pop("BANGTEX_PREAMBLE_AUDIT", None)
    kdebug = "-kpathsea-debug=40" if (profile or is_audit) else "-kpathsea-debug=8"
    result = subprocess.run(
        [str(engine), "-ini", "-progname=xelatex", "-no-shell-escape", "-no-pdf",
         "-halt-on-error", "-interaction=nonstopmode", "-file-line-error",
         "-recorder", kdebug, f"-jobname={doc.stem}",
         f"-output-directory={temp}", "&" + str(source.with_suffix("")), str(seed)],
        env=run_env,
        cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    if result.returncode:
        raise ValueError("preamble dump failed")
    log = (temp / (doc.stem + ".log")).read_bytes()
    if not is_audit and DIAGNOSTIC_RE.search(log):
        raise ValueError("preamble produced diagnostics")
    files = inputs(
        temp / (doc.stem + ".fls"), root, temp, name, doc.stem,
        allow_local_tex=is_audit, validator=validator, env=env,
    )
    if is_audit:
        missing = validate_audit(audit_path, seed, log, root, temp, doc.stem, files, result.stderr)
    elif profile:
        missing = check_profile(profile, files, root / name, result.stderr)
    else:
        missing = []
    return files, missing, search_roots(result.stderr, root)


def prepare(engine, base, doc, config, cache, *, env=None):
    """Return (PreambleSnapshot, hit) without modifying the process environment."""
    env = dict(os.environ if env is None else env)
    doc = doc.absolute()
    root = doc.parent
    name, declared, mode = configuration(doc, config)
    is_audit = (mode == AUDIT_MODE)
    profile = PROFILES.get(mode) if not is_audit else None
    cache = cache.resolve()
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    validator = find_validator(engine, env=env)

    # Split-lookup v3 cache slot: locate the candidate entry before launching
    # Fontconfig or multi-megabyte SHA-256 so bangtex-preamble-check can
    # overlap libfontconfig with parallel SHA-NI hashing in a single process.
    slot_identity = [3, str(engine), str(base), str(doc), name, declared, cache_environment(env)]
    if is_audit:
        slot_identity.append(["audit", 1])
    elif profile:
        slot_identity.extend([mode, profile])
    slot_key = checksum(slot_identity)
    entry = cache / slot_key
    entry.mkdir(mode=0o700, exist_ok=True)
    if entry.is_symlink():
        raise ValueError("symlinked preamble cache entry")

    def snapshot(fmt, record):
        files = (engine, base, config, fmt, *(root / dep for dep in declared),
                 *record["inputs"], *(root / p for p, _ in record.get("font_configs", ())))
        return PreambleSnapshot(fmt, name, tuple(dict.fromkeys(map(Path, files))),
                                tuple(map(tuple, record["roots"])),
                                tuple(record.get("missing", ())))

    checks = dict(engine=engine, base=base, root=root, validator=validator, env=env)
    if validator is not None:
        hit = _validated_snapshot(entry, slot_key, **checks)
    else:
        with ThreadPoolExecutor(max_workers=1) as worker:
            hit = _validated_snapshot(entry, slot_key, worker, **checks)
    if hit:
        return snapshot(*hit), True

    engine_hash, base_hash, fonts_hash, font_configs = _source_state(
        engine, base, root, validator, env)
    with tempfile.TemporaryDirectory(prefix="bangtex-preamble-") as directory:
        temp = Path(directory).resolve()
        source = temp / "base.fmt"
        shutil.copyfile(base, source)
        if digest(source) != base_hash:
            raise ValueError("base format changed during preparation")
        files, missing, dirs = _record_preamble(
            engine, doc, source, name, profile=profile, is_audit=is_audit,
            validator=validator, env=env)
        fmt = temp / (doc.stem + ".fmt")
        before = directory_state(dirs)
        verify_load(engine, fmt, doc, temp, env=env)
        if (not fmt.stat().st_size
                or configuration(doc, config) != (name, declared, mode)
                or any(os.path.lexists(f) for f in missing)
                or before != directory_state(dirs)
                or (native_hash_files(validator, list(files), env=env) != files
                    if validator is not None
                    else any(digest(Path(f)) != value for f, value in files.items()))):
            raise ValueError("preamble changed during preparation")
        record = dict(
            format=digest(fmt),
            engine_hash=engine_hash,
            base_hash=base_hash,
            fonts=fonts_hash,
            font_configs=[[p, h] for p, h in font_configs],
            inputs=files,
            roots=dirs,
            names=before,
            missing=missing,
        )
        target = publish(entry, slot_key, record, fmt)
        return snapshot(target, record), False


def materialize(engine, base, doc, config, cache):
    """Return a verified private format and whether an existing entry matched."""
    snapshot, hit = prepare(engine, base, doc, config, cache)
    return snapshot.fmt, hit
