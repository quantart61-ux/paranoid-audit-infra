"""Task 10 (T11 recovery): `risk_cli rebaseline` and the anchor file's `rebaseline` lines."""
import sys, pathlib, json, os, re, hashlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit, risk_cli

GOOD = "".join(f"{x}\n" for x in range(1, 101))
BAD = "1\nnan\n3\n"
H = "a" * 64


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


def run(capsys, e):
    return cli(capsys, "run", "--losses", e.losses, "--alpha", "0.95", "--log", e.log,
               "--state", e.state, "--anchor", e.anchor)


def ack(capsys, e):
    return cli(capsys, "ack", "--log", e.log, "--state", e.state, "--by", "alice", "--anchor", e.anchor)


def verify(capsys, e):
    return cli(capsys, "verify", "--log", e.log, "--anchor", e.anchor)


def rebase(capsys, e, by="bob", reason="log lost", confirm=True, anchor="default", state="default"):
    a = e.anchor if anchor == "default" else anchor
    s = e.state if state == "default" else state
    extra = ["--confirm-history-lost"] if confirm else []
    return cli(capsys, "rebaseline", "--log", e.log, "--state", s, "--anchor", a,
               "--by", by, "--reason", reason, *extra)


def st(e):
    return json.loads(pathlib.Path(e.state).read_text())


def recs(path):
    return [orjson.loads(x) for x in pathlib.Path(path).read_bytes().splitlines()]


def alines(e):
    return [json.loads(x) for x in e.anchor.read_bytes().splitlines()]


def old_logs(e):
    return sorted(p for p in e.tmp.iterdir() if p.name.startswith("audit.jsonl.rebaseline-"))


def snap(e):
    """Every byte a refused call must not change, and the directory listing."""
    files = tuple(p.read_bytes() if p.exists() else None for p in (e.log, e.state, e.anchor))
    return files, tuple(sorted(p.name for p in e.tmp.iterdir() if not p.name.endswith(".lock")))


def mismatch(capsys, e):
    """Two anchored runs, the last log line cut, a third run: TRIPPED because of the anchor."""
    assert run(capsys, e)[0] == 0 and run(capsys, e)[0] == 0
    lines = e.log.read_bytes().splitlines(keepends=True)
    e.log.write_bytes(b"".join(lines[:-1]))
    rc, _, err = run(capsys, e)
    assert rc == 20 and "does not match the anchor" in err
    assert st(e)["state"] == "TRIPPED"


def test_happy_path_keeps_the_old_log_and_starts_a_new_chain(capsys, env):
    mismatch(capsys, env)
    old_bytes, last = env.log.read_bytes(), alines(env)[-1]
    rc, out, err = rebase(capsys, env, by="bob", reason="tail lost in a crash")
    assert rc == 0, err
    (moved,) = old_logs(env)
    assert re.fullmatch(r"audit\.jsonl\.rebaseline-\d{8}T\d{6}Z-1", moved.name)
    assert moved.read_bytes() == old_bytes                       # moved, byte for byte
    first = recs(env.log)
    assert len(first) == 1 and first[0]["seq_id"] == 0
    ev = first[0]["event"]
    assert ev == {"kind": "REBASELINE", "by": "bob", "reason": "tail lost in a crash",
                  "prev_anchor": {"seq": last["seq"], "head": last["head"]},
                  "old_log": moved.name, "old_log_sha256": hashlib.sha256(old_bytes).hexdigest()}
    assert audit.verify_chain(str(env.log))[0]
    new_line = alines(env)[-1]
    assert new_line == {"log": os.path.realpath(env.log), "seq": 0, "head": first[0]["entry_hash"],
                        "rebaseline": True, "prev": {"seq": last["seq"], "head": last["head"]}}
    assert out.strip() == f"head 0 {first[0]['entry_hash']}"


def test_state_stays_tripped_and_run_is_still_refused(capsys, env):
    mismatch(capsys, env)
    bound = st(env)["anchor"]
    assert rebase(capsys, env)[0] == 0
    assert st(env)["state"] == "TRIPPED" and st(env)["anchor"] == bound
    rc, out, _ = run(capsys, env)
    assert rc == 20 and "var none" in out


def test_ack_then_works_and_the_whole_history_verifies(capsys, env):
    mismatch(capsys, env)
    assert rebase(capsys, env)[0] == 0
    rc, out, err = ack(capsys, env)
    assert rc == 0, err
    assert st(env)["state"] == "RECOVERY_PENDING"
    rc, out, err = verify(capsys, env)
    assert rc == 0, out + err


def test_two_rebaselines_in_a_row_verify_and_keep_both_old_logs(capsys, env):
    mismatch(capsys, env)
    assert rebase(capsys, env, reason="first")[0] == 0
    assert ack(capsys, env)[0] == 0
    lines = env.log.read_bytes().splitlines(keepends=True)
    env.log.write_bytes(b"".join(lines[:-1]))                    # damage the NEW log too
    assert run(capsys, env)[0] == 20 and st(env)["state"] == "TRIPPED"
    assert rebase(capsys, env, reason="second")[0] == 0
    assert len(old_logs(env)) == 2
    assert [json.loads(x).get("rebaseline") for x in env.anchor.read_bytes().splitlines()
            ].count(True) == 2
    assert ack(capsys, env)[0] == 0
    rc, out, err = verify(capsys, env)
    assert rc == 0, out + err


def test_log_that_does_not_exist_gives_null_old_log(capsys, env):
    mismatch(capsys, env)
    env.log.unlink()
    assert rebase(capsys, env)[0] == 0
    ev = recs(env.log)[0]["event"]
    assert ev["old_log"] is None and ev["old_log_sha256"] is None
    assert old_logs(env) == []
    assert ack(capsys, env)[0] == 0
    rc, out, err = verify(capsys, env)
    assert rc == 0 and "not verifiable" in out, out + err       # said, not hidden


def test_existing_old_log_name_is_never_overwritten(capsys, env, monkeypatch):
    mismatch(capsys, env)
    monkeypatch.setattr(risk_cli, "_utc_stamp", lambda: "20260101T000000Z")
    taken = env.tmp / "audit.jsonl.rebaseline-20260101T000000Z-1"
    taken.write_bytes(b"precious")
    assert rebase(capsys, env)[0] == 0
    assert taken.read_bytes() == b"precious"
    assert (env.tmp / "audit.jsonl.rebaseline-20260101T000000Z-2").exists()
    assert recs(env.log)[0]["event"]["old_log"].endswith("-2")


# ---- refusals: exit 2, nothing written ------------------------------------------------------

def test_refused_when_state_is_not_tripped(capsys, env):
    assert run(capsys, env)[0] == 0
    before = snap(env)
    rc, out, err = rebase(capsys, env)
    assert rc == 2 and "not TRIPPED" in err and snap(env) == before


def test_refused_when_tripped_but_the_anchor_check_passes_use_ack(capsys, env):
    env.losses.write_text(BAD)
    assert run(capsys, env)[0] == 20
    env.losses.write_text(GOOD)
    assert st(env)["state"] == "TRIPPED"
    before = snap(env)
    rc, out, err = rebase(capsys, env)
    assert rc == 2 and "use ack" in err and snap(env) == before


def test_refused_without_the_confirm_flag(capsys, env):
    mismatch(capsys, env)
    before = snap(env)
    rc, out, err = rebase(capsys, env, confirm=False)
    assert rc == 2 and "--confirm-history-lost" in err and snap(env) == before


@pytest.mark.parametrize("by,reason", [("", "x"), ("  ", "x"), ("bob", ""), ("bob", "   ")])
def test_refused_with_empty_by_or_reason(capsys, env, by, reason):
    mismatch(capsys, env)
    before = snap(env)
    rc, _, err = rebase(capsys, env, by=by, reason=reason)
    assert rc == 2 and ("--by" if not by.strip() else "--reason") in err and snap(env) == before


def test_refused_when_state_is_missing(capsys, env):
    mismatch(capsys, env)
    env.state.unlink()
    before = snap(env)
    rc, _, err = rebase(capsys, env)
    assert rc == 2 and "does not exist" in err and snap(env) == before


def test_refused_when_state_is_corrupt(capsys, env):
    mismatch(capsys, env)
    env.state.write_text("{not json")
    before = snap(env)
    rc, _, err = rebase(capsys, env)
    assert rc == 2 and "unusable" in err and snap(env) == before


def test_refused_when_state_is_bound_to_another_anchor(capsys, env):
    mismatch(capsys, env)
    other = env.tmp / "other.jsonl"
    before = snap(env)
    rc, _, err = rebase(capsys, env, anchor=other)
    assert rc == 2 and os.path.realpath(env.anchor) in err
    assert snap(env) == before and not other.exists()


def test_refused_when_the_anchor_file_is_unusable(capsys, env):
    mismatch(capsys, env)
    with open(env.anchor, "ab") as f:
        f.write(b"garbage\n")
    before = snap(env)
    rc, _, err = rebase(capsys, env)
    assert rc == 2 and "anchor unusable" in err and snap(env) == before


def test_refused_when_the_anchor_has_no_line_for_this_log(capsys, env):
    mismatch(capsys, env)
    # BOUND case: `mismatch` ran with --anchor, so STATE is bound; an anchor with no line for this
    # log is then ANCHOR_UNUSABLE (review fix), not "nothing anchored yet" (that is the unbound case)
    env.anchor.write_bytes(b"")
    before = snap(env)
    rc, _, err = rebase(capsys, env)
    assert rc == 2 and "anchor unusable" in err and "no line for this log" in err and snap(env) == before


# ---- write failures: exit 20, TRIPPED ----------------------------------------------------------

def boom(*a, **k):
    raise audit.AuditWriteError("injected")


def test_new_log_write_failure_is_exit_20_and_the_old_log_survives(capsys, env, monkeypatch):
    mismatch(capsys, env)
    old_bytes, anchor_bytes = env.log.read_bytes(), env.anchor.read_bytes()
    monkeypatch.setattr(audit, "append", boom)
    rc, out, err = rebase(capsys, env)
    assert rc == 20 and st(env)["state"] == "TRIPPED"
    assert env.anchor.read_bytes() == anchor_bytes
    assert old_bytes in [p.read_bytes() for p in env.tmp.iterdir() if p.is_file()]   # not lost


def test_anchor_write_failure_is_exit_20_and_a_retry_works(capsys, env, monkeypatch):
    mismatch(capsys, env)
    anchor_bytes = env.anchor.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(audit, "anchor_append", boom)
        rc, out, err = rebase(capsys, env)
    assert rc == 20 and st(env)["state"] == "TRIPPED" and "head" not in out
    assert env.anchor.read_bytes() == anchor_bytes
    rc, out, err = rebase(capsys, env, reason="retry")           # the half-made log is moved aside
    assert rc == 0, err
    assert len(old_logs(env)) == 2
    assert ack(capsys, env)[0] == 0
    assert verify(capsys, env)[0] == 0


def test_rename_failure_is_exit_20_and_changes_nothing(capsys, env, monkeypatch):
    mismatch(capsys, env)
    before = snap(env)
    def no_link(*a, **k):
        raise OSError("injected")
    monkeypatch.setattr(os, "link", no_link)
    monkeypatch.setattr(os, "rename", no_link)
    rc, _, err = rebase(capsys, env)
    assert rc == 20 and st(env)["state"] == "TRIPPED"
    assert env.log.exists() and old_logs(env) == []
    assert snap(env)[0][0] == before[0][0] and snap(env)[0][2] == before[0][2]


def test_state_save_failure_is_exit_20(capsys, env, monkeypatch):
    mismatch(capsys, env)
    def no_save(*a, **k):
        raise risk_cli.StateError("injected")
    monkeypatch.setattr(risk_cli, "save_state", no_save)
    rc, _, err = rebase(capsys, env)
    assert rc == 20


# ---- the anchor file rule: a seq may go back only on a rebaseline line ---------------------------

def _w(path, *lines):
    path.write_bytes(b"".join(json.dumps(x, sort_keys=True, separators=(",", ":")).encode() + b"\n"
                              for x in lines))


def L(tmp, seq, head=H, **extra):
    return {"log": os.path.realpath(tmp / "l"), "seq": seq, "head": head, **extra}


def RB(tmp, seq, prev_seq, prev_head, head=H):
    return L(tmp, seq, head, rebaseline=True, prev={"seq": prev_seq, "head": prev_head})


def test_anchor_read_accepts_a_backward_seq_on_a_matching_rebaseline_line(tmp_path):
    a = tmp_path / "a"
    h1, h2 = "1" * 64, "2" * 64
    _w(a, L(tmp_path, 0, "0" * 64), L(tmp_path, 5, h1), RB(tmp_path, 0, 5, h1, h2), L(tmp_path, 1, H))
    assert audit.anchor_read(str(a), str(tmp_path / "l")) == [(0, "0" * 64), (5, h1), (0, h2), (1, H)]


def test_anchor_read_accepts_a_rebaseline_line_at_the_same_or_a_higher_seq(tmp_path):
    a = tmp_path / "a"
    h1, h2, h3 = "1" * 64, "2" * 64, "3" * 64
    _w(a, L(tmp_path, 0, h1), RB(tmp_path, 0, 0, h1, h2), RB(tmp_path, 7, 0, h2, h3))
    assert audit.anchor_read(str(a), str(tmp_path / "l"))[-1] == (7, h3)


@pytest.mark.parametrize("bad", ["seq", "head"])
def test_anchor_read_rejects_a_rebaseline_whose_prev_is_not_the_last_line(tmp_path, bad):
    a = tmp_path / "a"
    h1 = "1" * 64
    prev = {"seq": 5, "head": h1}
    prev[bad] = 6 if bad == "seq" else "9" * 64
    _w(a, L(tmp_path, 5, h1), L(tmp_path, 0, H, rebaseline=True, prev=prev))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


def test_anchor_read_rejects_a_rebaseline_line_as_the_first_line_for_the_log(tmp_path):
    a = tmp_path / "a"
    _w(a, RB(tmp_path, 0, 3, "1" * 64))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


def test_anchor_read_prev_must_equal_the_last_line_not_an_older_one(tmp_path):
    a = tmp_path / "a"
    h1, h2 = "1" * 64, "2" * 64
    _w(a, L(tmp_path, 1, h1), L(tmp_path, 2, h2), RB(tmp_path, 0, 1, h1))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


def test_anchor_read_still_rejects_a_backward_seq_without_the_rebaseline_flag(tmp_path):
    a = tmp_path / "a"
    _w(a, L(tmp_path, 5, "1" * 64), L(tmp_path, 0, H))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


@pytest.mark.parametrize("flag", [False, 1, "true", None])
def test_anchor_read_rebaseline_flag_must_be_exactly_true(tmp_path, flag):
    a = tmp_path / "a"
    h1 = "1" * 64
    _w(a, L(tmp_path, 5, h1), L(tmp_path, 0, H, rebaseline=flag, prev={"seq": 5, "head": h1}))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


@pytest.mark.parametrize("prev", [{"seq": 5}, {"seq": 5, "head": "1" * 64, "x": 1},
                                  {"seq": "5", "head": "1" * 64}, {"seq": 5, "head": "Z" * 64}, [5], None])
def test_anchor_read_rejects_a_malformed_prev(tmp_path, prev):
    a = tmp_path / "a"
    _w(a, L(tmp_path, 5, "1" * 64), L(tmp_path, 0, H, rebaseline=True, prev=prev))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


def test_anchor_read_rejects_prev_or_rebaseline_alone(tmp_path):
    a = tmp_path / "a"
    _w(a, L(tmp_path, 5, "1" * 64), L(tmp_path, 6, H, prev={"seq": 5, "head": "1" * 64}))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))
    _w(a, L(tmp_path, 5, "1" * 64), L(tmp_path, 6, H, rebaseline=True))
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


def test_another_logs_rebaseline_history_does_not_touch_this_log(tmp_path):
    a = tmp_path / "a"
    o = os.path.realpath(tmp_path / "other")
    h1, h2 = "1" * 64, "2" * 64
    _w(a, L(tmp_path, 3, "3" * 64),
       {"log": o, "seq": 9, "head": h1},
       {"log": o, "seq": 0, "head": h2, "rebaseline": True, "prev": {"seq": 9, "head": h1}},
       L(tmp_path, 4, "4" * 64))
    assert audit.anchor_read(str(a), str(tmp_path / "l")) == [(3, "3" * 64), (4, "4" * 64)]


def test_another_logs_rebaseline_line_is_only_shape_checked(tmp_path):
    a = tmp_path / "a"
    o = os.path.realpath(tmp_path / "other")
    good = {"log": o, "seq": 0, "head": H, "rebaseline": True, "prev": {"seq": 9, "head": "1" * 64}}
    _w(a, L(tmp_path, 3, "2" * 64), good, L(tmp_path, 4, "3" * 64))      # predecessor not checked here
    assert audit.anchor_read(str(a), str(tmp_path / "l")) == [(3, "2" * 64), (4, "3" * 64)]
    bad = dict(good, prev={"seq": 9})                                    # but a bad shape never passes
    _w(a, L(tmp_path, 3, "2" * 64), bad)
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), str(tmp_path / "l"))


# ---- verify --anchor checks every segment ------------------------------------------------------

def rebased(capsys, e):
    mismatch(capsys, e)
    assert rebase(capsys, e)[0] == 0
    assert ack(capsys, e)[0] == 0
    assert verify(capsys, e)[0] == 0
    (moved,) = old_logs(e)
    return moved


def test_verify_fails_when_the_old_log_was_edited(capsys, env):
    moved = rebased(capsys, env)
    raw = bytearray(moved.read_bytes())
    raw[20] ^= 1
    moved.write_bytes(bytes(raw))
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_verify_fails_when_the_old_log_has_extra_records_after_the_anchor(capsys, env):
    moved = rebased(capsys, env)
    audit.append(str(moved), {"kind": "FORGED"})                 # chain still valid, sha256 differs
    assert audit.verify_chain(str(moved))[0]
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_verify_fails_when_the_old_log_is_gone(capsys, env):
    moved = rebased(capsys, env)
    moved.unlink()
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_verify_fails_when_the_old_log_was_truncated(capsys, env):
    moved = rebased(capsys, env)
    lines = moved.read_bytes().splitlines(keepends=True)
    moved.write_bytes(b"".join(lines[:-1]))
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_verify_fails_when_the_last_line_of_the_old_segment_is_edited(capsys, env):
    rebased(capsys, env)
    ls = env.anchor.read_bytes().splitlines(keepends=True)
    i = next(k for k, x in enumerate(ls) if b"rebaseline" in x) - 1      # last line before the rebaseline
    d = json.loads(ls[i])
    d["head"] = "f" * 64
    ls[i] = json.dumps(d, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    env.anchor.write_bytes(b"".join(ls))
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_verify_fails_when_the_rebaseline_line_claims_another_prev(capsys, env):
    rebased(capsys, env)
    ls = env.anchor.read_bytes().splitlines(keepends=True)
    i = next(k for k, x in enumerate(ls) if b"rebaseline" in x)
    d = json.loads(ls[i])
    d["prev"] = {"seq": 0, "head": json.loads(ls[0])["head"]}            # a real older line, not the last
    ls[i] = json.dumps(d, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    env.anchor.write_bytes(b"".join(ls))
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_verify_fails_when_record_0_prev_anchor_differs_from_the_anchor_file(capsys, env):
    """The anchor file is consistent with itself, but its old segment was rewritten and no longer
    equals the prev_anchor pinned inside the new log."""
    rebased(capsys, env)
    ls = env.anchor.read_bytes().splitlines(keepends=True)
    i = next(k for k, x in enumerate(ls) if b"rebaseline" in x)
    d = json.loads(ls[i - 1])
    d["head"] = "e" * 64
    ls[i - 1] = json.dumps(d, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    r = json.loads(ls[i])
    r["prev"]["head"] = "e" * 64
    ls[i] = json.dumps(r, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    env.anchor.write_bytes(b"".join(ls))
    assert audit.anchor_read(str(env.anchor), str(env.log))           # the file alone is fine
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_verify_fails_when_the_old_log_is_emptied_in_place(capsys, env):
    moved = rebased(capsys, env)
    keep = moved.read_bytes()
    moved.write_bytes(keep + b"")                                        # same bytes: still fine
    assert verify(capsys, env)[0] == 0
    moved.write_bytes(b"")
    assert verify(capsys, env)[0] == 20


def test_verify_fails_when_the_new_log_lost_its_rebaseline_record(capsys, env):
    rebased(capsys, env)
    rest = env.log.read_bytes().splitlines(keepends=True)[1:]
    env.log.write_bytes(b"".join(rest))
    rc, out, err = verify(capsys, env)
    assert rc == 20


def test_verify_ok_message_names_the_segments(capsys, env):
    rebased(capsys, env)
    rc, out, err = verify(capsys, env)
    assert rc == 0 and "2 segments" in out, out


# ---- forged rebaseline chains (hand-built, hash chain valid) ------------------------------------

def forge(e, old_log, sha, old_file=None, content=b"old evidence\n"):
    """A one-record log whose record 0 is a REBASELINE naming `old_log`, plus an anchor file that
    agrees with it. Everything is hash-valid, so only the verify rules for old_log can refuse it."""
    p0 = "1" * 64
    if old_file is not None:
        old_file.parent.mkdir(parents=True, exist_ok=True)
        old_file.write_bytes(content)
    rec = audit.append(str(e.log), {"kind": "REBASELINE", "by": "x", "reason": "y",
                                    "prev_anchor": {"seq": 0, "head": p0},
                                    "old_log": old_log, "old_log_sha256": sha})
    audit.anchor_append(str(e.anchor), 0, p0, str(e.log))
    audit.anchor_append(str(e.anchor), 0, rec["entry_hash"], str(e.log), prev=(0, p0))


def test_forge_control_a_plain_old_log_name_with_the_right_sha_verifies(capsys, env):
    content = b"old evidence\n"
    forge(env, "old.jsonl", hashlib.sha256(content).hexdigest(), env.tmp / "old.jsonl", content)
    rc, out, err = verify(capsys, env)
    assert rc == 0, out + err


def test_verify_fails_when_old_log_is_null_but_a_sha_is_recorded(capsys, env):
    forge(env, None, "a" * 64)
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


@pytest.mark.parametrize("name", ["sub/old.jsonl", "../x.jsonl", "", "/etc/hostname"])
def test_verify_fails_when_old_log_is_not_a_plain_file_name(capsys, env, name):
    content = b"old evidence\n"
    target = (env.tmp / name) if name and not name.startswith("/") else None
    forge(env, name, hashlib.sha256(content).hexdigest(), target, content)
    rc, out, err = verify(capsys, env)
    assert rc == 20, out + err


def test_write_failures_are_remembered_in_state_for_the_back_fill(capsys, env, monkeypatch):
    mismatch(capsys, env)
    monkeypatch.setattr(audit, "append", boom)
    assert rebase(capsys, env)[0] == 20
    assert st(env)["write_failure"]["lost_event_kind"] == "REBASELINE"
