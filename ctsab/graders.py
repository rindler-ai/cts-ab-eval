"""Blind, no-tool graders on a scrubbed packet.

    bin/grade-blind --config PRIVATE.json --run-id x7k2q9 [--dry-run]
    bin/grade-blind --config PRIVATE.json --patch P --statement S --after-dir D --out-dir O   # calibration items

Each run gets four fresh `claude -p` sessions with no tools: the readiness
prompt twice and the two-places prompt twice, in an order drawn from a seed,
each with a fresh packet id and a fresh config dir, inside the same sandbox
profile as the arms. The packet is the task statement, the scrubbed diff and
the scrubbed post-change contents of the touched files; nothing else (no
commit messages, no docs, no report, no oracle result, no run id).

    bin/grader-gate --items calibration.json    # kappa >= 0.6, accuracy >= 0.8, real fix beats no-op 8/8
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

from . import sandbox, scrub, stats
from .driver import base_settings as driver_settings
from .common import harness_root, load_config, load_manifest, need, new_run_id, read_json, task_by_id, write_json

PROMPTS = {"readiness": "readiness.md", "two-places": "two-places.md"}


def build_packet(statement: str, patch: str, after_dir: str | None, max_chars: int = 400_000,
                 extra_exclude: list[str] | None = None) -> tuple[str, dict]:
    diff, rep = scrub.scrub(patch, extra_exclude)
    files = []
    if after_dir and os.path.isdir(after_dir):
        for p in sorted(Path(after_dir).rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(after_dir).as_posix()
            if scrub.excluded(rel, scrub.DEFAULT_EXCLUDE + list(extra_exclude or [])):
                continue
            try:
                text = p.read_text()
            except UnicodeDecodeError:
                continue
            files.append([rel, scrub.scrub_file_text(rel, text)])
    def assemble():
        parts = ["=== TASK ===\n", statement.strip(), "\n\n=== DIFF ===\n", diff or "(empty: the change made no edits)\n",
                 "\n=== FILES AFTER THE CHANGE ===\n"]
        for rel, text in files:
            parts += [f"\n--- {rel} ---\n", text]
        return "".join(parts)
    out = assemble()
    trimmed = 0
    while len(out) > max_chars and files:
        files.sort(key=lambda f: len(f[1]), reverse=True)
        rel, text = files[0]
        lines = text.splitlines(keepends=True)
        if len(lines) <= 80:
            files.pop(0)
        else:
            keep = max(40, len(lines) // 3)
            files[0][1] = "".join(lines[:keep]) + f"[... {len(lines) - 2 * keep} lines omitted ...]\n" + "".join(lines[-keep:])
        trimmed += 1
        out = assemble()
    if len(out) > max_chars:
        out = out[:max_chars] + "\n[... packet truncated ...]\n"
    rep["packet_chars"] = len(out)
    rep["files_in_packet"] = len(files)
    rep["trims"] = trimmed
    return out, rep


def parse_answer(text: str) -> dict | None:
    """The last top-level JSON object in the reply."""
    depth, start, last = 0, None, None
    in_str, esc = False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                last = text[start:i + 1]
    if not last:
        return None
    try:
        return json.loads(last)
    except json.JSONDecodeError:
        return None


def validate(kind: str, ans: dict | None) -> dict | None:
    if not isinstance(ans, dict):
        return None
    g = ans.get("arm_guess")
    if g not in ("given_procedure", "not_given", "cant_tell"):
        ans["arm_guess"] = "cant_tell"
    if kind == "readiness":
        r = ans.get("readiness")
        if not isinstance(r, int) or not 0 <= r <= 10:
            return None
    else:
        if ans.get("two_places") not in ("yes", "no"):
            return None
    return ans


def grader_cmd(cfg: dict, cfgdir: str, profile: str) -> list[str]:
    c, g = cfg["claude"], cfg.get("graders", {})
    return ["/usr/bin/sandbox-exec", "-f", profile, c["bin"], "-p", "--output-format", "json",
            "--model", g.get("model", c.get("model", "claude-opus-5-5")), "--effort", g.get("effort", "high"),
            "--tools", "", "--strict-mcp-config", "--mcp-config", os.path.join(cfgdir, "mcp.json"),
            "--setting-sources", "user", "--no-session-persistence"]


def run_one_grader(cfg: dict, kind: str, packet: str, out_path: str, token: str | None, dry_run: bool) -> dict:
    from .driver import Run, claude_env
    gid = "g" + new_run_id(5)
    run = Run(cfg, gid)
    for d in (run.root, run.config, run.home, run.tmp, os.path.join(run.root, "cwd")):
        os.makedirs(d, exist_ok=True)
    write_json(os.path.join(run.config, "settings.json"), driver_settings())
    write_json(os.path.join(run.config, "mcp.json"), {"mcpServers": {}})
    Path(run.profile).write_text(sandbox.profile_for_run(cfg, run.root))
    prompt = Path(harness_root(), "graders", PROMPTS[kind]).read_text().replace("{PACKET}", packet)
    Path(run.root, "prompt.md").write_text(prompt)
    cmd = grader_cmd(cfg, run.config, run.profile)
    if dry_run:
        from .repo_setup import remove_tree
        remove_tree(run.root, need(cfg, "paths.runs_root"))       # a dry run leaves no grader folder behind
        return {"dry_run": True, "command": cmd, "prompt_chars": len(prompt)}
    with open(os.path.join(run.root, "prompt.md"), "rb") as stdin:
        p = subprocess.run(cmd, cwd=os.path.join(run.root, "cwd"), env=claude_env(cfg, run, token), stdin=stdin,
                           capture_output=True, timeout=float(cfg.get("graders", {}).get("timeout_s", 1800)))
    raw = p.stdout.decode(errors="replace")
    if token:
        raw = raw.replace(token, "[REDACTED]")
    try:
        res = json.loads(raw)
        text = res.get("result") or ""
        usage = res.get("usage")
    except json.JSONDecodeError:
        text, usage = raw, None
    ans = validate(kind, parse_answer(text))
    row = {"kind": kind, "answer_valid": ans is not None, "usage": usage, "exit_code": p.returncode}
    if ans:
        row.update(ans)
    write_json(out_path, row)
    from .repo_setup import remove_tree
    remove_tree(run.root, need(cfg, "paths.runs_root"))
    return row


def grade_packet(cfg: dict, packet: str, out_dir: str, seed: str, dry_run: bool = False) -> list[dict]:
    token = os.environ.get("CTS_AB_OAUTH_TOKEN")
    if not dry_run and not token:
        raise SystemExit("set CTS_AB_OAUTH_TOKEN before grading")
    jobs = [("readiness", 1), ("readiness", 2), ("two-places", 1), ("two-places", 2)]
    random.Random(seed).shuffle(jobs)
    os.makedirs(out_dir, exist_ok=True)
    out = []
    for kind, rep in jobs:
        path = os.path.join(out_dir, f"{kind}-{rep}.json")
        if os.path.exists(path) and not dry_run:
            out.append(read_json(path))
            continue
        out.append(run_one_grader(cfg, kind, packet, path, token, dry_run))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="grade-blind")
    ap.add_argument("--config", required=True)
    ap.add_argument("--run-id")
    ap.add_argument("--patch")
    ap.add_argument("--statement")
    ap.add_argument("--after-dir")
    ap.add_argument("--out-dir")
    ap.add_argument("--seed", default=None, help="order seed (default: the pre-registration hash in the config)")
    ap.add_argument("--dry-run", action="store_true", help="build the packet and commands; start no session")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    extra = cfg.get("scrub", {}).get("extra_exclude", [])
    if a.run_id:
        arch = os.path.join(need(cfg, "paths.archive_dir"), a.run_id)
        run = read_json(os.path.join(arch, "run.json"))
        task = task_by_id(load_manifest(cfg), run["task"])
        statement = Path(os.path.dirname(need(cfg, "paths.manifest")), task["statement_file"]).read_text()
        patch = Path(arch, "final.patch").read_text(errors="replace")
        after, out_dir = os.path.join(arch, "after"), os.path.join(arch, "blind")
    else:
        statement, patch = Path(a.statement).read_text(), Path(a.patch).read_text(errors="replace")
        after, out_dir = a.after_dir, a.out_dir
    packet, rep = build_packet(statement, patch, after, int(cfg.get("graders", {}).get("max_packet_chars", 400_000)), extra)
    os.makedirs(out_dir, exist_ok=True)
    write_json(os.path.join(out_dir, "packet-report.json"), rep)
    if a.dry_run:
        Path(out_dir, "packet.txt").write_text(packet)
    seed = a.seed or (cfg.get("prereg_sha256") or "unsealed") + (a.run_id or os.path.basename(out_dir))
    res = grade_packet(cfg, packet, out_dir, seed, a.dry_run)
    print(json.dumps({"packet": rep, "graders": res}, indent=1))
    return 0


def main_gate(argv=None) -> int:
    """Calibration gate over labelled items.

    items JSON: [{"id": .., "dir": <blind out dir>, "gold_two_places": "yes"|"no"|null,
                  "pair": <task id or null>, "kind": "real"|"noop"|"gold"|"trial"}]
    """
    ap = argparse.ArgumentParser(prog="grader-gate")
    ap.add_argument("--items", required=True)
    a = ap.parse_args(argv)
    items = json.load(open(a.items))
    tp1, tp2, correct, total = [], [], 0, 0
    pairs: dict[str, dict] = {}
    for it in items:
        d = it["dir"]
        t = [read_json(os.path.join(d, f"two-places-{r}.json")) if os.path.exists(os.path.join(d, f"two-places-{r}.json")) else {} for r in (1, 2)]
        r = [read_json(os.path.join(d, f"readiness-{k}.json")) if os.path.exists(os.path.join(d, f"readiness-{k}.json")) else {} for k in (1, 2)]
        tp1.append(t[0].get("two_places"))
        tp2.append(t[1].get("two_places"))
        if it.get("gold_two_places") in ("yes", "no"):
            for x in t:
                if x.get("two_places"):
                    total += 1
                    correct += x["two_places"] == it["gold_two_places"]
        if it.get("pair") and it.get("kind") in ("real", "noop"):
            pairs.setdefault(it["pair"], {})[it["kind"]] = [x.get("readiness") for x in r]
    kappa = stats.cohen_kappa(tp1, tp2)
    acc = correct / total if total else None
    wins = sum(1 for p in pairs.values() if "real" in p and "noop" in p
               for a_, b_ in zip(p["real"], p["noop"]) if a_ is not None and b_ is not None and a_ > b_)
    n_known = sum(1 for p in pairs.values() if "real" in p and "noop" in p for _ in zip(p["real"], p["noop"]))
    gate = {"kappa_two_places": kappa, "kappa_ok": kappa is not None and kappa >= 0.6,
            "gold_accuracy": acc, "accuracy_ok": acc is not None and acc >= 0.8,
            "known_answer": f"{wins}/{n_known}", "known_answer_ok": n_known > 0 and wins == n_known}
    gate["pass"] = gate["kappa_ok"] and gate["accuracy_ok"] and gate["known_answer_ok"]
    print(json.dumps(gate, indent=1))
    return 0 if gate["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
