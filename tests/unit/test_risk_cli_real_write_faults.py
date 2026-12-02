"""T12 end to end with REAL write faults, through the real entry point (`python -m governance.risk_cli`).

1. Disk full in the middle of a record: the child runs with RLIMIT_FSIZE just above the current log
   size (and SIGXFSZ ignored), so the kernel performs a SHORT write, as on a full disk. No root needed.
2. A torn tail left by a writer killed in the middle of a record (see test_audit_crash_kill.py).

In both cases nothing may be served: exit 20, `var none`, STATE TRIPPED; and a later run on the torn
log must refuse again without writing anything on top of the broken record."""
import json, os, pathlib, resource, signal, subprocess, sys
import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from governance import audit

LOSSES = "".join(f"{x}\n" for x in range(1, 101))


def risk_run(tmp, log, state, fsize=None):
    losses = tmp / "losses.txt"
    losses.write_text(LOSSES)

    def limit():
        if fsize is not None:
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
    p = subprocess.run([sys.executable, "-m", "governance.risk_cli", "run", "--losses", str(losses),
                        "--alpha", "0.95", "--log", str(log), "--state", str(state)],
                       cwd=REPO, capture_output=True, text=True, preexec_fn=limit, timeout=120)
    return p.returncode, p.stdout, p.stderr


def state_of(state):
    return json.loads(state.read_text())["state"]


def assert_refused(rc, out, err, state):
    assert rc == 20, (rc, out, err)
    assert "var none" in out and "var 95.0" not in out and "head " not in out, out
    assert state_of(state) == "TRIPPED"


def test_disk_full_short_write_then_the_torn_log_keeps_refusing(tmp_path):
    log, state = tmp_path / "audit.jsonl", tmp_path / "state.json"
    rc, out, err = risk_run(tmp_path, log, state)
    assert rc == 0 and "var 95.0" in out, (out, err)
    size = log.stat().st_size
    rc, out, err = risk_run(tmp_path, log, state, fsize=size + 40)     # room for 40 bytes only
    assert_refused(rc, out, err, state)
    assert "short write" in err or "audit write failed" in err, err
    torn = log.read_bytes()
    assert len(torn) == size + 40 and not torn.endswith(b"\n")         # the kernel really cut it
    ok, msg = audit.verify_chain(str(log))
    assert not ok and msg.startswith("line 2:"), msg
    rc, out, err = risk_run(tmp_path, log, state)                      # no limit: still refuses
    assert_refused(rc, out, err, state)
    assert log.read_bytes() == torn                                    # nothing written on top


CHILD = r"""
import os, sys, time
sys.path.insert(0, sys.argv[2])
from governance import audit
audit.append(sys.argv[1], {"kind": "BEFORE"})
real = os.write
def half(fd, data):
    real(fd, data[: len(data) // 2]); sys.stdout.write("MID\n"); sys.stdout.flush(); time.sleep(60)
os.write = half
audit.append(sys.argv[1], {"kind": "CUT"})
"""


def test_torn_tail_from_a_killed_writer_is_refused(tmp_path):
    log, state = tmp_path / "audit.jsonl", tmp_path / "state.json"
    p = subprocess.Popen([sys.executable, "-c", CHILD, str(log), str(REPO)],
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "MID\n"
    finally:
        p.kill()
        p.wait(timeout=30)
    torn = log.read_bytes()
    assert not torn.endswith(b"\n")
    rc, out, err = risk_run(tmp_path, log, state)
    assert_refused(rc, out, err, state)
    assert log.read_bytes() == torn
