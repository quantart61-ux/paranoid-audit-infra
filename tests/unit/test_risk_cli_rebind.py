"""Task 10 (T11 recovery): `risk_cli rebind` moves a bound STATE to another anchor file."""
import sys, pathlib, json, os, shutil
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
        new = tmp_path / "new-anchor.jsonl"
        tmp = tmp_path
    E.losses.write_text(GOOD)
    return E


def cli(capsys, *argv):
    rc = risk_cli.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def run(capsys, e, anchor=None):
    return cli(capsys, "run", "--losses", e.losses, "--alpha", "0.95", "--log", e.log,
               "--state", e.state, "--anchor", anchor or e.anchor)


def rebind(capsys, e, new="default", by="bob", reason="anchor moved"):
    n = e.new if new == "default" else new
    return cli(capsys, "rebind", "--log", e.log, "--state", e.state, "--anchor", n,
               "--by", by, "--reason", reason)


def st(e):
    return json.loads(pathlib.Path(e.state).read_text())


def recs(path):
    return [orjson.loads(x) for x in pathlib.Path(path).read_bytes().splitlines()]


def snap(e):
    files = tuple(p.read_bytes() if p.exists() else None for p in (e.log, e.state, e.anchor, e.new))
    return files, tuple(sorted(p.name for p in e.tmp.iterdir() if not p.name.endswith(".lock")))


def ready(capsys, e):
    """Two anchored runs; NEW is a copy of the anchor file."""
    assert run(capsys, e)[0] == 0 and run(capsys, e)[0] == 0
    shutil.copy(e.anchor, e.new)


def test_happy_path(capsys, env):
    ready(capsys, env)
    old_anchor = env.anchor.read_bytes()
    n_before = len(recs(env.log))
    rc, out, err = rebind(capsys, env, by="bob", reason="moved to /safe")
    assert rc == 0, err
    r = recs(env.log)
    assert len(r) == n_before + 1
    assert r[-1]["event"] == {"kind": "REBIND", "by": "bob", "reason": "moved to /safe",
                              "old": os.path.realpath(env.anchor), "new": os.path.realpath(env.new)}
    last = json.loads(env.new.read_bytes().splitlines()[-1])
    assert last == {"log": os.path.realpath(env.log), "seq": r[-1]["seq_id"], "head": r[-1]["entry_hash"]}
    assert out.strip().endswith(f"head {r[-1]['seq_id']} {r[-1]['entry_hash']}") or r[-1]["entry_hash"] in out
    assert st(env)["anchor"] == os.path.realpath(env.new)
    assert env.anchor.read_bytes() == old_anchor                 # the old anchor is not touched


def test_after_rebind_the_new_anchor_is_enforced_and_the_old_one_refused(capsys, env):
    ready(capsys, env)
    assert rebind(capsys, env)[0] == 0
    before = snap(env)
    rc, out, err = run(capsys, env, anchor=env.anchor)
    assert rc == 2 and os.path.realpath(env.new) in err and snap(env) == before
    rc, out, err = run(capsys, env, anchor=env.new)
    assert rc == 0, err
    assert cli(capsys, "verify", "--log", env.log, "--anchor", env.new)[0] == 0


def test_a_stale_copy_of_the_anchor_is_enough_when_the_log_only_grew(capsys, env):
    ready(capsys, env)
    assert run(capsys, env)[0] == 0                              # log now longer than NEW's last line
    assert rebind(capsys, env)[0] == 0


def test_keeps_the_state_of_the_breaker(capsys, env):
    ready(capsys, env)
    before = {k: v for k, v in st(env).items() if k != "anchor"}
    assert rebind(capsys, env)[0] == 0
    assert {k: v for k, v in st(env).items() if k != "anchor"} == before


# ---- refusals: exit 2, nothing written (also not in NEW) ---------------------------------------

def test_refused_when_state_is_not_bound(capsys, env):
    assert cli(capsys, "run", "--losses", env.losses, "--alpha", "0.95", "--log", env.log,
               "--state", env.state)[0] == 0
    assert "anchor" not in st(env)
    shutil.copy(env.log, env.new)
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "not bound" in err and snap(env) == before


def test_refused_when_state_is_missing_or_corrupt(capsys, env):
    ready(capsys, env)
    env.state.write_text("{nope")
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "unusable" in err and snap(env) == before
    env.state.unlink()
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "does not exist" in err and snap(env) == before


def test_refused_when_new_is_the_bound_anchor(capsys, env):
    ready(capsys, env)
    before = snap(env)
    rc, _, err = rebind(capsys, env, new=env.anchor)
    assert rc == 2 and "already bound" in err and snap(env) == before


def test_refused_when_new_does_not_exist(capsys, env):
    ready(capsys, env)
    env.new.unlink()
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "no line for this log" in err and snap(env) == before and not env.new.exists()


def test_refused_when_new_has_no_line_for_this_log(capsys, env):
    ready(capsys, env)
    other = {"log": os.path.realpath(env.tmp / "other"), "seq": 0, "head": "a" * 64}
    env.new.write_text(json.dumps(other, sort_keys=True, separators=(",", ":")) + "\n")
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "no line for this log" in err and snap(env) == before


def test_refused_when_new_is_an_empty_file(capsys, env):
    ready(capsys, env)
    env.new.write_bytes(b"")
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "no line for this log" in err and snap(env) == before


def test_refused_when_the_log_does_not_match_the_last_line_of_new(capsys, env):
    ready(capsys, env)
    ls = env.new.read_bytes().splitlines(keepends=True)
    d = json.loads(ls[-1])
    d["head"] = "f" * 64
    ls[-1] = json.dumps(d, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    env.new.write_bytes(b"".join(ls))
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "does not match" in err and snap(env) == before


def test_an_edited_older_line_of_new_is_refused_as_not_a_faithful_copy(capsys, env):
    ready(capsys, env)
    ls = env.new.read_bytes().splitlines(keepends=True)
    d = json.loads(ls[0])
    d["head"] = "f" * 64                                         # an older line of NEW now differs from OLD
    ls[0] = json.dumps(d, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    env.new.write_bytes(b"".join(ls))
    # review fix: NEW must be a faithful copy (prefix) of OLD for this log
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "not a faithful copy" in err and snap(env) == before


def test_refused_when_new_is_longer_than_the_log(capsys, env):
    ready(capsys, env)
    lines = env.log.read_bytes().splitlines(keepends=True)
    env.log.write_bytes(b"".join(lines[:-1]))                    # NEW anchors a record the log lost
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "does not match" in err and snap(env) == before


def test_refused_when_new_is_malformed(capsys, env):
    ready(capsys, env)
    with open(env.new, "ab") as f:
        f.write(b"garbage\n")
    before = snap(env)
    rc, _, err = rebind(capsys, env)
    assert rc == 2 and "anchor unusable" in err and snap(env) == before


@pytest.mark.parametrize("by,reason", [("", "x"), (" ", "x"), ("bob", ""), ("bob", "  ")])
def test_refused_with_empty_by_or_reason(capsys, env, by, reason):
    ready(capsys, env)
    before = snap(env)
    rc, _, err = rebind(capsys, env, by=by, reason=reason)
    assert rc == 2 and ("--by" if not by.strip() else "--reason") in err and snap(env) == before


# ---- write failures: exit 20, TRIPPED, still bound to the old anchor --------------------------

def boom(*a, **k):
    raise audit.AuditWriteError("injected")


def test_rebind_record_write_failure(capsys, env, monkeypatch):
    ready(capsys, env)
    new_bytes, log_bytes = env.new.read_bytes(), env.log.read_bytes()
    monkeypatch.setattr(audit, "append", boom)
    rc, out, err = rebind(capsys, env)
    assert rc == 20 and st(env)["state"] == "TRIPPED"
    assert st(env)["anchor"] == os.path.realpath(env.anchor)
    assert env.new.read_bytes() == new_bytes and env.log.read_bytes() == log_bytes


def test_new_anchor_write_failure(capsys, env, monkeypatch):
    ready(capsys, env)
    new_bytes = env.new.read_bytes()
    monkeypatch.setattr(audit, "anchor_append", boom)
    rc, out, err = rebind(capsys, env)
    assert rc == 20 and st(env)["state"] == "TRIPPED"
    assert st(env)["anchor"] == os.path.realpath(env.anchor)
    assert env.new.read_bytes() == new_bytes


def test_state_save_failure(capsys, env, monkeypatch):
    ready(capsys, env)
    state_bytes = env.state.read_bytes()
    def no_save(*a, **k):
        raise risk_cli.StateError("injected")
    monkeypatch.setattr(risk_cli, "save_state", no_save)
    rc, _, err = rebind(capsys, env)
    assert rc == 20 and env.state.read_bytes() == state_bytes
