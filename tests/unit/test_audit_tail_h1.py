"""H1: a torn or undecodable last line must raise AuditWriteError (never a raw decode error),
the log must stay untouched, and the engine must trip with AUDIT_WRITE_FAILED."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import pytest
from governance import audit
from governance.breaker import Action, Config, State
from governance.engine import Engine
from test_engine import Clk, GOOD


def good_log(p, n=2):
    for i in range(n):
        audit.append(str(p), {"e": i})
    return p.read_bytes()


TORN = {
    "cut_mid_json": lambda b: b[:-10],                 # no final 0x0A
    "no_newline_at_end": lambda b: b[:-1],
    "garbage_with_newline": lambda b: b + b"{not json\n",
    "utf8_cut_no_newline": lambda b: b + '{"a":"é'.encode()[:-1],   # cut inside 2-byte char
    "extra_byte_after_valid_record": lambda b: b + b"x",   # valid record, then 1 stray byte
    "invalid_utf8_with_newline": lambda b: b + b'{"a":"\xc3("}\n',
}


@pytest.mark.parametrize("name", sorted(TORN))
def test_append_and_head_raise_audit_write_error(tmp_path, name):
    p = tmp_path / "a.jsonl"
    bad = TORN[name](good_log(p))
    p.write_bytes(bad)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), {"e": 99})
    with pytest.raises(audit.AuditWriteError):
        audit.head(str(p))
    assert p.read_bytes() == bad          # never repaired, never extended


def test_engine_trips_on_torn_tail_and_leaves_log_alone(tmp_path):
    p = tmp_path / "a.jsonl"
    bad = good_log(p)[:-10]
    p.write_bytes(bad)
    clk = Clk()
    eng = Engine(str(p), cfg=Config(window_m=3, slow_n=1, clean_k=2),
                 soft_ns=100, hard_ns=1000, clock=clk)
    clk.tick = 200                         # soft slow -> state change -> audit write -> fails
    r = eng.evaluate(GOOD, 0.95)
    assert r.state is State.TRIPPED and r.var is None
    assert r.action is Action.NO_NEW_EXPOSURE and "audit" in r.note
    assert p.read_bytes() == bad
