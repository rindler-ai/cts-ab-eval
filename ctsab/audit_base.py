"""Audit each task's base before the pilot (read-only, `git show`, no checkout).

    bin/audit-base --config PRIVATE.json [--task T07]

For every base: the project hook commands (and which the preparation turns into
the no-op), the project skills it deletes, every line of the instructions files
matching the config's audit patterns (lines telling an agent to drive the app or
run the live CLI), and how many times each declared line edit matches. A required
edit that matches 0 times, or an audit line no edit removes, is flagged.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

from .common import load_config, load_manifest, need


def show(src: str, rev: str, path: str) -> str | None:
    p = subprocess.run(["git", "-C", src, "show", f"{rev}:{path}"], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else None


def ls(src: str, rev: str, path: str) -> list[str]:
    p = subprocess.run(["git", "-C", src, "ls-tree", "--name-only", f"{rev}:{path}"], capture_output=True, text=True)
    return p.stdout.split() if p.returncode == 0 else []


def audit(cfg: dict, task: dict) -> dict:
    src = need(cfg, "paths.source_repo")
    rs = cfg.get("repo_setup", {})
    base = task["base"]
    out: dict = {"task": task["id"], "base": base[:12], "flags": []}
    settings = show(src, base, rs.get("settings_file", ".claude/settings.json"))
    hooks = []
    if settings:
        for ev, entries in (json.loads(settings).get("hooks") or {}).items():
            for ent in entries:
                for h in ent.get("hooks", []):
                    cmd = h.get("command", "")
                    noop = any(re.search(p, cmd) for p in rs.get("neutralize_hooks", []))
                    hooks.append({"event": ev, "script": re.sub(r'.*/', '', cmd.split()[0].strip('"')) if cmd else "",
                                  "args": cmd[-80:], "becomes_noop": noop})
    out["hooks"] = hooks
    out["skills_deleted"] = [s for d in rs.get("delete_paths", []) for s in ls(src, base, d)]
    pats = [re.compile(p) for p in cfg.get("audit", {}).get("patterns", [])]
    edits = rs.get("line_edits", [])
    out["edits"] = []
    for ed in edits:
        text = show(src, base, ed["file"]) or ""
        n = len(re.findall(ed["regex"], text, flags=re.MULTILINE))
        out["edits"].append({"id": ed.get("id"), "file": ed["file"], "matches": n})
        if ed.get("required") and n == 0:
            out["flags"].append(f"required edit {ed.get('id')} matches nothing")
    for f in cfg.get("audit", {}).get("files", ["CLAUDE.md", "AGENTS.md"]):
        text = show(src, base, f) or ""
        after = text
        for ed in edits:
            if ed["file"] == f:
                after = re.sub(ed["regex"], ed.get("replace", ""), after, flags=re.MULTILINE)
        for i, line in enumerate(after.splitlines(), 1):
            if any(p.search(line) for p in pats):
                out["flags"].append(f"{f}:{i} still says: {line[:160]}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="audit-base")
    ap.add_argument("--config", required=True)
    ap.add_argument("--task")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    tasks = [t for t in load_manifest(cfg)["tasks"] if not a.task or t["id"] == a.task]
    res = [audit(cfg, t) for t in tasks]
    print(json.dumps(res, indent=1))
    return 1 if any(r["flags"] for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
