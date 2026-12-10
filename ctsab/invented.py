"""Strings the fix invented that its hidden tests pin: a statement can make them solvable only by saying them.

    bin/invented-strings --config PRIVATE.json --verdicts VERDICTS.json --keys K1,... \
        [--inputs DIR] --out OUT.json

A test that asserts on a name, sentence or receipt kind the fix made up (absent from the whole
base tree) cannot be passed by a correct fix that chose other words, unless the task statement
carries them. Many such tests fail as an assertion ("got undefined"), so the missing-symbol screen
does not see them.

For each key, from the private source clone, over EVERY file the freeze lays over (the fix's test
files, its support files: fixtures, data, expected outputs, helpers; and the base-pinned files),
each at the version the grader lays it at:
  1. tokens: in Go and JS/TS files, string literals (Go "..." and `...`; JS '...', "...", `...`
     split at ${...}; the word runs of /regex/ literals) and identifiers that look made up (an
     underscore or an inner capital, 6+ characters); in JSON, every key and string value; in any
     other text file, every line. Binary files are listed, not read;
  2. kept if the token occurs in the lines the fix ADDED to product (non-test, non-testdata) files,
     and occurs NOWHERE in the base tree (git grep -F at the parent; identifiers as whole words).
     For support files the check also runs the other way: a string the fix added to product code
     (split at format verbs and ${...}) that occurs inside the file, e.g. a golden line the product
     now prints;
  3. each kept token is attributed to the test rows whose body holds it, or, for a support file,
     the rows whose body names that file (else "file-level"); it lists every file that holds it
     (`holders`: file, version, test file or not, expected-output fixture or not), and, when
     DIR/<key>.txt holds the statement inputs (issue and stated goal), is marked stated or not
     (case-insensitive).
A support file counts as an expected-output fixture when its name or folder says so (golden,
expected, want, snapshot, .snap, .out, output, baseline) or a test line that names it also names a
want/expected/golden/snapshot value. Every laid file is listed in `files_scanned` with that mark,
so each hidden expected-output fixture can be hand-checked.
A key is flagged when an unstated token sits in a primary fail-to-pass row, at file level, or in an
expected-output fixture. Flags are for a person to judge; the tool never drops a task by itself.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

from . import freeze
from .common import load_config, need, read_json, write_json

MIN_LIT = 5
IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{5,}\b")
GO_LIT = re.compile(r'"((?:[^"\\\n]|\\.)*)"|`([^`]*)`')
JS_LIT = re.compile(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\]|\\.)*)`")
JS_RE = re.compile(r"(?:^|[=(,:!&|?{;\[]\s*)/((?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+)/[a-z]*")
RE_WORDS = re.compile(r"[A-Za-z][A-Za-z0-9 '_-]{%d,}" % (MIN_LIT - 1))
GO_FUNC = re.compile(r"^func (Test\w+)\(", re.M)
JS_TEST = re.compile(r"""\b(?:test|it)(?:\.only|\.skip)?\(\s*(['"`])((?:(?!\1)[^\\]|\\.)*)\1""")
JS_EXT = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")
FORMAT_SPLIT = re.compile(r"%[-+# 0-9.*]*[a-zA-Z]|\$\{[^}]*\}|\{\{[^}]*\}\}")
EXPECTED_NAME = re.compile(r"(?i)golden|expect|want|snapshot|baseline|\.snap$|\.out$|(^|[._-])out(put)?s?([._-]|$)")
EXPECTED_WORD = re.compile(r"(?i)want|expect|golden|snapshot")
MAX_FORWARD = 20000                     # tokens per support file checked against the added text
PIECE_EDGE = " \t:;,.!?-=|/()[]{}<>'\"`"


def _git(src: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", src, *args], capture_output=True, text=True, errors="replace")


def _show_bytes(src: str, sha: str, rel: str) -> bytes | None:
    p = subprocess.run(["git", "-C", src, "show", f"{sha}:{rel}"], capture_output=True)
    return p.stdout if p.returncode == 0 else None


def file_kind(path: str) -> str:
    low = path.lower()
    if low.endswith(".go"):
        return "go"
    if low.endswith(JS_EXT):
        return "js"
    if low.endswith(".json"):
        return "json"
    return "text"


def _unescape(s: str) -> str:
    return s.replace("\\'", "'").replace('\\"', '"').replace("\\`", "`").replace("\\\\", "\\")


def looks_made_up(ident: str) -> bool:
    return "_" in ident.strip("_") or re.search(r"[a-z][A-Z]", ident) is not None


def test_tokens(text: str, is_go: bool) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    lits = []
    if is_go:
        for m in GO_LIT.finditer(text):
            lits.append(m.group(1) if m.group(1) is not None else m.group(2))
    else:
        for m in JS_LIT.finditer(text):
            s = next(g for g in m.groups() if g is not None)
            lits += re.split(r"\$\{[^}]*\}", s) if m.group(3) is not None else [s]
        for m in JS_RE.finditer(text):
            body = re.sub(r"\\[sSdDwWbB]", " ", m.group(1))
            lits += [w.strip() for w in RE_WORDS.findall(re.sub(r"\\(.)", r"\1", body))]
    for s in lits:
        s = _unescape(s).strip()
        if len(s) >= MIN_LIT and re.search(r"[A-Za-z]", s) and "\n" not in s:
            out.add(("literal", s))
    for m in IDENT.finditer(text):
        if looks_made_up(m.group(0)):
            out.add(("identifier", m.group(0)))
    return out


def _json_strings(text: str) -> list[str]:
    try:
        data = json.loads(text)
    except ValueError:
        return [_unescape(m.group(1)) for m in re.finditer(r'"((?:[^"\\\n]|\\.)*)"', text)]
    out: list[str] = []

    def walk(x):
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            for k, v in x.items():
                out.append(k)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    return out


def data_tokens(text: str, kind: str) -> set[tuple[str, str]]:
    """JSON: every key and string value; other text: every line. Plus made-up identifiers."""
    out: set[tuple[str, str]] = set()
    for s in (_json_strings(text) if kind == "json" else [text]):
        for line in s.splitlines():
            line = line.strip()
            if IDENT.fullmatch(line) and looks_made_up(line):
                continue                    # a key like relabel_count is reported once, as an identifier
            if len(line) >= MIN_LIT and re.search(r"[A-Za-z]", line):
                out.add(("literal", line))
    for m in IDENT.finditer(text):
        if looks_made_up(m.group(0)):
            out.add(("identifier", m.group(0)))
    return out


def file_tokens(text: str, path: str) -> set[tuple[str, str]]:
    kind = file_kind(path)
    return test_tokens(text, kind == "go") if kind in ("go", "js") else data_tokens(text, kind)


def added_literals(added_files: dict[str, str]) -> set[tuple[str, str]]:
    """Strings and made-up identifiers in the lines the fix added to product files, string literals
    split at format verbs and ${...} (so a printed line can be found inside a golden file)."""
    out: set[tuple[str, str]] = set()
    for path, text in added_files.items():
        for kind, tok in file_tokens(text, path):
            if kind == "identifier":
                out.add((kind, tok))
                continue
            for piece in FORMAT_SPLIT.split(tok):
                piece = piece.strip(PIECE_EDGE)
                if len(piece) >= MIN_LIT and re.search(r"[A-Za-z]", piece):
                    out.add(("literal", piece))
    return out


def expected_output_why(path: str, test_texts: dict[str, str]) -> str | None:
    """Why a support file looks like an expected-output fixture (None when it does not)."""
    name, parent = os.path.basename(path), os.path.basename(os.path.dirname(path))
    if EXPECTED_NAME.search(name) or EXPECTED_NAME.search(parent):
        return "name"
    for tf in sorted(test_texts):
        for line in test_texts[tf].splitlines():
            if name in line and EXPECTED_WORD.search(line.replace(name, "")):
                return f"read as an expected value in {tf}"
    return None


def row_bodies(text: str, is_go: bool) -> list[tuple[str, int, int]]:
    """[(row name, start, end)] spans; a span ends where the next row begins."""
    rx = GO_FUNC if is_go else JS_TEST
    hits = [(m.group(1) if is_go else _unescape(m.group(2)), m.start()) for m in rx.finditer(text)]
    return [(n, s, hits[i + 1][1] if i + 1 < len(hits) else len(text)) for i, (n, s) in enumerate(hits)]


def added_product_files(src: str, base: str, fix: str, exclude: set[str]) -> dict[str, str]:
    """{product file: the lines the fix added to it}."""
    names = _git(src, "diff", "--name-only", "--diff-filter=AM", base, fix).stdout.split("\n")
    prod = [p for p in names if p and p not in exclude and not freeze._is_test(p)
            and "/testdata/" not in p and not p.startswith("testdata/")]
    out: dict[str, list[str]] = {}
    if not prod:
        return {}
    diff = _git(src, "diff", "--unified=0", "--no-color", "--no-ext-diff", "--no-textconv", base, fix, "--", *prod).stdout
    cur = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("+") and cur is not None:
            out.setdefault(cur, []).append(line[1:])
    return {p: "\n".join(v) for p, v in out.items()}


def added_product_text(src: str, base: str, fix: str, exclude: set[str]) -> str:
    return "\n".join(added_product_files(src, base, fix, exclude).values())


def in_base_tree(src: str, base: str, token: str, word: bool) -> bool:
    args = ["grep", "-q", "-I", "-F"] + (["-w"] if word else []) + ["-e", token, base]
    return _git(src, *args).returncode == 0


def scan(src: str, entry: dict, inputs_text: str | None) -> dict:
    base, fix = entry["parent_sha"], entry["fix_sha"]
    at_fix, at_base = freeze.overlay_sets(entry)
    laid = [(f, fix, "fix") for f in at_fix] + [(f, base, "base") for f in at_base]
    added_files = added_product_files(src, base, fix, set(at_fix) | set(at_base))
    added = "\n".join(added_files.values())
    added_idents = {m.group(0) for m in IDENT.finditer(added) if looks_made_up(m.group(0))}
    reverse = added_literals(added_files)
    red, _ = freeze.rows_for(entry)
    cross = set(entry.get("cross_surface_rows") or [])
    primary_red = {freeze._leaf(n) for n in red if n not in cross}
    found: dict[tuple[str, str], dict] = {}
    in_base: dict[tuple[str, str], bool] = {}

    def keep(kind: str, tok: str, holder: dict) -> dict | None:
        key = (kind, tok)
        if key not in found:
            if key not in in_base:
                in_base[key] = in_base_tree(src, base, tok, kind == "identifier")
            if in_base[key]:
                return None
            found[key] = {"kind": kind, "token": tok, "rows": [], "files": [], "holders": []}
        row = found[key]
        if holder["file"] not in row["files"]:
            row["files"].append(holder["file"])
            row["holders"].append(holder)
        return row

    # 1. test files: tokens the added product text holds, attributed to the row whose body holds them
    tests = [(f, sha, at) for f, sha, at in laid if freeze._is_test(f)]
    test_texts, test_spans = {}, {}
    for f, sha, at in tests:
        text = _git(src, "show", f"{sha}:{f}").stdout
        is_go = f.endswith(".go")
        spans = row_bodies(text, is_go)
        test_texts[f], test_spans[f] = text, spans
        for kind, tok in sorted(test_tokens(text, is_go)):
            if kind == "identifier":
                if tok not in added_idents:
                    continue
            elif tok not in added:
                continue
            row = keep(kind, tok, {"file": f, "at": at, "test_file": True, "expected_output": False})
            if row is None:
                continue
            for i in [m.start() for m in re.finditer(re.escape(tok), text)]:
                owner = next((n for n, s, e in spans if s <= i < e), None)
                if owner and owner not in row["rows"]:
                    row["rows"].append(owner)
    scanned = [{"file": f, "at": at, "test_file": True, "expected_output": False, "expected_output_why": None,
                "binary": False, "tokens": sum(f in r["files"] for r in found.values())} for f, _, at in tests]

    # 2. support, fixture and data files: both ways (their strings in the added text; the added strings in them)
    for f, sha, at in laid:
        if freeze._is_test(f):
            continue
        why = expected_output_why(f, test_texts)
        info = {"file": f, "at": at, "test_file": False, "expected_output": why is not None,
                "expected_output_why": why, "binary": False, "tokens": 0}
        scanned.append(info)
        blob = _show_bytes(src, sha, f)
        if blob is None:
            info["missing"] = True
            continue
        if b"\0" in blob[:8192]:
            info["binary"] = True
            continue
        text = blob.decode("utf-8", "replace")
        idents = {m.group(0) for m in IDENT.finditer(text)}
        hits: set[tuple[str, str]] = set()
        forward = sorted(file_tokens(text, f))
        if len(forward) > MAX_FORWARD:
            info["forward_capped"] = len(forward)
            forward = forward[:MAX_FORWARD]
        for kind, tok in forward:
            if (tok in added_idents) if kind == "identifier" else (tok in added):
                hits.add((kind, tok))
        for kind, tok in reverse:
            if (tok in idents) if kind == "identifier" else (tok in text):
                hits.add((kind, tok))
        name = os.path.basename(f)
        readers = [n for tf, spans in test_spans.items() for n, s, e in spans if name in test_texts[tf][s:e]]
        for kind, tok in sorted(hits):
            row = keep(kind, tok, {"file": f, "at": at, "test_file": False, "expected_output": why is not None})
            if row is None:
                continue
            info["tokens"] += 1
            for n in readers:
                if n not in row["rows"]:
                    row["rows"].append(n)

    flagged = []
    for row in found.values():
        if inputs_text is None:
            row["stated"] = None
        else:
            low = inputs_text.lower()
            row["stated"] = row["token"].lower() in low or row["token"].replace("_", " ").lower() in low
        row["in_primary_red"] = sorted(set(row["rows"]) & primary_red)
        row["file_level"] = not row["rows"]
        row["in_expected_output"] = any(h["expected_output"] for h in row["holders"])
        if row["stated"] is not True and (row["in_primary_red"] or row["file_level"] or row["in_expected_output"]):
            flagged.append(row["token"])
    return {"tokens": sorted(found.values(), key=lambda r: (r["kind"], r["token"])), "flagged": flagged,
            "inputs": inputs_text is not None, "files_scanned": scanned}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="invented-strings")
    ap.add_argument("--config", required=True)
    ap.add_argument("--verdicts", required=True)
    ap.add_argument("--keys", required=True)
    ap.add_argument("--inputs", help="folder of <key>.txt statement inputs (issue text and stated goal)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    src = need(cfg, "paths.source_repo")
    entries = read_json(a.verdicts)["entries"]
    out = {}
    for key in [k.strip() for k in a.keys.split(",") if k.strip()]:
        e = entries.get(key)
        if not e or e.get("status") != "verified":
            continue
        p = os.path.join(a.inputs, f"{key}.txt") if a.inputs else None
        text = open(p, encoding="utf-8").read() if p and os.path.exists(p) else None
        out[key] = scan(src, e, text)
        fx = [s for s in out[key]["files_scanned"] if s["expected_output"]]
        print(f"{key}: {len(out[key]['tokens'])} invented, flagged {out[key]['flagged'][:6]}"
              + ("" if text is not None else " (no inputs)")
              + (f"; {len(fx)} expected-output fixture(s) to hand-check, {sum(s['tokens'] for s in fx)} invented tokens in them"
                 if fx else ""), flush=True)
    write_json(a.out, out)
    return 1 if any(v["flagged"] for v in out.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
