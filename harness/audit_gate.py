from __future__ import annotations
import argparse, ast, json, pathlib, re, sys
from dataclasses import dataclass, asdict
from typing import Iterable, List, Optional, Tuple

SKIP_DIRS = {".venv", "build", ".git", "__pycache__", "fixtures", "node_modules"}
CPP_EXT = {".cpp", ".hpp", ".h", ".cc", ".cxx"}
PY_EXT = {".py"}
BUILD_NAMES = {"CMakeLists.txt", "Makefile"}
BUILD_EXT = {".sh", ".cmake", ".mk"}

RE_FASTMATH = re.compile(r"(-ffast-math|-Ofast|-funsafe-math-optimizations|-ffinite-math-only|fastmath\s*=\s*True)")  # audit-gate: ignore AG001
RE_PRAGMA_FAST = re.compile(r'#\s*pragma\s+GCC\s+optimize\s*\(\s*"[^"]*(Ofast|fast-math)')
RE_ALLOC = re.compile(r"(\bnew\s+[A-Za-z_(]|::\s*operator\s+new\b|\bstd::make_(unique|shared)\b|\bmalloc\s*\(|\bcalloc\s*\(|\brealloc\s*\()")
RE_SORT = re.compile(r"\bstd::(?:ranges::)?(?:sort|stable_sort|nth_element|partial_sort)\s*\(")
RE_SORT_BARE = re.compile(r"(?<![\w.:>])(?:sort|stable_sort|nth_element|partial_sort)\s*\(")
RE_USING_STD = re.compile(r"\busing\s+namespace\s+std\s*;")
RE_FINITE = re.compile(r"(sanitize|finite|isnan|isinf)")
RE_ALIGNAS = re.compile(r"\balignas\s*\(")
RE_EXTERN_C = re.compile(r'extern\s+"C"')
RE_THROW = re.compile(r"\bthrow\b")
RE_IGNORE = re.compile(r"audit-gate:\s*ignore\s+(AG\d+)")
RE_TRANSPARENT = re.compile(r'(extern\s+"C?"|\bnamespace(\s+[A-Za-z_]\w*)?)\s*$')


def _function_ids(code: str) -> List[int]:
    """Per character of `code` (comments and strings already blanked): the id of the outermost
    function-like block it is in, or 0 outside any. `extern "C" {` and `namespace x {` blocks are
    transparent, so the functions inside them get their own ids."""
    ids, stack, cur, nxt = [], [], 0, 0
    for i, c in enumerate(code):
        if c == "{":
            before = code[max(0, i - 200):i]
            kind = "T" if RE_TRANSPARENT.search(before) else "B"
            stack.append(kind)
            if kind == "B" and stack.count("B") == 1:
                nxt += 1
                cur = nxt
        ids.append(cur)
        if c == "}" and stack:
            if stack.pop() == "B" and stack.count("B") == 0:
                cur = 0
    return ids


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    file: str
    line: int
    message: str


def _cpp_code_lines(text: str, blank_strings: bool = True) -> List[str]:
    """Return one string per source line with comments (and optionally string contents) removed."""
    out: List[str] = []
    cur: List[str] = []
    state = "code"
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "\n":
            out.append("".join(cur))
            cur = []
            if state in ("line", "str", "chr"):
                state = "code"
            i += 1
            continue
        if state == "code":
            if c == "/" and nxt == "/":
                state = "line"
                i += 2
                continue
            if c == "/" and nxt == "*":
                state = "block"
                i += 2
                continue
            if c == '"':
                state = "str"
            elif c == "'":
                state = "chr"
            cur.append(c)
        elif state == "block":
            if c == "*" and nxt == "/":
                state = "code"
                i += 2
                continue
        elif state in ("str", "chr"):
            if c == "\\" and nxt != "\n":
                if not blank_strings:
                    cur.append(c + nxt)
                i += 2
                continue
            if (state == "str" and c == '"') or (state == "chr" and c == "'"):
                state = "code"
                cur.append(c)
            elif not blank_strings:
                cur.append(c)
        i += 1
    out.append("".join(cur))
    return out


def _orjson_info(text: str) -> Optional[Tuple[List[int], bool]]:
    """Return (lines of orjson.dumps calls, file has a finite/sanitize step), or None if unparseable."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    mod_alias, fn_alias = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "orjson":
                    mod_alias.add(a.asname or "orjson")
        elif isinstance(node, ast.ImportFrom) and node.module == "orjson":
            for a in node.names:
                if a.name == "dumps":
                    fn_alias.add(a.asname or "dumps")
    calls: List[int] = []
    sanitized = False
    for node in ast.walk(tree):
        name = None
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = node.name
        if name and RE_FINITE.search(name):
            sanitized = True
        if isinstance(node, ast.Call):
            f = node.func
            via_module = (isinstance(f, ast.Attribute) and f.attr == "dumps"
                          and isinstance(f.value, ast.Name) and f.value.id in mod_alias)
            via_name = isinstance(f, ast.Name) and f.id in fn_alias
            if via_module or via_name:
                calls.append(node.lineno)
    return sorted(set(calls)), sanitized


def _ignored(lines: List[str], f: Finding) -> bool:
    if f.line - 1 >= len(lines):
        return False
    m = RE_IGNORE.search(lines[f.line - 1])
    return bool(m and m.group(1) == f.rule)


def _scan_text(path: pathlib.Path, text: str) -> List[Finding]:
    out: List[Finding] = []
    ext = path.suffix
    is_cpp = ext in CPP_EXT
    is_py = ext in PY_EXT
    is_shell_like = path.name in BUILD_NAMES or ext in BUILD_EXT
    lines = text.splitlines()
    code = _cpp_code_lines(text) if is_cpp else []

    for n, raw in enumerate(lines, 1):
        if is_shell_like:
            scan_line = re.sub(r"(^|\s)#.*$", "", raw)
        elif is_py and not raw.lstrip().startswith("#"):
            scan_line = raw
        else:
            scan_line = ""
        if RE_FASTMATH.search(scan_line):
            out.append(Finding("AG001", "error", str(path), n,
                               "fast-math disables NaN/Inf detection"))
        if is_cpp:
            if RE_PRAGMA_FAST.search(raw) and not raw.lstrip().startswith("//"):
                out.append(Finding("AG001", "error", str(path), n,
                                   "pragma enables fast-math"))
            if n <= len(code) and RE_ALLOC.search(code[n - 1]):
                out.append(Finding("AG002", "warning", str(path), n,
                                   "dynamic allocation (check it is not in a hot path)"))
            if n <= len(code) and RE_THROW.search(code[n - 1]):
                out.append(Finding("AG006", "error", str(path), n,
                                   "throw in code built with -fno-exceptions"))

    if is_cpp:
        joined = "\n".join(code)
        has_check = bool(RE_FINITE.search(joined))
        bare_ok = bool(RE_USING_STD.search(joined))
        exposes_c = bool(RE_EXTERN_C.search("\n".join(_cpp_code_lines(text, blank_strings=False))))
        fid = _function_ids(joined)
        starts, pos = [], 0
        for c in code:
            starts.append(pos)
            pos += len(c) + 1
        checks = [(m.start(), fid[m.start()]) for m in RE_FINITE.finditer(joined)]
        for n, c in enumerate(code[:len(lines)], 1):
            m = RE_SORT.search(c) or (bare_ok and RE_SORT_BARE.search(c))
            if not m:
                pass
            elif not has_check:
                out.append(Finding("AG004", "error", str(path), n,
                                   "sort/select without any isfinite check in file (NaN breaks ordering)"))
            else:
                at = starts[n - 1] + m.start()
                if not any(p < at and f == fid[at] and f != 0 for p, f in checks):
                    out.append(Finding("AG004", "error", str(path), n,
                                       "sort/select without an isfinite check earlier in the same function"))
            if exposes_c and RE_ALIGNAS.search(c):
                out.append(Finding("AG005", "warning", str(path), n,
                                   "alignas in a file exposing extern C (keep ABI structs naturally aligned)"))

    if is_py:
        info = _orjson_info(text)
        if info and not info[1]:
            for n in info[0]:
                out.append(Finding("AG003", "error", str(path), n,
                                   "orjson.dumps turns NaN/Inf into null; sanitize floats first"))
    return [f for f in out if not _ignored(lines, f)]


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
