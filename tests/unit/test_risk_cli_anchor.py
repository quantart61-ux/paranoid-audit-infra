"""Task 6 (T11): automatic head anchoring for risk_cli (--anchor FILE on run, ack, verify)."""
import sys, pathlib, json, os
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit, risk_cli

GOOD = "".join(f"{x}\n" for x in range(1, 101))


@pytest.fixture
def env(tmp_path):
    class E:
        losses = tmp_path / "losses.csv"
        log = tmp_path / "audit.jsonl"
        state = tmp_path / "state.json"
        anchor = tmp_path / "anchor.jsonl"
        tmp = tmp_path
    E.losses.write_text(GOOD)
    return E


def cli(capsys, *argv):
    rc = risk_cli.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def run(capsys, e, anchor=True):
    extra = ["--anchor", e.anchor] if anchor else []
    return cli(capsys, "run", "--losses", e.losses, "--alpha", "0.95", "--log", e.log,
               "--state", e.state, *extra)


def ack(capsys, e, by="alice"):
    return cli(capsys, "ack", "--log", e.log, "--state", e.state, "--by", by, "--anchor", e.anchor)


def verify(capsys, e, *more):
    return cli(capsys, "verify", "--log", e.log, "--anchor", e.anchor, *more)


def kinds(log):
    return [orjson.loads(x)["event"]["kind"] for x in pathlib.Path(log).read_bytes().splitlines()]


def st(e):
    return json.loads(pathlib.Path(e.state).read_text())


def anchor_lines(e):
    return [json.loads(x) for x in e.anchor.read_bytes().splitlines()]


def two_runs(capsys, e):
    assert run(capsys, e)[0] == 0
    assert run(capsys, e)[0] == 0


def other_valid_log(path, n):
    for i in range(n):
        audit.append(str(path), {"kind": "OTHER", "i": i})


def test_two_runs_give_two_anchor_lines(capsys, env):
    rc1, out1, _ = run(capsys, env)
    rc2, out2, _ = run(capsys, env)
    assert rc1 == rc2 == 0
    lines = anchor_lines(env)
    assert len(lines) == 2
    assert [l["seq"] for l in lines] == [0, 1]
    assert all(l["log"] == str(env.log.resolve()) and os.path.isabs(l["log"]) for l in lines)
    assert f"head 0 {lines[0]['head']}" in out1 and f"head 1 {lines[1]['head']}" in out2
    assert (lines[1]["seq"], lines[1]["head"]) == audit.head(str(env.log))
    assert (env.anchor.stat().st_mode & 0o777) == 0o600
    assert verify(capsys, env)[0] == 0


def test_run_without_anchor_does_not_create_one(capsys, env):
    assert run(capsys, env, anchor=False)[0] == 0
    assert not env.anchor.exists()


def test_deleting_log_and_state_is_tripped_with_an_anchor(capsys, env):
    two_runs(capsys, env)
    env.log.unlink()
    env.state.unlink()
    rc, out, err = run(capsys, env)
    assert rc == 20 and "head" not in out and "var 95.0" not in out and "var none" in out
    assert "state TRIPPED" in out and st(env)["state"] == "TRIPPED"
    assert kinds(env.log)[0] == "ANCHOR_MISMATCH"
    assert len(anchor_lines(env)) == 2                    # nothing new is anchored after a mismatch
    rc, out, _ = run(capsys, env)                         # and it stays refused
    assert rc == 20 and "var 95.0" not in out


def test_residual_without_anchor_deleting_both_is_a_fresh_normal(capsys, env):
    assert run(capsys, env, anchor=False)[0] == 0
    env.log.unlink()
    env.state.unlink()
    rc, out, _ = run(capsys, env, anchor=False)
    assert rc == 0 and "state NORMAL" in out


def test_deleting_only_the_log_is_tripped(capsys, env):
    two_runs(capsys, env)
    env.log.unlink()
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var 95.0" not in out


def test_truncated_tail_is_tripped(capsys, env):
    for _ in range(3):
        assert run(capsys, env)[0] == 0
    lines = env.log.read_bytes().splitlines(keepends=True)
    env.log.write_bytes(b"".join(lines[:-1]))
    assert audit.verify_chain(str(env.log))[0]            # a bare chain does not see it
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "head" not in out and "var 95.0" not in out
    assert "ANCHOR_MISMATCH" in kinds(env.log)


def test_replaced_by_another_valid_log_is_tripped(capsys, env):
    two_runs(capsys, env)
    env.log.unlink()
    other_valid_log(env.log, 6)                           # longer, valid chain, other history
    assert audit.verify_chain(str(env.log))[0]
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var 95.0" not in out and "head" not in out
    assert "ANCHOR_MISMATCH" in kinds(env.log)


def test_edit_inside_the_anchored_prefix_is_tripped(capsys, env):
    for _ in range(3):
        assert run(capsys, env)[0] == 0
    lines = env.log.read_bytes().splitlines(keepends=True)
    lines[0] = lines[0].replace(b'"n":100', b'"n":101', 1)
    env.log.write_bytes(b"".join(lines))
    assert run(capsys, env)[0] == 20


def test_log_longer_than_the_anchor_is_fine(capsys, env):
    two_runs(capsys, env)
    audit.append(str(env.log), {"kind": "SOMETHING_ELSE"})   # a writer that does not anchor
    rc, out, _ = run(capsys, env)
    assert rc == 0 and "var 95.0" in out
    assert [l["seq"] for l in anchor_lines(env)] == [0, 1, 3]
    assert verify(capsys, env)[0] == 0


@pytest.mark.parametrize("raw", [b"garbage\n", b"\n", b'{"seq":0',
                                 b'{"seq":0,"head":"x","log":"/x"}\n'])
def test_corrupt_anchor_is_tripped_never_skipped(capsys, env, raw):
    assert run(capsys, env)[0] == 0
    with open(env.anchor, "ab") as f:
        f.write(raw)
    before = env.anchor.read_bytes()
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "head" not in out and "var 95.0" not in out and "state TRIPPED" in out
    assert "ANCHOR_UNUSABLE" in kinds(env.log)
    assert env.anchor.read_bytes() == before
    assert st(env)["state"] == "TRIPPED"


def test_corrupt_anchor_with_a_fresh_log_is_still_tripped(capsys, env):
    env.anchor.write_bytes(b"\x00\xff garbage\n")
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var 95.0" not in out


def test_unreadable_anchor_is_tripped(capsys, env):
    assert run(capsys, env)[0] == 0
    env.anchor.unlink()
    env.anchor.mkdir()
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var 95.0" not in out and "head" not in out


def test_anchor_write_failure_is_exit_20_and_no_head(capsys, env):
    env.anchor = env.tmp / "nodir" / "anchor.jsonl"       # parent does not exist
    rc, out, err = run(capsys, env)
    assert rc == 20 and "head" not in out and "var 95.0" not in out and "var none" in out
    assert "state TRIPPED" in out and "anchor" in err
    assert kinds(env.log) == ["RUN"]                      # the log write itself worked
    s = st(env)
    assert s["state"] == "TRIPPED" and s["write_failure"]["failure_count"] >= 1
    (env.tmp / "nodir").mkdir()                           # operator fixes it, then acks
    rc, out, _ = ack(capsys, env)
    assert rc == 0 and "head" in out and "state RECOVERY_PENDING" in out
    assert kinds(env.log) == ["RUN", "AUDIT_WRITE_FAILED", "HUMAN_ACK"]
    assert anchor_lines(env)[-1]["seq"] == 2


def test_anchor_write_failure_injected_after_good_history(capsys, env, monkeypatch):
    assert run(capsys, env)[0] == 0

    def boom(*a, **k):
        raise audit.AuditWriteError("disk full (injected)")
    monkeypatch.setattr(audit, "anchor_append", boom)
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "head" not in out and "var 95.0" not in out and "action ALLOW" not in out
    assert st(env)["state"] == "TRIPPED"


def test_ack_writes_an_anchor_line(capsys, env):
    env.losses.write_text("1\nnan\n3\n")
    assert run(capsys, env)[0] == 20
    n = len(anchor_lines(env))
    rc, out, _ = ack(capsys, env)
    assert rc == 0 and "head" in out and len(anchor_lines(env)) == n + 1
    assert (anchor_lines(env)[-1]["seq"], anchor_lines(env)[-1]["head"]) == audit.head(str(env.log))


def test_ack_refuses_on_anchor_mismatch(capsys, env):
    env.losses.write_text("1\nnan\n3\n")
    assert run(capsys, env)[0] == 20
    env.log.unlink()
    other_valid_log(env.log, 9)
    rc, out, _ = ack(capsys, env)
    assert rc == 20 and "head" not in out and "RECOVERY_PENDING" not in out
    assert "HUMAN_ACK" not in kinds(env.log) and "ANCHOR_MISMATCH" in kinds(env.log)
    assert st(env)["state"] == "TRIPPED"


def test_ack_refuses_on_corrupt_anchor(capsys, env):
    env.losses.write_text("1\nnan\n3\n")
    assert run(capsys, env)[0] == 20
    with open(env.anchor, "ab") as f:
        f.write(b"garbage\n")
    rc, out, _ = ack(capsys, env)
    assert rc == 20 and "HUMAN_ACK" not in kinds(env.log) and st(env)["state"] == "TRIPPED"


def test_ack_anchor_write_failure(capsys, env, monkeypatch):
    env.losses.write_text("1\nnan\n3\n")
    assert run(capsys, env)[0] == 20

    def boom(*a, **k):
        raise audit.AuditWriteError("disk full (injected)")
    monkeypatch.setattr(audit, "anchor_append", boom)
    rc, out, _ = ack(capsys, env)
    assert rc == 20 and "head" not in out and st(env)["state"] == "TRIPPED"


def test_other_logs_in_the_same_anchor_file_are_independent(capsys, env):
    two_runs(capsys, env)
    other = env.tmp / "other.jsonl"
    env2 = type("E2", (), dict(losses=env.losses, log=other, state=env.tmp / "s2.json", anchor=env.anchor))
    assert run(capsys, env2)[0] == 0                       # fresh log: other log's anchors do not apply
    assert run(capsys, env2)[0] == 0
    assert run(capsys, env)[0] == 0
    assert len(anchor_lines(env)) == 5


def test_residual_deleting_log_state_and_anchor_is_a_fresh_normal(capsys, env):
    two_runs(capsys, env)
    for p in (env.log, env.state, env.anchor):
        p.unlink()
    rc, out, _ = run(capsys, env)
    assert rc == 0 and "state NORMAL" in out             # documented limit: same user can delete all three


# ---- verify --anchor ----
def test_verify_anchor_ok_and_longer_log(capsys, env):
    two_runs(capsys, env)
    assert verify(capsys, env)[0] == 0
    audit.append(str(env.log), {"kind": "X"})
    assert verify(capsys, env)[0] == 0


def test_verify_anchor_catches_truncation(capsys, env):
    for _ in range(3):
        assert run(capsys, env)[0] == 0
    lines = env.log.read_bytes().splitlines(keepends=True)
    env.log.write_bytes(b"".join(lines[:-1]))
    assert cli(capsys, "verify", "--log", env.log)[0] == 0      # without --anchor: not seen
    assert verify(capsys, env)[0] == 20


def test_verify_anchor_catches_missing_log(capsys, env):
    two_runs(capsys, env)
    env.log.unlink()
    assert verify(capsys, env)[0] == 20


def test_verify_anchor_catches_replaced_log(capsys, env):
    two_runs(capsys, env)
    env.log.unlink()
    other_valid_log(env.log, 6)
    assert verify(capsys, env)[0] == 20


def test_verify_anchor_checks_every_anchor_line_not_only_the_last(capsys, env):
    for _ in range(3):
        assert run(capsys, env)[0] == 0
    lines = env.anchor.read_bytes().splitlines(keepends=True)
    d = json.loads(lines[0])
    d["head"] = "f" * 64
    lines[0] = (json.dumps(d, sort_keys=True, separators=(",", ":")) + "\n").encode()
    env.anchor.write_bytes(b"".join(lines))
    assert verify(capsys, env)[0] == 20


@pytest.mark.parametrize("raw", [b"garbage\n", b'{"seq":0'])
def test_verify_anchor_corrupt_anchor(capsys, env, raw):
    two_runs(capsys, env)
    with open(env.anchor, "ab") as f:
        f.write(raw)
    assert verify(capsys, env)[0] == 20


def test_verify_anchor_missing_file_or_no_lines_for_this_log(capsys, env):
    two_runs(capsys, env)
    env.anchor.rename(env.tmp / "moved.jsonl")
    rc, _, err = verify(capsys, env)
    assert rc == 20 and "not found" in err                 # asked to check against a file that is not there
    env.anchor.write_bytes(b"")
    assert verify(capsys, env)[0] == 20                    # nothing anchors this log: not a verification


def test_verify_anchor_still_runs_the_chain_check_and_expect_head(capsys, env):
    two_runs(capsys, env)
    assert verify(capsys, env, "--expect-head", "0" * 64)[0] == 20
    raw = bytearray(env.log.read_bytes())
    raw[20] ^= 1
    env.log.write_bytes(bytes(raw))
    assert verify(capsys, env)[0] == 20


def test_anchor_is_wired_through_the_module_entry_point(env):
    import subprocess
    root = pathlib.Path(__file__).resolve().parents[2]
    base = [sys.executable, "-m", "governance.risk_cli"]
    p = subprocess.run(base + ["run", "--losses", str(env.losses), "--alpha", "0.95", "--log", str(env.log),
                               "--state", str(env.state), "--anchor", str(env.anchor)],
                       cwd=root, capture_output=True, text=True)
    assert p.returncode == 0 and env.anchor.read_bytes().count(b"\n") == 1, p
    p = subprocess.run(base + ["verify", "--log", str(env.log), "--anchor", str(env.anchor)],
                       cwd=root, capture_output=True, text=True)
    assert p.returncode == 0, p
