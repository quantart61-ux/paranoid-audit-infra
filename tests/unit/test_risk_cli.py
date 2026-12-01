import sys, pathlib, io, json, fcntl, os, subprocess, re
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit, risk_cli
from governance.breaker import Action, BreakerState, Config, Kind, State
from governance.engine import Engine

ROOT = pathlib.Path(__file__).resolve().parents[2]
GOOD = "".join(f"{x}\n" for x in range(1, 101))
HEAD_RE = re.compile(r"^head (\d+) ([0-9a-f]{64})$", re.M)


@pytest.fixture
def env(tmp_path):
    class E:
        losses = tmp_path / "losses.csv"
        log = tmp_path / "audit.jsonl"
        state = tmp_path / "state.json"
        tmp = tmp_path
    E.losses.write_text(GOOD)
    return E


def cli(capsys, *argv):
    rc = risk_cli.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def run(capsys, e, losses=None, alpha="0.95"):
    return cli(capsys, "run", "--losses", losses or e.losses, "--alpha", alpha,
               "--log", e.log, "--state", e.state)


def events(log):
    return [orjson.loads(x)["event"] for x in pathlib.Path(log).read_bytes().splitlines()]


def st(e):
    return json.loads(pathlib.Path(e.state).read_text())


def trip(capsys, e):
    e.losses.write_text("1\nnan\n3\n")
    assert run(capsys, e)[0] == 20
    e.losses.write_text(GOOD)


def test_green_path(capsys, env):
    rc, out, err = run(capsys, env)
    assert rc == 0, (out, err)
    assert "var 95.0" in out and "state NORMAL" in out and "action ALLOW" in out
    m = HEAD_RE.search(out)
    assert m and (int(m[1]), m[2]) == audit.head(str(env.log))
    assert audit.verify_chain(str(env.log), m[2])[0]
    ev = events(env.log)
    assert [x["kind"] for x in ev] == ["RUN"] and ev[0]["n"] == 100 and ev[0]["var"] == 95.0
    assert st(env)["state"] == "NORMAL"


def test_stdin(capsys, env, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(GOOD.encode())))
    rc, out, _ = cli(capsys, "run", "--losses", "-", "--alpha", "0.95", "--log", env.log, "--state", env.state)
    assert rc == 0 and "var 95.0" in out


def test_nan_trips_and_exits_20(capsys, env):
    env.losses.write_text("1\nnan\n3\n")
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "state TRIPPED" in out and "action NO_NEW_EXPOSURE" in out
    assert "var none" in out and "es none" in out
    assert st(env)["state"] == "TRIPPED"
    kinds = [x["kind"] for x in events(env.log)]
    assert kinds[0] == "NON_FINITE" and kinds[-1] == "RUN"
    assert audit.verify_chain(str(env.log))[0]


@pytest.mark.parametrize("bad", [b"abc", b"1_0", b"", b"inf", b"-inf", b"1e999", b"1,2", b'"5"',
                                 b"loss", b"0x10", b"\xff\xfe"])
def test_bad_line_is_not_skipped_and_trips(capsys, env, bad):
    env.losses.write_bytes(GOOD.encode() + bad + b"\n")
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "state TRIPPED" in out and "var none" in out
    if bad not in (b"inf", b"-inf", b"1e999"):
        assert "bad_lines 1" in out


def test_empty_input_is_refused(capsys, env):
    env.losses.write_bytes(b"")
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var none" in out


@pytest.mark.parametrize("content", [b"\x00\xff garbage", b"", b"{", b"[]", b"{}", b"null",
                                     b'{"v":1,"state":"BOGUS","recent":[],"clean_streak":0,"last_change_ns":0,"write_failure":null}',
                                     b'{"v":1,"state":"NORMAL","recent":[1],"clean_streak":0,"last_change_ns":0,"write_failure":null}',
                                     b'{"v":1,"state":"NORMAL","recent":[],"clean_streak":true,"last_change_ns":0,"write_failure":null}',
                                     b'{"v":1,"state":"NORMAL","recent":[],"clean_streak":0,"last_change_ns":0}',
                                     b'{"v":2,"state":"NORMAL","recent":[],"clean_streak":0,"last_change_ns":0,"write_failure":null}',
                                     b'{"v":1,"state":"NORMAL","state":"NORMAL","recent":[],"clean_streak":0,"last_change_ns":0,"write_failure":null}',
                                     b'{"v":1,"state":"NORMAL","recent":[],"clean_streak":NaN,"last_change_ns":0,"write_failure":null}'])
def test_corrupt_state_is_tripped_not_reset(capsys, env, content):
    env.state.write_bytes(content)
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "state TRIPPED" in out and "var none" in out
    assert st(env)["state"] == "TRIPPED"
    assert "STATE_UNREADABLE" in [x["kind"] for x in events(env.log)]


def test_unreadable_state_directory_is_refused(capsys, env):
    env.state.mkdir()
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var 95.0" not in out


def test_state_survives_two_runs(capsys, env):
    trip(capsys, env)
    rc, out, _ = run(capsys, env)           # good data, but the breaker stays TRIPPED
    assert rc == 20 and "state TRIPPED" in out and "var none" in out
    assert st(env)["state"] == "TRIPPED"


def test_ack_then_recovery_counts_across_processes(capsys, env):
    trip(capsys, env)
    rc, out, _ = cli(capsys, "ack", "--log", env.log, "--state", env.state, "--by", "alice")
    assert rc == 0 and "state RECOVERY_PENDING" in out and HEAD_RE.search(out)
    assert st(env)["state"] == "RECOVERY_PENDING"
    ack = [x for x in events(env.log) if x["kind"] == "HUMAN_ACK"]
    assert len(ack) == 1 and ack[0]["by"] == "alice" and ack[0]["to"] == "RECOVERY_PENDING"
    for i in range(4):                       # clean_k = 5: four clean runs stay pending
        rc, out, _ = run(capsys, env)
        assert rc == 20 and "state RECOVERY_PENDING" in out, i
        assert st(env)["clean_streak"] == i + 1
    rc, out, _ = run(capsys, env)            # fifth clean run: NORMAL, value served
    assert rc == 0 and "state NORMAL" in out and "var 95.0" in out
    assert audit.verify_chain(str(env.log))[0]


def test_ack_when_not_tripped_is_refused(capsys, env):
    assert run(capsys, env)[0] == 0
    before = env.state.read_bytes()
    rc, _, err = cli(capsys, "ack", "--log", env.log, "--state", env.state, "--by", "bob")
    assert rc == 2 and "not TRIPPED" in err and env.state.read_bytes() == before
    assert "HUMAN_ACK" not in [x["kind"] for x in events(env.log)]


def test_degraded_exits_10_and_state_is_kept(capsys, env):
    risk_cli.save_state(str(env.state), BreakerState(State.DEGRADED, (True, True, True), 2, 7), None)
    rc, out, _ = run(capsys, env)
    assert rc == 10 and "action CAP_EXPOSURE" in out and "var 95.0" in out
    s = st(env)
    assert s["state"] == "DEGRADED" and s["clean_streak"] == 3 and s["recent"] == [True, True, True, False]


def test_state_roundtrip(env):
    bs = BreakerState(State.DEGRADED, (True, False, True), 3, 123456789012345678)
    wf = {"failed_at_wall_utc": "x", "failed_at_monotonic_ns": 5, "reason": "r",
          "lost_event_kind": "OK", "failure_count": 2}
    risk_cli.save_state(str(env.state), bs, wf)
    assert risk_cli.load_state(str(env.state)) == (bs, wf, None)
    assert risk_cli.load_state(str(env.tmp / "missing.json")) == (BreakerState(), None, None)


def test_state_write_is_atomic(env, monkeypatch):
    risk_cli.save_state(str(env.state), BreakerState(), None)
    old = env.state.read_bytes()

    def boom(fd):
        raise OSError("disk")
    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(risk_cli.StateError):
        risk_cli.save_state(str(env.state), BreakerState(State.TRIPPED), None)
    assert env.state.read_bytes() == old
    assert sorted(p.name for p in env.tmp.iterdir() if p.name.startswith("state")) == ["state.json"]


def test_state_lock_busy_is_refused(capsys, env):
    fd = os.open(str(env.state) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        rc, out, err = run(capsys, env)
    finally:
        os.close(fd)
    assert rc == 20 and "var 95.0" not in out and "busy" in err
    assert not env.log.exists() and not env.state.exists()


def test_log_write_failure_exits_20_without_head_and_keeps_failure(capsys, env):
    bad = env.tmp / "d"
    bad.write_text("i am a file, not a directory")
    env.log = bad / "audit.jsonl"
    rc, out, err = run(capsys, env)
    assert rc == 20 and "head" not in out and "var 95.0" not in out and "var none" in out
    assert "audit write failed" in err
    s = st(env)
    assert s["state"] == "TRIPPED" and s["write_failure"]["failure_count"] >= 1
    rc, out, err = cli(capsys, "ack", "--log", env.log, "--state", env.state, "--by", "carol")
    assert rc == 20 and "head" not in out and st(env)["state"] == "TRIPPED"
    bad.unlink()
    bad.mkdir()                              # operator fixes the directory
    rc, out, err = cli(capsys, "ack", "--log", env.log, "--state", env.state, "--by", "carol")
    assert rc == 0 and HEAD_RE.search(out), (out, err)
    ev = events(env.log)
    assert [x["kind"] for x in ev] == ["AUDIT_WRITE_FAILED", "HUMAN_ACK"] and ev[0]["backfill"] is True
    assert st(env)["write_failure"] is None


def test_log_failure_after_ok_evaluation_is_not_allow(capsys, env):
    env.log = env.tmp / "nodir" / "x" / "audit.jsonl"      # parent does not exist
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "action ALLOW" not in out and "var 95.0" not in out


def test_engine_record_trips_on_failure(tmp_path):
    f = tmp_path / "f"
    f.write_text("x")
    eng = Engine(str(f / "log"))
    assert eng.record({"kind": "RUN"}) == "audit write failed"
    assert eng.bs.state is State.TRIPPED and eng.pending_write_failure["lost_event_kind"] == "RUN"


def test_verify(capsys, env):
    assert run(capsys, env)[0] == 0
    h = audit.head(str(env.log))[1]
    assert cli(capsys, "verify", "--log", env.log)[0] == 0
    assert cli(capsys, "verify", "--log", env.log, "--expect-head", h)[0] == 0
    assert cli(capsys, "verify", "--log", env.log, "--expect-head", "0" * 64)[0] == 20
    raw = bytearray(env.log.read_bytes())
    raw[20] ^= 1
    env.log.write_bytes(bytes(raw))
    assert cli(capsys, "verify", "--log", env.log)[0] == 20
    assert cli(capsys, "verify", "--log", env.tmp / "nope.jsonl")[0] == 20


@pytest.mark.parametrize("alpha", ["0", "1", "-0.5", "1.5", "nan", "inf", "abc"])
def test_bad_alpha_is_usage_error_and_touches_nothing(capsys, env, alpha):
    rc, _, _ = run(capsys, env, alpha=alpha)
    assert rc == 2 and not env.log.exists() and not env.state.exists()


def test_missing_losses_file_is_usage_error(capsys, env):
    rc, _, _ = run(capsys, env, losses=env.tmp / "nope.csv")
    assert rc == 2 and not env.log.exists() and not env.state.exists()


def test_no_command_is_usage_error(capsys):
    assert risk_cli.main([]) == 2
    assert risk_cli.main(["ack", "--log", "l", "--state", "s", "--by", " "]) == 2


def test_module_entry_point_exit_codes(env):
    base = [sys.executable, "-m", "governance.risk_cli", "run", "--alpha", "0.95",
            "--log", str(env.log), "--state", str(env.state), "--losses"]
    p = subprocess.run(base + [str(env.losses)], cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0 and "var 95.0" in p.stdout, p
    env.losses.write_text("nan\n")
    p = subprocess.run(base + [str(env.losses)], cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 20, p
    assert subprocess.run([sys.executable, "-m", "governance.risk_cli"], cwd=ROOT,
                          capture_output=True).returncode == 2


def _boom(*a, **k):
    raise audit.AuditWriteError("disk full (injected)")


def test_log_fails_after_good_history_no_stale_head_no_allow(capsys, env, monkeypatch):
    assert run(capsys, env)[0] == 0                       # the log exists and has a readable head
    monkeypatch.setattr(audit, "append", _boom)
    rc, out, err = run(capsys, env)
    assert rc == 20 and "head" not in out and "var 95.0" not in out and "action ALLOW" not in out
    assert st(env)["state"] == "TRIPPED"


def test_ack_log_failure_after_good_history_prints_no_head(capsys, env, monkeypatch):
    trip(capsys, env)                                     # the log exists and has a readable head
    monkeypatch.setattr(audit, "append", _boom)
    rc, out, err = cli(capsys, "ack", "--log", env.log, "--state", env.state, "--by", "dave")
    assert rc == 20 and "head" not in out and "state TRIPPED" in out
    assert st(env)["state"] == "TRIPPED"


def test_state_save_failure_refuses_even_if_evaluation_was_allow(capsys, env, monkeypatch):
    def nosave(*a, **k):
        raise risk_cli.StateError("cannot save state: injected")
    monkeypatch.setattr(risk_cli, "save_state", nosave)
    rc, out, err = run(capsys, env)
    assert rc == 20 and "var 95.0" not in out and "cannot save state" in err


def test_unreadable_state_file_is_tripped(env, monkeypatch):
    env.state.write_text("{}")
    real = open

    def deny(path, *a, **k):
        if str(path) == str(env.state):
            raise PermissionError("denied (injected)")
        return real(path, *a, **k)
    monkeypatch.setattr(risk_cli, "open", deny, raising=False)
    bs, wf, err = risk_cli.load_state(str(env.state))
    assert bs.state is State.TRIPPED and wf is None and "unreadable" in err


# ---- review F5: a missing STATE with a non-empty LOG means lost state, not a fresh start ----
def test_missing_state_with_nonempty_log_is_tripped_and_needs_ack(capsys, env):
    assert run(capsys, env)[0] == 0
    env.state.unlink()
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "state TRIPPED" in out and "var none" in out
    assert st(env)["state"] == "TRIPPED"
    assert [x["kind"] for x in events(env.log)] == ["RUN", "STATE_MISSING", "RUN"]
    assert audit.verify_chain(str(env.log))[0]
    rc, out, _ = run(capsys, env)                      # stays TRIPPED, no second STATE_MISSING
    assert rc == 20 and [x["kind"] for x in events(env.log)].count("STATE_MISSING") == 1
    rc, out, _ = cli(capsys, "ack", "--log", env.log, "--state", env.state, "--by", "erin")
    assert rc == 0 and "state RECOVERY_PENDING" in out


def test_ack_with_missing_state_and_nonempty_log(capsys, env):
    assert run(capsys, env)[0] == 0
    env.state.unlink()
    rc, out, _ = cli(capsys, "ack", "--log", env.log, "--state", env.state, "--by", "erin")
    assert rc == 0 and "state RECOVERY_PENDING" in out
    assert [x["kind"] for x in events(env.log)] == ["RUN", "STATE_MISSING", "HUMAN_ACK"]


@pytest.mark.parametrize("prepare", ["no_log", "empty_log"])
def test_missing_state_with_empty_or_absent_log_is_normal(capsys, env, prepare):
    if prepare == "empty_log":
        env.log.write_bytes(b"")
    rc, out, _ = run(capsys, env)
    assert rc == 0 and "state NORMAL" in out and "var 95.0" in out
    assert "STATE_MISSING" not in [x["kind"] for x in events(env.log)]


# ---- review F6: RUN record carries the hash of the exact input bytes ----
def test_run_record_has_input_sha256(capsys, env):
    import hashlib
    seen = []
    for text in (GOOD, GOOD + "7\n"):
        env.losses.write_text(text)
        assert run(capsys, env)[0] == 0
        seen.append(events(env.log)[-1]["input_sha256"])
        want = subprocess.run(["sha256sum", str(env.losses)], capture_output=True, text=True).stdout.split()[0]
        assert seen[-1] == want == hashlib.sha256(text.encode()).hexdigest()
    assert seen[0] != seen[1]


def test_input_sha256_covers_bad_bytes_too(capsys, env):
    import hashlib
    raw = GOOD.encode() + b"\xff\xfe\n"
    env.losses.write_bytes(raw)
    assert run(capsys, env)[0] == 20
    assert events(env.log)[-1]["input_sha256"] == hashlib.sha256(raw).hexdigest()


# ---- review F7: Engine.restore keeps .action consistent with the restored state ----
@pytest.mark.parametrize("state,action", [(State.NORMAL, Action.ALLOW), (State.DEGRADED, Action.CAP_EXPOSURE),
                                          (State.TRIPPED, Action.NO_NEW_EXPOSURE),
                                          (State.RECOVERY_PENDING, Action.NO_NEW_EXPOSURE)])
def test_restore_sets_action_from_state(tmp_path, state, action):
    eng = Engine(str(tmp_path / "l.jsonl"))
    eng.restore(BreakerState(state), None)
    assert eng.bs.state is state and eng.action is action
