"""PRIVATE until the results; then published with them. The confirmation run (pre-registration 2): tools/main_run.py on
the confirmation's own folder, on three accounts (account 4 from PREREG-2 amendment 2, 2026-12-15).

    export CTS_AB_WORK=$HOME/cts-ab-work CTS_AB_HARNESS=$HOME/cts-ab-eval-confirm
    /usr/bin/python3 -I tools/confirm_run.py canary --account 5 --task T01     # once per account, before it runs
    /usr/bin/python3 -I tools/confirm_run.py order --seed <sha256 of the signed PREREG-2.md>
    /usr/bin/python3 -I tools/confirm_run.py run          (tools/confirm-start.sh starts it detached)
    /usr/bin/python3 -I tools/confirm_run.py status

Everything main_run.py's docstring says holds (blind log, refusals at start, reruns, pruning). Only these change:
- state lives in confirm/main/ (order.json, log.jsonl, STOP, .lock, out/), never in main/ or screen/;
- the configs are config/eval-pool2.json (account 5), then config/eval-pool2-a3.json (account 3), then
  config/eval-pool2-a4.json (account 4, added by amendment 2), identical but for the budget block and a free-text
  note, and pinned by sha256 below; --config is refused; each run goes to the first usable account below its ceiling,
  so account 4 runs a run only when neither account 5 nor account 3 can: each is held after a failure that names it,
  has no token file, is not cleared by its canary, is at its ceiling, or has its quota unreadable;
- an account is usable only once its own canary passed: `canary --account N` runs `bin/canary` with that account's
  config and token, keeps the report as confirm/main/canary-<N>.json and, on a pass, writes canary-ok-<N> holding the
  report's sha256; the gate checks that the report is there, unchanged, and passed;
- canary, order and run refuse, and the runner stops before every run, unless `bin/schedule hashes` on the harness
  equals confirm/hashes-at-signing.json (sha256 pinned below: the values PREREG-2 section 11 lists) and every config
  matches its pinned sha256;
- run refuses while the screening runner holds screen/.lock, and then holds that lock itself for its whole life, so a
  screening runner started later refuses.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import main_run as M  # noqa: E402  (requires CTS_AB_WORK and CTS_AB_HARNESS)

M.MDIR = os.path.join(M.WORK, "confirm", "main")
M.ORDER = os.path.join(M.MDIR, "order.json")
M.LOG = os.path.join(M.MDIR, "log.jsonl")
M.STOP = os.path.join(M.MDIR, "STOP")
M.LOCK = os.path.join(M.MDIR, ".lock")
CONFIGS = [os.path.join(M.WORK, "config", f) for f in ("eval-pool2.json", "eval-pool2-a3.json", "eval-pool2-a4.json")]
CONFIG_SHA256 = {"eval-pool2.json": "3b914149ace852b0542a3fa36ab49915db1038a6317b59c0ba28b77e856fa31c",
                 "eval-pool2-a3.json": "ec8ff640a630e84318655bcdacf00d28fb1d6081a100a206d48dbd012c4bfdce",
                 "eval-pool2-a4.json": "6d69029508b65370e3a3c7f9c9e65f2e71b25fcb154cd4f1161568d5838240fa"}
HASHES = os.path.join(M.WORK, "confirm", "hashes-at-signing.json")
HASHES_SHA256 = "2a2848ef2502f27be2e97b3ceee8621e3a1439359b9ca1593d3ef0f03df0d2cb"
SCREEN_LOCK = os.path.join(M.WORK, "screen", ".lock")
_screen_lock = None


def sha256(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def check_hashes() -> None:
    for c in CONFIGS:
        if sha256(c) != CONFIG_SHA256[os.path.basename(c)]:
            raise SystemExit(f"{c} is not the configuration pinned at signing")
    raw = open(HASHES, "rb").read()
    if hashlib.sha256(raw).hexdigest() != HASHES_SHA256:
        raise SystemExit(f"{HASHES} is not the file pinned at signing")
    p = subprocess.run([os.path.join(M.HARNESS, "bin", "schedule"), "hashes", "--config", CONFIGS[0]],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise SystemExit(f"bin/schedule hashes failed: {p.stderr.strip()[-300:]}")
    now, pinned = json.loads(p.stdout), json.loads(raw)
    diff = sorted(k for k in set(now) | set(pinned) if now.get(k) != pinned.get(k))
    if diff:
        raise SystemExit(f"the harness or its inputs differ from signing: {diff}")


def canary_cleared(cfg_path: str) -> bool:
    a = M.account(cfg_path)
    ok, rep = os.path.join(M.MDIR, f"canary-ok-{a}"), os.path.join(M.MDIR, f"canary-{a}.json")
    if not (os.path.exists(ok) and os.path.exists(rep)):
        return False
    want = open(ok).read().split()[0] if open(ok).read().split() else ""
    return want == sha256(rep) and M.read_json(rep).get("pass") is True


M.ACCOUNT_READY = canary_cleared
M.BEFORE_EACH_RUN = check_hashes


def canary_cmd(acct: int, task: str) -> int:
    check_hashes()
    cfg = next((c for c in CONFIGS if M.account(c) == acct), None)
    if cfg is None:
        raise SystemExit(f"no configuration for account {acct}")
    tf = M.token_file(cfg)
    if not os.path.exists(tf):
        raise SystemExit(f"account {acct} has no token file")
    os.makedirs(M.MDIR, exist_ok=True)
    with open(os.path.join(M.MDIR, f"canary-{acct}.err"), "w") as err:
        p = subprocess.run([os.path.join(M.HARNESS, "bin", "canary"), "--config", cfg, "--task", task],
                           env=M.env(tf), stdout=subprocess.PIPE, stderr=err, text=True, stdin=subprocess.DEVNULL)
    out = p.stdout
    k = out.rfind("\n{\n")
    try:
        summary = json.loads(out[k + 1:] if k >= 0 else out)
    except ValueError:
        raise SystemExit(f"canary printed no summary (exit {p.returncode}); see canary-{acct}.err")
    dest = os.path.join(M.MDIR, f"canary-{acct}.json")
    shutil.copyfile(summary["report"], dest)
    rep = M.read_json(dest)
    if p.returncode == 0 and summary.get("pass") is True and rep.get("pass") is True:
        open(os.path.join(M.MDIR, f"canary-ok-{acct}"), "w").write(
            f"{sha256(dest)} task={task} utc={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n")
        M.log("canary_passed", account=acct, task=task)
        print(json.dumps({"account": acct, "pass": True, "failed": summary.get("failed")}))
        return 0
    M.log("canary_failed", account=acct, task=task)
    print(json.dumps({"account": acct, "pass": False, "failed": summary.get("failed")}))
    return 1


def hold_screen_lock() -> None:
    global _screen_lock
    if not os.path.isdir(os.path.dirname(SCREEN_LOCK)):
        return
    fh = open(SCREEN_LOCK, "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        raise SystemExit("the screening runner holds its lock: screening must not run beside the confirmation")
    _screen_lock = fh                                  # held until this process ends


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a == "--config" or a.startswith("--config=") for a in argv):
        raise SystemExit("confirm_run uses its pinned configurations; --config is refused")
    cmd = next((a for a in argv if a in ("canary", "order", "run", "status")), None)
    os.makedirs(M.MDIR, exist_ok=True)
    if cmd == "canary":
        rest = argv[argv.index("canary") + 1:]
        if "--account" not in rest or "--task" not in rest:
            raise SystemExit("usage: confirm_run.py canary --account N --task T")
        return canary_cmd(int(rest[rest.index("--account") + 1]), rest[rest.index("--task") + 1])
    for cfg in CONFIGS:
        argv += ["--config", cfg]
    if cmd in ("order", "run"):
        check_hashes()
    if cmd == "run":
        hold_screen_lock()
    return M.main(argv)


if __name__ == "__main__":
    sys.exit(main())
