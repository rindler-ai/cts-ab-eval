"""Validate each candidate's hidden oracle exactly as it will be frozen and graded, before freezing.

    bin/oracle-validate --config PRIVATE.json --verdicts VERDICTS.json --keys K1,K2,... --out VALIDATION.json [--n 3]

For each key it builds the oracle block bin/freeze-manifest would freeze (ctsab/freeze.py), then
for each phase makes a scratch run folder under the runs root, laid out like an arm's, with a
checkout made by the arms' own preparation (ctsab/repo_setup.py), never the source clone itself:
  base: repo_setup.make_checkout, the function every arm's checkout comes from (the base only, the
        declared deletions, line edits and neutralized hooks committed, dependencies cloned in);
  fix:  the fix commit given that same preparation and the same dependencies (repo_setup.prepared_commit).
On each it lays the oracle the way the grader does (ctsab/oracle.py) and runs every check n times
with the grader's own environment and sandbox profile (ctsab/oracle.py:oracle_env_and_profile).
ok = at the base every fail-to-pass row failed every time on its own result line (never missing)
and every pass-to-pass row passed every time; at the fix every row passed every time.

The record keeps, per task, the sha256 of the oracle block, the prepared base's commit, and the
sha256 of the files that decide how an oracle runs (common.HARNESS_FILES: sandbox/arm.sb.tmpl,
ctsab/sandbox.py, ctsab/oracle.py, ctsab/repo_setup.py). bin/freeze-manifest freezes a task only
if its oracle hash is recorded here with ok under the current harness files, and writes the
prepared base into the manifest, so every arm's checkout must come out as the one validated.
A task recorded under other harness files is checked again. It stops (exit 3) under HEAVY-PAUSE,
a loaded box, or a listener check that cannot run, and resumes from the record. The source
clone is only read (fetched from over file://); it never fetches from the network.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

from . import freeze, oracle, repo_setup, sandbox
from .common import (EXIT_OK, EXIT_PAUSED, box_gate, harness_hashes, load_config, need, read_json, scratch_dir,
                     utc_now, write_json)


def judge(phase: str, res: dict, n: int) -> tuple[bool, list[str]]:
    why = []
    for name, row in res["per_test"].items():
        rs = row["results"]
        if phase == "base" and row["role"] == "fail_to_pass":
            if any(r != "fail" for r in rs):
                why.append(f"{row['scope']} fail-to-pass row not red {n}/{n} at base: {rs}")
        elif any(r != "pass" for r in rs) or len(rs) != n:
            why.append(f"{row['scope']} {row['role']} row not green {n}/{n} at {phase}: {rs}")
    return not why, why


def phase_tree(cfg: dict, rec: dict, phase: str, repo: str) -> dict:
    if phase == "base":
        return repo_setup.make_checkout(cfg, {"base": rec["base"], "fix": rec["fix"]}, repo)
    return repo_setup.prepared_commit(cfg, rec["fix"], repo)


def validate_one(cfg: dict, src: str, key: str, entry: dict, n: int, log_root: str) -> dict:
    rec = freeze.task_record(src, entry, f"V{key}", key)
    runs_root = need(cfg, "paths.runs_root")
    row = {"oracle_sha256": rec["oracle_sha256"], "checked_utc": utc_now(), "n": n, "phases": {},
           "harness_sha256": harness_hashes()}
    for phase in ("base", "fix"):
        code, msg = box_gate(cfg, runs_root)
        if code != EXIT_OK:
            return dict(row, status="pending", reason=msg)
        scratch = scratch_dir(runs_root)          # a random name: a run can list the runs root
        home, repo = os.path.join(scratch, "home"), os.path.join(scratch, "repo")
        os.makedirs(home)
        try:
            try:
                env, prof = oracle.oracle_env_and_profile(cfg, scratch, home, os.path.join(scratch, "tmp"))
            except sandbox.ListenerCheckError as e:
                return dict(row, status="pending", reason=f"listener check failed: {e}")
            try:
                setup = phase_tree(cfg, rec, phase, repo)
            except (repo_setup.SetupError, subprocess.CalledProcessError) as e:
                row["phases"][phase] = {"ok": False, "why": [f"the arms' preparation failed at {phase}: {e}"]}
                continue
            prepared = setup["prep"]["prepared_base"]
            if phase == "base":
                row["prepared_base"] = prepared
            oracle.lay_oracle(cfg, rec, repo, prepared)
            res = oracle.run_checks(cfg, rec, repo, env, prof, os.path.join(log_root, key, phase), n_exec=n)
        finally:
            repo_setup.remove_tree(scratch, runs_root)
        if res.get("status") != "graded":
            return dict(row, status="pending", reason=res.get("reason"))
        ok, why = judge(phase, res, n)
        row["phases"][phase] = {"ok": ok, "why": why, "flags": res["flags"], "prepared": prepared,
                                "per_test": {k: v["results"] for k, v in res["per_test"].items()}}
    row["ok"] = all(p["ok"] for p in row["phases"].values())
    row["status"] = "done"
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="oracle-validate")
    ap.add_argument("--config", required=True)
    ap.add_argument("--verdicts", required=True)
    ap.add_argument("--keys", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=oracle.N_EXEC)
    ap.add_argument("--redo", action="store_true", help="re-check keys already recorded")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    from .driver import check_runs_root
    check_runs_root(cfg)          # the checks run where an arm's would: outside the real home
    src = need(cfg, "paths.source_repo")
    entries = read_json(a.verdicts)["entries"]
    record = read_json(a.out) if os.path.exists(a.out) else {"version": 2, "tasks": {}}
    log_root = os.path.join(os.path.dirname(os.path.abspath(a.out)), "validation-logs")
    rc = EXIT_OK
    for key in [k.strip() for k in a.keys.split(",") if k.strip()]:
        e = entries.get(key)
        if not e or e.get("status") != "verified":
            record["tasks"][key] = {"status": "skipped", "reason": "not a verified entry", "ok": False}
            continue
        try:
            digest = freeze.task_record(src, e, f"V{key}", key)["oracle_sha256"]
        except (ValueError, subprocess.CalledProcessError) as ex:
            record["tasks"][key] = {"status": "unfreezable", "reason": str(ex)[:400], "ok": False}
            write_json(a.out, record)
            print(f"{key}: unfreezable: {ex}", flush=True)
            continue
        old = record["tasks"].get(key) or {}
        if (not a.redo and old.get("status") == "done" and old.get("oracle_sha256") == digest
                and old.get("harness_sha256") == harness_hashes()):
            continue
        t0 = time.time()
        row = validate_one(cfg, src, key, e, a.n, log_root)
        row["seconds"] = round(time.time() - t0, 1)
        record["tasks"][key] = row
        write_json(a.out, record)
        print(f"{key}: {row['status']} ok={row.get('ok')} {row.get('reason') or ''} "
              f"{[w for p in row.get('phases', {}).values() for w in p['why']][:3]} ({row['seconds']}s)", flush=True)
        if row["status"] == "pending":
            rc = EXIT_PAUSED
            break
    write_json(a.out, record)
    return rc


if __name__ == "__main__":
    sys.exit(main())
