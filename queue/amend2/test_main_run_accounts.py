"""PRIVATE until the results. Tests main_run.py's account rotation and confirm_run.py's gates against a stub harness
(no model, no network).

    /usr/bin/python3 -I tools/test_main_run_accounts.py      # prints OK n/n or the failures; exit 0 only when all pass
"""
from __future__ import annotations

import fcntl
import hashlib
import importlib
import json
import os
import shutil
import signal
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# The stub run-arm. A plan entry "<run id>:<account>" lists exit codes per call (the last repeats): 0 = runs and is
# graded, "infra" = runs and is an infrastructure failure, 5 = refused at its ceiling (run-arm's budget line with a
# reading), "5u" = refused with an unreadable quota (budget line with an error), anything else = that exit code.
RUN_ARM = r'''#!/usr/bin/python3 -I
import json, os, sys
a = sys.argv[1:]; cfg = a[a.index("--config") + 1]; rid = a[a.index("--run-id") + 1]
c = json.load(open(cfg)); slot = c["budget"]["slot"]; arch = c["paths"]["archive_dir"]
plan = json.load(open(os.environ["STUB_PLAN"])); calls = os.environ["STUB_CALLS"]
with open(calls, "a") as fh:
    fh.write(json.dumps({"rid": rid, "slot": slot, "token": os.environ.get("CTS_AB_OAUTH_TOKEN"),
                         "supersedes": a[a.index("--supersedes") + 1] if "--supersedes" in a else None}) + "\n")
seq = plan.get(f"{rid}:{slot}", [0])
n = sum(1 for l in open(calls) if json.loads(l)["rid"] == rid and json.loads(l)["slot"] == slot)
code = seq[min(n, len(seq)) - 1]
if code == 5:
    print("not starting: budget " + json.dumps({"checked": True, "slot": slot, "max": 50, "seven_day_pct": 49.5}), file=sys.stderr)
    sys.exit(5)
if code == "5u":
    print("not starting: budget " + json.dumps({"checked": True, "slot": slot, "max": 50, "seven_day_pct": None,
                                                 "error": "quota output unreadable"}), file=sys.stderr)
    sys.exit(5)
if code == "5x":
    sys.exit(5)
if code in (0, "infra", "leak", "leakinfra") or str(code).startswith("infra:"):
    os.makedirs(os.path.join(arch, rid))
    meta = {"task": "T01"}
    infra = code in ("infra", "leakinfra") or str(code).startswith("infra:")
    if infra:
        meta.update(infra_failure=True, infra_reason=("no session start" if code == "infra" else
                                                      "stopped at the pause" if code == "leakinfra" else code[6:]))
    json.dump(meta, open(os.path.join(arch, rid, "run.json"), "w"))
    if code in ("leak", "leakinfra"):
        json.dump({"leak_hit": True}, open(os.path.join(arch, rid, "markers.json"), "w"))
    json.dump({"status": "infra_failure" if infra else "graded"}, open(os.path.join(arch, rid, "grade.json"), "w"))
    if os.environ.get("STUB_DRIFT_AFTER") == rid:
        h = os.environ["STUB_HASHES"]; t = open(h).read(); open(h, "w").write(t.replace("def", "drifted"))
    sys.exit(0)
sys.exit(code)
'''
SCHEDULE = r'''#!/usr/bin/python3 -I
import json, os, sys
a = sys.argv[1:]
if a[0] == "hashes":
    print(open(os.environ["STUB_HASHES"]).read()); sys.exit(0)
if a[0] == "rerun":
    rid = a[a.index("--run-id") + 1]
    if rid in os.environ.get("STUB_RERUN_REFUSE", "").split(","):
        print(f"run {rid}: no rerun: spent", file=sys.stderr); sys.exit(1)
    print(json.dumps({"rerun_id": rid + "b", "attempt": 2})); sys.exit(0)
sys.exit(2)
'''
CANARY = r'''#!/usr/bin/python3 -I
import json, os, sys
a = sys.argv[1:]; cfg = a[a.index("--config") + 1]
c = json.load(open(cfg)); arch = c["paths"]["archive_dir"]
ok = os.environ.get("CTS_AB_OAUTH_TOKEN") in os.environ.get("STUB_CANARY_PASS", "").split(",")
out = os.path.join(arch, "canary-T01.json")
json.dump({"pass": ok, "token_seen": os.environ.get("CTS_AB_OAUTH_TOKEN")}, open(out, "w"))
print("driver chatter")
print(json.dumps({"pass": ok, "report": out, "failed": {"OFF": [], "ON": [] if ok else ["x"]}}, indent=1))
sys.exit(0 if ok else 1)
'''
ALLOWED_KEYS = {"t", "event", "n", "task", "run_id", "supersedes", "account", "exit", "why", "seven_day_pct", "error",
                "retry_in_s", "reasons", "round", "usable", "skipped", "minutes", "killed_at_wall", "stopped_at_pause",
                "infra", "leak", "mem_kills", "grade", "folders", "status", "rerun_id", "attempt"}


def setup(tokens=("a5", "a3"), differ=False, cap3=50, token_eq=False):
    w = tempfile.mkdtemp(prefix="mr-acct-")
    for d in ("config", "archive", "main/out", "h/bin", "runs", "confirm/main", "screen"):
        os.makedirs(os.path.join(w, d))
    for t in tokens:
        open(os.path.join(w, "config", f"{t}.token"), "w").write(f"TOKEN-{t}\n")
    cfgs = []
    for slot in (5, 3):
        tf = os.path.join(w, "config", f"a{slot}.token")
        c = {"_note": f"slot {slot}", "paths": {"archive_dir": os.path.join(w, "archive"), "runs_root": os.path.join(w, "runs"),
                                                 "arm_key": "k", "manifest": "m"},
             "budget": {"slot": slot, "max_seven_day_pct": cap3 if slot == 3 else 50, "margin_pct": 1.0,
                        "cmd": ["q", "--json", ("--token-file=" + tf) if (token_eq and slot == 3) else "--token-file"]
                        + ([] if (token_eq and slot == 3) else [tf]) + ["--slot", str(slot)]}}
        if differ and slot == 3:
            c["paths"]["manifest"] = "other"
        p = os.path.join(w, "config", f"c{slot}.json")
        json.dump(c, open(p, "w"))
        cfgs.append(p)
    for name, body in (("run-arm", RUN_ARM), ("schedule", SCHEDULE), ("canary", CANARY)):
        open(os.path.join(w, "h/bin", name), "w").write(body)
        os.chmod(os.path.join(w, "h/bin", name), 0o755)
    order = {"runs": [{"n": 1, "task": "T01", "run_id": "r1", "supersedes": None},
                      {"n": 2, "task": "T01", "run_id": "r2", "supersedes": None}]}
    json.dump(order, open(os.path.join(w, "main/order.json"), "w"))
    json.dump(order, open(os.path.join(w, "confirm/main/order.json"), "w"))
    return w, cfgs


def load(w, confirm=False):
    os.environ["CTS_AB_WORK"], os.environ["CTS_AB_HARNESS"] = w, os.path.join(w, "h")
    sys.path.insert(0, HERE)
    import main_run as M
    M = importlib.reload(M)
    M.WAIT = {3: 0, 4: 0, 5: 0}
    if not confirm:
        return M
    import confirm_run as C
    C = importlib.reload(C)
    return M, C


def calls(w):
    p = os.path.join(w, "calls.jsonl")
    return [json.loads(l) for l in open(p)] if os.path.exists(p) else []


def run(w, fn, plan, refuse=""):
    os.environ["STUB_RERUN_REFUSE"] = refuse
    json.dump(plan, open(os.path.join(w, "plan.json"), "w"))
    os.environ["STUB_PLAN"], os.environ["STUB_CALLS"] = os.path.join(w, "plan.json"), os.path.join(w, "calls.jsonl")
    try:
        return fn()
    except SystemExit as e:
        return f"exit:{e}"


def log_events(w, sub="main"):
    p = os.path.join(w, sub, "log.jsonl")
    return [json.loads(l) for l in open(p)] if os.path.exists(p) else []


FAIL = []


def check(name, cond, detail=""):
    if not cond:
        FAIL.append(f"{name}: {str(detail)[:600]}")


def blind(name, ev):
    for e in ev:
        extra = set(e) - ALLOWED_KEYS
        check(f"{name}: log keys allowed", not extra, (e, extra))
        check(f"{name}: no arm value", "ON" not in map(str, e.values()) and "OFF" not in map(str, e.values()), e)


def seq(c):
    return [(x["rid"], x["slot"]) for x in c]


def t_first_account_runs_everything():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {})
    c = calls(w)
    check("first: rc", rc == 0, rc)
    check("first: only account 5", seq(c) == [("r1", 5), ("r2", 5)], c)
    check("first: account 5's token", all(x["token"] == "TOKEN-a5" for x in c), c)
    blind("first", log_events(w))
    shutil.rmtree(w)


def t_ceiling_moves_to_next_account_with_its_token():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [5], "r2:5": [5]})
    c = calls(w); ev = log_events(w)
    check("ceiling: rc", rc == 0, rc)
    check("ceiling: 5 then 3 per run", seq(c) == [("r1", 5), ("r1", 3), ("r2", 5), ("r2", 3)], c)
    check("ceiling: account 3 ran with its own token", [x["token"] for x in c if x["slot"] == 3] == ["TOKEN-a3"] * 2, c)
    check("ceiling: refusal logged as ceiling with its reading",
          any(e["event"] == "refused_at_start" and e.get("account") == 5 and e.get("seven_day_pct") == 49.5 for e in ev), ev)
    blind("ceiling", ev)
    shutil.rmtree(w)


def t_unreadable_quota_is_logged_as_such_and_next_account_runs():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": ["5u"]})
    c = calls(w); ev = log_events(w)
    check("unreadable: rc", rc == 0, rc)
    check("unreadable: r1 on 3", seq(c)[:2] == [("r1", 5), ("r1", 3)], c)
    check("unreadable: logged as unreadable, not ceiling",
          any(e["event"] == "quota_unreadable" and e.get("account") == 5 for e in ev)
          and not any(e["event"] == "refused_at_start" and e.get("account") == 5 for e in ev), ev)
    shutil.rmtree(w)


def t_no_account_unreadable_stops_after_three_rounds():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": ["5u"], "r1:3": [5]})
    ev = log_events(w)
    check("stuck: stop rule 4", rc == 4, rc)
    check("stuck: never claims all at ceiling", not any(e["event"] == "all_accounts_at_ceiling" for e in ev), ev)
    check("stuck: three rounds", [e.get("round") for e in ev if e["event"] == "no_account_could_run"] == [1, 2, 3], ev)
    shutil.rmtree(w)


def t_missing_token_skips_that_account():
    w, cfgs = setup(tokens=("a5",)); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [5, 0]})
    c = calls(w); ev = log_events(w)
    check("missing: rc", rc == 0, rc)
    check("missing: waited then retried 5", seq(c) == [("r1", 5), ("r1", 5), ("r2", 5)], c)
    check("missing: skip logged", any(e["event"] == "accounts" and e.get("skipped", {}).get("3") == "no token file" for e in ev), ev)
    check("missing: all-at-ceiling logged", any(e["event"] == "all_accounts_at_ceiling" for e in ev), ev)
    shutil.rmtree(w)


def t_pause_waits_without_switching():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [3, 0]})
    check("pause: retried on 5, not 3", rc == 0 and seq(calls(w)) == [("r1", 5), ("r1", 5), ("r2", 5)], (rc, calls(w)))
    shutil.rmtree(w)


def t_both_at_ceiling_waits_then_resumes():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [5, 0], "r1:3": [5]})
    check("both: 5,3 refused then 5 runs", rc == 0 and seq(calls(w))[:3] == [("r1", 5), ("r1", 3), ("r1", 5)], (rc, calls(w)))
    shutil.rmtree(w)


def t_account_ready_hook_gates_an_account():
    w, cfgs = setup(); M = load(w)
    M.ACCOUNT_READY = lambda c: M.account(c) == 5
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [5, 0]})
    ev = log_events(w)
    check("ready: account 3 never tried", rc == 0 and all(x["slot"] == 5 for x in calls(w)), (rc, calls(w)))
    check("ready: skip reason logged", any(e["event"] == "accounts" and "canary" in e.get("skipped", {}).get("3", "") for e in ev), ev)
    shutil.rmtree(w)


def t_infra_failure_on_account_3_gets_its_rerun_next():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [5], "r1:3": ["infra:wall"], "r1b:5": [5]})
    c = calls(w); ev = log_events(w)
    check("rerun: rc", rc == 0, rc)
    check("rerun: r1b next, with --supersedes r1", [(x["rid"], x["slot"], x["supersedes"]) for x in c][2:4]
          == [("r1b", 5, "r1"), ("r1b", 3, "r1")], c)
    check("rerun: owed logged", any(e["event"] == "rerun_owed" and e.get("rerun_id") == "r1b" for e in ev), ev)
    blind("rerun", ev)
    shutil.rmtree(w)


def t_configs_differing_beyond_budget_refused():
    w, cfgs = setup(differ=True); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {})
    check("differ: refused before any run", isinstance(rc, str) and "differ" in rc and calls(w) == [], (rc, calls(w)))
    shutil.rmtree(w)


def t_different_ceilings_refused():
    w, cfgs = setup(cap3=60); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {})
    check("caps: refused", isinstance(rc, str) and "ceiling" in rc and calls(w) == [], (rc, calls(w)))
    shutil.rmtree(w)


def t_token_file_equals_form_refused():
    w, cfgs = setup(token_eq=True); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {})
    check("token=: refused", isinstance(rc, str) and "two items" in rc and calls(w) == [], (rc, calls(w)))
    shutil.rmtree(w)


def t_other_error_stops():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [7]})
    check("error: stop rule 4", rc == 4 and seq(calls(w)) == [("r1", 5)], (rc, calls(w)))
    shutil.rmtree(w)


def t_single_config_string_still_works():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs[0]), {})
    check("single: rc", rc == 0 and seq(calls(w)) == [("r1", 5), ("r2", 5)], (rc, calls(w)))
    shutil.rmtree(w)


def confirm_setup(w, C, hashes_ok=True, canary=(5,)):
    pinned = json.dumps({"sealed_arm_key": "abc", "ctsab/driver.py": "def"}, indent=1)
    open(os.path.join(w, "pinned.json"), "w").write(pinned)
    open(os.path.join(w, "now.json"), "w").write(pinned if hashes_ok else pinned.replace("def", "xyz"))
    os.environ["STUB_HASHES"] = os.path.join(w, "now.json")
    C.HASHES, C.HASHES_SHA256 = os.path.join(w, "pinned.json"), hashlib.sha256(pinned.encode()).hexdigest()
    C.CONFIGS = [os.path.join(w, "config", "c5.json"), os.path.join(w, "config", "c3.json")]
    C.CONFIG_SHA256 = {os.path.basename(c): C.sha256(c) for c in C.CONFIGS}
    for a in canary:
        rep = os.path.join(w, "confirm/main", f"canary-{a}.json")
        json.dump({"pass": True}, open(rep, "w"))
        open(os.path.join(w, "confirm/main", f"canary-ok-{a}"), "w").write(C.sha256(rep) + " task=T01\n")


def t_confirm_run_uses_its_folder_and_canary_gate():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C)
    rc = run(w, lambda: C.main(["run"]), {"r1:5": [5, 0]})
    ev = log_events(w, "confirm/main")
    check("confirm: rc", rc == 0, rc)
    check("confirm: account 3 not cleared, never tried", all(x["slot"] == 5 for x in calls(w)), calls(w))
    check("confirm: logs in confirm/main, none in main", ev and not log_events(w), (len(ev), len(log_events(w))))
    blind("confirm", ev)
    shutil.rmtree(w)


def t_confirm_run_refuses_changed_hashes():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C, hashes_ok=False)
    rc = run(w, lambda: C.main(["run"]), {})
    check("hashes: refused, nothing ran", isinstance(rc, str) and "differ from signing" in rc and calls(w) == [], (rc, calls(w)))
    shutil.rmtree(w)


def t_confirm_run_refuses_a_changed_pinned_file():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C)
    open(C.HASHES, "a").write(" ")
    rc = run(w, lambda: C.main(["order", "--seed", "00"]), {})
    check("pinned: refused", isinstance(rc, str) and "not the file pinned" in rc, rc)
    shutil.rmtree(w)


def t_confirm_run_refuses_while_screening_holds_its_lock():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C)
    C.SCREEN_LOCK = os.path.join(w, "screen", ".lock")
    fh = open(C.SCREEN_LOCK, "w"); fcntl.flock(fh, fcntl.LOCK_EX)
    try:
        rc = run(w, lambda: C.main(["run"]), {})
    finally:
        fh.close()
    check("screen lock: refused, nothing ran", isinstance(rc, str) and "screening runner" in rc and calls(w) == [], (rc, calls(w)))
    shutil.rmtree(w)


def t_stale_budget_line_is_not_reused():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [5, "5x"], "r1:3": [5]})
    ev = log_events(w)
    check("stale: stops for the operator", rc == 4, rc)
    check("stale: second refusal of 5 read as unreadable, not the old ceiling line",
          any(e["event"] == "quota_unreadable" and e.get("account") == 5 for e in ev), ev)
    shutil.rmtree(w)


def t_leak_hit_is_kept_and_never_rerun():
    """PREREG-2 amendment 1: an OFF marker hit is logged and stands; no rerun is asked even when one would be given."""
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": ["leak"]})
    ev = log_events(w)
    check("leak: rc", rc == 0, rc)
    check("leak: flag kept logged for r1 only", [e.get("run_id") for e in ev if e["event"] == "leak_flag_kept"] == ["r1"], ev)
    check("leak: the done line carries the flag", any(e["event"] == "done" and e.get("run_id") == "r1" and e.get("leak") is True
                                                       for e in ev), ev)
    check("leak: no rerun, no drop", not any(e["event"] in ("rerun_owed", "task_dropped") for e in ev), ev)
    check("leak: order unchanged, r2 ran next", seq(calls(w)) == [("r1", 5), ("r2", 5)]
          and [x["run_id"] for x in M.read_json(M.ORDER)["runs"]] == ["r1", "r2"], calls(w))
    blind("leak", ev)
    shutil.rmtree(w)


def t_leak_hit_on_an_infra_failure_is_rerun_as_one():
    """A flagged run that is also an infrastructure failure: the flag is logged and the infrastructure rerun still runs."""
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": ["leakinfra"]})
    ev = log_events(w)
    check("leakinfra: rc", rc == 0, rc)
    check("leakinfra: flag kept logged once", [e.get("run_id") for e in ev if e["event"] == "leak_flag_kept"] == ["r1"], ev)
    check("leakinfra: rerun owed", any(e["event"] == "rerun_owed" and e.get("rerun_id") == "r1b" for e in ev), ev)
    check("leakinfra: r1b next with --supersedes r1, then r2", [(x["rid"], x["slot"], x["supersedes"]) for x in calls(w)]
          == [("r1", 5, None), ("r1b", 5, "r1"), ("r2", 5, None)], calls(w))
    blind("leakinfra", ev)
    shutil.rmtree(w)


def t_leak_hit_on_an_infra_failure_whose_rerun_is_refused_drops_the_task():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": ["leakinfra"]}, refuse="r1")
    ev = log_events(w)
    check("leakinfra-drop: rc", rc == 0, rc)
    check("leakinfra-drop: flag kept logged once", [e.get("run_id") for e in ev if e["event"] == "leak_flag_kept"] == ["r1"], ev)
    check("leakinfra-drop: dropped, r2 never ran", any(e["event"] == "task_dropped" for e in ev)
          and seq(calls(w)) == [("r1", 5)], (ev, calls(w)))
    shutil.rmtree(w)


def t_infra_whose_rerun_is_refused_drops_the_task():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": ["infra:wall"]}, refuse="r1")
    ev = log_events(w)
    check("drop: rc", rc == 0, rc)
    check("drop: task dropped and r2 never ran", any(e["event"] == "task_dropped" for e in ev)
          and ("r2", 5) not in seq(calls(w)), (ev, calls(w)))
    shutil.rmtree(w)


def t_account_error_holds_that_account():
    w, cfgs = setup(); M = load(w)
    rc = run(w, lambda: M.run_cmd(cfgs), {"r1:5": [5], "r1:3": ["infra:API or account error"], "r1b:5": [5, 0], "r2:5": [0]})
    c = calls(w); ev = log_events(w)
    check("held: rc", rc == 0, rc)
    check("held: account 3 never tried again", [x for x in c if x["slot"] == 3] == [c[1]], c)
    check("held: logged", any(e["event"] == "account_held" and e.get("account") == 3 for e in ev), ev)
    shutil.rmtree(w)


def t_confirm_run_with_no_cleared_account_stops():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C, canary=())
    rc = run(w, lambda: C.main(["run"]), {})
    check("nocanary: stop 4, nothing ran", rc == 4 and calls(w) == [], (rc, calls(w)))
    shutil.rmtree(w)


def t_confirm_canary_command_clears_only_a_passing_account():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C, canary=())
    os.environ["STUB_CANARY_PASS"] = "TOKEN-a3"
    rc5 = run(w, lambda: C.main(["canary", "--account", "5", "--task", "T01"]), {})
    rc3 = run(w, lambda: C.main(["canary", "--account", "3", "--task", "T01"]), {})
    check("canary: 5 fails, 3 passes", (rc5, rc3) == (1, 0), (rc5, rc3))
    check("canary: gate", (C.canary_cleared(C.CONFIGS[0]), C.canary_cleared(C.CONFIGS[1])) == (False, True), "")
    rep3 = M.read_json(os.path.join(w, "confirm/main", "canary-3.json"))
    check("canary: account 3's report ran on its own token", rep3.get("token_seen") == "TOKEN-a3", rep3)
    open(os.path.join(w, "confirm/main", "canary-3.json"), "a").write(" ")
    check("canary: a changed report no longer clears", C.canary_cleared(C.CONFIGS[1]) is False, "")
    shutil.rmtree(w)


def t_confirm_run_stops_when_hashes_drift_mid_run():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C)
    os.environ["STUB_DRIFT_AFTER"] = "r1"
    try:
        rc = run(w, lambda: C.main(["run"]), {})
    finally:
        os.environ["STUB_DRIFT_AFTER"] = ""
    check("drift: stopped before r2", isinstance(rc, str) and "differ from signing" in rc and seq(calls(w)) == [("r1", 5)], (rc, calls(w)))
    shutil.rmtree(w)


def t_confirm_run_refuses_explicit_config_and_changed_config():
    w, _ = setup(); M, C = load(w, confirm=True)
    confirm_setup(w, C)
    rc = run(w, lambda: C.main(["run", "--config", C.CONFIGS[0]]), {})
    check("config: explicit refused", isinstance(rc, str) and "refused" in rc, rc)
    open(C.CONFIGS[1], "a").write(" ")
    rc = run(w, lambda: C.main(["run"]), {})
    check("config: changed config refused", isinstance(rc, str) and "pinned at signing" in rc and calls(w) == [], (rc, calls(w)))
    shutil.rmtree(w)


def t_confirm_run_pins_accounts_5_3_4_in_that_order():
    w, _ = setup(); M, C = load(w, confirm=True)
    names = [os.path.basename(c) for c in C.CONFIGS]
    check("pins: 5, then 3, then 4 (amendment 2)", names == ["eval-pool2.json", "eval-pool2-a3.json", "eval-pool2-a4.json"], names)
    check("pins: every config pinned, nothing else", sorted(C.CONFIG_SHA256) == sorted(names), C.CONFIG_SHA256)
    check("pins: the two signed configs keep their signed sha256",
          (C.CONFIG_SHA256.get("eval-pool2.json"), C.CONFIG_SHA256.get("eval-pool2-a3.json")) ==
          ("3b914149ace852b0542a3fa36ab49915db1038a6317b59c0ba28b77e856fa31c",
           "ec8ff640a630e84318655bcdacf00d28fb1d6081a100a206d48dbd012c4bfdce"), C.CONFIG_SHA256)
    check("pins: account 4's config pinned to the one checked in amendment 2",
          C.CONFIG_SHA256.get("eval-pool2-a4.json") == "6d69029508b65370e3a3c7f9c9e65f2e71b25fcb154cd4f1161568d5838240fa",
          C.CONFIG_SHA256)
    shutil.rmtree(w)


def t_confirm_run_third_account_runs_only_while_5_and_3_are_refused():
    w, _ = setup(tokens=("a5", "a3", "a4")); M, C = load(w, confirm=True)
    c4 = json.load(open(os.path.join(w, "config", "c3.json")))
    c4["_note"], c4["budget"]["slot"] = "slot 4", 4
    c4["budget"]["cmd"] = ["q", "--json", "--token-file", os.path.join(w, "config", "a4.token"), "--slot", "4"]
    json.dump(c4, open(os.path.join(w, "config", "c4.json"), "w"))
    confirm_setup(w, C, canary=(5, 3, 4))
    C.CONFIGS = C.CONFIGS + [os.path.join(w, "config", "c4.json")]
    C.CONFIG_SHA256 = {os.path.basename(c): C.sha256(c) for c in C.CONFIGS}
    rc = run(w, lambda: C.main(["run"]), {"r1:5": [5], "r1:3": [5], "r2:5": [0]})
    c = calls(w)
    check("third: rc", rc == 0, rc)
    check("third: r1 goes 5, 3, then 4; r2 back on 5", seq(c) == [("r1", 5), ("r1", 3), ("r1", 4), ("r2", 5)], c)
    check("third: account 4 spends its own token", [x["token"] for x in c if x["slot"] == 4] == ["TOKEN-a4"], c)
    blind("third", log_events(w, "confirm/main"))
    shutil.rmtree(w)


def t_confirm_run_third_account_without_its_canary_is_never_tried():
    w, _ = setup(tokens=("a5", "a3", "a4")); M, C = load(w, confirm=True)
    c4 = json.load(open(os.path.join(w, "config", "c3.json")))
    c4["_note"], c4["budget"]["slot"] = "slot 4", 4
    c4["budget"]["cmd"] = ["q", "--json", "--token-file", os.path.join(w, "config", "a4.token"), "--slot", "4"]
    json.dump(c4, open(os.path.join(w, "config", "c4.json"), "w"))
    confirm_setup(w, C, canary=(5, 3))
    C.CONFIGS = C.CONFIGS + [os.path.join(w, "config", "c4.json")]
    C.CONFIG_SHA256 = {os.path.basename(c): C.sha256(c) for c in C.CONFIGS}
    rc = run(w, lambda: C.main(["run"]), {"r1:5": [5, 0], "r1:3": [5]})
    c = calls(w)
    check("nocanary4: rc", rc == 0, rc)
    check("nocanary4: account 4 never tried; r1 waits, then runs on 5", seq(c)[:3] == [("r1", 5), ("r1", 3), ("r1", 5)]
          and all(x["slot"] != 4 for x in c), c)
    shutil.rmtree(w)


def t_confirm_run_refuses_a_changed_third_config():
    w, _ = setup(tokens=("a5", "a3", "a4")); M, C = load(w, confirm=True)
    c4 = json.load(open(os.path.join(w, "config", "c3.json")))
    c4["_note"], c4["budget"]["slot"] = "slot 4", 4
    c4["budget"]["cmd"] = ["q", "--json", "--token-file", os.path.join(w, "config", "a4.token"), "--slot", "4"]
    json.dump(c4, open(os.path.join(w, "config", "c4.json"), "w"))
    confirm_setup(w, C, canary=(5, 3, 4))
    C.CONFIGS = C.CONFIGS + [os.path.join(w, "config", "c4.json")]
    C.CONFIG_SHA256 = {os.path.basename(c): C.sha256(c) for c in C.CONFIGS}
    open(C.CONFIGS[2], "a").write(" ")
    rc = run(w, lambda: C.main(["run"]), {})
    check("config4: changed third config refused, nothing ran",
          isinstance(rc, str) and "pinned at signing" in rc and calls(w) == [], (rc, calls(w)))
    rc = run(w, lambda: C.main(["canary", "--account", "4", "--task", "T01"]), {})
    check("config4: its canary refused too", isinstance(rc, str) and "pinned at signing" in rc, rc)
    shutil.rmtree(w)


def t_confirm_canary_clears_account_4_only_on_its_own_token():
    w, _ = setup(tokens=("a5", "a3", "a4")); M, C = load(w, confirm=True)
    c4 = json.load(open(os.path.join(w, "config", "c3.json")))
    c4["_note"], c4["budget"]["slot"] = "slot 4", 4
    c4["budget"]["cmd"] = ["q", "--json", "--token-file", os.path.join(w, "config", "a4.token"), "--slot", "4"]
    json.dump(c4, open(os.path.join(w, "config", "c4.json"), "w"))
    confirm_setup(w, C, canary=(5, 3))
    C.CONFIGS = C.CONFIGS + [os.path.join(w, "config", "c4.json")]
    C.CONFIG_SHA256 = {os.path.basename(c): C.sha256(c) for c in C.CONFIGS}
    stub = open(os.path.join(w, "h/bin", "canary")).read()     # this test's stub also records the config's account
    open(os.path.join(w, "h/bin", "canary"), "w").write(stub.replace(
        '"token_seen": os.environ.get("CTS_AB_OAUTH_TOKEN")}', '"token_seen": os.environ.get("CTS_AB_OAUTH_TOKEN"), '
        '"slot_seen": c["budget"]["slot"]}'))
    try:
        os.environ["STUB_CANARY_PASS"] = "TOKEN-a3"
        rc_other = run(w, lambda: C.main(["canary", "--account", "4", "--task", "T01"]), {})
        cleared_other = C.canary_cleared(C.CONFIGS[2])
        os.environ["STUB_CANARY_PASS"] = "TOKEN-a4"
        rc_own = run(w, lambda: C.main(["canary", "--account", "4", "--task", "T01"]), {})
    finally:
        os.environ["STUB_CANARY_PASS"] = ""
    check("canary4: a pass on another account's token does not clear account 4", (rc_other, cleared_other) == (1, False),
          (rc_other, cleared_other))
    check("canary4: account 4's own token passes and clears it", rc_own == 0 and C.canary_cleared(C.CONFIGS[2]), rc_own)
    p = os.path.join(w, "confirm/main", "canary-4.json")
    rep = M.read_json(p) if rc_own == 0 and os.path.exists(p) else {}
    check("canary4: the report ran on account 4's token", rep.get("token_seen") == "TOKEN-a4", rep)
    check("canary4: the report ran on account 4's configuration", rep.get("slot_seen") == 4, rep)
    shutil.rmtree(w)


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_")]
if __name__ == "__main__":
    def hung(*_):
        raise TimeoutError("hung for 20 s (a runner loop that never ends)")
    signal.signal(signal.SIGALRM, hung)
    for t in TESTS:
        try:
            signal.alarm(20)
            t()
            signal.alarm(0)
        except Exception as e:  # noqa: BLE001
            signal.alarm(0)
            FAIL.append(f"{t.__name__}: raised {type(e).__name__}: {e}")
    print("\n".join(FAIL) if FAIL else f"OK {len(TESTS)}/{len(TESTS)}")
    sys.exit(1 if FAIL else 0)
