"""T12/T14: fsync fails with EIO AFTER the whole record was written.

The line is then in the log (with its final 0x0A, so verify_chain accepts it) although the caller
was told the write failed and nothing was served. Measured 2026-12-02 before the fix: the log said
`RUN ... var 95.0 action ALLOW` for a run that printed `var none` and exited 20, and the back-filled
AUDIT_WRITE_FAILED did not say which line was affected. Now the error, and so the back-fill, names
the seq_id and entry_hash of the unconfirmed line."""
import errno, json, os, pathlib, stat, subprocess, sys
import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from governance import audit

WRAP = r"""
import errno, os, runpy, stat, sys
sys.path.insert(0, sys.argv[2])
log = os.path.abspath(sys.argv[1]); real = os.fsync
def fsync(fd):
    st = os.fstat(fd)
    if stat.S_ISREG(st.st_mode) and os.path.exists(log) and os.path.samestat(st, os.stat(log)):
        raise OSError(errno.EIO, "injected EIO")
    return real(fd)
os.fsync = fsync
sys.argv = ["risk_cli"] + sys.argv[3:]
runpy.run_module("governance.risk_cli", run_name="__main__")
"""


def _lines(log):
    return [json.loads(l) for l in log.read_text().splitlines()]


def test_append_names_the_unconfirmed_line(tmp_path, monkeypatch):
    log = tmp_path / "a.jsonl"
    audit.append(str(log), {"kind": "FIRST"})
    real = os.fsync

    def eio(fd):
        if stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EIO, "injected EIO")
        return real(fd)
    monkeypatch.setattr(os, "fsync", eio)
    with pytest.raises(audit.AuditWriteError) as ei:
        audit.append(str(log), {"kind": "SECOND"})
    last = _lines(log)[-1]
    assert last["event"] == {"kind": "SECOND"}                    # the line IS in the log
    msg = str(ei.value)
    assert f"seq_id {last['seq_id']}" in msg and last["entry_hash"] in msg, msg
    assert "not confirmed" in msg.lower(), msg


def test_risk_cli_backfill_points_at_the_unserved_run(tmp_path):
    log, state, losses = tmp_path / "a.jsonl", tmp_path / "s.json", tmp_path / "l.txt"
    losses.write_text("".join(f"{x}\n" for x in range(1, 101)))
    args = ["run", "--losses", str(losses), "--alpha", "0.95", "--log", str(log), "--state", str(state)]
    ok = subprocess.run([sys.executable, "-m", "governance.risk_cli", *args], cwd=REPO,
                        capture_output=True, text=True, timeout=120)
    assert ok.returncode == 0 and "var 95.0" in ok.stdout, ok
    bad = subprocess.run([sys.executable, "-c", WRAP, str(log), str(REPO), *args], cwd=REPO,
                         capture_output=True, text=True, timeout=120)
    assert bad.returncode == 20 and "var none" in bad.stdout, bad       # nothing served
    unserved = _lines(log)[-1]
    assert unserved["event"]["kind"] == "RUN" and unserved["event"]["action"] == "ALLOW"
    ack = subprocess.run([sys.executable, "-m", "governance.risk_cli", "ack", "--log", str(log),
                          "--state", str(state), "--by", "test"], cwd=REPO,
                         capture_output=True, text=True, timeout=120)
    assert ack.returncode == 0, ack
    back = [r for r in _lines(log) if r["event"].get("backfill")]
    assert len(back) == 1
    reason = back[0]["event"]["reason"]
    assert f"seq_id {unserved['seq_id']}" in reason and unserved["entry_hash"] in reason, reason
