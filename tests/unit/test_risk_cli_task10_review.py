"""Task 10 review fixes: (1) rebind must not launder a cut log through a forged NEW anchor,
(2) a bound STATE whose anchor file is missing (or has no line for the log) is TRIPPED."""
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


def run(capsys, e):
    return cli(capsys, "run", "--losses", e.losses, "--alpha", "0.95", "--log", e.log,
               "--state", e.state, "--anchor", e.anchor)


def ack(capsys, e):
    return cli(capsys, "ack", "--log", e.log, "--state", e.state, "--by", "alice", "--anchor", e.anchor)


def rebind(capsys, e, new):
    return cli(capsys, "rebind", "--log", e.log, "--state", e.state, "--anchor", new,
               "--by", "bob", "--reason", "moved")


def snap(e):
    files = tuple(p.read_bytes() if p.exists() else None for p in (e.log, e.state, e.anchor, e.new))
    return files, tuple(sorted(p.name for p in e.tmp.iterdir() if not p.name.endswith(".lock")))


def three_runs(capsys, e):
    for _ in range(3):
        assert run(capsys, e)[0] == 0


def cut_last_record(e):
    lines = e.log.read_bytes().splitlines(keepends=True)
    e.log.write_bytes(b"".join(lines[:-1]))
    return len(lines) - 1


def forge_anchor_for_cut_log(e):
    """A hand-made NEW anchor with one line: the head of the cut log."""
    seq, h = audit.head(str(e.log))
    e.new.write_text(json.dumps({"seq": seq, "head": h, "log": os.path.realpath(e.log)},
                                sort_keys=True, separators=(",", ":")) + "\n")


# ---- fix 1: rebind laundering -------------------------------------------------------------

def test_rebind_refuses_a_forged_new_anchor_for_a_cut_log(capsys, env):
    three_runs(capsys, env)
    cut_last_record(env)
    forge_anchor_for_cut_log(env)
    before = snap(env)
    rc, out, err = rebind(capsys, env, env.new)
    assert rc == 2, (out, err)
    assert "rebaseline" in err
    assert snap(env) == before                      # nothing written, STATE still bound to OLD
    # and no plain ack can launder it
    rc, out, err = ack(capsys, env)
    assert rc == 20
    assert json.loads(env.state.read_text())["anchor"] == os.path.realpath(env.anchor)


def test_rebind_refuses_when_the_old_anchor_is_missing(capsys, env):
    three_runs(capsys, env)
    shutil.copy(env.anchor, env.new)
    env.anchor.unlink()
    before = snap(env)
    rc, out, err = rebind(capsys, env, env.new)
    assert rc == 2, (out, err)
    assert "rebaseline" in err
    assert snap(env) == before


def test_rebind_refuses_when_new_differs_from_old_for_this_log(capsys, env):
    """The log is intact and matches NEW's last line, but an older NEW line was altered."""
    three_runs(capsys, env)
    shutil.copy(env.anchor, env.new)
    lines = env.new.read_text().splitlines()
    d = json.loads(lines[0])
    d["head"] = "b" * 64
    lines[0] = json.dumps(d, sort_keys=True, separators=(",", ":"))
    env.new.write_text("\n".join(lines) + "\n")
    before = snap(env)
    rc, out, err = rebind(capsys, env, env.new)
    assert rc == 2, (out, err)
    assert "rebaseline" in err
    assert snap(env) == before


# ---- fix 2: bound STATE, missing anchor ---------------------------------------------------

def test_bound_state_missing_anchor_after_cut_is_tripped(capsys, env):
    three_runs(capsys, env)
    cut_last_record(env)
    env.anchor.unlink()
    rc, out, err = run(capsys, env)
    assert rc == 20, (out, err)
    assert json.loads(env.state.read_text())["state"] == "TRIPPED"
    assert any(r["event"].get("kind") == "ANCHOR_UNUSABLE"
               for r in map(orjson.loads, env.log.read_bytes().splitlines()))


def test_bound_state_missing_anchor_blocks_ack(capsys, env):
    three_runs(capsys, env)
    env.anchor.unlink()
    assert run(capsys, env)[0] == 20
    rc, out, err = ack(capsys, env)
    assert rc == 20, (out, err)
    assert json.loads(env.state.read_text())["state"] == "TRIPPED"


def test_bound_state_anchor_without_a_line_for_this_log_is_tripped(capsys, env):
    three_runs(capsys, env)
    other = {"seq": 0, "head": "c" * 64, "log": os.path.realpath(env.tmp / "other.jsonl")}
    env.anchor.write_text(json.dumps(other, sort_keys=True, separators=(",", ":")) + "\n")
    rc, out, err = run(capsys, env)
    assert rc == 20, (out, err)


def test_unbound_state_missing_anchor_is_still_no_anchor_yet(capsys, env):
    """No STATE binding yet: a missing anchor file means 'no anchor yet' (first run creates it)."""
    assert run(capsys, env)[0] == 0
    assert env.anchor.exists()
