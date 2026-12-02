"""Real path through Engine (plan step 6, G1): VaR/ES from a file, breaker state kept between
processes, every decision in the audit log (v2). Exit codes: 0 ALLOW, 10 DEGRADE, 20 TRIPPED /
REFUSE / any failure to log or save state, 2 bad invocation. See docs/GOVERNANCE_POLICY.md."""
from __future__ import annotations
import argparse, fcntl, hashlib, json, math, os, re, signal, subprocess, sys
from datetime import datetime, timezone
from typing import Optional
from governance import audit
from governance.breaker import Action, BreakerState, State
from governance.engine import Engine

EXIT_ALLOW, EXIT_DEGRADE, EXIT_REFUSE, EXIT_USAGE = 0, 10, 20, 2
_NUM = re.compile(rb"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_WF_KEYS = {"failed_at_wall_utc": str, "failed_at_monotonic_ns": int, "reason": str,
            "lost_event_kind": str, "failure_count": int}
_KEYS = {"v", "state", "recent", "clean_streak", "last_change_ns", "write_failure"}
# Task 11: the off-machine push script, found from this file (never from PATH).
_PUSH_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "scripts", "anchor_push.sh")
_PUSH_TIMEOUT = 60


class StateError(Exception):
    pass


def _is_int(x) -> bool:
    return type(x) is int and x >= 0


def _no_dups(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"duplicate key {k!r}")
        d[k] = v
    return d


def _reject(name):
    raise ValueError(f"non-finite constant {name}")


def _parse_state(raw: bytes):
    d = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dups, parse_constant=_reject)
    if not isinstance(d, dict) or not (_KEYS <= set(d) <= _KEYS | {"anchor", "anchor_push"}) or d["v"] != 1 \
            or type(d["v"]) is not int:
        raise ValueError("wrong shape or version")
    bound = d.get("anchor")
    if "anchor" in d and not (type(bound) is str and os.path.isabs(bound)):
        raise ValueError("anchor must be an absolute path")
    push = d.get("anchor_push")
    if "anchor_push" in d and not (type(push) is str and os.path.isabs(push) and "anchor" in d):
        raise ValueError("anchor_push must be an absolute path and needs anchor")
    if d["state"] not in {s.value for s in State}:
        raise ValueError("unknown state")
    if not isinstance(d["recent"], list) or any(type(x) is not bool for x in d["recent"]):
        raise ValueError("recent must be a list of booleans")
    if not _is_int(d["clean_streak"]) or not _is_int(d["last_change_ns"]):
        raise ValueError("counters must be non-negative integers")
    wf = d["write_failure"]
    if wf is not None:
        if not isinstance(wf, dict) or set(wf) != set(_WF_KEYS) or any(
                type(wf[k]) is not t for k, t in _WF_KEYS.items()) or wf["failure_count"] < 1:
            raise ValueError("bad write_failure")
    return BreakerState(State(d["state"]), tuple(d["recent"]), d["clean_streak"],
                        d["last_change_ns"]), wf, bound, push


def load_state_bound(path: str):
    """(BreakerState, pending write failure, error, bound anchor real path or None, bound push clone
    real path or None). Missing file =
    fresh NORMAL. Any other problem (unreadable, corrupt, wrong shape) = TRIPPED plus the reason;
    never NORMAL. No `anchor` key = no anchor bound yet."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return BreakerState(), None, None, None, None
    except OSError as e:
        return BreakerState(State.TRIPPED), None, f"state unreadable: {e}", None, None
    try:
        bs, wf, bound, push = _parse_state(raw)
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        return BreakerState(State.TRIPPED), None, f"state corrupt: {e}", None, None
    return bs, wf, None, bound, push


def load_state(path: str):
    """(BreakerState, pending write failure, error); see load_state_bound."""
    return load_state_bound(path)[:3]


def save_state(path: str, bs: BreakerState, wf: Optional[dict], anchor: Optional[str] = None,
               anchor_push: Optional[str] = None) -> None:
    """Atomic: temp file in the same directory, fsync, rename, fsync directory. `anchor` (a real
    absolute path) is stored in the same write, so binding happens only if the save succeeds."""
    doc = {"v": 1, "state": bs.state.value, "recent": list(bs.recent),
           "clean_streak": bs.clean_streak, "last_change_ns": bs.last_change_ns,
           "write_failure": wf}
    if anchor is not None:
        doc["anchor"] = anchor
        if anchor_push is not None:
            doc["anchor_push"] = anchor_push
    data = json.dumps(doc, sort_keys=True, allow_nan=False).encode() + b"\n"
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        dfd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError as e:
        raise StateError(f"cannot save state: {e}") from e


def parse_losses(raw: bytes):
    """One decimal number per line. Anything else becomes NaN (never skipped, never guessed), so
    the engine rejects it. Returns (values, count of bad lines)."""
    vals, bad = [], 0
    for line in raw.splitlines():
        s = line.strip()
        if _NUM.fullmatch(s):
            vals.append(float(s))   # 1e999 -> inf: the engine rejects it
        else:
            vals.append(float("nan"))
            bad += 1
    return vals, bad


def exit_code(action: Action) -> int:
    return {Action.ALLOW: EXIT_ALLOW, Action.CAP_EXPOSURE: EXIT_DEGRADE}.get(action, EXIT_REFUSE)


class _Locked:
    """Exclusive non-blocking lock on STATE.lock: two runs must not overwrite each other."""
    def __init__(self, state: Optional[str]):
        self.state, self.fd = state, None

    def __enter__(self):
        if self.state is None:
            return self
        try:
            self.fd = os.open(self.state + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            if self.fd is not None:
                os.close(self.fd)
            raise StateError(f"state busy or lock failed: {e}") from e
        return self

    def __exit__(self, *a):
        if self.fd is not None:
            os.close(self.fd)


def _log_nonempty(log: str) -> bool:
    """True if the log may hold records. Any doubt (stat error, size > 0) counts as non-empty."""
    try:
        return os.stat(log).st_size > 0
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _engine(log: str, state: Optional[str]):
    """Returns (engine, error reason or None, kind of the log record to write for it)."""
    eng = Engine(log)
    err, kind = None, "STATE_UNREADABLE"
    if state is not None:
        bs, wf, err = load_state(state)
        if err is None and not os.path.exists(state) and _log_nonempty(log):
            bs, err, kind = BreakerState(State.TRIPPED), "state file missing but the log has records", "STATE_MISSING"
        eng.restore(bs, wf)
    return eng, err, kind


def _anchor_check(anchor: Optional[str], log: str, required: bool = False):
    """(reason, kind) when the anchor file forbids this run, else (None, None). A bad anchor file
    is never skipped. If the file has lines for this log, LOG must hold the last anchored record.
    `required` (STATE is already bound): a missing file, or one with no line for this log, is
    ANCHOR_UNUSABLE; unbound, it means "no anchor yet"."""
    if anchor is None:
        return None, None
    try:
        entries = audit.anchor_read(anchor, log, missing_ok=not required)
    except audit.AnchorError as e:
        return f"anchor unusable: {e}", "ANCHOR_UNUSABLE"
    if required and not entries:
        return "anchor unusable: STATE is bound but the anchor has no line for this log", "ANCHOR_UNUSABLE"
    if entries:
        seq, h = entries[-1]
        ok, msg = audit.check_records(log, {seq: h})
        if not ok:
            return f"log does not match the anchor at seq {seq}: {msg}", "ANCHOR_MISMATCH"
    return None, None


def _guard_anchor(eng: Engine, anchor: Optional[str], log: str, required: bool = False):
    """Run the anchor check; on failure force TRIPPED and log the reason (if still writable).
    Returns (reason or None, record failed)."""
    reason, kind = _anchor_check(anchor, log, required)
    if reason is None:
        return None, False
    eng.restore(BreakerState(State.TRIPPED), eng.pending_write_failure)
    return reason, bool(eng.record({"kind": kind, "reason": reason}))


def _head_line(eng: Engine, log: str, anchor: Optional[str]) -> Optional[str]:
    """`head SEQ HASH` after a successful write, or None (error printed) if the head cannot be
    read or its anchor line cannot be written; an anchor failure trips the breaker like a log failure."""
    try:
        seq, h = audit.head(log)
    except (OSError, audit.AuditWriteError) as e:
        print(f"error: head unavailable: {e}", file=sys.stderr)
        return None
    if anchor is not None:
        try:
            audit.anchor_append(anchor, seq, h, log)
        except audit.AuditWriteError as e:
            eng.note_write_failure(str(e), "ANCHOR")
            print(f"error: anchor write failed: {e}", file=sys.stderr)
            return None
    return f"head {seq} {h}"


def _fail(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return EXIT_REFUSE


def _bind_if_anchored(bound: Optional[str], was_bound: bool, anchor: Optional[str], log: str):
    """A new binding is stored only if the anchor file already has a line for this log: a bound
    STATE with no anchor line is TRIPPED (ANCHOR_UNUSABLE), so a first run whose anchor write
    failed must stay unbound and can be retried."""
    if bound is None or was_bound:
        return bound
    try:
        return bound if audit.anchor_read(anchor, log) else None
    except audit.AnchorError:
        return None


def _save(eng: Engine, state: Optional[str], bound: Optional[str], pbound: Optional[str] = None) -> None:
    if state is not None:
        save_state(state, eng.bs, eng.pending_write_failure, bound,
                   pbound if bound is not None else None)


def _push_binding(state: Optional[str], clone: Optional[str]):
    """(clone real path to store in STATE or None, refusal text or None). Same rule as the anchor
    binding: a STATE that names a clone needs the same one (real path) on every call."""
    if state is None:
        return None, None
    bound = load_state_bound(state)[4]
    want = os.path.realpath(clone) if clone is not None else None
    if bound is not None and want != bound:
        got = f"got {want}" if want is not None else "got no --anchor-push"
        return None, f"STATE is bound to anchor clone {bound}; {got}; nothing done"
    return (bound if bound is not None else want), None


def _push_usage(a) -> Optional[str]:
    if a.anchor_push is not None and a.anchor is None:
        return "--anchor-push needs --anchor"
    return None


def _push_anchor(anchor: str, clone: str):
    """Run scripts/anchor_push.sh. ("ok"|"alert"|"failed", {exit, detail}). No shell, own process
    group so a timeout also stops git."""
    try:
        p = subprocess.Popen([_PUSH_SCRIPT, anchor, "--clone", clone], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             errors="replace", start_new_session=True)
    except OSError as e:
        return "failed", {"exit": None, "detail": f"cannot run {_PUSH_SCRIPT}: {e}"}
    try:
        out, err = p.communicate(timeout=_PUSH_TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return "failed", {"exit": None, "detail": f"timeout after {_PUSH_TIMEOUT}s"}
    detail = (err.strip() or out.strip())[-500:]
    if p.returncode == 0:
        return "ok", {"exit": 0, "detail": detail}
    return ("alert" if p.returncode == 3 else "failed"), {"exit": p.returncode, "detail": detail}


def _push(eng: Engine, a) -> bool:
    """After a successful anchor write: push it off the machine. True = ALERT (breaker forced
    TRIPPED, caller exits 20). Any other failure is logged and warned about, nothing else changes."""
    if a.anchor_push is None:
        return False
    verdict, info = _push_anchor(a.anchor, a.anchor_push)
    if verdict == "alert":
        eng.restore(BreakerState(State.TRIPPED), eng.pending_write_failure)
        eng.record({"kind": "ANCHOR_PUSH_ALERT", "detail": info["detail"]})
        print(f"error: ANCHOR_PUSH_ALERT: {info['detail']}; refusing", file=sys.stderr)
        return True
    if verdict == "failed":
        eng.record({"kind": "ANCHOR_PUSH_FAILED", "exit": info["exit"], "detail": info["detail"]})
        print(f"warning: anchor push failed (exit {info['exit']}): {info['detail']}", file=sys.stderr)
    return False


def _binding(state: Optional[str], anchor: Optional[str]):
    """(anchor real path to store in STATE or None, refusal text or None, STATE was already bound).
    If STATE already names
    an anchor, the call must pass the same file (compared by real path); else nothing is touched.
    Called before anything is written. A missing or corrupt STATE has no binding to enforce."""
    if state is None:
        return None, None, False
    bound = load_state_bound(state)[3]
    want = os.path.realpath(anchor) if anchor is not None else None
    if bound is not None and want != bound:
        got = f"got {want}" if want is not None else "got no --anchor"
        return None, f"STATE is bound to anchor {bound}; {got}; nothing done", True
    return (bound if bound is not None else want), None, bound is not None


def cmd_run(a) -> int:
    if not (math.isfinite(a.alpha) and 0.0 < a.alpha < 1.0):
        print("error: --alpha must be a finite number with 0 < alpha < 1", file=sys.stderr)
        return EXIT_USAGE
    if _push_usage(a):
        print(f"error: {_push_usage(a)}", file=sys.stderr)
        return EXIT_USAGE
    try:
        raw = sys.stdin.buffer.read() if a.losses == "-" else open(a.losses, "rb").read()
    except OSError as e:
        print(f"error: cannot read losses: {e}", file=sys.stderr)
        return EXIT_USAGE
    losses, bad = parse_losses(raw)
    try:
        with _Locked(a.state):
            bound, refusal, was_bound = _binding(a.state, a.anchor)
            pb, prefusal = _push_binding(a.state, a.anchor_push)
            if refusal or prefusal:
                print(f"error: {refusal or prefusal}", file=sys.stderr)
                return EXIT_USAGE
            try:
                eng, err, kind = _engine(a.log, a.state)
            except OSError as e:                       # the C library cannot be loaded
                return _fail(f"engine unavailable: {e}")
            failed = False
            if err:
                failed |= bool(eng.record({"kind": kind, "reason": err}))
            aerr, afail = _guard_anchor(eng, a.anchor, a.log, was_bound)
            failed |= afail
            res = eng.evaluate(losses, a.alpha)
            failed |= bool(res.note == "audit write failed")
            emit = res.var is not None and not failed
            failed |= bool(eng.record({
                "kind": "RUN", "input_sha256": hashlib.sha256(raw).hexdigest(), "alpha": a.alpha, "n": len(losses), "bad_lines": bad,
                "result_kind": res.kind.value if res.kind else None, "note": res.note,
                "var": res.var if emit else None, "es": res.es if emit else None,
                "state": res.state.value, "action": res.action.value}))
            action = res.action
            head = None
            if aerr:
                print(f"error: {aerr}; refusing", file=sys.stderr)
            elif not failed:
                head = _head_line(eng, a.log, a.anchor)
                failed = head is None
                if not failed and _push(eng, a):
                    action = Action.NO_NEW_EXPOSURE
            try:
                _save(eng, a.state, _bind_if_anchored(bound, was_bound, a.anchor, a.log), pb)
            except StateError as e:
                return _fail(str(e))
            if failed:
                action = Action.NO_NEW_EXPOSURE
                print("error: audit write failed or head unavailable; refusing", file=sys.stderr)
    except StateError as e:
        return _fail(str(e))
    show = action in (Action.ALLOW, Action.CAP_EXPOSURE) and res.var is not None
    print(f"var {res.var!r}" if show else "var none")
    print(f"es {res.es!r}" if show else "es none")
    print(f"state {eng.bs.state.value}")
    print(f"action {action.value}")
    print(f"bad_lines {bad}")
    if head:
        print(head)
    return exit_code(action)


def cmd_ack(a) -> int:
    who = a.by.strip()
    if not who:
        print("error: --by must not be empty", file=sys.stderr)
        return EXIT_USAGE
    if _push_usage(a):
        print(f"error: {_push_usage(a)}", file=sys.stderr)
        return EXIT_USAGE
    alert = False
    try:
        with _Locked(a.state):
            bound, refusal, was_bound = _binding(a.state, a.anchor)
            pb, prefusal = _push_binding(a.state, a.anchor_push)
            if refusal or prefusal:
                print(f"error: {refusal or prefusal}", file=sys.stderr)
                return EXIT_USAGE
            try:
                eng, err, kind = _engine(a.log, a.state)
            except OSError as e:
                return _fail(f"engine unavailable: {e}")
            failed = bool(err and eng.record({"kind": kind, "reason": err}))
            aerr, afail = _guard_anchor(eng, a.anchor, a.log, was_bound)
            if aerr:                               # never acknowledge on top of a log we do not trust
                _save(eng, a.state, bound, pb)
                print(f"state {eng.bs.state.value}")
                print(f"error: {aerr}; refusing", file=sys.stderr)
                return EXIT_REFUSE
            if eng.bs.state is not State.TRIPPED:
                print(f"error: state is {eng.bs.state.value}, not TRIPPED; nothing done",
                      file=sys.stderr)
                return EXIT_USAGE
            failed |= bool(eng.acknowledge(who))
            head = None
            if not failed:
                head = _head_line(eng, a.log, a.anchor)
                failed = head is None
                alert = not failed and _push(eng, a)
            _save(eng, a.state, _bind_if_anchored(bound, was_bound, a.anchor, a.log), pb)
    except StateError as e:
        return _fail(str(e))
    print(f"state {eng.bs.state.value}")
    if failed:
        print(f"error: audit or anchor write failed; state is {eng.bs.state.value}", file=sys.stderr)
        return EXIT_REFUSE
    print(head)
    return EXIT_REFUSE if alert else EXIT_ALLOW


def _refuse(msg: str) -> int:
    print(f"error: {msg}; nothing done", file=sys.stderr)
    return EXIT_USAGE


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _move_log_aside(log: str):
    """(file name or None, sha256 or None). Never deletes and never overwrites: the new name is
    claimed with os.link (fails if it exists), the old name is removed only after that."""
    if not os.path.lexists(log):
        return None, None
    stamp, n = _utc_stamp(), 1
    while True:
        cand = f"{log}.rebaseline-{stamp}-{n}"
        try:
            os.link(log, cand)
            break
        except FileExistsError:
            n += 1
    h = hashlib.sha256()
    with open(cand, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    os.unlink(log)
    audit._fsync_dir(log)
    return os.path.basename(cand), h.hexdigest()


def _usable_state(state: str):
    """(BreakerState, write failure, bound anchor, refusal text or None)."""
    if not os.path.exists(state):
        return None, None, None, "STATE does not exist"
    bs, wf, err, bound, _ = load_state_bound(state)
    if err:
        return None, None, None, f"STATE unusable: {err}"
    return bs, wf, bound, None


def cmd_rebaseline(a) -> int:
    who, why = a.by.strip(), a.reason.strip()
    if not a.confirm_history_lost:
        return _refuse("--confirm-history-lost is required: the old log leaves the anchored chain")
    if not who or not why:
        return _refuse("--by and --reason must not be empty")
    if _push_usage(a):
        return _refuse(_push_usage(a))
    alert = False
    try:
        with _Locked(a.state):
            bound, refusal, was_bound = _binding(a.state, a.anchor)
            pb, prefusal = _push_binding(a.state, a.anchor_push)
            if refusal or prefusal:
                return _refuse(refusal or prefusal)
            bs, wf, _, refusal = _usable_state(a.state)
            if refusal:
                return _refuse(refusal)
            if bs.state is not State.TRIPPED:
                return _refuse(f"state is {bs.state.value}, not TRIPPED")
            reason, kind = _anchor_check(a.anchor, a.log, was_bound)
            if reason is None:
                return _refuse("the anchor check for this log passes; use ack")
            if kind == "ANCHOR_UNUSABLE":
                return _refuse(reason)
            seq, h = audit.anchor_read(a.anchor, a.log)[-1]
            try:
                eng = Engine(a.log)
            except OSError as e:
                return _fail(f"engine unavailable: {e}")
            eng.restore(bs, wf)
            head = None
            try:
                moved, sha = _move_log_aside(a.log)
                rec = audit.append(a.log, {"kind": "REBASELINE", "by": who, "reason": why,
                                           "prev_anchor": {"seq": seq, "head": h},
                                           "old_log": moved, "old_log_sha256": sha})
                audit.anchor_append(a.anchor, rec["seq_id"], rec["entry_hash"], a.log, prev=(seq, h))
                head = f"head {rec['seq_id']} {rec['entry_hash']}"
                alert = _push(eng, a)
            except (OSError, audit.AuditWriteError) as e:
                eng.note_write_failure(str(e), "REBASELINE")
                print(f"error: rebaseline write failed: {e}", file=sys.stderr)
            _save(eng, a.state, bound, pb)
    except StateError as e:
        return _fail(str(e))
    if head is None:
        return EXIT_REFUSE
    print(head)
    return EXIT_REFUSE if alert else EXIT_ALLOW


def cmd_rebind(a) -> int:
    who, why = a.by.strip(), a.reason.strip()
    if not who or not why:
        return _refuse("--by and --reason must not be empty")
    if _push_usage(a):
        return _refuse(_push_usage(a))
    alert = False
    try:
        with _Locked(a.state):
            pb, prefusal = _push_binding(a.state, a.anchor_push)
            if prefusal:
                return _refuse(prefusal)
            bs, wf, bound, refusal = _usable_state(a.state)
            if refusal:
                return _refuse(refusal)
            if bound is None:
                return _refuse("STATE is not bound to an anchor")
            new = os.path.realpath(a.anchor)
            if new == bound:
                return _refuse("STATE is already bound to this anchor")
            try:
                old_segs = audit.anchor_segments(bound, a.log, missing_ok=False)
                entries = audit.anchor_read(a.anchor, a.log)
            except audit.AnchorError as e:
                return _refuse(f"anchor unusable: {e}; if the history is lost use rebaseline")
            ok, msg = audit.check_segments(a.log, old_segs)
            if not ok:
                return _refuse(f"the log does not match the OLD anchor {bound}: {msg}; "
                               "rebind only copies a trusted anchor, use rebaseline")
            if not entries:
                return _refuse("the new anchor has no line for this log")
            old_all = [e for s_ in old_segs for e in s_]
            if entries != old_all[:len(entries)]:       # a copy made earlier is a prefix of the old file
                return _refuse("the new anchor does not match the old one for this log (not a "
                               "faithful copy); use rebaseline")
            try:
                eng = Engine(a.log)
            except OSError as e:
                return _fail(f"engine unavailable: {e}")
            eng.restore(bs, wf)
            failed = bool(eng.record({"kind": "REBIND", "by": who, "reason": why,
                                      "old": bound, "new": new}))
            head = None if failed else _head_line(eng, a.log, a.anchor)
            failed = head is None
            alert = not failed and _push(eng, a)
            _save(eng, a.state, bound if failed else new, pb)
    except StateError as e:
        return _fail(str(e))
    print(f"state {eng.bs.state.value}")
    if failed:
        print(f"error: audit or anchor write failed; still bound to {bound}", file=sys.stderr)
        return EXIT_REFUSE
    print(head)
    return EXIT_REFUSE if alert else EXIT_ALLOW


def cmd_verify(a) -> int:
    try:
        ok, msg = audit.verify_chain(a.log, a.expect_head)
        if ok and a.anchor is not None:
            segs = audit.anchor_segments(a.anchor, a.log, missing_ok=False)
            ok, msg = audit.check_segments(a.log, segs)
            msg = f"{msg}; anchor lines: {sum(map(len, segs))}" if ok else msg
    except (OSError, audit.AuditWriteError, audit.AnchorError, ValueError) as e:
        return _fail(str(e))
    print(msg)
    return EXIT_ALLOW if ok else EXIT_REFUSE


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m governance.risk_cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--losses", required=True)
    r.add_argument("--alpha", required=True, type=float)
    r.add_argument("--log", required=True)
    r.add_argument("--state")
    r.add_argument("--anchor")
    r.add_argument("--anchor-push")
    k = sub.add_parser("ack")
    k.add_argument("--log", required=True)
    k.add_argument("--state", required=True)
    k.add_argument("--by", required=True)
    k.add_argument("--anchor")
    k.add_argument("--anchor-push")
    v = sub.add_parser("verify")
    v.add_argument("--log", required=True)
    v.add_argument("--expect-head")
    v.add_argument("--anchor")
    b = sub.add_parser("rebaseline")
    b.add_argument("--log", required=True)
    b.add_argument("--state", required=True)
    b.add_argument("--anchor", required=True)
    b.add_argument("--by", required=True)
    b.add_argument("--reason", required=True)
    b.add_argument("--confirm-history-lost", action="store_true")
    b.add_argument("--anchor-push")
    d = sub.add_parser("rebind")
    d.add_argument("--log", required=True)
    d.add_argument("--state", required=True)
    d.add_argument("--anchor", required=True)
    d.add_argument("--by", required=True)
    d.add_argument("--reason", required=True)
    d.add_argument("--anchor-push")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    return {"run": cmd_run, "ack": cmd_ack, "verify": cmd_verify,
            "rebaseline": cmd_rebaseline, "rebind": cmd_rebind}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
