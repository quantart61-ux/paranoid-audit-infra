#!/usr/bin/env bash
# T14 power loss with dm-flakey (THREAT_MODEL T14; xfstests method). Needs root, a loop device and
# the dm_flakey module. It works ONLY on a 256 MiB image file in a temp dir; it never touches a disk.
# Per run: a writer appends audit records (fsync each) on an ext4 fs on a flakey device; at a random
# moment the writer is stopped, the records it reported are noted, the device starts DROPPING every
# write (power cut: what is not on the device is lost), the writer is killed, the fs is unmounted
# (dirty page cache is lost), writes are allowed again and the fs remounted. Then:
#   1. every record append() reported before the cut is in the log, byte-identical;
#   2. verify_chain is ok, or fails only on the LAST line (torn tail);
#   3. on a torn tail, the next append() raises AuditWriteError and writes nothing.
# Usage: sudo scripts/powerloss_test.sh            (N=20 runs; PY=path to python; DRY=1: no dm, SIGKILL only)
# Exit: 0 all runs pass, 1 an invariant failed, 2 setup problem.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
PY=${PY:-$REPO/.venv/bin/python}; N=${N:-20}; DRY=${DRY:-0}
[ -x "$PY" ] || { echo "python not found: $PY"; exit 2; }
W=$(mktemp -d); MNT=$W/mnt; NAME=paranoid_flakey_$$; LOOP=""
mkdir -p "$MNT"
cleanup() {
  [ "$DRY" = 1 ] || { umount "$MNT" 2>/dev/null; dmsetup remove "$NAME" 2>/dev/null; [ -n "$LOOP" ] && losetup -d "$LOOP"; }
  rm -rf "$W"
}
trap cleanup EXIT

if [ "$DRY" != 1 ]; then
  [ "$(id -u)" = 0 ] || { echo "run with sudo (needs a loop device and device-mapper)"; exit 2; }
  for t in losetup dmsetup blockdev mkfs.ext4 mount umount; do command -v "$t" >/dev/null || { echo "missing: $t"; exit 2; }; done
  modprobe dm_flakey || { echo "dm_flakey not available"; exit 2; }
  truncate -s 256M "$W/disk.img"
  LOOP=$(losetup --show -f "$W/disk.img") || exit 2
  SZ=$(blockdev --getsz "$LOOP")
  ALLOW="0 $SZ flakey $LOOP 0 180 0"
  DROP="0 $SZ flakey $LOOP 0 0 180 1 drop_writes"
  dmsetup create "$NAME" --table "$ALLOW" || exit 2
  mkfs.ext4 -q "/dev/mapper/$NAME" || exit 2
  table() { dmsetup suspend --nolockfs "$NAME" && dmsetup load "$NAME" --table "$1" && dmsetup resume "$NAME"; }
fi

CHILD='
import sys
sys.path.insert(0, sys.argv[2])
from governance import audit
out = open(sys.argv[3], "a", buffering=1)
i = 0
while True:
    r = audit.append(sys.argv[1], {"kind": "POWERLOSS_TEST", "i": i, "pad": "x" * 2000})
    out.write(str(r["seq_id"]) + " " + r["entry_hash"] + "\n")
    i += 1
'
CHECK='
import sys
sys.path.insert(0, sys.argv[3])
from governance import audit
log, rep = sys.argv[1], sys.argv[2]
reported = dict(l.split() for l in open(rep) if l.strip())
try:
    data = open(log, "rb").read()
except FileNotFoundError:
    data = None
if data is None:
    print("FAIL log file missing" if reported else "OK clean (no file, nothing reported)"); sys.exit(1 if reported else 0)
on_disk = {}
for line in data.split(b"\n")[:-1] if data.endswith(b"\n") else data.split(b"\n")[:-1]:
    try:
        body, h = audit.split_line(line + b"\n"); on_disk[str(audit.parse_body(body)["seq_id"])] = h
    except ValueError:
        break
lost = [s for s, h in reported.items() if on_disk.get(s) != h]
if lost:
    print(f"FAIL {len(lost)} reported record(s) lost or changed, first seq {sorted(lost, key=int)[0]}"); sys.exit(1)
ok, msg = audit.verify_chain(log)
if ok:
    if data and not data.endswith(b"\n"):
        print("FAIL verify ok on a torn tail"); sys.exit(1)
    print(f"OK clean reported={len(reported)} on_disk={len(on_disk)}"); sys.exit(0)
last = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
if not msg.startswith(f"line {last}:"):
    print(f"FAIL damage not at the last line ({last}): {msg}"); sys.exit(1)
size = len(data)
try:
    audit.append(log, {"kind": "AFTER_POWER_LOSS"}); print("FAIL append accepted on a torn tail"); sys.exit(1)
except audit.AuditWriteError:
    pass
if len(open(log, "rb").read()) != size:
    print("FAIL append wrote on a torn tail"); sys.exit(1)
print(f"OK torn reported={len(reported)} on_disk={len(on_disk)} ({msg})")
'
clean=0; torn=0; fail=0
for run in $(seq "$N"); do
  [ "$DRY" = 1 ] || mount "/dev/mapper/$NAME" "$MNT" || exit 2
  rm -f "$MNT/audit.jsonl"; : > "$W/reported.txt"
  [ "$DRY" = 1 ] || sync
  "$PY" -c "$CHILD" "$MNT/audit.jsonl" "$REPO" "$W/reported.txt" & pid=$!
  # precondition (no false PASS): the writer is alive and has reported at least one record
  for _ in $(seq 200); do [ -s "$W/reported.txt" ] && break; kill -0 "$pid" 2>/dev/null || break; sleep 0.05; done
  sleep "$("$PY" -c "import random; print(round(random.uniform(0.0, 0.5), 3))")"
  if ! kill -STOP "$pid" 2>/dev/null || [ ! -s "$W/reported.txt" ]; then
    echo "run $run: FAIL the writer died or reported nothing (setup problem, not a result)"; fail=$((fail+1))
    kill -KILL "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; [ "$DRY" = 1 ] || umount "$MNT"; continue
  fi                                      # frozen: everything in reported.txt has returned
  cp "$W/reported.txt" "$W/before_cut.txt"
  [ "$DRY" = 1 ] || table "$DROP"         # power cut: from now on nothing reaches the device
  kill -KILL "$pid"; wait "$pid" 2>/dev/null
  if [ "$DRY" != 1 ]; then umount "$MNT"; table "$ALLOW"; mount "/dev/mapper/$NAME" "$MNT" || exit 2; fi
  res=$("$PY" -c "$CHECK" "$MNT/audit.jsonl" "$W/before_cut.txt" "$REPO"); rc=$?
  echo "run $run: $res"
  case "$rc:$res" in 0:"OK clean"*) clean=$((clean+1));; 0:"OK torn"*) torn=$((torn+1));; *) fail=$((fail+1));; esac
  [ "$DRY" = 1 ] || umount "$MNT"
done
echo "runs=$N clean=$clean torn=$torn fail=$fail mode=$([ "$DRY" = 1 ] && echo dry-sigkill || echo dm-flakey)"
[ "$fail" -eq 0 ] && echo POWERLOSS_OK
[ "$fail" -eq 0 ]
