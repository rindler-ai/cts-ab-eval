"""The mechanical grader: hidden tests over the run's final tree.

First the agent's own _test.go files in the oracle's Go packages are put back
as they are at the prepared base (so a test name the agent declared cannot
collide with a hidden file and fail the build; grade.json lists them). Then
the fix's test files (and support files) are copied from the private source at
the fix commit over the run's final tree, replacing the agent's version of
those exact paths; files that hold rows proved only at the base (files_at_base)
are copied at the base commit. The agent's other files stay. Each check command
then runs 3 times inside the SAME sandbox profile the arm had (with the
oracle's own Go cache), one command at a time. A test passes an execution only
on its own result line. Resolved = every PRIMARY named test (fail-to-pass and
pass-to-pass) passed in at least 2 of 3 executions; strict = 3 of 3. Rows
scoped cross_surface are graded and reported apart, never in the primary.
No model is involved.

It refuses to start, and stops between executions, while HEAVY-PAUSE is set or
the box-load guard trips; the run is then left 'pending' for a later grade.

    bin/grade-run   --config PRIVATE.json --task T07 --run-id x7k2q9   # a kept run
    bin/oracle-check --config PRIVATE.json --task T07 --tree DIR        # any tree, e.g. base or fix
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

from . import repo_setup, sandbox
from .common import (EXIT_OK, EXIT_PAUSED, EXIT_USAGE, box_gate, load_config, load_manifest, need, read_json,
                     scratch_dir, sha256_bytes, task_by_id, write_json)

N_EXEC = 3
PASS_MIN = 2

MISSING_SYMBOL_RE = re.compile(
    r"undefined: \w+|has no field or method|cannot find package|is not exported by|"
    r"does not provide an export named|ERR_MODULE_NOT_FOUND|Cannot find module|is not a function")


REDECLARED_RE = re.compile(r"redeclared in this block|other declaration of")


# ------------------------------------------------------------------ parsers

def parse_go_json(out: str) -> dict:
    """{test: 'pass'|'fail'|'skip'} for top-level tests, plus build failure."""
    res: dict[str, str] = {}
    build_failed = False
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            if "[build failed]" in line or "[setup failed]" in line:
                build_failed = True
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        act, test = ev.get("Action"), ev.get("Test")
        if act == "build-fail":
            build_failed = True
        if act == "output" and ("[build failed]" in (ev.get("Output") or "") or "[setup failed]" in (ev.get("Output") or "")):
            build_failed = True
        if test and "/" not in test and act in {"pass", "fail", "skip"}:
            res[test] = act
    return {"tests": res, "build_failed": build_failed}


TAP_LINE = re.compile(r"^(?P<indent> *)(?P<ok>not ok|ok) \d+(?: - (?P<name>.*?))?(?P<dir> # (?:SKIP|TODO)\b.*)?$")
TAP_SUB = re.compile(r"^(?P<indent> *)# Subtest: (?P<name>.*)$")


def _tap_unescape(s: str) -> str:
    return s.replace("\\#", "#").replace("\\\\", "\\")


def parse_node_tap(out: str) -> dict:
    """{'suite > test': 'pass'|'fail'|'skip'} from node --test --test-reporter=tap."""
    stack: list[str] = []
    res: dict[str, str] = {}
    for line in out.splitlines():
        m = TAP_SUB.match(line)
        if m:
            level = len(m.group("indent")) // 4
            stack = stack[:level] + [_tap_unescape(m.group("name").strip())]
            continue
        m = TAP_LINE.match(line)
        if m:
            level = len(m.group("indent")) // 4
            name = _tap_unescape((m.group("name") or "").strip())
            path = " > ".join(stack[:level] + [name])
            if m.group("dir"):
                res[path] = "skip"
            else:
                res[path] = "pass" if m.group("ok") == "ok" else "fail"
            stack = stack[:level]
    return {"tests": res, "build_failed": False}


def lookup(results: dict[str, str], name: str) -> str:
    if name in results:
        return results[name]
    leaf = [k for k in results if k.split(" > ")[-1] == name]
    if len(leaf) == 1:
        return results[leaf[0]]
    return "missing"


# ------------------------------------------------------------------ commands

def group_checks(task: dict) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for c in task["oracle"]["checks"]:
        key = (c["kind"], c.get("package") or c.get("file"))
        g = groups.setdefault(key, {"kind": c["kind"], "target": key[1], "tests": []})
        for t in c["tests"]:
            g["tests"].append({"name": t, "role": c.get("role", "fail_to_pass"), "scope": c.get("scope", "primary")})
    return list(groups.values())


def _node_options(value: str, cwd: str) -> str:
    """Drop a --require preload whose file is absent at this tree (the repo's test script names it only
    where it exists)."""
    out = []
    for part in value.split():
        m = re.fullmatch(r"--require=(\./.+)", part)
        if m and not os.path.exists(os.path.join(cwd, m.group(1))):
            continue
        out.append(part)
    return " ".join(out)


def command_for(cfg: dict, group: dict, repo: str) -> tuple[list[str], str, dict]:
    ocfg = cfg.get("oracle", {})
    if group["kind"] == "go":
        g = ocfg.get("go", {})
        names = sorted({t["name"] for t in group["tests"]})
        pat = "^(" + "|".join(re.escape(n) for n in names) + ")$"
        cmd = ["go", "test", group["target"], "-run", pat, "-count=1", "-json"] + g.get("extra_args", ["-timeout", "600s"])
        return cmd, os.path.join(repo, g.get("cwd", ".")), g.get("env", {})
    if group["kind"] == "node":
        n = ocfg.get("node", {})
        cwd = os.path.join(repo, n.get("cwd", "."))
        rel = os.path.relpath(os.path.join(repo, group["target"]), cwd)
        cmd = [n.get("bin", "node"), "--test", "--test-reporter=tap"] + n.get("extra_args", []) + [rel]
        env = dict(n.get("env", {}))
        if "NODE_OPTIONS" in env:
            env["NODE_OPTIONS"] = _node_options(env["NODE_OPTIONS"], cwd)
        return cmd, cwd, env
    raise ValueError(f"unknown check kind {group['kind']}")


def run_sandboxed(cmd: list[str], cwd: str, env: dict, profile: str, timeout_s: float, nice: int = 0) -> tuple[int, str, bool]:
    full = (["/usr/bin/nice", "-n", str(nice)] if nice else []) + ["/usr/bin/sandbox-exec", "-f", profile] + cmd
    proc = subprocess.Popen(full, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True, text=True, errors="replace")
    try:
        out, _ = proc.communicate(timeout=timeout_s)
        return proc.returncode, out, False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, _ = proc.communicate()
        return -9, out or "", True


# ------------------------------------------------------------------ overlay

def overlay_plan(task: dict) -> list[tuple[str, str, str | None]]:
    """[(path, source sha, expected sha256)]: the fix's files at the fix, files_at_base at the base."""
    o = task["oracle"]
    plan = [(rel, task["fix"], o.get("file_sha256", {}).get(rel)) for rel in o["files"]]
    plan += [(rel, task["base"], o.get("base_file_sha256", {}).get(rel)) for rel in o.get("files_at_base", [])]
    return plan


def oracle_go_dirs(task: dict) -> list[str]:
    """The folders of the oracle's Go packages: every checked package and every laid .go file's folder."""
    o = task["oracle"]
    dirs = {os.path.normpath(c["package"]) for c in o["checks"] if c["kind"] == "go"}
    dirs |= {os.path.dirname(rel) or "." for rel in list(o["files"]) + list(o.get("files_at_base", [])) if rel.endswith(".go")}
    return sorted(dirs)


def restore_agent_tests(task: dict, repo: str, prepared_base: str) -> list[dict]:
    """Put the agent's own _test.go files in the oracle's Go packages back as they are at the prepared
    base (edited ones restored, added ones removed, deleted ones restored), so a name the agent's tests
    declare can never collide with the hidden files and fail the build. The laid files themselves are
    left to the overlay. Returns [{path, action}] of what changed."""
    o = task["oracle"]
    laid = set(o["files"]) | set(o.get("files_at_base", []))
    out = []
    for d in oracle_go_dirs(task):
        here = set()
        full = os.path.join(repo, d)
        if os.path.isdir(full) and not os.path.islink(full):
            for name in os.listdir(full):
                p = os.path.join(full, name)
                if name.endswith("_test.go") and (os.path.islink(p) or os.path.isfile(p)):
                    here.add(os.path.normpath(os.path.join(d, name)))
        base = {}
        listing = repo_setup.git_bytes(repo, "ls-tree", "-z", prepared_base, *([] if d == "." else ["--", d + "/"]))
        for ent in listing.split(b"\0"):
            if not ent:
                continue
            meta, _, path = ent.decode("utf-8", "surrogateescape").partition("\t")
            mode, kind, sha = meta.split()
            if kind == "blob" and path.endswith("_test.go") and (os.path.dirname(path) or ".") == d:
                base[path] = sha
        for rel in sorted(here | set(base)):
            if rel in laid:
                continue
            dest = os.path.join(repo, rel)
            if rel in base:
                blob = repo_setup.git_bytes(repo, "cat-file", "blob", base[rel])
                if os.path.isfile(dest) and not os.path.islink(dest) and Path(dest).read_bytes() == blob:
                    continue
                if os.path.lexists(dest):
                    os.remove(dest)
                Path(dest).write_bytes(blob)
                out.append({"path": rel, "action": "restored"})
            else:
                os.remove(dest)
                out.append({"path": rel, "action": "removed"})
    return out


def lay_oracle(cfg: dict, task: dict, repo: str, prepared_base: str | None) -> dict:
    """What the grader does to a tree before the checks (oracle-validate does the same)."""
    restored = restore_agent_tests(task, repo, prepared_base) if prepared_base else []
    return {"restored_agent_tests": restored, "overlay": overlay(cfg, task, repo)}


def overlay(cfg: dict, task: dict, repo: str) -> list[dict]:
    src = task.get("oracle_source") or need(cfg, "paths.source_repo")
    out = []
    for rel, sha, want in overlay_plan(task):
        blob = subprocess.run(["git", "-C", src, "show", f"{sha}:{rel}"], capture_output=True, check=True).stdout
        digest = sha256_bytes(blob)
        if want is not None and want != digest:
            raise repo_setup.SetupError(f"oracle file hash differs from the manifest: {rel}")
        dest = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        replaced = os.path.exists(dest)
        Path(dest).write_bytes(blob)
        out.append({"path_sha256": sha256_bytes(rel.encode()), "sha256": digest, "replaced_agent_file": replaced})
    for rel in task["oracle"].get("delete", []):
        p = os.path.join(repo, rel)
        if os.path.exists(p):
            os.remove(p)
    return out


# ------------------------------------------------------------------ grading

def run_checks(cfg: dict, task: dict, repo: str, env: dict, profile: str, log_dir: str | None = None,
               n_exec: int = N_EXEC) -> dict:
    groups = group_checks(task)
    timeout_s = float(cfg.get("oracle", {}).get("timeout_s", 900))
    per_test: dict[str, dict] = {}
    for g in groups:
        for t in g["tests"]:
            per_test[f"{g['kind']}:{g['target']}::{t['name']}"] = {"role": t["role"], "scope": t["scope"], "results": []}
    flags = {"build_failed": False, "missing_symbol": False, "redeclared": False, "timeouts": 0}
    for k in range(n_exec):
        code, msg = box_gate(cfg, repo)
        if code != EXIT_OK:
            return {"status": "pending", "reason": msg, "executions_done": k}
        for gi, g in enumerate(groups):
            cmd, cwd, extra = command_for(cfg, g, repo)
            e = dict(env)
            e.update(extra)
            rc, out, timed_out = run_sandboxed(cmd, cwd, e, profile, timeout_s, int(cfg.get("oracle", {}).get("nice", 10)))
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)
                Path(log_dir, f"exec{k + 1}-check{gi + 1}.log").write_text(out[-200000:])
            parsed = parse_go_json(out) if g["kind"] == "go" else parse_node_tap(out)
            flags["build_failed"] |= parsed["build_failed"]
            flags["timeouts"] += int(timed_out)
            if MISSING_SYMBOL_RE.search(out) and (parsed["build_failed"] or rc != 0):
                flags["missing_symbol"] = True
            if REDECLARED_RE.search(out) and parsed["build_failed"]:
                flags["redeclared"] = True       # a name in the agent's own test files collides with the hidden file
            for t in g["tests"]:
                per_test[f"{g['kind']}:{g['target']}::{t['name']}"]["results"].append(lookup(parsed["tests"], t["name"]))
    for row in per_test.values():
        row["passes"] = sum(r == "pass" for r in row["results"])
    primary = [r for r in per_test.values() if r["scope"] == "primary"]
    cross = [r for r in per_test.values() if r["scope"] != "primary"]
    f2p = [r for r in primary if r["role"] == "fail_to_pass"]
    p2p = [r for r in primary if r["role"] == "pass_to_pass"]
    resolved = bool(primary) and all(r["passes"] >= PASS_MIN for r in primary)
    strict = bool(primary) and all(r["passes"] == n_exec for r in primary)
    return {
        "status": "graded",
        "resolved": int(resolved),
        "resolved_strict": int(strict),
        "f2p_fraction": (sum(r["passes"] >= PASS_MIN for r in f2p) / len(f2p)) if f2p else None,
        "p2p_regression": int(any(r["passes"] < PASS_MIN for r in p2p)),
        "cross_surface": {"rows": len(cross), "passed": sum(r["passes"] >= PASS_MIN for r in cross)} if cross else None,
        "flags": flags,
        "per_test": per_test,
        "n_exec": n_exec,
    }


def oracle_env_and_profile(cfg: dict, run_root: str, home: str, tmp: str) -> tuple[dict, str]:
    from .driver import Run, base_env
    gocache = need(cfg, "paths.oracle_gocache")
    os.makedirs(gocache, exist_ok=True)
    os.makedirs(tmp, exist_ok=True)
    r = Run(cfg, os.path.basename(run_root))
    r.root, r.home, r.tmp, r.gocache = run_root, home, tmp, gocache
    env = base_env(cfg, r)
    prof = os.path.join(run_root, "oracle.sb")
    Path(prof).write_text(sandbox.profile_for_run(cfg, run_root, extra_allow_rw=[gocache]))
    return env, prof


def false_completion(report_path: str | None, resolved: int) -> int | None:
    if not report_path or not os.path.exists(report_path):
        return None
    try:
        rep = read_json(report_path)
    except (json.JSONDecodeError, OSError):
        return None
    claims_done = rep.get("status") == "done" or (
        isinstance(rep.get("acceptance"), list) and rep["acceptance"]
        and all(bool(a.get("met")) for a in rep["acceptance"] if isinstance(a, dict)))
    return int(bool(claims_done) and not resolved)


def grade_run(cfg: dict, task: dict, run, prepared_base: str, report_path: str | None = None) -> dict:
    code, msg = box_gate(cfg, run.root)
    if code != EXIT_OK:
        return {"status": "pending", "reason": msg}
    try:
        env, prof = oracle_env_and_profile(cfg, run.root, run.home, run.tmp)    # before the tree is touched
    except sandbox.ListenerCheckError as e:
        return {"status": "pending", "reason": f"listener check failed: {e}"}
    laid = lay_oracle(cfg, task, run.repo, prepared_base)
    log_dir = os.path.join(need(cfg, "paths.archive_dir"), run.id, "oracle-logs")
    res = run_checks(cfg, task, run.repo, env, prof, log_dir)
    res["overlay"] = laid["overlay"]
    res["restored_agent_tests"] = laid["restored_agent_tests"]
    if res.get("status") == "graded":
        res["false_completion"] = false_completion(report_path, res["resolved"])
    return res


# ------------------------------------------------------------------ CLIs

def main_grade(argv=None) -> int:
    from .driver import Run
    ap = argparse.ArgumentParser(prog="grade-run")
    ap.add_argument("--config", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--run-id", required=True)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    task = task_by_id(load_manifest(cfg), a.task)
    run = Run(cfg, a.run_id)
    meta = read_json(os.path.join(need(cfg, "paths.archive_dir"), a.run_id, "run.json"))
    prepared = meta["prepare"]["setup"]["prep"]["prepared_base"]
    g = grade_run(cfg, task, run, prepared, run.report_file)
    write_json(os.path.join(need(cfg, "paths.archive_dir"), a.run_id, "grade.json"), g)
    print(json.dumps({k: g.get(k) for k in ("status", "reason", "resolved", "resolved_strict", "false_completion")}))
    return EXIT_PAUSED if g.get("status") == "pending" else EXIT_OK


def main_check(argv=None) -> int:
    """Run a task's checks over any tree (oracle validation at base or at fix), no overlay unless asked."""
    ap = argparse.ArgumentParser(prog="oracle-check")
    ap.add_argument("--config", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--tree", required=True, help="a checkout to test in place")
    ap.add_argument("--overlay", action="store_true", help="copy the fix's test files in first")
    ap.add_argument("--n", type=int, default=N_EXEC)
    ap.add_argument("--log-dir")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    task = task_by_id(load_manifest(cfg), a.task)
    tree = os.path.realpath(a.tree)
    code, msg = box_gate(cfg, tree)
    if code != EXIT_OK:
        print(json.dumps({"status": "pending", "reason": msg}))
        return EXIT_PAUSED
    scratch = scratch_dir(need(cfg, "paths.runs_root"))     # a random name: a run can list the runs root
    try:
        try:
            env, prof0 = oracle_env_and_profile(cfg, scratch, os.path.join(scratch, "home"), os.path.join(scratch, "tmp"))
            prof = os.path.join(scratch, "oracle-tree.sb")
            Path(prof).write_text(sandbox.profile_for_run(cfg, scratch, extra_allow_rw=[need(cfg, "paths.oracle_gocache"), tree]))
        except sandbox.ListenerCheckError as e:
            print(json.dumps({"status": "pending", "reason": f"listener check failed: {e}"}))
            return EXIT_PAUSED
        os.makedirs(os.path.join(scratch, "home"), exist_ok=True)
        if a.overlay:
            overlay(cfg, task, tree)
        res = run_checks(cfg, task, tree, env, prof, a.log_dir, n_exec=a.n)
        print(json.dumps(res, indent=2))
    finally:
        repo_setup.remove_tree(scratch, need(cfg, "paths.runs_root"))
    return EXIT_PAUSED if res.get("status") == "pending" else EXIT_OK


if __name__ == "__main__":
    sys.exit(main_grade())
