"""Task 11 (T11): `--anchor-push CLONE` pushes the anchor off the machine after each successful anchor
write. Real git against a local bare repo with receive.denyNonFastForwards (no network), real
scripts/anchor_push.sh; only the timeout test uses a fake script."""
import sys, pathlib, json, os, shutil, subprocess, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import risk_cli

REPO = pathlib.Path(__file__).resolve().parents[2]
GOOD = "".join(f"{x}\n" for x in range(1, 101))
BAD = "1\nnan\n3\n"
GITENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
          "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def git(*a):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/nonexistent", **GITENV}
    return subprocess.run(["git", *a], env=env, check=True, capture_output=True, text=True).stdout


@pytest.fixture(autouse=True)
def _git_env(monkeypatch):
    for k, v in GITENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HOME", "/nonexistent")


@pytest.fixture
def env(tmp_path):
    bare = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(bare))
    git("-C", str(bare), "config", "receive.denyNonFastForwards", "true")
    git("-C", str(bare), "config", "receive.denyDeletes", "true")
    seed = tmp_path / "seed"
    git("clone", "-q", str(bare), str(seed))
    (seed / "README.md").write_text("anchors\n")
    git("-C", str(seed), "add", "-A"); git("-C", str(seed), "commit", "-q", "-m", "init")
    git("-C", str(seed), "push", "-q", "origin", "HEAD:main")
    work = tmp_path / "work"
    work.mkdir()

    class E:
        losses = work / "losses.csv"
        log = work / "audit.jsonl"
        state = work / "state.json"
        anchor = work / "anchor.jsonl"
        new = work / "new-anchor.jsonl"
        clone = tmp_path / "clone"
        other = tmp_path / "clone2"
        remote = bare
        tmp = work
    git("clone", "-q", str(bare), str(E.clone))
    git("clone", "-q", str(bare), str(E.other))
    E.losses.write_text(GOOD)
    return E


def cli(capsys, *argv):
    rc = risk_cli.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def run(capsys, e, push="default", anchor="default"):
    p = e.clone if push == "default" else push
    a = e.anchor if anchor == "default" else anchor
    extra = (["--anchor", a] if a is not None else []) + (["--anchor-push", p] if p is not None else [])
    return cli(capsys, "run", "--losses", e.losses, "--alpha", "0.95", "--log", e.log,
               "--state", e.state, *extra)


def ack(capsys, e, push="default"):
    p = e.clone if push == "default" else push
    extra = ["--anchor-push", p] if p is not None else []
    return cli(capsys, "ack", "--log", e.log, "--state", e.state, "--by", "alice",
               "--anchor", e.anchor, *extra)


def rebase(capsys, e, push="default"):
    p = e.clone if push == "default" else push
    extra = ["--anchor-push", p] if p is not None else []
    return cli(capsys, "rebaseline", "--log", e.log, "--state", e.state, "--anchor", e.anchor,
               "--by", "bob", "--reason", "log lost", "--confirm-history-lost", *extra)


def rebind(capsys, e, push="default"):
    p = e.clone if push == "default" else push
    extra = ["--anchor-push", p] if p is not None else []
    return cli(capsys, "rebind", "--log", e.log, "--state", e.state, "--anchor", e.new,
               "--by", "bob", "--reason", "moved", *extra)


def st(e):
    return json.loads(pathlib.Path(e.state).read_text())


def kinds(e):
    return [orjson.loads(x)["event"]["kind"] for x in e.log.read_bytes().splitlines()]


def recs_of(e, kind):
    return [orjson.loads(x)["event"] for x in e.log.read_bytes().splitlines()
            if orjson.loads(x)["event"]["kind"] == kind]


def remote_copies(e):
    files = [f for f in git("-C", str(e.remote), "ls-tree", "-r", "--name-only", "main").split()
             if f.startswith("anchors/")]
    return {f: git("-C", str(e.remote), "show", f"main:{f}").encode() for f in files}


def remote_head(e):
    return git("-C", str(e.remote), "rev-parse", "main").strip()


def snap(e):
    """Every byte a refused call must not change (None = does not exist), and the remote head."""
    files = tuple(p.read_bytes() if p.exists() else None
                  for p in (e.log, e.state, e.anchor, e.new))
    return files, tuple(sorted(p.name for p in e.tmp.iterdir() if not p.name.endswith(".lock"))), \
        remote_head(e)


def cut_last_log_line(e):
    lines = e.log.read_bytes().splitlines(keepends=True)
    e.log.write_bytes(b"".join(lines[:-1]))


def tamper_first_anchor_line(e):
    """Rewrite an OLD anchor line (the last line stays valid, so risk_cli's own check passes)."""
    lines = e.anchor.read_bytes().splitlines(keepends=True)
    d = json.loads(lines[0])
    d["head"] = "f" * 64
    lines[0] = json.dumps(d, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    e.anchor.write_bytes(b"".join(lines))


def tripped(capsys, e):
    """Bound and pushed once, then TRIPPED by a bad input."""
    assert run(capsys, e)[0] == 0
    e.losses.write_text(BAD)
    assert run(capsys, e)[0] == 20
    e.losses.write_text(GOOD)
    assert st(e)["state"] == "TRIPPED"


def real(p):
    return os.path.realpath(p)


# ---- push happens ------------------------------------------------------------------------------

def test_run_pushes_the_anchor_and_binds_the_clone(capsys, env):
    rc, out, err = run(capsys, env)
    assert rc == 0, err
    (copy,) = remote_copies(env).values()
    assert copy == env.anchor.read_bytes() and copy.count(b"\n") == 1
    assert st(env)["anchor_push"] == real(env.clone)
    assert not any(k.startswith("ANCHOR_PUSH") for k in kinds(env))     # exit 0: nothing extra


def test_every_run_pushes_the_new_line(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    (copy,) = remote_copies(env).values()
    assert copy == env.anchor.read_bytes() and copy.count(b"\n") == 2


def test_ack_pushes(capsys, env):
    tripped(capsys, env)
    before = remote_copies(env)
    assert ack(capsys, env)[0] == 0
    (copy,) = remote_copies(env).values()
    assert copy == env.anchor.read_bytes() and copy != list(before.values())[0]


def test_rebaseline_pushes(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    cut_last_log_line(env)
    assert run(capsys, env)[0] == 20 and st(env)["state"] == "TRIPPED"
    rc, out, err = rebase(capsys, env)
    assert rc == 0, err
    (copy,) = remote_copies(env).values()
    assert copy == env.anchor.read_bytes() and b'"rebaseline":true' in copy


def test_rebind_pushes_the_new_anchor(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    shutil.copy(env.anchor, env.new)
    rc, out, err = rebind(capsys, env)
    assert rc == 0, err
    copies = remote_copies(env)
    assert len(copies) == 2 and env.new.read_bytes() in copies.values()
    assert st(env)["anchor"] == real(env.new) and st(env)["anchor_push"] == real(env.clone)


# ---- exit 3: ALERT -----------------------------------------------------------------------------

def test_tampered_anchor_trips_and_exits_20(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    remote_before = remote_copies(env)
    tamper_first_anchor_line(env)
    rc, out, err = run(capsys, env)
    assert rc == 20 and "ANCHOR_PUSH_ALERT" in err
    assert "state TRIPPED" in out and "var none" in out
    assert st(env)["state"] == "TRIPPED"
    (alert,) = recs_of(env, "ANCHOR_PUSH_ALERT")
    assert "ALERT" in alert["detail"]
    assert remote_copies(env) == remote_before          # the remote keeps the evidence


def test_alert_in_ack_leaves_tripped_and_exits_20(capsys, env):
    tripped(capsys, env)
    tamper_first_anchor_line(env)
    rc, out, err = ack(capsys, env)
    assert rc == 20 and "ANCHOR_PUSH_ALERT" in err and "state TRIPPED" in out
    assert st(env)["state"] == "TRIPPED"
    assert len(recs_of(env, "ANCHOR_PUSH_ALERT")) == 1


def test_alert_in_rebaseline_exits_20(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    tamper_first_anchor_line(env)
    cut_last_log_line(env)
    assert run(capsys, env)[0] == 20           # TRIPPED by the anchor mismatch (no push: no write)
    rc, out, err = rebase(capsys, env)
    assert rc == 20 and "ANCHOR_PUSH_ALERT" in err and st(env)["state"] == "TRIPPED"


def test_alert_in_rebind_exits_20(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    # NEW already has an off-machine copy with other content (someone pushed a different file
    # for that path): the faithful copy made now is not an extension of it.
    env.new.write_bytes(b'{"head":"' + b"e" * 64 + b'","log":"/x","seq":0}\n')
    subprocess.run([risk_cli._PUSH_SCRIPT, str(env.new), "--clone", str(env.clone)],
                   check=True, capture_output=True)
    shutil.copy(env.anchor, env.new)
    rc, out, err = rebind(capsys, env)
    assert rc == 20 and "ANCHOR_PUSH_ALERT" in err and st(env)["state"] == "TRIPPED"


# ---- exit 20 / other / timeout: warn only ------------------------------------------------------

def refuse_pushes(e):
    hook = e.remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho refused >&2\nexit 1\n")
    hook.chmod(0o755)


def test_refused_push_is_logged_and_changes_nothing_else(capsys, env):
    assert run(capsys, env)[0] == 0
    refuse_pushes(env)
    rc, out, err = run(capsys, env)
    assert rc == 0 and "warning: anchor push failed (exit 20)" in err and "ANCHOR_PUSH_ALERT" not in err
    assert st(env)["state"] == "NORMAL" and "state NORMAL" in out and "action ALLOW" in out
    (f,) = recs_of(env, "ANCHOR_PUSH_FAILED")
    assert f["exit"] == 20 and f["detail"]
    assert remote_copies(env)[next(iter(remote_copies(env)))].count(b"\n") == 1   # remote not advanced


def test_pull_failure_exit_20_is_a_warning(capsys, env):
    shutil.rmtree(env.remote)
    rc, out, err = run(capsys, env)
    assert rc == 0 and st(env)["state"] == "NORMAL"
    assert recs_of(env, "ANCHOR_PUSH_FAILED")[0]["exit"] == 20


def test_other_exit_code_is_a_warning(capsys, env):
    rc, out, err = run(capsys, env, push=env.tmp / "not-a-clone")     # the script exits 2
    assert rc == 0 and "warning: anchor push failed (exit 2)" in err
    assert recs_of(env, "ANCHOR_PUSH_FAILED")[0]["exit"] == 2 and st(env)["state"] == "NORMAL"


def test_failed_push_keeps_the_exit_code_of_ack(capsys, env):
    tripped(capsys, env)
    refuse_pushes(env)
    rc, out, err = ack(capsys, env)
    assert rc == 0 and "warning: anchor push failed" in err and st(env)["state"] == "RECOVERY_PENDING"


def fake_script(tmp, body):
    f = tmp / "fake_push.sh"
    f.write_text("#!/bin/sh\n" + body)
    f.chmod(0o755)
    return str(f)


def test_timeout_is_a_failure_and_the_process_is_killed(capsys, env, monkeypatch):
    pidfile = env.tmp / "pid"
    monkeypatch.setattr(risk_cli, "_PUSH_SCRIPT", fake_script(env.tmp, f"echo $$ > {pidfile}\nsleep 30 &\necho $! > {pidfile}.child\nwait\n"))
    monkeypatch.setattr(risk_cli, "_PUSH_TIMEOUT", 1)
    t0 = time.monotonic()
    rc, out, err = run(capsys, env)
    assert time.monotonic() - t0 < 10
    assert rc == 0 and "timeout" in err and st(env)["state"] == "NORMAL"
    (f,) = recs_of(env, "ANCHOR_PUSH_FAILED")
    assert f["exit"] is None and "timeout" in f["detail"]
    time.sleep(0.2)
    for f in (pidfile, pathlib.Path(f"{pidfile}.child")):      # the script and what it started
        assert not _alive(int(f.read_text())), f"{f.name}: process still running after the timeout"


def _alive(pid: int) -> bool:
    """True if pid is a running process. A zombie (state Z) is dead: a killed child is reparented to
    PID 1 and stays a zombie when PID 1 does not reap (seen in a container whose PID 1 is not an
    init), so os.kill(pid, 0) alone would call it alive."""
    try:
        stat = pathlib.Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return False
    return stat[stat.rindex(")") + 2] != "Z"


def test_script_is_the_repo_script_no_path_lookup_no_shell(capsys, env, monkeypatch):
    assert risk_cli._PUSH_SCRIPT == str(REPO / "scripts" / "anchor_push.sh")
    fake = env.tmp / "bin"
    fake.mkdir()
    (fake / "anchor_push.sh").write_text("#!/bin/sh\nexit 3\n")
    (fake / "anchor_push.sh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")
    seen = []
    real_popen = subprocess.Popen

    def spy(args, **kw):
        seen.append((args, kw))
        return real_popen(args, **kw)
    monkeypatch.setattr(risk_cli.subprocess, "Popen", spy)
    rc, out, err = run(capsys, env)
    assert rc == 0, err                       # the fake in PATH (exit 3) was not used
    (args, kw), = seen
    assert isinstance(args, list) and args[0] == str(REPO / "scripts" / "anchor_push.sh")
    assert args[2:] == ["--clone", str(env.clone)] and not kw.get("shell")


# ---- binding -----------------------------------------------------------------------------------

def test_run_without_the_option_after_binding_is_refused_and_writes_nothing(capsys, env):
    assert run(capsys, env)[0] == 0
    s = snap(env)
    rc, out, err = run(capsys, env, push=None)
    assert rc == 2 and real(env.clone) in err and "no --anchor-push" in err and "nothing done" in err
    assert snap(env) == s


def test_another_clone_is_refused_and_writes_nothing(capsys, env):
    assert run(capsys, env)[0] == 0
    s = snap(env)
    rc, out, err = run(capsys, env, push=env.other)
    assert rc == 2 and real(env.clone) in err and real(env.other) in err
    assert snap(env) == s


def test_same_clone_by_another_spelling_is_accepted(capsys, env):
    assert run(capsys, env)[0] == 0
    link = env.tmp / "link-to-clone"
    link.symlink_to(env.clone)
    assert run(capsys, env, push=link)[0] == 0
    assert st(env)["anchor_push"] == real(env.clone)


def test_ack_without_the_option_is_refused_and_writes_nothing(capsys, env):
    tripped(capsys, env)
    s = snap(env)
    rc, out, err = ack(capsys, env, push=None)
    assert rc == 2 and "anchor clone" in err
    assert snap(env) == s
    rc, out, err = ack(capsys, env, push=env.other)
    assert rc == 2 and snap(env) == s


def test_rebaseline_without_the_option_is_refused_and_writes_nothing(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    cut_last_log_line(env)
    assert run(capsys, env)[0] == 20
    s = snap(env)
    rc, out, err = rebase(capsys, env, push=None)
    assert rc == 2 and "anchor clone" in err and snap(env) == s
    rc, out, err = rebase(capsys, env, push=env.other)
    assert rc == 2 and snap(env) == s


def test_rebind_without_the_option_is_refused_and_writes_nothing(capsys, env):
    assert run(capsys, env)[0] == 0 and run(capsys, env)[0] == 0
    shutil.copy(env.anchor, env.new)
    s = snap(env)
    rc, out, err = rebind(capsys, env, push=None)
    assert rc == 2 and "anchor clone" in err and snap(env) == s
    rc, out, err = rebind(capsys, env, push=env.other)
    assert rc == 2 and snap(env) == s


def test_old_state_without_the_key_stays_valid_and_binds_later(capsys, env):
    assert run(capsys, env, push=None)[0] == 0
    assert "anchor_push" not in st(env)
    assert run(capsys, env, push=None)[0] == 0 and "anchor_push" not in st(env)
    assert run(capsys, env)[0] == 0                       # first call with the option binds
    assert st(env)["anchor_push"] == real(env.clone)
    assert run(capsys, env, push=None)[0] == 2            # and now it is enforced


def test_the_key_survives_other_saves(capsys, env):
    tripped(capsys, env)
    assert ack(capsys, env)[0] == 0
    assert st(env)["anchor_push"] == real(env.clone)


def test_a_failed_push_still_binds(capsys, env):
    rc, out, err = run(capsys, env, push=env.tmp / "not-a-clone")
    assert rc == 0 and st(env)["anchor_push"] == real(env.tmp / "not-a-clone")


def test_a_failed_state_write_does_not_bind(capsys, env, monkeypatch):
    def nosave(*a, **k):
        raise risk_cli.StateError("disk full")
    monkeypatch.setattr(risk_cli, "save_state", nosave)
    assert run(capsys, env)[0] == 20
    assert not env.state.exists()


def test_without_state_the_push_still_runs(capsys, env):
    rc, out, err = cli(capsys, "run", "--losses", env.losses, "--alpha", "0.95", "--log", env.log,
                       "--anchor", env.anchor, "--anchor-push", env.clone)
    assert rc == 0, err
    (copy,) = remote_copies(env).values()
    assert copy == env.anchor.read_bytes()


def test_anchor_push_needs_anchor(capsys, env):
    for argv in (("run", "--losses", env.losses, "--alpha", "0.95", "--log", env.log,
                  "--state", env.state),
                 ("ack", "--log", env.log, "--state", env.state, "--by", "a")):
        s = snap(env)
        rc, out, err = cli(capsys, *argv, "--anchor-push", env.clone)
        assert rc == 2 and "--anchor-push needs --anchor" in err
        assert snap(env) == s and not env.log.exists() and not env.state.exists()


@pytest.mark.parametrize("bad", ["relative/clone", 5, None, ""])
def test_malformed_anchor_push_value_is_corrupt_state(capsys, env, bad):
    assert run(capsys, env)[0] == 0
    d = st(env)
    d["anchor_push"] = bad
    env.state.write_text(json.dumps(d))
    rc, out, err = run(capsys, env)
    assert rc == 20 and any("state corrupt" in e["reason"] for e in recs_of(env, "STATE_UNREADABLE"))


def test_anchor_push_key_without_anchor_key_is_corrupt_state(capsys, env):
    assert run(capsys, env)[0] == 0
    d = st(env)
    del d["anchor"]
    env.state.write_text(json.dumps(d))
    rc, out, err = run(capsys, env)
    assert rc == 20 and recs_of(env, "STATE_UNREADABLE")


def test_verify_is_unchanged(capsys, env):
    assert run(capsys, env)[0] == 0
    rc, out, err = cli(capsys, "verify", "--log", env.log, "--anchor", env.anchor)
    assert rc == 0
