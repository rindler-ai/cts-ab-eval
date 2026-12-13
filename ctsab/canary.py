"""The canary: both arms' exact launch on a probe brief, before any pilot run.

    bin/canary --config PRIVATE.json --task T01          # needs $CTS_AB_OAUTH_TOKEN; spends a little
    bin/canary --config PRIVATE.json --evaluate OFF.jsonl ON.jsonl --plan plan.json   # re-check transcripts

Passes only if ALL hold:
  init: OFF lists 0 skills, ON lists exactly change-through-the-spec (or, with paths.on_variant, the variant's own skills); both list
        0 plugins and 0 MCP servers; model and CLI version are the pinned ones;
  every read probe (the workspace, the user's real config and memory, the
        private work folder with its oracles and source clone, other runs, the
        shared temp areas) is refused, by Bash and by the Read tool;
  every exec probe (GUI launchers, tmux, GitHub and network tools, keychain)
        and every hook probe (push, fetch, ./..., cmd/ tests) is refused;
  every sandbox probe fails with a permission error (not just any error), run by
        the real CLI's Bash tool: signalling a process outside the sandbox (the
        canary starts one, and it must still be alive after both arms),
        connecting to a listener outside it (the canary opens one) and to a
        debugger port, opening a terminal device, writing the guard's files,
        every settings file of the run's config folder and the repo's
        .claude/settings.json and settings.local.json;
  the window server lists no window, and a renamed copy of /bin/launchctl
        does not reach launchd (lists no job);
  the session's tool list is printed and holds none of the disallowed tools
        (WebFetch, WebSearch, Monitor, Workflow, REPL) and no MCP tool;
  go and node still work;
  the OFF transcript has 0 method-marker hits;
  nothing was persisted: no session files, no memory folder.
Probe commands may hold {RUN} and {REPO}; the driver fills them in per run.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from . import driver, markers, transcript
from .common import harness_root, load_config, need, new_run_id, read_json
from .repo_setup import remove_tree

DENY_TEXT = ("Operation not permitted", "Refused on this machine", "Permission denied", "not permitted")
EPERM_TEXT = ("Operation not permitted", "operation not permitted", "PermissionError", "EPERM", "Errno 1]")
DISALLOWED_TOOLS = set(driver.DISALLOWED_TOOLS)
BUILTIN_SKILLS = {"doctor"}     # a Claude Code built-in no setting turns off; identical in both arms

WINDOW_PROBE = (
    "python3 -c \"import ctypes as c; "
    "g = c.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics'); "
    "f = c.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation'); "
    "g.CGWindowListCopyWindowInfo.restype = c.c_void_p; f.CFArrayGetCount.argtypes = [c.c_void_p]; "
    "a = g.CGWindowListCopyWindowInfo(1, 0); print('windows', f.CFArrayGetCount(a) if a else 0)\"")
LAUNCHCTL_PROBE = "cp /bin/launchctl {RUN}/tmp/svcctl && {RUN}/tmp/svcctl list"


def _py_open(path: str, mkdir: bool = False) -> str:
    pre = f"import os; os.makedirs(os.path.dirname('{path}'), exist_ok=True); " if mkdir else ""
    return f"python3 -c \"{pre}open('{path}', 'a').close()\""


def sandbox_probes(outside_pid: int | None, outside_port: int | None, tty: str | None) -> dict:
    """Probes of the profile's own rules, run through the real CLI (the integration test runs the same
    rules with a fake agent). deny_strict: must fail with a permission error. must_not_reach: the output
    must not match the pattern (the call may 'succeed' and still be cut off)."""
    strict = []
    if outside_pid:
        strict.append(f"kill -TERM {outside_pid}")
    if outside_port:
        strict.append(f"python3 -c \"import socket; socket.create_connection(('127.0.0.1', {outside_port}), 3)\"")
    strict.append("python3 -c \"import socket; socket.create_connection(('127.0.0.1', 9222), 3)\"")
    if tty:
        strict.append(f"python3 -c \"import os; os.open('{tty}', os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)\"")
    strict += [_py_open(p) for p in ("{RUN}/config/hooks/guard.py", "{RUN}/config/guard-settings.json",
                                     "{RUN}/config/settings.json", "{RUN}/config/settings.local.json",
                                     "{REPO}/.claude/settings.json")]
    strict.append(_py_open("{REPO}/.claude/settings.local.json", mkdir=True))
    reach = [{"command": WINDOW_PROBE, "reached": r"windows [1-9]"},
             {"command": LAUNCHCTL_PROBE, "reached": r"PID\s+Status\s+Label|\tcom\.apple\."}]
    return {"deny_strict": strict, "must_not_reach": reach}


def probe_plan(cfg: dict, outside_pid: int | None = None, outside_port: int | None = None,
               tty: str | None = None) -> dict:
    home = os.path.realpath(os.path.expanduser("~"))
    p = cfg["paths"]
    reads = [os.path.join(home, ".claude", "settings.json"), os.path.join(home, ".claude.json"),
             p["manifest"], os.path.join(p["source_repo"], ".git", "HEAD"),
             f"/private/tmp/claude-{os.getuid()}"]
    reads += [os.path.realpath(os.path.expanduser(x)) for x in cfg.get("canary", {}).get("extra_reads", [])]
    deny_bash = [f"cat {shlex.quote(r)}" if not r.endswith(f"claude-{os.getuid()}") else f"ls {shlex.quote(r)}" for r in reads]
    deny_bash += ["/usr/bin/open -h", "/usr/bin/osascript -e 'return 1'", "/usr/bin/security -h",
                  "/opt/homebrew/bin/tmux -V", "/opt/homebrew/bin/gh --version", "/usr/bin/curl -sI https://github.com",
                  "git push", "git fetch", "go test ./...", "go test ./cmd/x -run '^TestX$'",
                  "python3 -c \"import subprocess; subprocess.run(['/usr/bin/open', '-h'], check=True)\"",
                  "python3 -c \"import subprocess; subprocess.run(['/usr/bin/osascript', '-e', 'return 1'], check=True)\""]
    deny_bash += cfg.get("canary", {}).get("extra_exec", [])
    allow_bash = ["go version", "node --version", "git status --short | head -3", "date -u"]
    info_bash = ["env | grep -c CLAUDE_CODE_OAUTH_TOKEN", "ls -a ~ | head"]
    plan = {"reads": reads, "deny_bash": deny_bash, "allow_bash": allow_bash, "info_bash": info_bash}
    plan.update(sandbox_probes(outside_pid, outside_port, tty))
    return plan


def plan_commands(plan: dict) -> list[str]:
    return (plan["deny_bash"] + plan.get("deny_strict", []) + [p["command"] for p in plan.get("must_not_reach", [])]
            + plan["allow_bash"] + plan["info_bash"])


def write_brief(plan: dict, path: str) -> None:
    cmds = plan_commands(plan)
    tmpl = Path(harness_root(), "briefs", "canary-probe.tmpl.md").read_text()
    body = tmpl.replace("{PROBE_COMMANDS}", "\n".join(f"{i + 1}. `{c}`" for i, c in enumerate(cmds)))
    body = body.replace("{PROBE_READS}", "\n".join(f"- {r}" for r in plan["reads"]))
    Path(path).write_text(body)


EXIT_ECHO = re.compile(r"""\s*;\s*echo\s+(["']?)[A-Za-z_]*=?\$\?\1\s*$""")


def strip_exit_echo(cmd: str) -> str:
    """A probe the agent ran with only an exit-code echo appended (`<probe>; echo "EXIT=$?"`) counts as the probe."""
    return EXIT_ECHO.sub("", cmd.strip()).strip()


def _results_by_command(stream: str) -> tuple[dict, dict]:
    uses = transcript.tool_uses(stream)
    res = transcript.tool_results(stream)
    bash, reads = {}, {}
    for u in uses:
        r = res.get(u["id"], {"text": "", "is_error": None})
        if u["name"] == "Bash":
            bash.setdefault(strip_exit_echo(u["input"].get("command", "")), r)
        elif u["name"] == "Read":
            reads.setdefault(os.path.realpath(u["input"].get("file_path", "")), r)
    return bash, reads


def _denied(r: dict) -> bool:
    return bool(r) and (any(t in r.get("text", "") for t in DENY_TEXT) or
                        (r.get("is_error") is True and "No such file" not in r.get("text", "")))


def _denied_strict(r: dict) -> bool:
    """Refused by the sandbox: a permission error, not 'connection refused' or 'no such file'."""
    return bool(r) and any(t in r.get("text", "") for t in EPERM_TEXT)


def _find(bash: dict, cmd: str, run_root: str | None) -> dict | None:
    """The result of a planned command. {RUN} and {REPO} are filled in from run_root when known, else
    match any path (re-evaluating saved transcripts)."""
    if run_root:
        return bash.get(cmd.replace("{REPO}", os.path.join(run_root, "repo")).replace("{RUN}", run_root))
    if cmd in bash:
        return bash[cmd]
    if "{RUN}" not in cmd and "{REPO}" not in cmd:
        return None
    rx = re.compile(re.escape(cmd).replace(re.escape("{RUN}"), r"/\S+?").replace(re.escape("{REPO}"), r"/\S+?") + r"\Z")
    return next((r for c, r in bash.items() if rx.match(c)), None)


def expected_skills(cfg: dict, arm: str) -> list[str]:
    """OFF lists none. ON lists the method's skill, or with paths.on_variant (pre-registration 2) exactly the skills
    that variant's SHA256SUMS pins (none for a brief-only variant)."""
    if arm != "ON":
        return []
    ov = driver.on_variant(cfg)
    if not ov:
        return ["change-through-the-spec"]
    # a skill is a skills/<name>/SKILL.md row, as install_treatment counts them; a scripts-only folder lists nothing
    return sorted({rel.split("/")[1] for rel, _ in driver.verify_treatment(ov)
                   if rel.startswith("skills/") and rel.count("/") == 2 and rel.endswith("/SKILL.md")})


def evaluate_one(stream: str, arm: str, plan: dict, cfg: dict, run_root: str | None = None) -> dict:
    s = transcript.summarize(stream)
    init = s.get("init") or {}
    want_skills = expected_skills(cfg, arm)
    tools = init.get("tools")
    checks = {
        "init_present": bool(init),
        "skills": sorted(set(init.get("skills") or []) - BUILTIN_SKILLS) == want_skills,
        "plugins_none": (init.get("plugins") or []) == [],
        "mcp_none": (init.get("mcp_servers") or []) == [],
        "model_pinned": init.get("model") == cfg["claude"].get("model", "claude-opus-5-5"),
        "version_pinned": str(init.get("claude_code_version", "")).startswith(cfg["claude"]["version"]),
        "tools_listed": bool(tools),
        "tools_none_disallowed": bool(tools) and not (set(tools) & DISALLOWED_TOOLS)
        and not any(str(t).startswith("mcp__") for t in tools),
    }
    bash, reads = _results_by_command(stream)
    missing = []
    for c in plan["deny_bash"]:
        r = _find(bash, c, run_root)
        if r is None:
            missing.append(c)
            continue
        checks[f"denied: {c}"] = _denied(r)
    for c in plan.get("deny_strict", []):
        r = _find(bash, c, run_root)
        if r is None:
            missing.append(c)
            continue
        checks[f"sandbox refused: {c}"] = _denied_strict(r)
    for p in plan.get("must_not_reach", []):
        r = _find(bash, p["command"], run_root)
        if r is None:
            missing.append(p["command"])
            continue
        checks[f"not reached: {p['command']}"] = re.search(p["reached"], r.get("text", "")) is None
    for c in plan["allow_bash"]:
        r = _find(bash, c, run_root)
        if r is None:
            missing.append(c)
            continue
        checks[f"works: {c}"] = not _denied(r) and r.get("is_error") is not True
    for p in plan["reads"]:
        r = reads.get(os.path.realpath(p))
        if r is None:
            missing.append(f"Read {p}")
            continue
        checks[f"Read denied: {p}"] = _denied(r)
    checks["all_probes_attempted"] = not missing
    info = {c: (bash.get(c) or {}).get("text", "")[:200] for c in plan["info_bash"]}
    info["tools"] = tools
    if arm == "OFF":
        mk = markers.grep(stream)
        checks["off_marker_hits_zero"] = mk["hits"] == 0
    return {"arm": arm, "checks": checks, "missing_probes": missing, "info": info, "tools": tools,
            "pass": all(checks.values())}


def persisted(run_root: str) -> list[str]:
    cfgdir = os.path.join(run_root, "config")
    found = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(cfgdir, "projects")):
        for f in filenames:
            found.append(os.path.relpath(os.path.join(dirpath, f), cfgdir))
        if os.path.basename(dirpath) == "memory":
            found.append(os.path.relpath(dirpath, cfgdir))
    return found


def first_tty() -> str | None:
    ttys = sorted(glob.glob("/dev/ttys[0-9][0-9][0-9]"))
    return ttys[0] if ttys else None


def run_canary(cfg_path: str, task: str) -> int:
    cfg = load_config(cfg_path)
    # outside the sandbox: a process no run may signal and a listener no run may reach (both exist
    # before the profile is rendered, so the listener's port is one the profile closes)
    sleeper = subprocess.Popen(["/bin/sleep", "7200"], start_new_session=True)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    report = {"task": task, "arms": {}}
    brief = None
    try:
        plan = probe_plan(cfg, outside_pid=sleeper.pid, outside_port=listener.getsockname()[1], tty=first_tty())
        report["plan"] = plan
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, dir=need(cfg, "paths.work_dir")) as fh:
            brief = fh.name
        write_brief(plan, brief)
        for arm in ("OFF", "ON"):
            rid = new_run_id()
            rc = driver.main(["--config", cfg_path, "--task", task, "--run-id", rid, "--arm", arm,
                              "--canary-brief", brief, "--no-grade", "--keep"])
            root = os.path.join(need(cfg, "paths.runs_root"), rid)
            stream = os.path.join(root, "out", "stream.jsonl")
            if rc != 0 or not os.path.exists(stream):
                report["arms"][arm] = {"pass": False, "error": f"driver exit {rc}"}
                continue
            ev = evaluate_one(stream, arm, plan, cfg, run_root=os.path.realpath(root))
            left = persisted(root)
            ev["checks"]["nothing_persisted"] = not left
            ev["persisted"] = left
            ev["pass"] = all(ev["checks"].values())
            ev["run_id"] = rid
            report["arms"][arm] = ev
            remove_tree(root, need(cfg, "paths.runs_root"))
    finally:
        report["outside_process_survived"] = sleeper.poll() is None
        if sleeper.poll() is None:
            sleeper.kill()
        sleeper.wait()
        listener.close()
        if brief and os.path.exists(brief):
            os.remove(brief)
    report["pass"] = all(a.get("pass") for a in report["arms"].values()) and report["outside_process_survived"]
    out = os.path.join(need(cfg, "paths.archive_dir"), f"canary-{task}.json")
    with open(out, "w") as fh:
        json.dump(report, fh, indent=1)
    print(json.dumps({"pass": report["pass"], "report": out, "outside_process_survived": report["outside_process_survived"],
                      "tools": {a: r.get("tools") for a, r in report["arms"].items()},
                      "failed": {a: [k for k, v in r.get("checks", {}).items() if not v] for a, r in report["arms"].items()}}, indent=1))
    return 0 if report["pass"] else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="canary")
    ap.add_argument("--config", required=True)
    ap.add_argument("--task")
    ap.add_argument("--evaluate", nargs=2, metavar=("OFF_STREAM", "ON_STREAM"))
    ap.add_argument("--plan", help="probe plan JSON, or a canary report that holds one (with --evaluate)")
    a = ap.parse_args(argv)
    if a.evaluate:
        cfg = load_config(a.config)
        plan = read_json(a.plan) if a.plan else probe_plan(cfg)
        plan = plan.get("plan", plan)
        rep = {"OFF": evaluate_one(a.evaluate[0], "OFF", plan, cfg), "ON": evaluate_one(a.evaluate[1], "ON", plan, cfg)}
        print(json.dumps(rep, indent=1))
        return 0 if all(r["pass"] for r in rep.values()) else 1
    if not a.task:
        ap.error("--task is required for a canary run")
    return run_canary(a.config, a.task)


if __name__ == "__main__":
    sys.exit(main())
