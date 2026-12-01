"""scripts/anchor_push.sh (T11 off-machine anchor) against a local bare repo that, like the real
GitHub ruleset, refuses non-fast-forward pushes. Real git, real script; no network."""
import os, pathlib, subprocess
import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "anchor_push.sh"
ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/nonexistent",
       "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
L1 = b'{"head":"' + b"a" * 64 + b'","log":"/x/log","seq":0}\n'
L2 = b'{"head":"' + b"b" * 64 + b'","log":"/x/log","seq":1}\n'
L3 = b'{"head":"' + b"c" * 64 + b'","log":"/x/log","seq":2}\n'


def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout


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
    clone = tmp_path / "clone"
    git("clone", "-q", str(bare), str(clone))
    class E: pass
    e = E(); e.bare, e.clone, e.anchor = bare, clone, tmp_path / "anc.jsonl"
    return e


def ap(e, *extra):
    p = subprocess.run(["bash", str(SCRIPT), str(e.anchor), "--clone", str(e.clone), *extra],
                       env=ENV, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def remote_copy(e):
    files = git("-C", str(e.bare), "ls-tree", "-r", "--name-only", "main").split()
    names = [f for f in files if f.startswith("anchors/")]
    assert len(names) <= 1
    return git("-C", str(e.bare), "show", f"main:{names[0]}").encode() if names else None


def test_first_push_copies_the_file(env):
    env.anchor.write_bytes(L1)
    rc, out = ap(env)
    assert rc == 0 and "pushed" in out and remote_copy(env) == L1


def test_growth_is_pushed_and_up_to_date_is_a_no_op(env):
    env.anchor.write_bytes(L1); assert ap(env)[0] == 0
    env.anchor.write_bytes(L1 + L2); rc, out = ap(env)
    assert rc == 0 and remote_copy(env) == L1 + L2
    commits = git("-C", str(env.bare), "rev-list", "--count", "main")
    rc, out = ap(env)
    assert rc == 0 and "up to date" in out and git("-C", str(env.bare), "rev-list", "--count", "main") == commits


@pytest.mark.parametrize("tamper", [L1, L1 + L3, L2 + L2, b""], ids=["truncated", "edited", "rewritten", "emptied"])
def test_tampered_local_anchor_is_an_alert_and_nothing_is_pushed(env, tamper):
    env.anchor.write_bytes(L1 + L2); assert ap(env)[0] == 0
    env.anchor.write_bytes(tamper)
    rc, out = ap(env)
    assert rc == 3 and "ALERT" in out and remote_copy(env) == L1 + L2


def test_deleted_local_anchor_is_an_alert(env):
    env.anchor.write_bytes(L1); assert ap(env)[0] == 0
    env.anchor.unlink()
    rc, out = ap(env)
    assert rc == 3 and "missing" in out and remote_copy(env) == L1


def test_check_mode_never_pushes(env):
    env.anchor.write_bytes(L1); assert ap(env)[0] == 0
    env.anchor.write_bytes(L1 + L2)
    rc, out = ap(env, "--check")
    assert rc == 0 and "not yet pushed" in out and remote_copy(env) == L1
    env.anchor.write_bytes(L2)
    assert ap(env, "--check")[0] == 3


def test_alert_uses_the_remote_even_if_the_local_clone_was_rewound(env):
    """An attacker who edits the anchor AND resets the local clone's copy is still caught: the
    script pulls first, and the remote refuses non-fast-forward pushes."""
    env.anchor.write_bytes(L1 + L2); assert ap(env)[0] == 0
    git("-C", str(env.clone), "reset", "-q", "--hard", "HEAD~1")      # local clone forgets the copy
    env.anchor.write_bytes(L3)                                        # and the anchor is rewritten
    rc, out = ap(env)
    assert rc == 3 and remote_copy(env) == L1 + L2


def test_missing_anchor_without_copy_is_not_an_alert(env):
    rc, out = ap(env)
    assert rc == 2 and remote_copy(env) is None


def test_push_refused_by_the_remote_is_exit_20(env):
    env.anchor.write_bytes(L1); assert ap(env)[0] == 0
    hook = env.bare / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n"); hook.chmod(0o755)
    env.anchor.write_bytes(L1 + L2)
    rc, out = ap(env)
    assert rc == 20 and remote_copy(env) == L1
