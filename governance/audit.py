from __future__ import annotations
import fcntl, hashlib, json, math, os, re, time
from datetime import datetime, timezone
from typing import Any
import orjson

GENESIS = "0" * 64


class AuditWriteError(Exception):
    pass


def sanitize(obj: Any) -> Any:
    """orjson turns NaN/Inf into null. Encode them as the one-key object {"$nf": ...} so that a
    float NaN and the string "NaN" stay different records. Any key starting with `$`, at any
    depth, is rejected (AuditWriteError): the `$` namespace belongs to this encoding."""
    if isinstance(obj, float):
        if math.isnan(obj):
            return {"$nf": "NaN"}
        if math.isinf(obj):
            return {"$nf": "+Inf" if obj > 0 else "-Inf"}
        return obj
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            k = str(k)
            if k.startswith("$"):
                raise AuditWriteError(f"event key {k!r} starts with '$' (reserved)")
            if k in out:
                raise AuditWriteError(f"event keys collide after str(): {k!r}")
            out[k] = sanitize(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    return obj


INT_MIN, INT_MAX = -(2**63), 2**63 - 1


def _check_ints(obj: Any) -> None:
    """Reject any integer outside signed 64-bit (iterative: no recursion limit on deep input)."""
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, int) and not INT_MIN <= o <= INT_MAX:
            raise AuditWriteError("integer outside the signed 64-bit range")
        elif isinstance(o, dict):
            stack.extend(o.values())
        elif isinstance(o, (list, tuple)):
            stack.extend(o)


def _prepare_event(event: dict) -> dict:
    """Validate and sanitize an event BEFORE the log is opened; every failure is AuditWriteError."""
    try:
        ev = sanitize(event)
        _check_ints(ev)
        orjson.dumps(ev)
        return ev
    except AuditWriteError:
        raise
    except (TypeError, ValueError, RecursionError) as e:   # JSONEncodeError is a TypeError
        raise AuditWriteError(f"event cannot be serialized: {e}") from e


def _canonical(d: dict) -> bytes:
    return orjson.dumps(d, option=orjson.OPT_SORT_KEYS)


_SUFFIX = re.compile(rb',"entry_hash":"([0-9a-f]{64})"\}\Z')   # \Z, never $ (also matches before \n)


def split_line(line: bytes):
    """Framing (v2). `line` includes its final 0x0A. Returns (body_bytes, entry_hash_hex).
    No re-serialization: the body is the raw bytes before the suffix, plus a closing brace."""
    if not line.endswith(b"\n"):
        raise ValueError("torn line: no 0x0A at end")
    if b"\r" in line:
        raise ValueError("0x0D byte in line")
    core = line[:-1]
    if b"\n" in core:
        raise ValueError("more than one 0x0A in line")
    m = _SUFFIX.search(core)
    if m is None:
        raise ValueError("no entry_hash suffix at end of line")
    return core[:m.start()] + b"}", m.group(1).decode("ascii")


def _no_dups(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"duplicate key {k!r}")
        d[k] = v
    return d


def _reject_constant(name):
    raise ValueError(f"non-standard constant {name}")


def _finite_float(text):
    f = float(text)
    if not math.isfinite(f):
        raise ValueError(f"float out of range: {text}")
    return f


def parse_body(body: bytes) -> dict:
    """Strict parse of body bytes: exact ints, no duplicate keys at any depth, no NaN/Infinity,
    no overflowing float. (orjson.loads would turn ints above 64 bits into floats.)"""
    obj = json.loads(body.decode("utf-8"), object_pairs_hook=_no_dups,
                     parse_constant=_reject_constant, parse_float=_finite_float)
    if not isinstance(obj, dict):
        raise ValueError("body is not an object")
    if "entry_hash" in obj:
        raise ValueError("entry_hash key inside body")
    return obj


def _hash_bytes(prev_hash: str, body: bytes) -> str:
    return hashlib.sha256(prev_hash.encode("ascii") + body).hexdigest()


def _hash(prev_hash: str, body: dict) -> str:
    return hashlib.sha256(prev_hash.encode() + _canonical(body)).hexdigest()


def _read_tail(fd: int):
    """Return (last_seq, last_hash) from an already-locked file.
    Reads backwards in chunks; the chunk doubles when a record is longer than the buffer."""
    size = os.fstat(fd).st_size
    if size == 0:
        return -1, GENESIS
    if os.pread(fd, 1, size - 1) != b"\n":
        raise AuditWriteError("torn tail: last byte is not 0x0A")
    pos, chunk, buf = size - 1, 4096, b""
    while True:
        start = max(0, pos - chunk)
        buf = os.pread(fd, pos - start, start) + buf
        pos = start
        i = buf.rfind(b"\n")
        if i >= 0:
            last = buf[i + 1:]
            break
        if pos == 0:
            last = buf
            break
        chunk *= 2
    try:
        body, h = split_line(last + b"\n")
        rec = parse_body(body)
        seq = rec["seq_id"]
        if type(seq) is not int:
            raise ValueError("seq_id is not an integer")
        return seq, h
    except (ValueError, KeyError, TypeError) as e:   # JSONDecodeError and bad UTF-8 are ValueError
        raise AuditWriteError(f"undecodable tail: {e}") from e


def _fsync_dir(path: str) -> None:
    dfd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def append(path: str, event: dict) -> dict:
    event = _prepare_event(event)
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    except OSError as e:
        raise AuditWriteError(str(e)) from e
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if os.fstat(fd).st_size == 0:      # new (or still empty) file: make its name durable first
            _fsync_dir(path)
        seq, prev = _read_tail(fd)
        body = {
            "seq_id": seq + 1,
            "monotonic_ns": time.monotonic_ns(),
            "wall_utc": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "prev_hash": prev,
            "v": 2,
        }
        body_bytes = _canonical(body)
        h = _hash_bytes(prev, body_bytes)
        rec = dict(body)
        rec["entry_hash"] = h
        line = body_bytes[:-1] + b',"entry_hash":"' + h.encode("ascii") + b'"}\n'
        n = os.write(fd, line)
        if n != len(line):      # short write leaves a torn tail; never report success
            raise AuditWriteError(f"short write: {n} of {len(line)} bytes")
        try:
            os.fsync(fd)
        except OSError as e:    # the whole line is in the log, but its durability is unknown
            raise AuditWriteError(f"fsync failed after the whole record was written: seq_id {seq + 1} "
                                  f"entry_hash {h} is in the log but NOT confirmed ({e})") from e
        return rec
    except OSError as e:
        raise AuditWriteError(str(e)) from e
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


_NF = {"NaN", "+Inf", "-Inf"}


def _check_body_values(obj) -> None:
    """Verifier side of the `$` rule and the 64-bit integer rule, applied at every depth
    (dicts inside dicts and lists). Iterative; raises ValueError."""
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, int) and not isinstance(o, bool) and not INT_MIN <= o <= INT_MAX:
            raise ValueError("integer outside the signed 64-bit range")
        elif isinstance(o, dict):
            dollar = [k for k in o if k.startswith("$")]
            if dollar and not (len(o) == 1 and dollar[0] == "$nf"
                               and type(o["$nf"]) is str and o["$nf"] in _NF):
                raise ValueError("`$` key other than the exact {\"$nf\": NaN|+Inf|-Inf} form")
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)


def verify_chain(path: str, expect_head: str | None = None):
    """Return (ok, message). Detects edits, deletions, reordering and malformed lines.
    Hash is checked on the raw bytes BEFORE the body is parsed (no re-serialization)."""
    prev = GENESIS
    expected_seq = 0
    with open(path, "rb") as f:
        for n, line in enumerate(f, 1):
            try:
                body, h = split_line(line)
            except ValueError as e:
                return False, f"line {n}: {e}"
            if _hash_bytes(prev, body) != h:
                return False, f"line {n}: entry_hash mismatch (or prev_hash mismatch)"
            try:
                rec = parse_body(body)
                _check_body_values(rec)
            except (ValueError, RecursionError) as e:
                return False, f"line {n}: invalid body: {e}"
            if type(rec.get("v")) is not int or rec["v"] != 2:
                return False, f"line {n}: v is not 2"
            if type(rec.get("seq_id")) is not int or rec["seq_id"] != expected_seq:
                return False, f"line {n}: seq_id gap or reorder"
            if rec.get("prev_hash") != prev:
                return False, f"line {n}: prev_hash mismatch"
            prev = h
            expected_seq += 1
    if expect_head is not None and prev != expect_head:
        return False, "head mismatch (tail truncated or log replaced)"
    return True, f"ok, {expected_seq} entries"


def head(path: str):
    """Return (last_seq_id, last_entry_hash); (-1, GENESIS) for an empty log."""
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)      # never read the tail while a writer is mid-append
        try:
            return _read_tail(fd)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def check_records(path: str, wanted: dict):
    """(ok, message): the log holds record seq S with entry_hash H for every S->H in `wanted`.
    ONE pass; stops at the last wanted seq. The hash chain is recomputed from the raw bytes of
    every line up to there (sha256 only, no JSON parse except for the wanted lines), so a match
    at seq S also pins the whole prefix. Records after the last wanted seq are not read."""
    if not wanted:
        return True, "nothing to check"
    last = max(wanted)
    prev, count = GENESIS, 0
    try:
        with open(path, "rb") as f:
            for i, line in enumerate(f):
                count = i + 1
                try:
                    body, h = split_line(line)
                except ValueError as e:
                    return False, f"line {i + 1}: {e}"
                if _hash_bytes(prev, body) != h:
                    return False, f"line {i + 1}: entry_hash mismatch (or prev_hash mismatch)"
                if i in wanted:
                    if h != wanted[i]:
                        return False, f"seq {i}: entry_hash differs from the anchor"
                    try:
                        rec = parse_body(body)
                    except (ValueError, RecursionError) as e:
                        return False, f"seq {i}: invalid body: {e}"
                    if type(rec.get("seq_id")) is not int or rec["seq_id"] != i or rec.get("prev_hash") != prev:
                        return False, f"seq {i}: seq_id or prev_hash does not fit"
                prev = h
                if i == last:
                    return True, f"ok, {len(wanted)} anchored records"
    except OSError as e:
        return False, f"log unreadable: {e}"
    return False, f"log has {count} records, the anchor needs seq {last}"


def has_record(path: str, seq: int, entry_hash: str) -> bool:
    """True if the log holds record `seq` with this entry_hash (single pass, see check_records)."""
    return check_records(path, {seq: entry_hash})[0]


class AnchorError(Exception):
    """The anchor file is unreadable or malformed. Callers must treat it as a failure, never skip it."""


_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


def anchor_append(path: str, seq: int, head_hash: str, log: str, prev=None) -> None:
    """Append one JSON line {"seq","head","log"} (log = real absolute path). O_APPEND + flock +
    fsync (and the directory for a new file). A short write, or a file whose last byte is not
    0x0A, is an AuditWriteError. `prev` = (seq, head) of the last line for this log makes it a
    rebaseline line: {"rebaseline":true,"prev":{"seq","head"}} added (the only line that may go
    back in seq, see anchor_read)."""
    d = {"seq": seq, "head": head_hash, "log": os.path.realpath(log)}
    if prev is not None:
        d["rebaseline"], d["prev"] = True, {"seq": prev[0], "head": prev[1]}
    line = json.dumps(d, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    except OSError as e:
        raise AuditWriteError(f"anchor: {e}") from e
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        size = os.fstat(fd).st_size
        if size == 0:
            _fsync_dir(path)
        elif os.pread(fd, 1, size - 1) != b"\n":
            raise AuditWriteError("anchor: torn tail, last byte is not 0x0A")
        n = os.write(fd, line)
        if n != len(line):
            raise AuditWriteError(f"anchor: short write: {n} of {len(line)} bytes")
        os.fsync(fd)
    except OSError as e:
        raise AuditWriteError(f"anchor: {e}") from e
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _anchor_parse(path: str, log: str, missing_ok: bool):
    """(entries, starts): entries = [(seq, head), ...] for this log in file order; starts = indexes
    in `entries` of the rebaseline lines. EVERY line of the file must be valid (also lines for
    other logs). For this log seq must not go backwards nor change head at the same seq, EXCEPT on
    a rebaseline line, which must carry {"rebaseline":true,"prev":{"seq","head"}} equal to the
    last line for this log (so it cannot be the first one); else AnchorError."""
    key = os.path.realpath(log)
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        if missing_ok:
            return [], []
        raise AnchorError("anchor file not found") from None
    except OSError as e:
        raise AnchorError(f"anchor unreadable: {e}") from e
    if raw and not raw.endswith(b"\n"):
        raise AnchorError("anchor torn: last line has no 0x0A")
    out, starts = [], []
    for n, line in enumerate(raw.split(b"\n")[:-1], 1):
        try:
            if b"\r" in line:
                raise ValueError("0x0D byte")
            d = json.loads(line.decode("utf-8"), object_pairs_hook=_no_dups, parse_constant=_reject_constant)
            rb = isinstance(d, dict) and set(d) == {"seq", "head", "log", "rebaseline", "prev"}
            if (not isinstance(d, dict) or not (rb or set(d) == {"seq", "head", "log"})
                    or type(d["seq"]) is not int or d["seq"] < 0 or type(d["head"]) is not str
                    or not _HEX64.match(d["head"]) or type(d["log"]) is not str):
                raise ValueError("wrong shape")
            if rb:
                p = d["prev"]
                if (d["rebaseline"] is not True or not isinstance(p, dict) or set(p) != {"seq", "head"}
                        or type(p["seq"]) is not int or p["seq"] < 0 or type(p["head"]) is not str
                        or not _HEX64.match(p["head"])):
                    raise ValueError("wrong shape")
        except (ValueError, RecursionError) as e:
            raise AnchorError(f"anchor line {n}: {e}") from e
        if d["log"] != key:
            continue
        if rb:
            if not out or out[-1] != (d["prev"]["seq"], d["prev"]["head"]):
                raise AnchorError(f"anchor line {n}: rebaseline prev is not the last line for this log")
            starts.append(len(out))
        elif out and (d["seq"] < out[-1][0] or (d["seq"] == out[-1][0] and d["head"] != out[-1][1])):
            raise AnchorError(f"anchor line {n}: seq goes backwards or head changes at the same seq")
        out.append((d["seq"], d["head"]))
    return out, starts


def anchor_read(path: str, log: str, missing_ok: bool = True):
    """[(seq, head), ...] for this log, in file order (see _anchor_parse for the rules). A missing
    file is [] if missing_ok, else AnchorError."""
    return _anchor_parse(path, log, missing_ok)[0]


def anchor_segments(path: str, log: str, missing_ok: bool = True):
    """The lines of anchor_read split at every rebaseline line: one list per log "life"."""
    out, starts = _anchor_parse(path, log, missing_ok)
    cut = [0] + starts + [len(out)]
    return [out[a:b] for a, b in zip(cut, cut[1:])] if out else []


def check_segments(log: str, segs):
    """(ok, message). The last segment must match LOG (check_records). Every earlier segment is
    reached through the REBASELINE record (record 0) of the next one, which must match the anchor
    (prev_anchor = last line of the earlier segment) and name the old log: if old_log is not null
    the file must exist with exactly the recorded sha256, else FAIL (the evidence was deleted or
    edited). The earlier anchor lines are NOT compared with the old log: rebaseline is only allowed
    when the old log no longer matches its last anchor line, so that comparison would always fail.
    old_log null = no log existed at the rebaseline: that segment cannot be checked, and the
    message says so."""
    if not segs:
        return False, "anchor file has no line for this log"
    ok, msg = check_records(log, dict(segs[-1]))
    if not ok:
        return False, f"segment {len(segs) - 1}: {msg}" if len(segs) > 1 else msg
    cur = log
    for j in range(len(segs) - 1, 0, -1):
        try:
            with open(cur, "rb") as f:
                body, _ = split_line(f.readline())
            ev = parse_body(body)["event"]
            seq, head_ = segs[j - 1][-1]
            if ev["kind"] != "REBASELINE" or ev["prev_anchor"] != {"seq": seq, "head": head_}:
                raise ValueError("record 0 is not the REBASELINE that matches the anchor")
            name, sha = ev["old_log"], ev["old_log_sha256"]
            if name is None:
                if sha is not None:
                    raise ValueError("old_log null but old_log_sha256 set")
                return True, (f"{msg}; {len(segs)} segments; segments 0..{j - 1} not verifiable: "
                              "no old log existed at the rebaseline")
            if type(name) is not str or not name or os.path.basename(name) != name:
                raise ValueError("old_log is not a plain file name")
            old = os.path.join(os.path.dirname(os.path.abspath(cur)), name)
            h = hashlib.sha256()
            with open(old, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != sha:
                raise ValueError(f"{name} does not match old_log_sha256")
        except (ValueError, KeyError, TypeError, OSError, RecursionError) as e:
            return False, f"segment {j}: cannot follow the rebaseline to the old log: {e}"
        cur = old
    return True, msg if len(segs) == 1 else f"{msg}; {len(segs)} segments"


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
    except (OSError, AuditWriteError) as e:
        print(f"error: {e}")
        return 2
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
