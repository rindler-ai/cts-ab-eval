"""Diff scrubber for the blind graders, applied identically to both arms.

    bin/scrub-diff final.patch > scrubbed.patch      (report on stderr as JSON)

1. Drops whole file sections for docs and prose: docs/**, any *.md / *.mdx,
   anything with SPEC in its name, .claude/**, .loop/**, binary patches, plus
   the private config's extra globs. Graders are not told files were dropped.
2. In every remaining line of every hunk, a comment (whole-line, or trailing
   after code) that matches a method marker or a spec row id is removed. Code is
   never changed.
3. Checks its own work: each file's lines with ALL comments stripped must be
   byte-identical before and after (so only comments moved), and a marker grep
   over the result must be empty. Matches left in code (test names, strings)
   are reported as residual, and the packet is labelled.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys

from .common import harness_root

DEFAULT_EXCLUDE = ["docs/*", "*/docs/*", "*.md", "*.mdx", "*SPEC*", "*spec.md", ".claude/*", ".loop/*",
                   "*/.claude/*", "*/.loop/*"]

C_LIKE = {".go", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".mts", ".cts", ".java", ".c", ".h", ".cc",
          ".cpp", ".hpp", ".swift", ".kt", ".kts", ".rs", ".dart", ".css", ".scss", ".proto", ".gradle"}
HASH = {".py", ".sh", ".bash", ".zsh", ".yaml", ".yml", ".toml", ".rb", ".pl", ".mk", ".cfg", ".ini", ".conf", ".tf"}
HASH_NAMES = {"Makefile", "Dockerfile", ".gitignore", ".gitattributes", ".dockerignore", ".npmrc", ".env.example"}


def load_patterns(path: str) -> list[re.Pattern]:
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.strip() and not line.lstrip().startswith("#"):
                out.append(re.compile(line))
    return out


def default_patterns() -> tuple[list[re.Pattern], list[re.Pattern]]:
    """(method markers plus the wider scrub vocabulary, spec row ids)."""
    root = harness_root()
    return (load_patterns(os.path.join(root, "config", "markers.txt"))
            + load_patterns(os.path.join(root, "config", "scrub-words.txt")),
            load_patterns(os.path.join(root, "config", "row-ids.txt")))


def lang_of(path: str) -> str | None:
    base = os.path.basename(path)
    ext = os.path.splitext(base)[1]
    if ext in C_LIKE:
        return "c"
    if ext in HASH or base in HASH_NAMES:
        return "hash"
    return None


def _code_end(text: str, token: str) -> int | None:
    """Index where a trailing comment starts, outside string literals; None if none."""
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        else:
            if ch in "\"'`":
                quote = ch
            elif text.startswith(token, i) and (i == 0 or text[i - 1] in " \t;,)}]"):
                if token == "//" and i > 0 and text[i - 1] == ":":
                    i += 1
                    continue
                return i
        i += 1
    return None


def split_comment(body: str, lang: str | None) -> tuple[str, str]:
    """(code, comment) for one source line. Whole-line comments give ('', line)."""
    if lang is None:
        return body, ""
    s = body.lstrip()
    if lang == "c":
        if s.startswith(("//", "/*", "*/")) or s == "*" or s.startswith("* "):
            return "", body
        for tok in ("//", "/*"):
            k = _code_end(body, tok)
            if k is not None:
                return body[:k].rstrip(), body[k:]
        return body, ""
    if s.startswith("#") and not s.startswith("#!"):
        return "", body
    k = _code_end(body, "#")
    if k is not None and k > 0:
        return body[:k].rstrip(), body[k:]
    return body, ""


def _hit(text: str, pats: list[re.Pattern]) -> bool:
    return any(p.search(text) for p in pats)


def split_sections(diff: str) -> list[list[str]]:
    secs, cur = [], []
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if cur:
                secs.append(cur)
            cur = [line]
        else:
            cur.append(line)
    if cur:
        secs.append(cur)
    return secs


def section_path(sec: list[str]) -> str:
    m = re.match(r"diff --git a/(.+?) b/(.+)$", sec[0].rstrip("\n"))
    if not m:
        return ""
    return m.group(2)


def excluded(path: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(os.path.basename(path), g) for g in globs)


def _recount(hunk_header: str, lines: list[str]) -> str:
    m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$", hunk_header.rstrip("\n"))
    if not m:
        return hunk_header
    old = sum(1 for l in lines if l[:1] in (" ", "-"))
    new = sum(1 for l in lines if l[:1] in (" ", "+"))
    return f"@@ -{m.group(1)},{old} +{m.group(2)},{new} @@{m.group(3)}\n"


def scrub_section(sec: list[str], markers, rowids) -> tuple[list[str], dict]:
    path = section_path(sec)
    lang = lang_of(path)
    pats = markers + rowids
    out: list[str] = []
    stats = {"comments_removed": 0, "trailing_removed": 0}
    before_code: list[str] = []
    after_code: list[str] = []
    hunk_hdr, hunk_lines = None, []

    def flush():
        nonlocal hunk_hdr, hunk_lines
        if hunk_hdr is not None:
            if any(l[:1] in "+-" for l in hunk_lines) or hunk_lines:
                out.append(_recount(hunk_hdr, hunk_lines))
                out.extend(hunk_lines)
        hunk_hdr, hunk_lines = None, []

    for line in sec:
        if line.startswith("@@"):
            flush()
            hunk_hdr = line
            continue
        if hunk_hdr is None or line[:1] not in (" ", "+", "-") or line.startswith(("+++", "---")):
            if hunk_hdr is not None and line.startswith("\\"):
                hunk_lines.append(line)
                continue
            flush()
            out.append(line)
            continue
        sign, body = line[0], line[1:].rstrip("\n")
        code, comment = split_comment(body, lang)
        before_code.append(sign + code.strip())
        if comment and _hit(comment, pats):
            if code.strip() == "":
                stats["comments_removed"] += 1
                continue
            stats["trailing_removed"] += 1
            body = code
            # The kept text is this split's code, verbatim. Splitting it again is not the same split when an
            # inline /* */ comment sits before the removed // one (main run, 12-11), so it is not re-split.
            after_code.append(sign + code.strip())
            hunk_lines.append(sign + body + "\n")
            continue
        after_code.append(sign + split_comment(body, lang)[0].strip())
        hunk_lines.append(sign + body + "\n")
    flush()
    strip = lambda xs: [x for x in xs if x[1:] != ""]  # noqa: E731
    if strip(before_code) != strip(after_code):
        raise AssertionError(f"scrubber changed code in {path}")
    return out, stats


def scrub(diff: str, extra_exclude: list[str] | None = None, markers=None, rowids=None) -> tuple[str, dict]:
    if markers is None or rowids is None:
        markers, rowids = default_patterns()
    globs = DEFAULT_EXCLUDE + list(extra_exclude or [])
    kept, report = [], {"files_kept": 0, "files_dropped": 0, "binary_dropped": 0,
                        "comments_removed": 0, "trailing_removed": 0, "residual": []}
    for sec in split_sections(diff):
        path = section_path(sec)
        if not path:
            continue
        if excluded(path, globs):
            report["files_dropped"] += 1
            continue
        if any(l.startswith(("GIT binary patch", "Binary files")) for l in sec):
            report["binary_dropped"] += 1
            continue
        lines, st = scrub_section(sec, markers, rowids)
        report["comments_removed"] += st["comments_removed"]
        report["trailing_removed"] += st["trailing_removed"]
        report["files_kept"] += 1
        kept.extend(lines)
    out = "".join(kept)
    for i, line in enumerate(out.splitlines()):
        if line.startswith("diff --git") and _hit(line, markers):
            report["residual"].append({"line": i + 1, "kind": "path", "text": line[:160]})
        elif _hit(line, markers):
            report["residual"].append({"line": i + 1, "kind": "marker", "text": line[:160]})
        elif line[:1] in "+-" and _hit(line, rowids):
            report["residual"].append({"line": i + 1, "kind": "row-id-like", "text": line[:160]})
    report["residual_markers"] = sum(r["kind"] in ("marker", "path") for r in report["residual"])
    report["residual_rowid_like"] = sum(r["kind"] == "row-id-like" for r in report["residual"])
    return out, report


def scrub_file_text(path: str, text: str, markers=None, rowids=None) -> str:
    """Same comment rule over a whole file (for the post-change contents in a packet)."""
    if markers is None or rowids is None:
        markers, rowids = default_patterns()
    lang = lang_of(path)
    pats = markers + rowids
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\n")
        code, comment = split_comment(body, lang)
        if comment and _hit(comment, pats):
            if code.strip() == "":
                continue
            body = code
        out.append(body + ("\n" if line.endswith("\n") else ""))
    return "".join(out)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="scrub-diff")
    ap.add_argument("patch")
    ap.add_argument("--exclude", action="append", default=[], help="extra glob to drop (repeatable)")
    a = ap.parse_args(argv)
    with open(a.patch, encoding="utf-8", errors="replace") as fh:
        diff = fh.read()
    out, rep = scrub(diff, a.exclude)
    sys.stdout.write(out)
    sys.stderr.write(json.dumps(rep, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
