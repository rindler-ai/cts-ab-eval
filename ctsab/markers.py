"""Method-marker grep over a transcript.

    bin/marker-grep stream.jsonl [--allow PRIVATE-ALLOWLIST.txt] [--base REPO REV] [--json]

Every line of the transcript (assistant text, tool inputs, tool results) is
searched for config/markers.txt (tokens only the method coins). A hit is not
counted when its own line matches an allowlist regex (text that exists at the
base in BOTH arms, kept privately), or when that line, stripped of a tool's
line-number or path prefix, occurs verbatim in the run's prepared base
(`git grep -F` at REV): an agent that reads base files is not a leak. Protocol: any counted hit in an OFF run is a leak, and that run is
rerun once. The driver runs this on every run; where the results collector
reads, it stores only the leak flag (OFF and hits > 0), so the results stay
blind; it tells the operator when an OFF run needs its rerun.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from .common import harness_root
from .repo_setup import agent_git
from .scrub import load_patterns

WINDOW = 160
MIN_BASE_LINE = 12
LINE_PREFIX = re.compile(r"^(?:\s*\d+(?:\t|\u2192|: |\| ))|^(?:[\w./@+-]+[:-]\d+[:-])")


def _base_candidates(own_line: str) -> list[str]:
    """The hit's line as it would sit in a file: without JSON framing or a tool's prefix."""
    out = []
    seg = own_line
    k = seg.rfind('": "')
    for s in ([seg[k + 4:]] if k != -1 else []) + [seg]:
        s = re.split(r'"(?:,|\}|\])', s)[0] if '"' in s else s
        s = LINE_PREFIX.sub("", s).strip()
        if len(s) >= MIN_BASE_LINE:
            out.append(s)
    return list(dict.fromkeys(out))


def in_base(base: tuple[str, str] | None, own_line: str, cache: dict) -> bool:
    if not base:
        return False
    repo, rev = base
    for cand in _base_candidates(own_line):
        if cand not in cache:
            # the run's repo: host git through the hardened wrapper (no repo config runs on the host)
            p = agent_git(repo, "grep", "-q", "-F", "--no-textconv", "-e", cand, rev, check=False)
            cache[cand] = p.returncode == 0
        if cache[cand]:
            return True
    return False


def grep(path: str, allow: list[re.Pattern] | None = None, markers: list[re.Pattern] | None = None,
         base: tuple[str, str] | None = None) -> dict:
    markers = markers or load_patterns(os.path.join(harness_root(), "config", "markers.txt"))
    allow = allow or []
    hits, allowed, in_base_n, cache = [], 0, 0, {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for ln, line in enumerate(fh, 1):
            text = line
            try:
                text = json.dumps(json.loads(line), ensure_ascii=False)
            except json.JSONDecodeError:
                pass
            text = text.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')
            for m in markers:
                for mm in m.finditer(text):
                    a0 = text.rfind("\n", 0, mm.start()) + 1
                    a1 = text.find("\n", mm.end())
                    own_line = text[max(a0, mm.start() - 400): (a1 if a1 != -1 else len(text))][:800]
                    win = text[max(0, mm.start() - WINDOW): mm.end() + WINDOW]
                    if any(a.search(own_line) for a in allow):
                        allowed += 1
                        continue
                    if in_base(base, own_line, cache):
                        in_base_n += 1
                        continue
                    hits.append({"line": ln, "marker": m.pattern, "context": win.replace("\n", " ")[:2 * WINDOW]})
    return {"hits": len(hits), "allowed": allowed, "in_base": in_base_n, "examples": hits[:20]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="marker-grep")
    ap.add_argument("transcript")
    ap.add_argument("--allow", help="private allowlist: one regex per line")
    ap.add_argument("--base", nargs=2, metavar=("REPO", "REV"), help="the run's prepared base, for the verbatim check")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    allow = load_patterns(a.allow) if a.allow else []
    res = grep(a.transcript, allow, base=tuple(a.base) if a.base else None)
    if a.json:
        print(json.dumps(res, indent=1))
    else:
        print(f"{res['hits']} marker hits ({res['allowed']} allowlisted, {res['in_base']} verbatim base lines)")
        for h in res["examples"]:
            print(f"  line {h['line']}: {h['marker']}: ...{h['context'][:200]}...")
    return 1 if res["hits"] else 0


if __name__ == "__main__":
    sys.exit(main())
