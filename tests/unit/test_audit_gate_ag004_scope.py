"""AG004 scope: the isfinite check must come EARLIER in the SAME function as the sort.
extern "C" and namespace blocks are transparent (the functions inside them are separate)."""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness import audit_gate

ISF = "#include <cmath>\n#include <algorithm>\n"


def ag004(tmp_path, body):
    (tmp_path / "k.cpp").write_text(ISF + body)
    return sorted(f.line for f in audit_gate.scan(str(tmp_path)) if f.rule == "AG004")


def test_check_before_sort_in_same_function_inside_extern_c_is_clean(tmp_path):
    body = ('extern "C" {\n'
            'int f(double* a, int n) noexcept {\n'
            '  for (int i = 0; i < n; ++i) if (!std::isfinite(a[i])) return 2;\n'
            '  std::sort(a, a + n);\n'
            '  return 0;\n'
            '}\n'
            '}\n')
    assert ag004(tmp_path, body) == []


def test_check_before_sort_inside_namespace_is_clean(tmp_path):
    body = ('namespace k {\n'
            'void f(double* a, int n) { if (!std::isfinite(a[0])) return; std::sort(a, a + n); }\n'
            '}\n')
    assert ag004(tmp_path, body) == []


def test_check_in_another_function_inside_extern_c_is_flagged(tmp_path):
    body = ('extern "C" {\n'
            'bool ok(double x) noexcept { return std::isfinite(x); }\n'
            'void f(double* a, int n) noexcept { std::sort(a, a + n); }\n'
            '}\n')
    assert ag004(tmp_path, body) == [5]


def test_check_after_sort_in_same_function_is_flagged(tmp_path):
    body = ('void f(double* a, int n) {\n'
            '  std::sort(a, a + n);\n'
            '  if (!std::isfinite(a[0])) return;\n'
            '}\n')
    assert ag004(tmp_path, body) == [4]


def test_second_function_needs_its_own_check(tmp_path):
    body = ('namespace k {\n'
            'void f(double* a, int n) { if (!std::isfinite(a[0])) return; std::sort(a, a + n); }\n'
            'void g(double* a, int n) { std::sort(a, a + n); }\n'
            '}\n')
    assert ag004(tmp_path, body) == [5]


def test_check_only_in_a_comment_or_string_does_not_count(tmp_path):
    body = ('void f(double* a, int n) {\n'
            '  // std::isfinite checked elsewhere\n'
            '  const char* s = "isfinite";\n'
            '  std::sort(a, a + n);\n'
            '}\n'
            'bool ok(double x) { return std::isfinite(x); }\n')
    assert ag004(tmp_path, body) == [6]


def test_real_kernel_var_es_is_clean():
    findings = audit_gate.scan(str(ROOT / "runtime_shield"))
    assert not [f for f in findings if f.rule == "AG004"]
