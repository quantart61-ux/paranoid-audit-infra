from __future__ import annotations
import argparse, json, pathlib, re, sys
from dataclasses import dataclass, asdict
from typing import Iterable, List

SKIP_DIRS = {".venv", "build", ".git", "__pycache__", "fixtures", "node_modules"}
CPP_EXT = {".cpp", ".hpp", ".h", ".cc", ".cxx"}
PY_EXT = {".py"}
BUILD_NAMES = {"CMakeLists.txt", "Makefile"}
BUILD_EXT = {".sh", ".cmake", ".mk"}

RE_FASTMATH = re.compile(r"(-ffast-math|-Ofast|fastmath\s*=\s*True)")  # audit-gate: ignore AG001
RE_ALLOC = re.compile(r"(\bnew\s+[A-Za-z_(]|\bmalloc\s*\(|\bcalloc\s*\(|\brealloc\s*\()")
RE_ORJSON = re.compile(r"\borjson\.dumps\s*\(")
RE_SANITIZED = re.compile(r"(sanitize|isfinite|isnan|isinf)")
RE_IGNORE = re.compile(r"audit-gate:\s*ignore\s+(AG\d+)")


RE_SORT = re.compile(r"\bstd::(ranges::)?(sort|stable_sort|nth_element|partial_sort)\s*\(")
RE_ALIGNAS = re.compile(r"\balignas\s*\(")
RE_EXTERN_C = re.compile(r'extern\s+"C"')


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    file: str
    line: int
    message: str


def _strip_cpp_comment(line: str) -> str:
    i = line.find("//")
    return line if i < 0 else line[:i]


def _scan_text(path: pathlib.Path, text: str) -> List[Finding]:
    out: List[Finding] = []
    ext = path.suffix
    is_cpp = ext in CPP_EXT
    is_py = ext in PY_EXT
    is_build = path.name in BUILD_NAMES or ext in BUILD_EXT or is_py
    lines = text.splitlines()

    for n, raw in enumerate(lines, 1):
        if is_build and RE_FASTMATH.search(raw) and not raw.lstrip().startswith("#"):
            out.append(Finding("AG001", "error", str(path), n,
                               "fast-math disables NaN/Inf detection"))
        if is_cpp:
            code = _strip_cpp_comment(raw)
            if RE_ALLOC.search(code):
                out.append(Finding("AG002", "warning", str(path), n,
                                   "dynamic allocation (check it is not in a hot path)"))

    if is_cpp:
        code_lines = [_strip_cpp_comment(x) for x in lines]
        has_finite_check = bool(RE_SANITIZED.search("\n".join(code_lines)))
        for n, code in enumerate(code_lines, 1):
            if RE_SORT.search(code) and not has_finite_check:
                out.append(Finding("AG004", "error", str(path), n,
                                   "sort/select without any isfinite check in file (NaN breaks ordering)"))
        if RE_EXTERN_C.search("\n".join(code_lines)):
            for n, code in enumerate(code_lines, 1):
                if RE_ALIGNAS.search(code):
                    out.append(Finding("AG005", "warning", str(path), n,
                                       "alignas in a file exposing extern C (keep ABI structs naturally aligned)"))

    if is_py and RE_ORJSON.search(text) and not RE_SANITIZED.search(text):
        for n, raw in enumerate(lines, 1):
            if RE_ORJSON.search(raw):
                out.append(Finding("AG003", "error", str(path), n,
                                   "orjson.dumps turns NaN/Inf into null; sanitize floats first"))
    return [f for f in out if not _ignored(lines, f)]


def _ignored(lines, f) -> bool:
    m = RE_IGNORE.search(lines[f.line - 1])
    return bool(m and m.group(1) == f.rule)


def iter_files(root: pathlib.Path) -> Iterable[pathlib.Path]:
    if root.is_file():
        yield root
        return
    for p in sorted(root.rglob("*")):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        if p.suffix in CPP_EXT | PY_EXT | BUILD_EXT or p.name in BUILD_NAMES:
            yield p


def scan(root: str) -> List[Finding]:
    findings: List[Finding] = []
    for p in iter_files(pathlib.Path(root)):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        findings.extend(_scan_text(p, text))
    return findings


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="audit-gate")
    ap.add_argument("path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    findings = scan(args.path)
    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        for f in findings:
            print(f"{f.file}:{f.line}: [{f.severity}] {f.rule} {f.message}")
        errors = sum(f.severity == "error" for f in findings)
        print(f"audit-gate: {len(findings)} findings ({errors} errors)")
    return 1 if any(f.severity == "error" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
