from __future__ import annotations
import ctypes, math, os, pathlib, time
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Callable, Optional, Sequence
from governance import audit
from governance.breaker import (Action, BreakerState, Config, HARD_FAULTS,
                                Kind, State, _action, step)

_D = ctypes.c_double
_PD = ctypes.POINTER(_D)

RC_TO_KIND = {1: Kind.NON_FINITE, 2: Kind.INVARIANT_BREACH,
              4: Kind.ABI_MISMATCH, 5: Kind.INVARIANT_BREACH}


def load_lib(path: Optional[str] = None):
    p = path or os.environ.get("WELFORD_LIB") or str(
        pathlib.Path(__file__).resolve().parents[1] / "build" / "libwelford.so")
    lib = ctypes.CDLL(p)
    lib.var_es.argtypes = [_PD, ctypes.c_uint64, _D, _PD, _PD, _PD]
    lib.var_es.restype = ctypes.c_int32
    return lib


@dataclass(frozen=True)
class Result:
    var: Optional[float]
    es: Optional[float]
    state: State
    action: Action
    kind: Optional[Kind]
    latency_ns: int
    note: str = ""


class Engine:
    def __init__(self, audit_path: str, cfg: Config = Config(),
                 soft_ns: int = 1_000_000, hard_ns: int = 10_000_000,
                 clock: Callable[[], int] = time.monotonic_ns, lib=None):
        self.audit_path = audit_path
        self.cfg = cfg
        self.soft_ns = soft_ns
        self.hard_ns = hard_ns
        self.clock = clock
        self.lib = lib or load_lib()
        self.bs = BreakerState()
        self.action = Action.ALLOW
        # In-memory record of audit write failures not yet written to the log (first one + count).
        self._write_failure: Optional[dict] = None

    def _remember_failure(self, now_ns: int, reason: str, lost_kind: str) -> None:
        if self._write_failure is None:
            self._write_failure = {"failed_at_wall_utc": datetime.now(timezone.utc).isoformat(),
                                   "failed_at_monotonic_ns": int(now_ns), "reason": reason,
                                   "lost_event_kind": lost_kind, "failure_count": 1}
        else:
            self._write_failure["failure_count"] += 1

    def _apply(self, kind: Kind, now_ns: int, detail: dict) -> str:
        old = self.bs.state
        self.bs, self.action = step(self.bs, kind, now_ns, self.cfg)
        note = ""
        if self.bs.state is not old or kind in HARD_FAULTS:
            event = {"kind": kind.value, "from": old.value, "to": self.bs.state.value}
            event.update(detail)
            try:
                audit.append(self.audit_path, event)
            except audit.AuditWriteError as e:
                self._remember_failure(now_ns, str(e), kind.value)
                self.bs, self.action = step(self.bs, Kind.AUDIT_WRITE_FAILED, now_ns, self.cfg)
                note = "audit write failed"
        return note

    @property
    def pending_write_failure(self) -> Optional[dict]:
        return self._write_failure

    def restore(self, bs: BreakerState, write_failure: Optional[dict]) -> None:
        """Load persisted state (used by the CLI between processes)."""
        self.bs = bs
        self.action = _action(bs.state)
        self._write_failure = write_failure

    def record(self, event: dict) -> str:
        """Log an event that is not a transition (e.g. one decision). A failed write is treated
        like any audit failure: remembered, breaker -> TRIPPED, returns "audit write failed"."""
        try:
            audit.append(self.audit_path, event)
        except audit.AuditWriteError as e:
            self.note_write_failure(str(e), str(event.get("kind", "RECORD")))
            return "audit write failed"
        return ""

    def note_write_failure(self, reason: str, lost_kind: str) -> None:
        """A write that belongs to the audit trail failed (the record itself, or its anchor):
        remember it for the back-fill and force TRIPPED."""
        now = self.clock()
        self._remember_failure(now, reason, lost_kind)
        self.bs, self.action = step(self.bs, Kind.AUDIT_WRITE_FAILED, now, self.cfg)

    def acknowledge(self, who: str = "operator") -> str:
        if self._write_failure is not None:
            # The log has no record of the failed write (or, after an fsync error, has the line but
            # not its failure; the reason names its seq_id/entry_hash): write it (marked back-filled) BEFORE
            # HUMAN_ACK. If that fails too, stay TRIPPED and write no HUMAN_ACK.
            event = {"kind": Kind.AUDIT_WRITE_FAILED.value, "backfill": True}
            event.update(self._write_failure)
            try:
                audit.append(self.audit_path, event)
            except audit.AuditWriteError as e:
                self._remember_failure(self.clock(), str(e), Kind.AUDIT_WRITE_FAILED.value)
                return "audit write failed"
            self._write_failure = None
        return self._apply(Kind.HUMAN_ACK, self.clock(), {"by": who})

    def evaluate(self, losses: Sequence[float], alpha: float) -> Result:
        if self.bs.state is State.TRIPPED:
            return Result(None, None, self.bs.state, Action.NO_NEW_EXPOSURE, None, 0, "refused: TRIPPED")
        n = len(losses)
        arr = (_D * n)(*losses)
        work = (_D * n)()
        v, e = _D(), _D()
        t0 = self.clock()
        rc = self.lib.var_es(arr, n, alpha, work, ctypes.byref(v), ctypes.byref(e))
        t1 = self.clock()
        lat = t1 - t0
        if rc != 0:
            kind = RC_TO_KIND.get(rc, Kind.INVARIANT_BREACH)
        elif not (math.isfinite(v.value) and math.isfinite(e.value)):
            kind = Kind.NON_FINITE
        elif lat >= self.hard_ns:
            kind = Kind.HARD_DEADLINE
        elif lat >= self.soft_ns:
            kind = Kind.SOFT_SLOW
        else:
            kind = Kind.OK
        note = self._apply(kind, t1, {"rc": int(rc), "latency_ns": int(lat)})
        emit = self.action in (Action.ALLOW, Action.CAP_EXPOSURE)
        return Result(v.value if emit else None, e.value if emit else None,
                      self.bs.state, self.action, kind, lat, note)
