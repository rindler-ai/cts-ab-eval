"""PRIVATE. The main run: every sealed run in the signed order, one arm at a time, blind.

    /usr/bin/python3 -I tools/main_run.py order --seed <sha256 of the signed PREREG.md>   # once; refuses to overwrite
    /usr/bin/python3 -I tools/main_run.py run [--config P.json [--config P-account2.json ...]]
    /usr/bin/python3 -I tools/main_run.py status

Never start it under Homebrew python or GNU timeout (an ad-hoc-signed parent empties netstat and every
run-arm then refuses on the listener check).

order: `bin/schedule order` from the signed PREREG's sha256 -> main/order.json (run ids and tasks only).

run: for each run in main/order.json without an archive, in order: no main/STOP file, then
`bin/run-arm --config P --task T --run-id ID` (no --arm: the driver takes the arm from the sealed key)
with the token of the account its config's budget gate reads, in its environment only (several configs that
differ only in that account: the first usable one not at its ceiling runs it). run-arm itself refuses to
start under HEAVY-PAUSE, a loaded or full box, or an account at its ceiling (exit 3, 4, 5: wait and retry;
5 tries the next account, then waits for a reset); a failed listener check (exit 6), a quota command that
hangs and any other run-arm error stop the runner for the operator. After a run: a run left pending by the
grader is graded again; an infrastructure failure (a stop at the pause is one) asks `bin/schedule rerun` for
the slot's next sealed id, inserted next, and a refusal there drops the task, as PREREG 6 says. An OFF marker
hit is logged (`leak_flag_kept`) and asks no rerun of its own (PREREG-2 amendment 1, 2026-12-14; neither arm of
the confirmation is given the method, so rerunning only flagged OFF attempts would select on one arm): a flagged
graded attempt stands, and a flagged infrastructure failure is rerun or dropped as any infrastructure failure.
An infrastructure failure that names the account ("no session start", "API or account error") holds that
account until the runner restarts, so an account problem cannot drop task after task.

DISK: a run folder holds about 2.6 GB (the checkout and the task tree). run-arm deletes a run's folder itself
when it grades the run at once; it keeps the folder of an infrastructure failure and of a run left pending
(graded again later inside its own checkout). Once such a run's grade is final (anything but pending), its
repo, task, tmp, home and gocache folders are deleted here, and out/, config/, brief.md and sandbox.sb stay.
The archive holds what grading and the analysis read (final.patch, after/, stream.jsonl, run.json, grade.json).

BLIND: the log holds run ids, tasks, minutes, exit codes, infrastructure and leak flags, the grade
status (graded / pending / infra_failure), the account a run went to and an account's weekly use when it
refused a run, only: never an arm, a result, a cost or a skill-use flag. As in PREREG 1, a leak flag can only
be raised by an OFF run, so it marks that run's (and its rerun's) arm; nothing else does. Nobody looks at
results by arm before the last run (PREREG 6).

ENVIRONMENT: CTS_AB_HARNESS (the harness checkout) and CTS_AB_WORK (the private work folder) are required.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import stat
import subprocess
import sys
import time

HARNESS = os.environ.get("CTS_AB_HARNESS") or ""
WORK = os.environ.get("CTS_AB_WORK") or ""
if not (HARNESS and WORK):
    raise SystemExit("set CTS_AB_HARNESS (the harness checkout) and CTS_AB_WORK (the private work folder)")
MDIR = os.path.join(WORK, "main")
ORDER = os.path.join(MDIR, "order.json")
LOG = os.path.join(MDIR, "log.jsonl")
STOP = os.path.join(MDIR, "STOP")
LOCK = os.path.join(MDIR, ".lock")
WAIT = {3: 300, 4: 300, 5: 1800}          # paused, loaded, account at its ceiling: seconds before retrying
UNREADABLE_STOP = 3                       # rounds in a row with no account usable and one unreadable: stop
ACCOUNT_READY = lambda cfg_path: True     # noqa: E731  (confirm_run.py: the account's own canary passed)
BEFORE_EACH_RUN = lambda: None            # noqa: E731  (confirm_run.py: the signed hashes still hold)
ACCOUNT_INFRA = ("no session start", "API or account error")


def log(event: str, **kw) -> None:
    row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **kw}
    with open(LOG, "a") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    print(json.dumps(row, sort_keys=True), flush=True)


def read_json(p: str) -> dict:
    with open(p) as fh:
        return json.load(fh)


def write_json(p: str, obj) -> None:
    tmp = p + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1)
    os.replace(tmp, p)


def env(tok_file: str | None = None) -> dict:
    tok = open(tok_file or os.path.join(WORK, "config", "a5.token")).read().strip()
    return dict(os.environ, CTS_AB_OAUTH_TOKEN=tok, PYTHONDONTWRITEBYTECODE="1")


def token_file(cfg_path: str) -> str:
    """The token a run under this config spends: the one its budget gate reads (budget.cmd's --token-file), so a run
    never spends an account other than the one checked. Without one, account 5's (ab_quota.py's default)."""
    cmd = (read_json(cfg_path).get("budget") or {}).get("cmd") or []
    if any(str(x).startswith("--token-file=") for x in cmd):
        raise SystemExit(f"{cfg_path}: write budget.cmd's token file as two items, --token-file PATH")
    if "--token-file" in cmd and cmd.index("--token-file") + 1 < len(cmd):
        return cmd[cmd.index("--token-file") + 1]
    return os.path.join(WORK, "config", "a5.token")


def account(cfg_path: str):
    return (read_json(cfg_path).get("budget") or {}).get("slot")


def same_but_account(cfgs: list[str]) -> None:
    """Several configs are one run on several accounts: everything but the budget block (and the note) is identical."""
    def body(c):
        d = read_json(c)
        return json.dumps({k: v for k, v in d.items() if k not in ("budget", "_note")}, sort_keys=True)
    if len({body(c) for c in cfgs}) != 1:
        raise SystemExit(f"configs {cfgs} differ in more than the budget block: one queue runs one configuration")
    caps = {json.dumps([(read_json(c).get("budget") or {}).get(k) for k in ("max_seven_day_pct", "margin_pct")]) for c in cfgs}
    if len(caps) != 1:
        raise SystemExit("every account must have the same ceiling (budget.max_seven_day_pct and margin_pct)")
    if len({token_file(c) for c in cfgs}) != len(cfgs) or len({account(c) for c in cfgs}) != len(cfgs):
        raise SystemExit("each config must gate on, and spend, its own account")


def budget_refusal(err_path: str, offset: int) -> dict | None:
    """run-arm's own reason for exit 5, from what it wrote to stderr after `offset`: 'not starting: budget {...}'."""
    try:
        with open(err_path) as fh:
            fh.seek(offset)
            lines = [l for l in fh.read().splitlines() if l.startswith("not starting: budget ")]
        return json.loads(lines[-1][len("not starting: budget "):]) if lines else None
    except (OSError, ValueError):
        return None


def order_cmd(cfg_path: str, seed: str) -> int:
    if os.path.exists(ORDER):
        raise SystemExit(f"refusing to overwrite {ORDER}")
    os.makedirs(MDIR, exist_ok=True)
    p = subprocess.run([os.path.join(HARNESS, "bin", "schedule"), "order", "--config", cfg_path, "--seed", seed],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise SystemExit(p.stderr)
    plan = json.loads(p.stdout)
    if any("arm" in r for r in plan):
        raise SystemExit("bin/schedule order printed an arm: refusing to write it")
    write_json(ORDER, {"seed": seed, "runs": [{"n": r["n"], "task": r["task"], "run_id": r["run_id"],
                                               "supersedes": None} for r in plan]})
    log("order_written", runs=len(plan), seed=seed)
    return 0


PRUNE = ("repo", "task", "tmp", "home", "gocache")


def prune(cfg_path: str, run_id: str) -> None:
    """Delete a finished run's large folders once its grade is final; never a pending run's."""
    cfg = read_json(cfg_path)
    arch, root = cfg["paths"]["archive_dir"], os.path.join(cfg["paths"]["runs_root"], run_id)
    gp = os.path.join(arch, run_id, "grade.json")
    if not os.path.exists(os.path.join(arch, run_id, "run.json")) or \
            (os.path.exists(gp) and read_json(gp).get("status") == "pending"):
        return

    def writable(fn, path, _exc):
        os.chmod(os.path.dirname(path), stat.S_IRWXU)
        os.chmod(path, stat.S_IRWXU)
        fn(path)
    gone = []
    for d in PRUNE:
        p = os.path.join(root, d)
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p, onerror=writable)
            gone.append(d)
    if gone:
        log("pruned", run_id=run_id, folders=gone)


def regrade_pending(cfg_path: str, arch: str, runs: list[dict]) -> None:
    for r in runs:
        gp = os.path.join(arch, r["run_id"], "grade.json")
        if os.path.exists(gp) and read_json(gp).get("status") == "pending":
            p = subprocess.run([os.path.join(HARNESS, "bin", "grade-run"), "--config", cfg_path, "--task", r["task"],
                                "--run-id", r["run_id"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            log("regraded", run_id=r["run_id"], exit=p.returncode, status=read_json(gp).get("status"))
            prune(cfg_path, r["run_id"])


def run_cmd(cfg_paths) -> int:
    """cfg_paths: one config, or several that differ only in the account (same_but_account). Each run goes to the first
    account, in the order given, that is usable (its token file exists and ACCOUNT_READY holds) and that run-arm does not
    refuse at its budget gate (exit 5). The refusal's reason, from run-arm's own stderr, is logged: the account at its
    ceiling (with its weekly use), or its quota unreadable. With no account able to run, the runner waits; it stops for
    the operator after UNREADABLE_STOP such rounds in a row where an unreadable quota was among the reasons. The account
    never depends on the arm: the runner does not know it."""
    cfgs = [cfg_paths] if isinstance(cfg_paths, str) else list(cfg_paths)
    same_but_account(cfgs)
    os.makedirs(os.path.join(MDIR, "out"), exist_ok=True)
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("another main runner holds the lock")
    arch = read_json(cfgs[0])["paths"]["archive_dir"]
    last_usable, unreadable_rounds, held = None, 0, {}
    while True:
        plan = read_json(ORDER)
        runs = plan["runs"]
        pending = [k for k, x in enumerate(runs) if not os.path.exists(os.path.join(arch, x["run_id"]))
                   and not x.get("dropped")]
        if not pending:
            break
        if os.path.exists(STOP):
            log("stopped", why="main/STOP present")
            return 3
        regrade_pending(cfgs[0], arch, runs)
        BEFORE_EACH_RUN()
        i = pending[0]
        r = runs[i]
        usable, skipped = [], {}
        for c in cfgs:
            if account(c) in held:
                skipped[str(account(c))] = f"held: {held[account(c)]}"
            elif not os.path.exists(token_file(c)):
                skipped[str(account(c))] = "no token file"
            elif not ACCOUNT_READY(c):
                skipped[str(account(c))] = "not cleared (its canary has not passed)"
            else:
                usable.append(c)
        if [account(c) for c in usable] != last_usable:
            log("accounts", usable=[account(c) for c in usable], skipped=skipped)
            last_usable = [account(c) for c in usable]
        if not usable:
            log("stop_rule", why="no usable account", skipped=skipped, run_id=r["run_id"])
            return 4
        cfg_path, p, reasons = None, None, {}
        for c in usable:
            cmd = [os.path.join(HARNESS, "bin", "run-arm"), "--config", c, "--task", r["task"], "--run-id", r["run_id"]]
            if r.get("supersedes"):
                cmd += ["--supersedes", r["supersedes"]]
            log("start", n=r["n"], task=r["task"], run_id=r["run_id"], supersedes=r.get("supersedes"), account=account(c))
            t0 = time.time()
            err_path = os.path.join(MDIR, "out", r["run_id"] + ".err")
            offset = os.path.getsize(err_path) if os.path.exists(err_path) else 0
            with open(os.path.join(MDIR, "out", r["run_id"] + ".out"), "a") as out, open(err_path, "a") as err:
                p = subprocess.run(cmd, env=env(token_file(c)), stdout=out, stderr=err, stdin=subprocess.DEVNULL)
            if p.returncode == 5 and not os.path.exists(os.path.join(arch, r["run_id"])):
                info = budget_refusal(err_path, offset) or {}
                if info.get("seven_day_pct") is not None and not info.get("error"):
                    reasons[account(c)] = "ceiling"
                    log("refused_at_start", run_id=r["run_id"], exit=5, account=account(c), why="at its ceiling",
                        seven_day_pct=info.get("seven_day_pct"))
                else:
                    reasons[account(c)] = "unreadable"
                    log("quota_unreadable", run_id=r["run_id"], exit=5, account=account(c),
                        error=info.get("error") or "no budget line from run-arm")
                continue                               # this account cannot run it now: try the next one
            cfg_path = c
            break
        mins = round((time.time() - t0) / 60, 1)
        if cfg_path is None:
            if all(v == "ceiling" for v in reasons.values()):
                unreadable_rounds = 0
                log("all_accounts_at_ceiling", run_id=r["run_id"], retry_in_s=WAIT[5])
            else:
                unreadable_rounds += 1
                log("no_account_could_run", run_id=r["run_id"], reasons={str(k): v for k, v in reasons.items()},
                    round=unreadable_rounds, retry_in_s=WAIT[5])
                if unreadable_rounds >= UNREADABLE_STOP:
                    log("stop_rule", why=f"no account could run for {unreadable_rounds} rounds, an unreadable quota among them",
                        run_id=r["run_id"])
                    return 4
            time.sleep(WAIT[5])
            continue
        unreadable_rounds = 0
        if p.returncode in WAIT and not os.path.exists(os.path.join(arch, r["run_id"])):
            log("refused_at_start", run_id=r["run_id"], exit=p.returncode, retry_in_s=WAIT[p.returncode])
            time.sleep(WAIT[p.returncode])
            continue
        if p.returncode != 0:
            log("stop_rule", why=f"run-arm exit {p.returncode}", run_id=r["run_id"], minutes=mins)
            return 4
        meta = read_json(os.path.join(arch, r["run_id"], "run.json"))
        mk = os.path.join(arch, r["run_id"], "markers.json")
        leak = bool(os.path.exists(mk) and read_json(mk).get("leak_hit"))
        gp = os.path.join(arch, r["run_id"], "grade.json")
        launch = meta.get("launch") or {}
        log("done", n=r["n"], task=r["task"], run_id=r["run_id"], minutes=mins,
            killed_at_wall=launch.get("killed_at_wall"), stopped_at_pause=launch.get("stopped_at_pause"),
            infra=meta.get("infra_reason"), leak=leak, mem_kills=len(launch.get("mem_kills") or []),
            grade=(read_json(gp).get("status") if os.path.exists(gp) else None))
        prune(cfg_path, r["run_id"])
        if leak:                                       # PREREG-2 amendment 1: flagged and reported, never rerun
            log("leak_flag_kept", task=r["task"], run_id=r["run_id"])
        if meta.get("infra_failure"):
            q = subprocess.run([os.path.join(HARNESS, "bin", "schedule"), "rerun", "--config", cfg_path,
                                "--run-id", r["run_id"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            if q.returncode == 0:
                nxt = json.loads(q.stdout)
                runs.insert(i + 1, {"n": r["n"], "task": r["task"], "run_id": nxt["rerun_id"], "supersedes": r["run_id"]})
                write_json(ORDER, plan)
                log("rerun_owed", run_id=r["run_id"], rerun_id=nxt["rerun_id"], attempt=nxt.get("attempt"))
            else:
                for x in runs:
                    if x["task"] == r["task"] and not os.path.exists(os.path.join(arch, x["run_id"])):
                        x["dropped"] = True
                write_json(ORDER, plan)
                log("task_dropped", task=r["task"], run_id=r["run_id"], why=(q.stderr or q.stdout).strip()[-300:])
        if meta.get("infra_reason") in ACCOUNT_INFRA:
            held[account(cfg_path)] = meta.get("infra_reason")
            log("account_held", account=account(cfg_path), run_id=r["run_id"], why=meta.get("infra_reason"))
    regrade_pending(cfgs[0], arch, read_json(ORDER)["runs"])
    log("main_complete")
    return 0


def status_cmd(cfg_path: str) -> int:
    arch = read_json(cfg_path)["paths"]["archive_dir"]
    runs = read_json(ORDER)["runs"]
    done = [r for r in runs if os.path.exists(os.path.join(arch, r["run_id"]))]
    print(json.dumps({"runs": len(runs), "archived": len(done), "dropped": sum(bool(r.get("dropped")) for r in runs),
                      "next": next((r["run_id"] for r in runs if r not in done and not r.get("dropped")), None)}))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="main_run")
    ap.add_argument("cmd", choices=["order", "run", "status"])
    ap.add_argument("--config", action="append", help="repeat for one config per account (run); first is used otherwise")
    ap.add_argument("--seed")
    a = ap.parse_args(argv)
    cfgs = a.config or [os.path.join(WORK, "config", "eval.json")]
    if a.cmd == "order":
        if not a.seed:
            raise SystemExit("--seed <sha256 of the signed PREREG.md> is required")
        return order_cmd(cfgs[0], a.seed)
    return run_cmd(cfgs) if a.cmd == "run" else status_cmd(cfgs[0])


if __name__ == "__main__":
    sys.exit(main())
