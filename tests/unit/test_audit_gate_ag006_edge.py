import sys, pathlib
import pytest
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness import audit_gate

CASES = [
    ("t1.cpp", "void f(){ throw 1; }\n", True),
    ("t2.cpp", "// throw here\nint a;\n", False),
    ("t3.cpp", 'const char* s = "throw";\n', False),
    ("t4.cpp", "/* throw */ int a;\n", False),
    ("t5.cpp", "int rethrow_count = 0;\n", False),
    ("t6.cpp", "void f(){ try{}catch(...){ throw; } }\n", True),
    ("t7.cpp", "int x = y ? 1 : (throw 2);\n", True),
    ("t8.cpp", "void f(){ throw 1; } // audit-gate: ignore AG006\n", False),
    ("t9.hpp", "inline void f(){ throw 1; }\n", True),
    ("t10.py", "x = 'throw'\nthrow = 1\n", False),
    ("t11.cpp", "void f() throw();\n", True),  # known false positive: old dynamic exception spec
]


@pytest.mark.parametrize("name,text,flagged", CASES)
def test_ag006_cases(name, text, flagged):
    hit = [f for f in audit_gate._scan_text(pathlib.Path(name), text) if f.rule == "AG006"]
    assert bool(hit) == flagged
    if hit:
        assert hit[0].severity == "error" and hit[0].line == 1


def test_ag006_reports_the_right_line():
    text = "int a;\nint b;\nvoid f(){ throw 1; }\n"
    hits = [f.line for f in audit_gate._scan_text(pathlib.Path("x.cpp"), text) if f.rule == "AG006"]
    assert hits == [3]
