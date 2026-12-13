"""Run ONE arm on ONE task.

    bin/run-arm --config PRIVATE.json --task T07 --run-id x7k2q9          # arm from the sealed key
    bin/run-arm --config PRIVATE.json --task T07 --arm off --run-id x7k2q9 # pilot/canary only
    bin/run-arm ... --dry-run      # build everything, print the launch, start nothing

The two arms differ in exactly three things (ON only): the CLAUDE.md line in
the fresh config dir, the pinned skill (plus the sibling scripts it runs) in the
config dir's skills/, and one sentence in the brief. With paths.on_variant set
(pre-registration 2), ON instead gets that one pinned variant folder: its brief
text in the brief's arm slot, and its CLAUDE.md and skills/ if it has them.
Everything else (clone, preparation, env, flags, sandbox, hook, cap) is the same
code path.

The credential is read from $CTS_AB_OAUTH_TOKEN at launch, passed to claude in
its environment only, never written to disk, and redacted from the transcript
if it ever appears there.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import analysis, markers, repo_setup, sandbox, transcript
from .common import (EXIT_BUDGET, EXIT_OK, EXIT_SETUP, EXIT_USAGE, ConfigError, box_gate, harness_root,
                     heavy_pause_set, load_config, load_manifest, need, new_run_id, read_json, sha256_file,
                     task_by_id, utc_now, valid_run_id, write_json)

TOKEN_ENV = "CTS_AB_OAUTH_TOKEN"
SKILL_NAME = "change-through-the-spec"
STOPPED_AT_PAUSE = analysis.STOPPED_AT_PAUSE
DEFAULT_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


# ------------------------------------------------------------------ layout

# Claude Code's built-in plugins, read from the pinned 2.1.336 binary (strings | grep cc-plugin-). Which of
# them load varies with remote feature flags, so every one is switched off and the flags are disabled.
BUILTIN_PLUGINS = ("cc-plugin-agents-md", "cc-plugin-claude-test", "cc-plugin-diff", "cc-plugin-easel", "cc-plugin-example-prompts", "cc-plugin-hipaa-default", "cc-plugin-keep-awake", "cc-plugin-mermaid", "cc-plugin-mods-guide", "cc-plugin-plugin-authoring", "cc-plugin-privacy", "cc-plugin-promos", "cc-plugin-responsive-mode", "cc-plugin-sec-default", "cc-plugin-telemetry", "cc-plugin-terminal-progress", "cc-plugin-tips", "cc-plugin-title-mark", "cc-plugin-verbs", "cc-plugin-you-should-know")
DISALLOWED_TOOLS = ("WebFetch", "WebSearch", "Monitor", "Workflow", "REPL", "SendMessage", "ListAgents",
                    "RemoteTrigger", "CronCreate", "CronDelete", "CronList", "ScheduleWakeup", "PushNotification",
                    "DesignSync")


def base_settings() -> dict:
    """User settings for every isolated session (arms, graders, statement writers)."""
    return {"autoMemoryEnabled": False, "disableBundledSkills": True, "autoUpdates": False,
            "enabledPlugins": {f"{n}@builtin": False for n in BUILTIN_PLUGINS}}


class Run:
    def __init__(self, cfg: dict, run_id: str):
        self.id = run_id
        self.root = os.path.join(need(cfg, "paths.runs_root"), run_id)
        self.repo = os.path.join(self.root, "repo")
        self.home = os.path.join(self.root, "home")
        self.config = os.path.join(self.root, "config")
        self.tmp = os.path.join(self.root, "tmp")
        self.gocache = os.path.join(self.root, "gocache")
        self.task_dir = os.path.join(self.root, "task")
        self.out = os.path.join(self.root, "out")
        self.profile = os.path.join(self.root, "sandbox.sb")
        self.brief = os.path.join(self.root, "brief.md")
        self.task_file = os.path.join(self.task_dir, "TASK.md")
        self.report_file = os.path.join(self.task_dir, "REPORT.json")
        self.stream = os.path.join(self.out, "stream.jsonl")
        self.stderr = os.path.join(self.out, "stderr.log")
        self.meta = os.path.join(self.out, "run.json")


# ------------------------------------------------------------------ arm key

def sealed_row(cfg: dict, run_id: str) -> dict | None:
    key_path = cfg.get("paths", {}).get("arm_key")
    if key_path and os.path.exists(key_path):
        return read_json(key_path).get("runs", {}).get(run_id)
    return None


def arm_for(cfg: dict, run_id: str, task_id: str, override: str | None) -> str:
    row = sealed_row(cfg, run_id)
    sealed = None
    if row:
        if row.get("task") != task_id:
            raise ConfigError(f"run {run_id} is sealed to task {row.get('task')}, not {task_id}")
        sealed = row["arm"].upper()
    if override:
        o = override.upper()
        if sealed and sealed != o:
            raise ConfigError("--arm disagrees with the sealed key")
        return o
    if not sealed:
        raise ConfigError(f"run {run_id} is not in the sealed arm key; pass --arm only for pilot or canary runs")
    return sealed


def attempt_for(cfg: dict, run_id: str, task_id: str, supersedes: str | None) -> dict:
    """{slot, attempt, supersedes}. Sealed runs take both from the key; an unsealed (pilot) rerun
    names the run it replaces, and joins that run's slot one attempt later."""
    row = sealed_row(cfg, run_id)
    if row:
        if supersedes:
            prev = sealed_row(cfg, supersedes)
            if not prev or prev.get("slot", supersedes) != row.get("slot", run_id):
                raise ConfigError(f"{run_id} is not a sealed spare of {supersedes}'s slot")
        return {"slot": row.get("slot", run_id), "attempt": row.get("attempt", 1), "supersedes": supersedes}
    if not supersedes:
        return {"slot": run_id, "attempt": 1, "supersedes": None}
    prev_meta = os.path.join(need(cfg, "paths.archive_dir"), supersedes, "run.json")
    if not os.path.exists(prev_meta):
        raise ConfigError(f"--supersedes {supersedes}: no archived run")
    prev = read_json(prev_meta)
    if prev.get("task") != task_id:
        raise ConfigError(f"--supersedes {supersedes} is a run of {prev.get('task')}, not {task_id}")
    return {"slot": prev.get("slot", supersedes), "attempt": int(prev.get("attempt", 1)) + 1, "supersedes": supersedes}


def check_rerun(cfg: dict, att: dict) -> None:
    """A later attempt starts only when the rerun rules (PREREG 6, ctsab/analysis.py:replay) allow one after
    its slot's current attempt: an infrastructure failure (not the slot's second) or an OFF leak hit (once)."""
    if int(att.get("attempt") or 1) <= 1:
        return
    rp = analysis.replay(analysis.slot_attempts(need(cfg, "paths.archive_dir"), att["slot"]))
    cur = rp["final"]
    if cur is None:
        raise ConfigError(f"attempt {att['attempt']} of slot {att['slot']}: the slot has no archived first attempt")
    if att.get("supersedes") and cur["rid"] != att["supersedes"]:
        raise ConfigError(f"{att['supersedes']} is not its slot's current attempt ({cur['rid']} is)")
    if cur["attempt"] >= int(att["attempt"]):
        raise ConfigError(f"attempt {att['attempt']} would not follow the slot's current attempt {cur['attempt']}")
    if not rp["may_rerun"]:
        raise ConfigError(f"no rerun after {cur['rid']}: {rp['why']}")


# ------------------------------------------------------------------ environment

def base_env(cfg: dict, run: Run) -> dict:
    """The environment every process in the sandbox gets (agent, hooks, tests)."""
    r = cfg.get("run", {})
    env = {
        "HOME": run.home,
        "USER": os.environ.get("USER", "agent"),
        "LOGNAME": os.environ.get("LOGNAME", os.environ.get("USER", "agent")),
        "SHELL": r.get("shell", "/bin/zsh"),
        "PATH": r.get("path", DEFAULT_PATH),
        "TMPDIR": run.tmp + "/",
        "LANG": "en_US.UTF-8",
        "TERM": "dumb",
        "GOPROXY": "off",
        "GOSUMDB": "off",
        "GOTOOLCHAIN": "local",
        "GOFLAGS": r.get("goflags", "-mod=readonly -buildvcs=false"),
        "GOCACHE": run.gocache,
        "GOMODCACHE": need(cfg, "paths.gomodcache"),
        "GOPATH": os.path.join(run.home, "go"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.path.join(run.home, ".gitconfig"),
        "GIT_TERMINAL_PROMPT": "0",
        "GH_CONFIG_DIR": os.path.join(run.home, ".config", "gh"),
        "XDG_CONFIG_HOME": os.path.join(run.home, ".config"),
        "XDG_CACHE_HOME": os.path.join(run.home, ".cache"),
        "npm_config_cache": os.path.join(run.home, ".npm"),
        "npm_config_offline": "true",
    }
    env.update(r.get("extra_env", {}))
    return env


def claude_env(cfg: dict, run: Run, token: str | None) -> dict:
    env = base_env(cfg, run)
    env.update({
        "CLAUDE_CONFIG_DIR": run.config,
        "CLAUDE_CODE_TMPDIR": run.tmp,
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_DISABLE_FEATURE_FLAGS": "1",
        "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
        "DISABLE_AUTOUPDATER": "1",
    })
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    return env


# ------------------------------------------------------------------ config dir

def write_config_dir(cfg: dict, run: Run, arm: str, variant: str | None = None) -> dict:
    os.makedirs(os.path.join(run.config, "hooks"), exist_ok=True)
    # User settings (the fresh config dir): no memory, no bundled skills, no updates.
    write_json(os.path.join(run.config, "settings.json"), {"skipDangerousModePermissionPrompt": True, **base_settings()})
    shutil.copy2(os.path.join(harness_root(), "hooks", "guard.py"), os.path.join(run.config, "hooks", "guard.py"))
    write_json(os.path.join(run.config, "hooks", "guard-config.json"), cfg.get("hook", {}))
    py = cfg.get("run", {}).get("python", "/opt/homebrew/bin/python3")
    write_json(os.path.join(run.config, "guard-settings.json"), {"hooks": {"PreToolUse": [{
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": f"{py} -I {run.config}/hooks/guard.py", "timeout": 30}],
    }]}})
    write_json(os.path.join(run.config, "mcp.json"), {"mcpServers": {}})
    installed = []
    if arm == "ON":
        ov = on_variant(cfg)
        installed = install_variant(ov, run.config) if ov else install_treatment(need(cfg, "paths.treatment_dir"), run.config)
    elif variant:
        installed = install_variant(variant, run.config)
    return {"treatment_files": installed}


def verify_treatment(tdir: str) -> list[tuple[str, str]]:
    sums = Path(tdir, "SHA256SUMS").read_text().splitlines()
    rows = []
    for line in sums:
        digest, rel = line.split(None, 1)
        rel = rel.strip().lstrip("*").removeprefix("./")
        if sha256_file(os.path.join(tdir, rel)) != digest:
            raise repo_setup.SetupError(f"treatment file changed: {rel}")
        rows.append((rel, digest))
    return rows


def install_treatment(tdir: str, config_dir: str) -> list[str]:
    """ON only: the CLAUDE.md line and the pinned skills/ tree. Nothing else."""
    rows = verify_treatment(tdir)
    out = []
    for rel, _ in rows:
        if rel == "CLAUDE.md" or rel.startswith("skills/"):
            dest = os.path.join(config_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(tdir, rel), dest)
            out.append(rel)
    listed = [d for d in os.listdir(os.path.join(config_dir, "skills"))
              if os.path.exists(os.path.join(config_dir, "skills", d, "SKILL.md"))]
    if listed != [SKILL_NAME]:
        raise repo_setup.SetupError(f"ON must list exactly one skill, found {listed}")
    return out


def install_variant(vdir: str, config_dir: str) -> list[str]:
    """A variant folder's CLAUDE.md, skills/ tree and brief.txt, each pinned by the folder's SHA256SUMS, installed
    over a screening OFF run (--variant) or, under pre-registration 2, as the sealed ON arm (paths.on_variant). The
    method's own skill is refused."""
    rows = verify_treatment(vdir)
    if "brief.txt" not in {rel for rel, _ in rows}:
        raise repo_setup.SetupError("variant has no brief.txt in its SHA256SUMS")
    out = []
    for rel, _ in rows:
        if rel == "CLAUDE.md" or rel.startswith("skills/"):
            if rel.startswith(f"skills/{SKILL_NAME}/"):
                raise repo_setup.SetupError(f"a variant may not carry {SKILL_NAME}")
            dest = os.path.join(config_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(vdir, rel), dest)
            out.append(rel)
    return out


def variant_text(vdir: str | None) -> str:
    if not vdir:
        return ""
    verify_treatment(vdir)
    return "\n\n" + Path(vdir, "brief.txt").read_text().strip()


def on_variant(cfg: dict) -> str | None:
    """Pre-registration 2: ON is OFF plus one pinned variant folder (config paths.on_variant), installed and rendered
    exactly as a screening variant, in place of the method's treatment and ON sentence. Unset, ON is PREREG 1's."""
    v = (cfg.get("paths") or {}).get("on_variant")
    if not v:
        return None
    if not os.path.isfile(os.path.join(v, "SHA256SUMS")):
        raise ConfigError(f"paths.on_variant {v!r} is not a variant folder with a SHA256SUMS (remove the key or set it to null for PREREG 1's ON)")
    return os.path.abspath(v)


def on_variant_sums(cfg: dict) -> str | None:
    """Recorded in EVERY run's meta, both arms alike, so the variant in force is on file without naming the arm. Every
    run, either arm, first verifies every pinned file, so a changed variant stops OFF and ON alike, before any folder."""
    ov = on_variant(cfg)
    if not ov:
        return None
    try:
        verify_treatment(ov)
    except repo_setup.SetupError as e:
        raise ConfigError(f"paths.on_variant: {e}") from e
    return sha256_file(os.path.join(ov, "SHA256SUMS"))


def write_home(run: Run) -> None:
    os.makedirs(os.path.join(run.home, ".config", "gh"), exist_ok=True)
    Path(run.home, ".gitconfig").write_text(
        "[user]\n\tname = Agent\n\temail = agent@localhost\n[init]\n\tdefaultBranch = main\n")


# ------------------------------------------------------------------ brief

def render_brief(cfg: dict, run: Run, arm: str, deadline_utc: str, template: str | None = None,
                 variant: str | None = None) -> str:
    tmpl = Path(template or os.path.join(harness_root(), "briefs", "brief.tmpl.md")).read_text()
    sentence = Path(harness_root(), "briefs", "on-sentence.txt").read_text().strip()
    if arm == "ON":
        slot = variant_text(on_variant(cfg)) if on_variant(cfg) else " " + sentence
    else:
        slot = variant_text(variant)
    return (tmpl.replace("{REPO}", run.repo)
                .replace("{RUN}", run.root)                 # canary probe briefs only; the run brief has none
                .replace("{TASK_FILE}", run.task_file)
                .replace("{REPORT_FILE}", run.report_file)
                .replace("{DEADLINE_UTC}", deadline_utc)
                .replace("{ON_SENTENCE}", slot))


# ------------------------------------------------------------------ budget

def budget_gate(cfg: dict) -> tuple[bool, dict]:
    b = cfg.get("budget")
    if not b:
        return True, {"checked": False}
    p = subprocess.run(b["cmd"], capture_output=True, text=True, timeout=180)
    info = {"checked": True, "slot": b["slot"], "max": b["max_seven_day_pct"]}
    try:
        rows = json.loads(p.stdout).get("accounts", [])
    except json.JSONDecodeError:
        info["error"] = "quota output unreadable"
        return False, info
    row = next((r for r in rows if str(r.get("slot")) == str(b["slot"])), None)
    pct = None if row is None else row.get("sevenDayPct")
    info["seven_day_pct"] = pct          # never the account's name or address
    if pct is None:
        info["error"] = "no reading for the eval slot"
        return False, info
    return float(pct) + float(b.get("margin_pct", 1.0)) < float(b["max_seven_day_pct"]), info


# ------------------------------------------------------------------ launch

def claude_cmd(cfg: dict, run: Run) -> list[str]:
    c = cfg["claude"]
    return ["/usr/bin/sandbox-exec", "-f", run.profile, c["bin"], "-p",
            "--output-format", "stream-json", "--verbose",
            "--model", c.get("model", "claude-opus-5-5"), "--effort", c.get("effort", "xhigh"),
            "--strict-mcp-config", "--mcp-config", os.path.join(run.config, "mcp.json"),
            "--disallowedTools", ",".join(DISALLOWED_TOOLS),
            "--settings", os.path.join(run.config, "guard-settings.json"),
            "--setting-sources", "user,project",
            "--no-session-persistence",
            "--dangerously-skip-permissions"]


def check_claude_version(cfg: dict) -> str:
    c = cfg["claude"]
    out = subprocess.run([c["bin"], "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
    if not out.startswith(c["version"]):
        raise repo_setup.SetupError(f"claude binary is {out!r}, pinned {c['version']}")
    return out


def _owned(pid: int, needle: str) -> bool:
    p = subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True)
    return needle in p.stdout


def _kill_group(proc: subprocess.Popen, needle: str) -> None:
    if not _owned(proc.pid, needle):
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def _left_in_run(root: str, pgid: int | None) -> dict[int, str]:
    """This user's processes still in the run: in the arm's process group, or with a working folder or
    command line inside the run folder. A child that made its own group (GNU timeout does) or outlived
    its parent is caught by its folder; the harness's own processes are never listed."""
    roots = {os.path.abspath(root), os.path.realpath(root)}
    inside = lambda p: any(p == r or p.startswith(r + "/") for r in roots)
    uid, mine = os.getuid(), {os.getpid(), os.getppid(), 0, 1}
    ps = subprocess.run(["/bin/ps", "-Ao", "pid=,pgid=,uid=,command="], capture_output=True, text=True).stdout
    cmds, found = {}, {}
    for line in ps.splitlines():
        f = line.split(None, 3)
        if len(f) < 4 or int(f[2]) != uid or int(f[0]) in mine:
            continue
        pid, cmd = int(f[0]), f[3]
        cmds[pid] = cmd
        if (pgid is not None and int(f[1]) == pgid) or any(r + "/" in cmd for r in roots):
            found[pid] = cmd
    lsof = subprocess.run(["/usr/sbin/lsof", "-a", "-u", str(uid), "-d", "cwd", "-Fpn"],
                          capture_output=True, text=True).stdout
    pid = None
    for line in lsof.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n") and pid in cmds and inside(line[1:]):
            found[pid] = cmds[pid]
    return found


def sweep_run(root: str, pgid: int | None = None, grace_s: float = 10.0) -> list[str]:
    """End every process the run left behind (TERM, then KILL after grace_s); returns their commands."""
    left = _left_in_run(root, pgid)
    for pid in left:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    end = time.monotonic() + grace_s
    alive = set(left)
    while alive and time.monotonic() < end:
        time.sleep(0.1)
        for pid in list(alive):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                alive.discard(pid)
    for pid in alive:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return sorted(c[:200] for c in left.values())


def _workload(agent_pid: int, root: str | None) -> list[tuple[int, int, str]]:
    """(pid, rss_kb, command) of what the agent started: its descendants (a child that made its own
    group, as GNU timeout does, still descends from it), plus anything whose command names the run
    folder. The agent CLI itself is not counted."""
    ps = subprocess.run(["/bin/ps", "-Ao", "pid=,ppid=,rss=,command="], capture_output=True, text=True).stdout
    rows, kids = {}, {}
    for line in ps.splitlines():
        f = line.split(None, 3)
        if len(f) < 4:
            continue
        pid, ppid = int(f[0]), int(f[1])
        rows[pid] = (int(f[2]), f[3])
        kids.setdefault(ppid, []).append(pid)
    seen, todo = set(), list(kids.get(agent_pid, []))
    while todo:
        p = todo.pop()
        if p not in seen:
            seen.add(p)
            todo.extend(kids.get(p, []))
    if root:
        seen |= {p for p, (_, c) in rows.items() if root.rstrip("/") + "/" in c}
    seen -= {agent_pid, os.getpid()}
    return [(p, rows[p][0], rows[p][1]) for p in seen if p in rows]


def supervise(proc: subprocess.Popen, cfg: dict, needle: str, cap_s: float, kill_s: float, poll_s: float = 5.0,
              root: str | None = None) -> dict:
    """Wait for the process; kill its group by pid at the wall, and when HEAVY-PAUSE appears (unless
    run.stop_at_pause is false, which only records the sighting). Every poll also reads what the agent
    started: a process past run.proc_mem_cap_mb is killed (the agent sees it die, as on a CI runner with
    a memory limit); while the total is past run.total_mem_cap_mb, the largest process is killed, one
    per poll; the peak total is recorded."""
    start = time.monotonic()
    stop_at_pause = bool(cfg.get("run", {}).get("stop_at_pause", True))
    cap_mb = cfg.get("run", {}).get("proc_mem_cap_mb")
    total_cap_mb = cfg.get("run", {}).get("total_mem_cap_mb")
    pause_seen_at = None
    killed = stopped = False
    peak_mb, mem_kills = 0, []

    def kill(pid: int, rss: int, cmd: str, el: float, **why) -> bool:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            return False
        mem_kills.append({"at_s": round(el), "rss_mb": rss // 1024, "command": cmd[:200], **why})
        return True

    while True:
        rc = proc.poll()
        if rc is not None:
            break
        el = time.monotonic() - start
        work = _workload(proc.pid, root)
        peak_mb = max(peak_mb, sum(r for _, r, _ in work) // 1024)
        left = []
        for pid, rss, cmd in work:
            if not (cap_mb and rss // 1024 > cap_mb and kill(pid, rss, cmd, el, over="process")):
                left.append((pid, rss, cmd))
        total_mb = sum(r for _, r, _ in left) // 1024
        if total_cap_mb and left and total_mb > total_cap_mb:
            pid, rss, cmd = max(left, key=lambda w: w[1])
            kill(pid, rss, cmd, el, over="total", total_mb=total_mb)
        if pause_seen_at is None and heavy_pause_set(cfg):
            pause_seen_at = round(el)
            if stop_at_pause:
                _kill_group(proc, needle)
                stopped = True
                break
        if el >= kill_s:
            _kill_group(proc, needle)
            killed = True
            break
        time.sleep(poll_s)
    return {"exit_code": proc.returncode, "elapsed_s": round(time.monotonic() - start),
            "killed_at_wall": killed, "stopped_at_pause": stopped, "heavy_pause_seen_at_s": pause_seen_at,
            "past_cap": (time.monotonic() - start) >= cap_s, "workload_peak_mb": peak_mb, "mem_kills": mem_kills}


def redact(path: str, token: str | None) -> int:
    if not token or not os.path.exists(path):
        return 0
    data = Path(path).read_bytes()
    n = data.count(token.encode())
    if n:
        Path(path).write_bytes(data.replace(token.encode(), b"[REDACTED]"))
    return n


# ------------------------------------------------------------------ archive

def archive(cfg: dict, run: Run, prepared_base: str) -> dict:
    """The run's final tree as a patch over the prepared base, its commits and its logs. Host git here
    reads the agent's repo only through repo_setup.agent_git, and refuses a repo whose config would make
    it run the agent's code (a filter, an fsmonitor, an include): SetupError, nothing archived."""
    repo_setup.check_agent_repo(run.repo)
    dest = os.path.join(need(cfg, "paths.archive_dir"), run.id)
    os.makedirs(dest, exist_ok=False)        # a run id is used once; a rerun is a new id
    idx = os.path.join(run.root, "archive.index")
    env = {"GIT_INDEX_FILE": idx}
    ag = repo_setup.agent_git
    ag(run.repo, "read-tree", prepared_base, env=env)
    ag(run.repo, "add", "-A", env=env)
    patch = ag(run.repo, "diff", "--cached", "--binary", *repo_setup.NO_DIFF_PROGRAMS, prepared_base, env=env).stdout
    stat = ag(run.repo, "diff", "--cached", "--numstat", *repo_setup.NO_DIFF_PROGRAMS, prepared_base, env=env).stdout
    changed = ag(run.repo, "diff", "--cached", "--name-only", "-z", "--diff-filter=AMR", *repo_setup.NO_DIFF_PROGRAMS,
                 prepared_base, env=env).stdout
    os.remove(idx)
    for rel in [c for c in changed.split("\0") if c]:
        src = os.path.join(run.repo, rel)
        if os.path.isfile(src) and not os.path.islink(src) and os.path.getsize(src) <= 400_000:
            dst = os.path.join(dest, "after", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    Path(dest, "final.patch").write_text(patch)
    Path(dest, "numstat.txt").write_text(stat)
    log = ag(run.repo, "log", "--no-show-signature", "--format=%H%x09%s", f"{prepared_base}..HEAD", check=False).stdout
    Path(dest, "commits.txt").write_text(log)
    for src, name in ((run.stream, "stream.jsonl"), (run.stderr, "stderr.log"), (run.report_file, "REPORT.json"),
                      (run.brief, "brief.md"), (run.meta, "run.json")):
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dest, name))
    return {"archive_dir": dest, "patch_sha256": sha256_file(os.path.join(dest, "final.patch")),
            "patch_bytes": os.path.getsize(os.path.join(dest, "final.patch")),
            "commits": len([x for x in log.splitlines() if x.strip()])}


# ------------------------------------------------------------------ main flow

TEMP_ROOTS = ("/private/tmp", "/private/var/tmp", "/private/var/folders")


def check_runs_root(cfg: dict) -> None:
    """A run's ancestor folders can be opened from inside it (sandbox section 3), so the runs root
    must not sit in the real home (that would make the home's entry names listable). And some test
    loaders refuse a state root on a temporary filesystem and fall back to the real home (which the
    sandbox closes), so by default a run folder must live on a durable path."""
    root = os.path.realpath(need(cfg, "paths.runs_root"))
    home = os.path.realpath(os.path.expanduser("~"))
    if root == home or root.startswith(home + "/"):
        raise repo_setup.SetupError(f"runs_root {root} is inside the real home; use a folder outside it "
                                    "(for example /Users/Shared/<name>, mode 0700)")
    if not cfg.get("run", {}).get("require_durable_runs_root", True):
        return
    if any(root == t or root.startswith(t + "/") for t in TEMP_ROOTS):
        raise repo_setup.SetupError(f"runs_root {root} is on a temporary root; use a durable folder")


def refuse_debuggers(cfg: dict) -> set[int]:
    """The listening ports to close in the profile; refuses the run while a browser's or node's remote
    debugger listens (it hands out control of that program, its logged-in sessions included), and when
    the listening ports cannot be read at all (fail closed: an unread port would stay open)."""
    try:
        ports, owners = sandbox.listening_ports()
    except sandbox.ListenerCheckError as e:
        raise repo_setup.SetupError(f"listener check failed ({e}); not starting a run whose open ports are unknown")
    dbg = sandbox.debugger_listeners(ports, owners)
    if dbg and cfg.get("sandbox", {}).get("refuse_debugger_listeners", True):
        raise repo_setup.SetupError("a remote debugger is listening on localhost ("
                                    + "; ".join(f"port {d['port']}: {', '.join(d['commands'])}" for d in dbg)
                                    + "); close it before a run")
    return ports


def prepare_run(cfg: dict, task: dict, run: Run, arm: str, brief_template: str | None = None,
                deadline_epoch: float | None = None, variant: str | None = None) -> dict:
    check_runs_root(cfg)
    refuse_debuggers(cfg)                    # fail before cloning; checked again when the profile is written
    if os.path.exists(run.root):
        raise repo_setup.SetupError(f"run folder already exists: {run.root}")
    for d in (run.root, run.tmp, run.gocache, run.task_dir, run.out):
        os.makedirs(d, exist_ok=True)
    seed = cfg.get("run", {}).get("gocache_seed")
    if seed:
        os.rmdir(run.gocache)
        subprocess.run(["/bin/cp", "-cR", seed, run.gocache], check=True)
    write_home(run)
    setup = repo_setup.make_checkout(cfg, task, run.repo)
    statement = Path(os.path.join(os.path.dirname(need(cfg, "paths.manifest")), task["statement_file"])).read_text()
    Path(run.task_file).write_text(statement)
    cdir = write_config_dir(cfg, run, arm, variant)
    ports = refuse_debuggers(cfg)
    Path(run.profile).write_text(sandbox.profile_for_run(cfg, run.root, deny_ports=ports))
    cap_min = float(cfg.get("run", {}).get("cap_minutes", 90))
    deadline = deadline_epoch or (time.time() + cap_min * 60)
    deadline_utc = time.strftime("%H:%M", time.gmtime(deadline))
    Path(run.brief).write_text(render_brief(cfg, run, arm, deadline_utc, brief_template, variant))
    return {"setup": setup, "config_dir": cdir, "deadline_utc": deadline_utc,
            "brief_sha256": sha256_file(run.brief), "statement_sha256": sha256_file(run.task_file),
            "profile_sha256": sha256_file(run.profile)}


def launch(cfg: dict, run: Run, token: str | None, fake_agent: str | None = None) -> dict:
    cap_s = float(cfg.get("run", {}).get("cap_minutes", 90)) * 60
    kill_s = float(cfg.get("run", {}).get("kill_minutes", 95)) * 60
    if fake_agent:
        local = os.path.join(run.root, "fake-agent")
        shutil.copy2(fake_agent, local)
        cmd = ["/usr/bin/sandbox-exec", "-f", run.profile, local, run.root]
        env = base_env(cfg, run)
        needle = os.path.basename(fake_agent)
    else:
        cmd = claude_cmd(cfg, run)
        env = claude_env(cfg, run, token)
        needle = os.path.basename(cfg["claude"]["bin"])
    with open(run.brief, "rb") as stdin, open(run.stream, "wb") as out, open(run.stderr, "wb") as err:
        proc = subprocess.Popen(cmd, cwd=run.repo, env=env, stdin=stdin, stdout=out, stderr=err,
                                start_new_session=True)
        sup = supervise(proc, cfg, needle, cap_s, kill_s, poll_s=float(cfg.get("run", {}).get("poll_s", 5)),
                        root=run.root)
    sup["swept"] = sweep_run(run.root, pgid=proc.pid)     # nothing of this run outlives it into the next
    sup["redacted"] = redact(run.stream, token) + redact(run.stderr, token)
    return sup


def stderr_tail(path: str, n: int = 4096) -> str:
    if not os.path.exists(path):
        return ""
    with open(path, "rb") as fh:
        fh.seek(max(0, os.path.getsize(path) - n))
        return fh.read().decode("utf-8", "replace")


def classify(summary: dict, sup: dict, arch: dict, err_tail: str = "") -> dict:
    """Infrastructure failure (PREREG 6) = the run left NO edit (final.patch empty and no commits, however
    the files were changed: an edit tool, sed, a heredoc) AND the agent never got going: no session
    start, or the session ended on an API or account error (not at the wall). A run the driver stopped
    because HEAVY-PAUSE appeared is one too, edit or not (it was cut short by the box, not the agent).
    Any other run is graded."""
    has_edit = bool(arch.get("patch_bytes")) or int(arch.get("commits") or 0) > 0
    res = summary.get("result")
    api = bool(summary.get("api_error")) or (
        (res is None or bool(res.get("is_error"))) and bool(transcript.API_ERROR_TEXT.search(err_tail or "")))
    reason = None
    if sup.get("stopped_at_pause"):
        reason = STOPPED_AT_PAUSE
    elif not has_edit:
        if summary.get("init") is None:
            reason = "no session start"
        elif api and not sup.get("killed_at_wall"):
            reason = "API or account error"
    return {"infra_failure": reason is not None, "infra_reason": reason, "has_edit": has_edit}


def run_one(args) -> int:
    cfg = load_config(args.config)
    manifest = load_manifest(cfg)
    task = task_by_id(manifest, args.task)
    run_id = args.run_id or new_run_id()
    if not valid_run_id(run_id):
        print("run id must be 6 lowercase letters or digits", file=sys.stderr)
        return EXIT_USAGE
    arm = arm_for(cfg, run_id, args.task, args.arm)
    on_sums = on_variant_sums(cfg)           # every run, both arms: a bad paths.on_variant fails here, before any folder
    variant = os.path.abspath(args.variant) if args.variant else None
    if variant and (arm != "OFF" or sealed_row(cfg, run_id)):
        print("--variant needs --arm off and an unsealed run id (screening only)", file=sys.stderr)
        return EXIT_USAGE
    if os.path.exists(os.path.join(need(cfg, "paths.archive_dir"), run_id)):
        print(f"run {run_id} was already used; a rerun is a new sealed id (bin/schedule rerun --run-id {run_id})",
              file=sys.stderr)
        return EXIT_USAGE
    att = attempt_for(cfg, run_id, args.task, args.supersedes)
    check_rerun(cfg, att)
    run = Run(cfg, run_id)
    token = None
    if not (args.dry_run or args.fake_agent):
        token = os.environ.get(TOKEN_ENV)
        if not token:
            print(f"set {TOKEN_ENV} (a setup token for the eval account) before a live run", file=sys.stderr)
            return EXIT_USAGE
        code, msg = box_gate(cfg, need(cfg, "paths.runs_root"))
        if code != EXIT_OK:
            print(f"not starting: {msg}", file=sys.stderr)
            return code
        ok, binfo = budget_gate(cfg)
        if not ok:
            print(f"not starting: budget {json.dumps(binfo)}", file=sys.stderr)
            return EXIT_BUDGET
    else:
        binfo = {"checked": False}
    meta = {"run_id": run_id, "task": args.task, "started_utc": utc_now(), "budget": binfo, **att,
            "mode": "dry-run" if args.dry_run else ("fake-agent" if args.fake_agent else ("canary" if args.canary_brief else "live")),
            "variant": ({"name": os.path.basename(variant), "sums_sha256": sha256_file(os.path.join(variant, "SHA256SUMS"))}
                        if variant else None),
            "on_variant_sums_sha256": on_sums}
    try:
        meta["claude_version"] = check_claude_version(cfg) if not args.fake_agent else None
        meta["prepare"] = prepare_run(cfg, task, run, arm, args.canary_brief, variant=variant)
    except (repo_setup.SetupError, ConfigError, subprocess.CalledProcessError) as e:
        print(f"setup failed: {e}", file=sys.stderr)
        return EXIT_SETUP
    if args.dry_run:
        meta["command"] = claude_cmd(cfg, run)
        meta["env_keys"] = sorted(claude_env(cfg, run, "x").keys())
        write_json(run.meta, meta)
        print(json.dumps({"run_dir": run.root, "arm": arm, "command": meta["command"],
                          "prepared_base": meta["prepare"]["setup"]["prep"]["prepared_base"]}, indent=2))
        return EXIT_OK
    meta["launch"] = launch(cfg, run, token, args.fake_agent)
    meta["finished_utc"] = utc_now()
    summary = transcript.summarize(run.stream, SKILL_NAME)
    meta["transcript"] = summary
    write_json(run.meta, meta)
    prepared = meta["prepare"]["setup"]["prep"]["prepared_base"]
    try:
        meta["archive"] = archive(cfg, run, prepared)
    except repo_setup.SetupError as e:
        meta["archive_refused"] = str(e)
        write_json(run.meta, meta)
        print(f"run {run_id}: {e} ({run.root})", file=sys.stderr)
        return EXIT_SETUP
    meta.update(classify(summary, meta["launch"], meta["archive"], stderr_tail(run.stderr)))
    write_json(run.meta, meta)
    write_json(os.path.join(meta["archive"]["archive_dir"], "run.json"), meta)
    allow_path = cfg.get("paths", {}).get("marker_allowlist")
    allow = markers.load_patterns(allow_path) if allow_path and os.path.exists(allow_path) else []
    mk = markers.grep(run.stream, allow, base=(run.repo, prepared))
    leak = int(arm == "OFF" and mk["hits"] > 0)
    write_json(os.path.join(meta["archive"]["archive_dir"], "markers.json"), {"leak_hit": leak})
    write_json(os.path.join(meta["archive"]["archive_dir"], "markers-detail.json"), mk)
    if leak:
        print(f"OFF run {run_id} has {mk['hits']} method-marker hits", file=sys.stderr)
    if meta["infra_failure"]:
        # never graded: the untouched base would score as an agent failure.
        write_json(os.path.join(meta["archive"]["archive_dir"], "grade.json"),
                   {"status": "infra_failure", "reason": f"not graded ({meta['infra_reason']})"})
        meta["grade_status"] = "infra_failure"
        print(f"run {run_id} is an infrastructure failure ({meta['infra_reason']})", file=sys.stderr)
    if leak or meta["infra_failure"]:
        rp = analysis.replay(analysis.slot_attempts(need(cfg, "paths.archive_dir"), att["slot"]))
        if rp["may_rerun"]:
            print(f"run {run_id}: {rp['why']} with the slot's next sealed id (bin/schedule rerun --run-id {run_id})",
                  file=sys.stderr)
        else:
            print(f"run {run_id}: {rp['why']}", file=sys.stderr)
    if not meta["infra_failure"] and args.grade and not args.canary_brief:
        from . import oracle
        g = oracle.grade_run(cfg, task, run, prepared, report_path=run.report_file)
        write_json(os.path.join(meta["archive"]["archive_dir"], "grade.json"), g)
        meta["grade_status"] = g.get("status")
        if g.get("status") == "graded" and not args.keep:
            repo_setup.remove_tree(run.root, need(cfg, "paths.runs_root"))
    print(json.dumps({"run_id": run_id, "task": args.task, "archive": meta["archive"]["archive_dir"],
                      "exit_code": meta["launch"]["exit_code"], "killed_at_wall": meta["launch"]["killed_at_wall"],
                      "infra_failure": meta["infra_failure"], "grade_status": meta.get("grade_status")}, indent=2))
    return EXIT_OK


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="run-arm", description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", required=True, help="private config JSON")
    ap.add_argument("--task", required=True)
    ap.add_argument("--run-id", help="6-char id; the sealed key maps it to an arm")
    ap.add_argument("--arm", choices=["on", "off", "ON", "OFF"], help="pilot/canary only")
    ap.add_argument("--dry-run", action="store_true", help="prepare and print; start nothing")
    ap.add_argument("--no-grade", dest="grade", action="store_false")
    ap.add_argument("--keep", action="store_true", help="keep the run folder after grading")
    ap.add_argument("--supersedes", help="the run this one reruns (sealed spares know their slot already)")
    ap.add_argument("--fake-agent", help=argparse.SUPPRESS)        # tests: run this instead of claude
    ap.add_argument("--canary-brief", help=argparse.SUPPRESS)      # canary: brief template override
    ap.add_argument("--variant", help="screening only: a variant folder (brief.txt, optional CLAUDE.md and skills/, SHA256SUMS) over an OFF run")
    args = ap.parse_args(argv)
    try:
        return run_one(args)
    except ConfigError as e:
        print(f"config: {e}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
