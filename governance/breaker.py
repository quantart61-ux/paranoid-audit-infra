from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Tuple


class State(str, Enum):
    NORMAL = "NORMAL"
    DEGRADED = "DEGRADED"
    TRIPPED = "TRIPPED"
    RECOVERY_PENDING = "RECOVERY_PENDING"


class Action(str, Enum):
    ALLOW = "ALLOW"
    CAP_EXPOSURE = "CAP_EXPOSURE"
    NO_NEW_EXPOSURE = "NO_NEW_EXPOSURE"


class Kind(str, Enum):
    OK = "OK"
    SOFT_SLOW = "SOFT_SLOW"
    HARD_DEADLINE = "HARD_DEADLINE"
    NON_FINITE = "NON_FINITE"
    INVARIANT_BREACH = "INVARIANT_BREACH"
    ABI_MISMATCH = "ABI_MISMATCH"
    AUDIT_WRITE_FAILED = "AUDIT_WRITE_FAILED"
    HUMAN_ACK = "HUMAN_ACK"


HARD_FAULTS = {Kind.HARD_DEADLINE, Kind.NON_FINITE, Kind.INVARIANT_BREACH,
               Kind.ABI_MISMATCH, Kind.AUDIT_WRITE_FAILED}


@dataclass(frozen=True)
class Config:
    window_m: int = 10
    slow_n: int = 3
    clean_k: int = 5


@dataclass(frozen=True)
class BreakerState:
    state: State = State.NORMAL
    recent: Tuple[bool, ...] = field(default_factory=tuple)
    clean_streak: int = 0
    last_change_ns: int = 0


def _action(s: State) -> Action:
    return {State.NORMAL: Action.ALLOW, State.DEGRADED: Action.CAP_EXPOSURE,
            State.TRIPPED: Action.NO_NEW_EXPOSURE,
            State.RECOVERY_PENDING: Action.NO_NEW_EXPOSURE}[s]


def step(bs: BreakerState, kind: Kind, now_ns: int, cfg: Config = Config()):
    """Pure function: (state, event, now_ns) -> (new state, action)."""
    cur = bs.state

    if kind in HARD_FAULTS:
        change = bs.last_change_ns if cur is State.TRIPPED else now_ns
        return BreakerState(State.TRIPPED, (), 0, change), _action(State.TRIPPED)

    if cur is State.TRIPPED:
        if kind is Kind.HUMAN_ACK:
            return BreakerState(State.RECOVERY_PENDING, (), 0, now_ns), _action(State.RECOVERY_PENDING)
        return bs, _action(cur)

    if kind is Kind.HUMAN_ACK:
        return bs, _action(cur)

    slow = kind is Kind.SOFT_SLOW
    recent = (bs.recent + (slow,))[-cfg.window_m:]
    streak = 0 if slow else bs.clean_streak + 1

    if cur is State.RECOVERY_PENDING:
        if slow:
            return BreakerState(State.TRIPPED, (), 0, now_ns), _action(State.TRIPPED)
        if streak >= cfg.clean_k:
            return BreakerState(State.NORMAL, (), 0, now_ns), _action(State.NORMAL)
        return BreakerState(cur, recent, streak, bs.last_change_ns), _action(cur)

    if cur is State.NORMAL:
        if sum(recent) >= cfg.slow_n:
            return BreakerState(State.DEGRADED, recent, 0, now_ns), _action(State.DEGRADED)
        return BreakerState(cur, recent, streak, bs.last_change_ns), _action(cur)

    if streak >= cfg.clean_k:
        return BreakerState(State.NORMAL, (), 0, now_ns), _action(State.NORMAL)
    return BreakerState(cur, recent, streak, bs.last_change_ns), _action(cur)
