"""Exercise a live fork checkpoint in a disposable, fixed-input Linux job."""

from collections import Counter
import hashlib
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import time

from common import bench, execution, oracle_digest, parse_fls
from oracle import pass_record

EVENTS = ".bt-events"
TERMINAL = ".bt-terminal"


def files(job):
    result = {}
    for path in job.rglob("*"):
        item = path.relative_to(job)
        if ".evidence" in item.parts:
            continue
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("only regular files in the private job")
        if path.is_file():
            result[str(item)] = path
    return result


def ledger(fls, job):
    """Collect writes and dependencies that have actually happened by the stop."""
    outputs, deps = parse_fls(fls, job, strict=True)
    outputs |= {EVENTS, TERMINAL, fls.name}
    if not deps:
        raise ValueError("no recorded inputs")
    return outputs, deps


def fingerprint(paths):
    return {str(name): bench.digest(path) for name, path in paths.items()}


def prefix_bytes(prior, edited, offset):
    # XeTeX sniffs the encoding even before it requests line one.
    if (not 0 <= offset <= min(len(prior), len(edited)) or prior[:3] != edited[:3]
            or prior[:offset] != edited[:offset]):
        raise ValueError("changed bytes have already been consumed")
    prior.decode("utf-8")
    edited.decode("utf-8")


def restore(job, journal, outputs, prior, target, edited):
    """Recreate private file prefixes in place, preserving open inodes."""
    current = files(job)
    if target in outputs or not journal.keys() <= outputs:
        raise ValueError("invalid output ledger")
    for name in current.keys() - prior.keys():
        if name not in outputs:
            raise ValueError("unrecorded output")
        (job / name).unlink()
    for name, content in journal.items():
        (job / name).write_bytes(content)
    if fingerprint(files(job)) != prior:
        raise ValueError("incomplete prefix replay")
    (job / target).write_bytes(edited)


def receive(stream, label, size):
    fields = stream.readline(256).split()
    if len(fields) != size + 1 or fields[0] != label.encode():
        raise ValueError(f"expected {label} from checkpoint, got {fields!r}")
    values = [int(v) for v in fields[1:]]
    if min(values) < 0:
        raise ValueError("invalid checkpoint metrics")
    return values


def observe(job, main, code):
    doc = job / main

    def content(path):
        return path.read_bytes().replace(os.fsencode(job), b"<job>")

    text = content(job / TERMINAL)
    result = pass_record(job, text.decode(errors="replace"), code, {})
    result["xdv"] = bench.digest(doc.with_suffix(".xdv")) if doc.with_suffix(".xdv").exists() else None
    details = {name: hashlib.sha256(content(path)).hexdigest() for name, path in (
        ("log", doc.with_suffix(".log")), ("recorder", doc.with_suffix(".fls")),
        ("terminal", job / TERMINAL), ("events", job / EVENTS))}
    return result, details


def command(probe, argv):
    if "-no-pdf" not in argv or "-no-shell-escape" not in argv:
        raise ValueError("requires isolated XDV and no shell escape")
    return [probe, *argv[1:-1], "-recorder", argv[-1]]


def settings():
    return execution.clean_env({
        "BANGTEX_PREAMBLE_RECORD": "1",
        "BANGTEX_FMT_PREFETCH": "0",
        "BT_EDIT_EVENTS": EVENTS,
        "BT_EDIT_CHANNEL": None,
        "BT_EDIT_TARGET": None,
        "BT_EDIT_LINE": None,
    }, fixed=True)


def uninterrupted(probe, argv, job, timeout):
    with (job / TERMINAL).open("wb") as terminal:
        step = subprocess.run(command(probe, argv), cwd=job, env=settings(), timeout=timeout,
                              stdin=subprocess.DEVNULL, stdout=terminal, stderr=subprocess.STDOUT)
    return observe(job, argv[-1], step.returncode)


def experiment(probe, argv, job, target, line, edited, timeout, old_expected, new_code=0):
    """Finish both branches and compare with an independent, uninterrupted run.

    This is a test of a preselected edit, never a cache for arbitrary inputs.
    Both runs use the same frozen clock, private fixtures and interpreter.
    """
    main = argv[-1]
    fls = (job / main).with_suffix(".fls")
    original = (job / target).read_bytes()
    control = job.parent / "uninterrupted"
    shutil.copytree(job, control, ignore=shutil.ignore_patterns(".evidence"))
    try:
        (control / target).write_bytes(edited)
        expected, details = uninterrupted(probe, argv, control, timeout)
    finally:
        shutil.rmtree(control)
    if expected["exit"] != new_code:
        raise ValueError(f"unexpected complete run exit: {expected['exit']}")
    a, b = socket.socketpair()
    with a, b, a.makefile("rb") as stream, (job / TERMINAL).open("wb") as terminal:
        a.settimeout(timeout)
        env = dict(settings(), BT_EDIT_CHANNEL=str(b.fileno()), BT_EDIT_TARGET=target,
                   BT_EDIT_LINE=str(line))
        proc = subprocess.Popen(command(probe, argv), cwd=job, env=env, stdin=subprocess.DEVNULL,
                                stdout=terminal, stderr=subprocess.STDOUT, start_new_session=True,
                                pass_fds=(b.fileno(),))
        b.close()
        try:
            offset, descriptors, flush_ns = receive(stream, "ready", 3)
            if len(list(Path(f"/proc/{proc.pid}/task").iterdir())) != 1:
                raise ValueError("fork requires a single thread")
            prefix_bytes(original, edited, offset)
            start = time.perf_counter_ns()
            paths = files(job)
            outputs, external = ledger(fls, job)
            # Save even closed outputs. Hash everything else and reject
            # unrecorded changes, including unjournalled late overwrites.
            before = fingerprint(paths)
            journal = {name: paths[name].read_bytes() for name in outputs if name in paths}
            saved = time.perf_counter_ns()
            external_hashes = fingerprint({p: p for p in external})
            checked = time.perf_counter_ns()
            a.sendall(b"C")
            private, rss = receive(stream, "memory", 2)
            old_code, fork_ns = receive(stream, "finished", 2)
            observed, _ = observe(job, main, old_code)
            if observed != old_expected:
                raise ValueError("old suffix differs from complete execution")
            all_outputs, _ = ledger(fls, job)
            if not outputs <= all_outputs:
                raise ValueError("recorder lost an output")
            start_replay = time.perf_counter_ns()
            if fingerprint({p: p for p in external}) != external_hashes:
                raise ValueError("external dependency changed")
            checked_again = time.perf_counter_ns()
            restore(job, journal, all_outputs, before, target, edited)
            replayed = time.perf_counter_ns()
            a.sendall(b"R")
            restore_ns, = receive(stream, "restored", 1)
            code = proc.wait(timeout)
        except BaseException:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait()
            raise
    actual, restored = observe(job, main, code)
    if actual != expected or restored != details:
        failures = [k for k in details if restored[k] != details[k]]
        failures += [k for k in actual if actual[k] != expected[k]]
        raise ValueError(f"uninterrupted and restored execution differ: {failures}")
    events = Counter(int(row.split()[0]) for row in journal[EVENTS].splitlines())
    costs = dict(flush=flush_ns, capture=saved-start, hash=checked-saved, fork=fork_ns,
                 recheck=checked_again-start_replay, replay=replayed-checked_again, seek=restore_ns)
    return dict(offset=offset, descriptors=descriptors, old_child_private_dirty_kib=private,
                old_child_rss_kib=rss, external_inputs=len(external), prefix_events=dict(events),
                journal_bytes=sum(map(len, journal.values())),
                journal_sha256=oracle_digest({k: hashlib.sha256(v).hexdigest() for k, v in journal.items()}),
                output_sha256=oracle_digest(actual), verified=restored, costs_ns=costs)
