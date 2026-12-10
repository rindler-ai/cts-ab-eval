"""Task statements: an isolated writer, a script check, two isolated screeners.

    bin/write-statements --config PRIVATE.json --verdicts V.json --candidates C.json --invented I.json \
                         --inputs DIR --keys K1,K2,... --out DIR [--dry-run]

Per task (one `claude -p` at a time, each in a fresh config dir inside the arms' sandbox, no tools):
1. The writer gets only the statement inputs (the issue and the fix's stated goal; the goal alone when
   the candidate list says the issue is not the task) and statements/writer.md. Never the diff.
2. A script rejects the statement if it names a file the fix changed, an identifier on a changed
   line, a hidden test's name, or a method word (config/markers.txt and config/scrub-words.txt), or
   if it drops a string a fail-to-pass row pins that the inputs state (bin/invented-strings). The
   writer is told only the offending words it wrote itself, or the inputs' own phrase, and retries
   (at most 3 writes).
3. Two screeners each get the statement, the hidden tests and the reference fix and judge it
   solvable, leak-free and free of procedure (statements/screener.md). Both must pass.
4. On a screener failure the writer rewrites once from the screeners' notes, adding a fact only if
   the inputs state it (else "cannot"), then the script check and two fresh screeners run again. A
   second failure drops the task. A dropped task is never patched with hints.

The token is read from $CTS_AB_OAUTH_TOKEN and redacted from everything written.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import sandbox
from .driver import base_settings as driver_settings
from .common import box_gate, harness_root, load_config, need, new_run_id, read_json, write_json
from .graders import parse_answer

ALLOW_CAMEL = {"JavaScript", "TypeScript", "GitHub", "macOS", "iOS", "iPhone", "iPad", "OAuth", "WebSocket",
               "YouTube", "LinkedIn", "PowerShell", "NodeJS", "VSCode", "JSON", "README"}
IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{5,}\b")
TEST_PATH = re.compile(r"(_test\.go$|\.test\.[cm]?[jt]sx?$|\.test\.cts$|\.test\.mts$|(^|/)tests?/|(^|/)__tests__/|(^|/)testdata/|fixtures?/)")


def looks_like_identifier(tok: str) -> bool:
    if tok in ALLOW_CAMEL:
        return False
    if "_" in tok.strip("_"):
        return True
    if re.search(r"[a-z][A-Z]", tok) or re.search(r"[A-Z]{2,}[a-z]", tok):
        return True
    return False


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout


def method_patterns() -> list[re.Pattern]:
    pats = []
    for name in ("markers.txt", "scrub-words.txt"):
        for line in Path(harness_root(), "config", name).read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pats.append(re.compile(line))
    pats.append(re.compile(r"(?i)\bspecs?\b"))
    return pats


def forbidden_terms(repo: str, entry: dict) -> dict:
    parent, fix = entry["parent_sha"], entry["fix_sha"]
    files = [f for f in git(repo, "diff", "--name-only", parent, fix).splitlines() if f]
    names = set()
    for f in files:
        base = os.path.basename(f)
        names.add(base)
        stem = base.split(".")[0]
        if len(stem) >= 6 and looks_like_identifier(stem):
            names.add(stem)
    diff = git(repo, "diff", "-U0", parent, fix)
    idents = set()
    for line in diff.splitlines():
        if line.startswith(("+++", "---")) or not line.startswith(("+", "-")):
            continue
        for tok in IDENT.findall(line[1:]):
            if looks_like_identifier(tok):
                idents.add(tok)
    rows = set(entry.get("row_files", {}).keys()) | set(entry.get("oracle_red", [])) | set(entry.get("guard_tests", []))
    test_ids = {r for r in rows if looks_like_identifier(r) or " " not in r}
    test_titles = {r for r in rows if " " in r and len(r) >= 25}
    return {"files": sorted(names), "idents": sorted(idents), "test_ids": sorted(test_ids),
            "test_titles": sorted(test_titles), "changed_files": files}


def required_phrases(invented: dict, key: str) -> list[str]:
    scan = invented.get("scan", invented).get(str(key), {})
    out = []
    for t in scan.get("tokens", []):
        if t.get("in_primary_red") and t.get("stated") is True:
            out.append(t["token"])
    # a phrase contained in a longer required phrase is covered by it
    return sorted({p for p in out if not any(p != q and p in q for q in out)})


def check_statement(text: str, forb: dict, required: list[str], pats: list[re.Pattern]) -> dict:
    hits = []
    low = text.lower()
    req_low = [r.lower() for r in required]
    for group in ("files", "idents", "test_ids"):
        for term in forb[group]:
            if any(term.lower() in r for r in req_low):
                continue
            if re.search(r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])", text):
                hits.append({"kind": group, "term": term})
    for title in forb["test_titles"]:
        if title.lower() in low:
            hits.append({"kind": "test_titles", "term": title})
    for p in pats:
        m = p.search(text)
        if m:
            hits.append({"kind": "method", "term": m.group(0)})
    missing = [r for r in required if r not in text]
    words = len(re.findall(r"\S+", text))
    return {"ok": not hits and not missing and 60 <= words <= 360, "hits": hits, "missing": missing, "words": words}


def read_inputs(inputs_dir: str, key: str, source: str | None) -> str:
    text = Path(inputs_dir, f"{key}.txt").read_text()
    if source == "pr-goal" and "PR GOAL:" in text:
        text = text[text.index("PR GOAL:"):]
    return text.strip()


def screener_packet(repo: str, entry: dict, forb: dict, max_tests: int = 120_000, max_fix: int = 80_000) -> dict:
    fix, parent = entry["fix_sha"], entry["parent_sha"]
    tests = []
    for f in entry.get("oracle_files", []):
        body = git(repo, "show", f"{fix}:{f}")
        tests.append(f"--- {f} ---\n{body[:max_tests // max(1, len(entry['oracle_files']))]}")
    support = set(entry.get("oracle_files", [])) | set(entry.get("oracle_support_files", []))
    product = [f for f in forb["changed_files"] if f not in support and not TEST_PATH.search(f)]
    fixdiff = git(repo, "diff", parent, fix, "--", *product) if product else "(no product files)"
    f2p = list(entry.get("oracle_red", []))
    return {"tests": "\n\n".join(tests), "fix": fixdiff[:max_fix], "f2p": ", ".join(f2p) or "(see file)"}


class Caller:
    """One isolated, tool-less `claude -p` per call, inside the arms' sandbox profile."""

    def __init__(self, cfg: dict, token: str | None, dry_run: bool):
        self.cfg, self.token, self.dry = cfg, token, dry_run
        self.calls = []
        self._budget_at, self._budget_info = 0.0, {}

    def budget(self) -> dict:
        """The account check spawns the quota tool (an app-bundle Python on the operator's Mac, so each run
        shows in the Dock); check at most every statements.budget_interval_s (default 900 s)."""
        from .driver import budget_gate
        every = float(self.cfg.get("statements", {}).get("budget_interval_s", 900))
        if time.time() - self._budget_at >= every:
            ok, info = budget_gate(self.cfg)
            if not ok:
                raise SystemExit(f"budget gate: {info}")
            self._budget_at, self._budget_info = time.time(), info
        return self._budget_info

    def __call__(self, prompt: str, label: str) -> str:
        from .driver import Run, claude_env
        from .repo_setup import remove_tree
        code, why = box_gate(self.cfg, need(self.cfg, "paths.runs_root"))
        while code:
            if code == 3 or code == 4:
                time.sleep(60)
                code, why = box_gate(self.cfg, need(self.cfg, "paths.runs_root"))
                continue
            raise SystemExit(why)
        if self.dry:
            self.calls.append({"label": label, "prompt_chars": len(prompt)})
            return json.dumps({"statement": " ".join(["dry"] * 100), "cannot": False, "solvable": "yes", "unstated": [], "leaks": [], "procedure": []})
        info = self.budget()
        run = Run(self.cfg, "s" + new_run_id(5))
        cwd = os.path.join(run.root, "cwd")
        for d in (run.root, run.config, run.home, run.tmp, cwd):
            os.makedirs(d, exist_ok=True)
        write_json(os.path.join(run.config, "settings.json"),
                   driver_settings())
        write_json(os.path.join(run.config, "mcp.json"), {"mcpServers": {}})
        Path(run.profile).write_text(sandbox.profile_for_run(self.cfg, run.root))
        c, s = self.cfg["claude"], self.cfg.get("statements", {})
        cmd = ["/usr/bin/sandbox-exec", "-f", run.profile, c["bin"], "-p", "--output-format", "json",
               "--model", s.get("model", c.get("model", "claude-opus-5-5")), "--effort", s.get("effort", "high"),
               "--tools", "", "--strict-mcp-config", "--mcp-config", os.path.join(run.config, "mcp.json"),
               "--setting-sources", "user", "--no-session-persistence"]
        t0 = time.time()
        p = subprocess.run(cmd, cwd=cwd, env=claude_env(self.cfg, run, self.token), input=prompt.encode(),
                           capture_output=True, timeout=float(s.get("timeout_s", 1800)))
        raw = p.stdout.decode(errors="replace")
        if self.token:
            raw = raw.replace(self.token, "[REDACTED]")
        try:
            res = json.loads(raw)
            text, usage = res.get("result") or "", res.get("usage")
        except json.JSONDecodeError:
            text, usage = raw, None
        remove_tree(run.root, need(self.cfg, "paths.runs_root"))
        self.calls.append({"label": label, "exit": p.returncode, "seconds": round(time.time() - t0, 1),
                           "usage": usage, "seven_day_pct_before": info.get("seven_day_pct")})
        return text


def feedback_for(check: dict) -> str:
    lines = []
    if check["hits"]:
        lines.append("Your last statement broke rule 1 or rule 3 with these words; rewrite without them: "
                     + ", ".join(sorted({h["term"] for h in check["hits"]})))
    for m in check["missing"]:
        lines.append(f"The report states this exact text; keep it verbatim in backticks: `{m}`")
    if not 60 <= check["words"] <= 360:
        lines.append(f"Your last statement had {check['words']} words; keep it between 80 and 300.")
    return "\n".join(lines)


def write_and_check(call, writer_t: str, inputs: str, forb, required, pats, log, extra_feedback: str = "",
                    previous: str | None = None, max_writes: int = 3):
    fb = extra_feedback
    for i in range(max_writes):
        block = ""
        if previous:
            block += "Your previous statement:\n<<<\n" + previous + "\n>>>\n"
        if fb:
            block += "Fix these problems:\n" + fb + "\n"
        prompt = writer_t.replace("{FEEDBACK}", block).replace("{INPUTS}", inputs)
        ans = parse_answer(call(prompt, "writer")) or {}
        if ans.get("cannot"):
            log.append({"step": "writer", "cannot": True, "why": ans.get("why")})
            return None
        st = (ans.get("statement") or "").strip()
        chk = check_statement(st, forb, required, pats)
        log.append({"step": "writer", "attempt": i + 1, "check": chk})
        if chk["ok"]:
            return st
        previous, fb = st, feedback_for(chk)
    return None


def screen(call, screener_t: str, st: str, packet: dict, log) -> list[dict]:
    out = []
    for n in (1, 2):
        prompt = (screener_t.replace("{STATEMENT}", st).replace("{F2P}", packet["f2p"])
                  .replace("{TESTS}", packet["tests"]).replace("{FIX}", packet["fix"]))
        ans = parse_answer(call(prompt, f"screener{n}")) or {}
        ok = ans.get("solvable") == "yes" and not ans.get("leaks") and not ans.get("procedure")
        row = {"step": f"screener{n}", "pass": ok, **{k: ans.get(k) for k in ("solvable", "unstated", "leaks", "procedure", "notes")}}
        log.append(row)
        out.append(row)
    return out


def one_task(call, cfg, key, entry, cand, invented, inputs_dir, out_dir) -> dict:
    repo = need(cfg, "paths.source_repo")
    writer_t = Path(harness_root(), "statements", "writer.md").read_text()
    screener_t = Path(harness_root(), "statements", "screener.md").read_text()
    pats = method_patterns()
    forb = forbidden_terms(repo, entry)
    req = required_phrases(invented, key)
    inputs = read_inputs(inputs_dir, key, (cand or {}).get("statement_source"))
    packet = screener_packet(repo, entry, forb)
    log: list = []
    result = {"key": key, "required": req, "forbidden_counts": {k: len(v) for k, v in forb.items()}, "log": log}
    st = write_and_check(call, writer_t, inputs, forb, req, pats, log)
    if st is None:
        result["status"] = "drop"
        result["reason"] = "writer could not produce a statement that passes the script check"
        return result
    verdicts = screen(call, screener_t, st, packet, log)
    if not all(v["pass"] for v in verdicts):
        notes = []
        for v in verdicts:
            notes += [f"omits: {u}" for u in v.get("unstated") or []]
            notes += [f"gives away the fix: {x}" for x in v.get("leaks") or []]
            notes += [f"tells how to work: {x}" for x in v.get("procedure") or []]
        fb = ("Two reviewers read your statement. Address each note below. Add an omitted fact ONLY if the bug "
              "report or goal above states it, in its words; if any omitted fact is not stated there, answer "
              "with \"cannot\": true and name it in \"why\". Remove anything that gives away the fix.\n- "
              + "\n- ".join(notes))
        st2 = write_and_check(call, writer_t, inputs, forb, req, pats, log, extra_feedback=fb, previous=st, max_writes=2)
        if st2 is None:
            result["status"] = "drop"
            result["reason"] = "screeners failed it and the rewrite was refused or failed the script check"
            return result
        verdicts = screen(call, screener_t, st2, packet, log)
        if not all(v["pass"] for v in verdicts):
            result["status"] = "drop"
            result["reason"] = "screeners failed the rewrite"
            result["last_statement"] = st2
            return result
        st, result["rewritten"] = st2, True
    Path(out_dir, f"{key}.md").write_text(st.strip() + "\n")
    result["status"] = "ok"
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="write-statements")
    ap.add_argument("--config", required=True)
    ap.add_argument("--verdicts", required=True)
    ap.add_argument("--candidates", required=True)
    ap.add_argument("--invented", required=True)
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--keys", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    token = os.environ.get("CTS_AB_OAUTH_TOKEN")
    if not a.dry_run and not token:
        raise SystemExit("set CTS_AB_OAUTH_TOKEN")
    entries = read_json(a.verdicts)["entries"]
    cands = read_json(a.candidates)
    cands = cands if isinstance(cands, list) else cands.get("candidates") or cands.get("records") or []
    by_pr = {str(c.get("pr")): c for c in cands}
    invented = read_json(a.invented)
    os.makedirs(a.out, exist_ok=True)
    call = Caller(cfg, token, a.dry_run)
    summary = []
    for key in [k.strip() for k in a.keys.split(",") if k.strip()]:
        log_path = os.path.join(a.out, f"{key}.log.json")
        if os.path.exists(os.path.join(a.out, f"{key}.md")) and not a.dry_run:
            summary.append({"key": key, "status": "ok", "skipped": "exists"})
            continue
        n0 = len(call.calls)
        res = one_task(call, cfg, key, entries[key], by_pr.get(key), invented, a.inputs, a.out)
        res["calls"] = call.calls[n0:]
        if not a.dry_run:
            write_json(log_path, res)
        summary.append({"key": key, "status": res["status"], "reason": res.get("reason"),
                        "rewritten": res.get("rewritten", False), "calls": len(res["calls"])})
        print(json.dumps(summary[-1]), flush=True)
    if not a.dry_run:
        write_json(os.path.join(a.out, "summary.json"), summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
