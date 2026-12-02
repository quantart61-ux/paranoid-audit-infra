"""T14, process-crash part: kill an audit writer with SIGKILL and check what is left on disk.
This simulates a PROCESS crash (the page cache survives). It does NOT simulate a power loss.

Invariants after every kill:
  1. verify_chain is ok (and the file ends with 0x0A), or it fails only on the LAST line;
  2. every record that append() reported as written before the kill is in the log, unchanged;
  3. if the tail is torn, the next append() raises AuditWriteError and writes nothing (fail-closed),
     and verify_chain still does not report ok.

Two ways to kill:
  - at random moments (realistic timing; a torn tail is rare because a write is short);
  - exactly in the middle of a record: in the child, os.write is wrapped to write the first half,
    tell the parent "MID", and wait. The bytes left on disk are a prefix of the line, the same as a
    partial write by the kernel. Deterministic, so the torn-tail path is always exercised."""
import os, pathlib, random, signal, subprocess, sys, threading, time
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from governance import audit

REPO = pathlib.Path(__file__).resolve().parents[2]
CHILD = r"""
import os, sys, time
sys.path.insert(0, sys.argv[2])
from governance import audit
mode, n_clean = sys.argv[3], int(sys.argv[4])
if mode == "mid":
    real_write, count = os.write, [0]
    def half_write(fd, data):
        count[0] += 1
        if count[0] <= n_clean:                 # the first records are written whole
            return real_write(fd, data)
        k = real_write(fd, data[: len(data) // 2])
        sys.stdout.write("MID\n"); sys.stdout.flush()
        time.sleep(60)                          # killed here
        return k
    os.write = half_write
pad = "x" * (1 << 16)
i = 0
while True:
    rec = audit.append(sys.argv[1], {"kind": "CRASH_TEST", "i": i, "pad": pad})
    sys.stdout.write(f"{rec['seq_id']} {rec['entry_hash']}\n"); sys.stdout.flush()
    i += 1
"""


def _start(log, mode, n_clean=0):
    p = subprocess.Popen([sys.executable, "-c", CHILD, str(log), str(REPO), mode, str(n_clean)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p._seen = {}
    p._watchdog = threading.Timer(20, p.kill)      # a test must end even if the child never reaches MID
    p._watchdog.start()
    return p


def _finish(p):
    p._watchdog.cancel()
    p.send_signal(signal.SIGKILL)
    out, err = p.communicate(timeout=30)
    assert p.returncode == -signal.SIGKILL, err
    return p._seen | {int(s): h for s, h in (l.split() for l in out.splitlines() if l.strip() and l != "MID")}


def _last_line_no(data: bytes) -> int:
    return data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)


def _records(path):
    out = {}
    with open(path, "rb") as f:
        for line in f:
            if not line.endswith(b"\n"):
                break
            try:
                body, h = audit.split_line(line)
                out[audit.parse_body(body)["seq_id"]] = h
            except ValueError:
                break
    return out


def _check(log, reported) -> bool:
    """Assert the three invariants; return True if the tail was torn."""
    if not log.exists():
        assert not reported
        return False
    on_disk = _records(log)
    for seq, h in reported.items():                                     # 2
        assert on_disk.get(seq) == h, f"reported seq {seq} missing or changed"
    ok, msg = audit.verify_chain(str(log))
    data = log.read_bytes()
    if ok:                                                              # 1 (clean case)
        assert data.endswith(b"\n") or not data, "verify ok on a torn tail"
        return False
    last = _last_line_no(data)                                          # 1 (torn case)
    assert msg.startswith(f"line {last}:"), f"damage not at the last line ({last}): {msg}"
    size = len(data)                                                    # 3
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(log), {"kind": "AFTER_CRASH"})
    assert log.stat().st_size == size
    assert not audit.verify_chain(str(log))[0]
    return True


def test_sigkill_in_the_middle_of_a_record(tmp_path):
    for n_clean in (0, 1, 5):
        log = tmp_path / f"mid{n_clean}.jsonl"
        p = _start(log, "mid", n_clean)
        while (line := p.stdout.readline()) != "MID\n":   # whole records first, then the half one
            assert line, "child ended before MID"
            seq, h = line.split()
            p._seen[int(seq)] = h
        reported = _finish(p)
        assert len(reported) == n_clean, (n_clean, reported)
        assert _check(log, reported), f"n_clean={n_clean}: the tail should be torn"


def test_sigkill_at_random_moments(tmp_path):
    rng = random.Random(14)
    clean = torn = 0
    for n in range(10):
        log = tmp_path / f"rnd{n}.jsonl"
        p = _start(log, "random")
        time.sleep(rng.uniform(0.05, 0.3))
        if _check(log, _finish(p)):
            torn += 1
        else:
            clean += 1
    assert clean >= 1, f"clean={clean} torn={torn}"
