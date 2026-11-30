from __future__ import annotations
import fcntl, hashlib, math, os, time
from datetime import datetime, timezone
from typing import Any
import orjson

GENESIS = "0" * 64


class AuditWriteError(Exception):
    pass


def sanitize(obj: Any) -> Any:
    """orjson turns NaN/Inf into null; encode them as strings instead."""
    if isinstance(obj, float):
        if math.isnan(obj):
            return "NaN"
        if math.isinf(obj):
            return "+Inf" if obj > 0 else "-Inf"
        return obj
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    return obj


def _canonical(d: dict) -> bytes:
    return orjson.dumps(d, option=orjson.OPT_SORT_KEYS)


def _hash(prev_hash: str, body: dict) -> str:
    return hashlib.sha256(prev_hash.encode() + _canonical(body)).hexdigest()


def _read_tail(fd: int):
    """Return (last_seq, last_hash) from an already-locked file."""
    with os.fdopen(os.dup(fd), "rb") as f:
        f.seek(0)
        last = None
        for line in f:
            if line.strip():
                last = line
    if last is None:
        return -1, GENESIS
    rec = orjson.loads(last)
    return rec["seq_id"], rec["entry_hash"]


def append(path: str, event: dict) -> dict:
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    except OSError as e:
        raise AuditWriteError(str(e)) from e
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        seq, prev = _read_tail(fd)
        body = {
            "seq_id": seq + 1,
            "monotonic_ns": time.monotonic_ns(),
            "wall_utc": datetime.now(timezone.utc).isoformat(),
            "event": sanitize(event),
            "prev_hash": prev,
        }
        rec = dict(body)
        rec["entry_hash"] = _hash(prev, body)
        os.write(fd, _canonical(rec) + b"\n")
        os.fsync(fd)
        return rec
    except OSError as e:
        raise AuditWriteError(str(e)) from e
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def verify_chain(path: str, expect_head: str | None = None):
    """Return (ok, message). Detects edits, deletions and reordering."""
    prev = GENESIS
    expected_seq = 0
    with open(path, "rb") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                rec = orjson.loads(line)
            except orjson.JSONDecodeError:
                return False, f"line {n}: invalid JSON"
            h = rec.pop("entry_hash", None)
            if rec.get("seq_id") != expected_seq:
                return False, f"line {n}: seq_id gap or reorder"
            if rec.get("prev_hash") != prev:
                return False, f"line {n}: prev_hash mismatch"
            if _hash(prev, rec) != h:
                return False, f"line {n}: entry_hash mismatch"
            prev = h
            expected_seq += 1
    if expect_head is not None and prev != expect_head:
        return False, "head mismatch (tail truncated or log replaced)"
    return True, f"ok, {expected_seq} entries"


def head(path: str):
    """Return (last_seq_id, last_entry_hash); (-1, GENESIS) for an empty log."""
    fd = os.open(path, os.O_RDONLY)
    try:
        return _read_tail(fd)
    finally:
        os.close(fd)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m governance.audit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("path")
    v.add_argument("--expect-head")
    h = sub.add_parser("head")
    h.add_argument("path")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "head":
            seq, hh = head(a.path)
            print(f"{seq} {hh}")
            return 0
        ok, msg = verify_chain(a.path, a.expect_head)
    except OSError as e:
        print(f"error: {e}")
        return 2
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
