"""Task 7 (T11 gap): STATE binds to the anchor's real path; run/ack without that anchor are refused."""
import sys, pathlib, json, os
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit, risk_cli
from governance.engine import Engine

GOOD = "".join(f"{x}\n" for x in range(1, 101))
BAD = "1\nnan\n3\n"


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


def run(capsys, e, anchor="default"):
    a = e.anchor if anchor == "default" else anchor
    extra = ["--anchor", a] if a is not None else []
    return cli(capsys, "run", "--losses", e.losses, "--alpha", "0.95", "--log", e.log,
               "--state", e.state, *extra)


def ack(capsys, e, anchor="default"):
    a = e.anchor if anchor == "default" else anchor
    extra = ["--anchor", a] if a is not None else []
    return cli(capsys, "ack", "--log", e.log, "--state", e.state, "--by", "alice", *extra)


def st(e):
    return json.loads(pathlib.Path(e.state).read_text())


def snap(e):
    """Bytes of every file a refused call must not touch (None = does not exist)."""
    return tuple(p.read_bytes() if p.exists() else None for p in (e.log, e.state, e.anchor))


def tripped_and_bound(capsys, e):
    e.losses.write_text(BAD)
    assert run(capsys, e)[0] == 20
    e.losses.write_text(GOOD)
    assert st(e)["state"] == "TRIPPED"


def test_state_records_the_real_anchor_path(capsys, env):
    assert run(capsys, env)[0] == 0
    assert st(env)["anchor"] == os.path.realpath(env.anchor) and os.path.isabs(st(env)["anchor"])


def test_binding_survives_further_runs_and_ack(capsys, env):
    tripped_and_bound(capsys, env)
    real = os.path.realpath(env.anchor)
    assert st(env)["anchor"] == real
    assert ack(capsys, env)[0] == 0
    assert st(env)["anchor"] == real
    assert run(capsys, env)[0] in (0, 20)
    assert st(env)["anchor"] == real


def test_ack_without_anchor_on_a_cut_log_is_refused_and_writes_nothing(capsys, env):
    tripped_and_bound(capsys, env)
    lines = env.log.read_bytes().splitlines(keepends=True)
    env.log.write_bytes(b"".join(lines[:-1]))               # cut the tail; a bare chain still verifies
    before = snap(env)
    rc, out, err = ack(capsys, env, anchor=None)
    assert rc == 2 and os.path.realpath(env.anchor) in err and "head" not in out
    assert snap(env) == before


def test_ack_without_anchor_on_an_intact_log_is_refused_too(capsys, env):
    tripped_and_bound(capsys, env)
    before = snap(env)
    rc, out, err = ack(capsys, env, anchor=None)
    assert rc == 2 and os.path.realpath(env.anchor) in err
    assert snap(env) == before


def test_run_without_anchor_after_binding_is_refused_and_writes_nothing(capsys, env):
    assert run(capsys, env)[0] == 0
    before = snap(env)
    rc, out, err = run(capsys, env, anchor=None)
    assert rc == 2 and os.path.realpath(env.anchor) in err
    assert "var" not in out and "action" not in out and "head" not in out
    assert snap(env) == before
    assert [orjson.loads(x)["event"]["kind"] for x in env.log.read_bytes().splitlines()] == ["RUN"]


def test_run_without_anchor_cannot_hide_a_deleted_log(capsys, env):
    assert run(capsys, env)[0] == 0
    env.log.unlink()
    before = snap(env)
    rc, out, err = run(capsys, env, anchor=None)
    assert rc == 2 and snap(env) == before and not env.log.exists()


def test_a_different_anchor_path_is_refused_for_run_and_ack(capsys, env):
    tripped_and_bound(capsys, env)
    other = env.tmp / "other-anchor.jsonl"
    before = snap(env)
    for call in (run, ack):
        rc, out, err = call(capsys, env, anchor=other)
        assert rc == 2 and os.path.realpath(env.anchor) in err, call.__name__
        assert snap(env) == before and not other.exists(), call.__name__


def test_a_symlink_to_the_same_anchor_file_is_accepted(capsys, env):
    assert run(capsys, env)[0] == 0
    link = env.tmp / "link-to-anchor.jsonl"
    link.symlink_to(env.anchor)
    rc, out, err = run(capsys, env, anchor=link)
    assert rc == 0, err
    assert env.anchor.read_bytes().count(b"\n") == 2
    assert st(env)["anchor"] == os.path.realpath(env.anchor)   # still the real path, not the link


def test_a_relative_spelling_of_the_same_anchor_is_accepted(capsys, env, monkeypatch):
    assert run(capsys, env)[0] == 0
    monkeypatch.chdir(env.tmp)
    rc, _, err = run(capsys, env, anchor="anchor.jsonl")
    assert rc == 0, err


def test_old_state_without_the_key_stays_valid_and_unbound(capsys, env):
    assert run(capsys, env, anchor=None)[0] == 0
    assert "anchor" not in st(env)
    assert run(capsys, env, anchor=None)[0] == 0              # no anchor bound yet: no anchor needed
    assert "anchor" not in st(env)


def test_old_state_without_the_key_binds_on_the_first_run_with_an_anchor(capsys, env):
    assert run(capsys, env, anchor=None)[0] == 0
    assert run(capsys, env)[0] == 0
    assert st(env)["anchor"] == os.path.realpath(env.anchor)
    before = snap(env)
    assert run(capsys, env, anchor=None)[0] == 2              # and now it is enforced
    assert snap(env) == before


def test_old_state_without_the_key_binds_on_ack_with_an_anchor(capsys, env):
    env.losses.write_text(BAD)
    assert run(capsys, env, anchor=None)[0] == 20
    assert "anchor" not in st(env)
    assert ack(capsys, env)[0] == 0
    assert st(env)["anchor"] == os.path.realpath(env.anchor)


def test_a_crash_during_the_run_does_not_bind(capsys, env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("injected crash")
    monkeypatch.setattr(Engine, "evaluate", boom)
    with pytest.raises(RuntimeError):
        run(capsys, env)
    assert not env.state.exists()                              # nothing bound, nothing saved


def test_a_failed_state_write_does_not_bind(capsys, env, monkeypatch):
    def nosave(*a, **k):
        raise risk_cli.StateError("cannot save state: injected")
    monkeypatch.setattr(risk_cli, "save_state", nosave)
    rc, _, err = run(capsys, env)
    assert rc == 20 and "cannot save state" in err and not env.state.exists()
    monkeypatch.undo()
    assert run(capsys, env, anchor=None)[0] in (0, 20)         # not bound: no anchor needed


def test_a_failed_os_replace_does_not_bind(capsys, env, monkeypatch):
    def deny(*a, **k):
        raise OSError("injected")
    monkeypatch.setattr(os, "replace", deny)
    rc, _, _ = run(capsys, env)
    assert rc == 20 and not env.state.exists()


def test_a_bad_invocation_does_not_bind(capsys, env):
    rc, _, _ = cli(capsys, "run", "--losses", env.losses, "--alpha", "2", "--log", env.log,
                   "--state", env.state, "--anchor", env.anchor)
    assert rc == 2 and not env.state.exists() and not env.anchor.exists()


def test_verify_is_unchanged_by_the_binding(capsys, env):
    assert run(capsys, env)[0] == 0
    assert cli(capsys, "verify", "--log", env.log)[0] == 0
    assert cli(capsys, "verify", "--log", env.log, "--anchor", env.anchor)[0] == 0
    other = env.tmp / "other-anchor.jsonl"
    assert cli(capsys, "verify", "--log", env.log, "--anchor", other)[0] == 20   # as before: nothing to verify with


def test_run_without_state_and_with_anchor_still_works(capsys, env):
    rc, _, err = cli(capsys, "run", "--losses", env.losses, "--alpha", "0.95", "--log", env.log,
                     "--anchor", env.anchor)
    assert rc == 0, err


@pytest.mark.parametrize("bad", [5, None, "", "relative/anchor.jsonl", ["/x"]])
def test_a_malformed_anchor_value_in_state_is_corrupt_never_ignored(capsys, env, bad):
    assert run(capsys, env)[0] == 0
    s = st(env)
    s["anchor"] = bad
    env.state.write_text(json.dumps(s))
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var 95.0" not in out and "state TRIPPED" in out
