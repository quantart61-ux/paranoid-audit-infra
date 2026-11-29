import sys, pathlib, math, tempfile, ctypes
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "unit"))
import orjson
from governance import audit
from governance.breaker import BreakerState, Config, Kind, step
from test_welford import lib
import test_neumaier as tn
import test_var_es as tv

rows = []

def row(name, default_out, ours_out, ok):
    rows.append((name, default_out, ours_out, "PASS" if ok else "FAIL"))

# 1. Catastrophic cancellation
naive = 0.0
for x in (1e100, 1.0, -1e100):
    naive += x
neu = tn.total([1e100, 1.0, -1e100])
row("1 cancellation 1e100+1-1e100", f"naive={naive}", f"neumaier={neu}", naive == 0.0 and neu == 1.0)

# 2. NaN in loss array (naive VaR = plain Python sort, picks element k)
data = [1.0, 2.0, math.nan, 4.0, 5.0]
naive_var = sorted(data)[3]
rc, v, e, _ = tv.call(data, 0.8)
row("2 NaN in VaR input", f"naive_var={naive_var} (no error)", f"rc={rc}, outputs untouched", rc == 1 and v == -1.0)

# 3. Inf in audit log
plain = orjson.dumps({"loss": math.inf})  # audit-gate: ignore AG003  # audit-gate: ignore AG003
with tempfile.TemporaryDirectory() as d:
    p = pathlib.Path(d) / "a.jsonl"
    audit.append(str(p), {"loss": math.inf})
    rec = orjson.loads(p.read_bytes().splitlines()[0])
    chain = audit.verify_chain(str(p))[0]
row("3 Inf in audit log", f"orjson={plain.decode()}", f"logged={rec['event']['loss']}, chain_ok={chain}",
    plain == b'{"loss":null}' and rec["event"]["loss"] == "+Inf" and chain)

# 4. Tail latency
cfg = Config(window_m=5, slow_n=2, clean_k=3)
bs = BreakerState()
states = []
for kind in (Kind.SOFT_SLOW, Kind.SOFT_SLOW, Kind.HARD_DEADLINE):
    bs, _ = step(bs, kind, 1, cfg)
    states.append(bs.state.value)
row("4 tail latency", "no reaction", " -> ".join(states), states == ["NORMAL", "DEGRADED", "TRIPPED"])

w = max(len(r[0]) for r in rows)
for r in rows:
    print(f"{r[0]:<{w}} | default: {r[1]:<32} | ours: {r[2]:<40} | {r[3]}")
sys.exit(0 if all(r[3] == "PASS" for r in rows) else 1)
