"""Sealed arm key, run order from the pre-registration hash, and the hashes PREREG.md needs.

    bin/schedule seal   --config PRIVATE.json --tasks T01,T02,... [--repeats 1] [--spares 4]
    bin/schedule order  --config PRIVATE.json --seed <sha256 of the signed PREREG.md> [--repeat 1]
    bin/schedule rerun  --config PRIVATE.json --run-id x7k2q9
    bin/schedule hashes --config PRIVATE.json

seal: before signing. Two random run ids per task and repeat (two SLOTS); which
slot is ON comes from the OS random source, not from the seed. Each slot also
gets --spares sealed rerun ids of the same arm (attempts 2, 3, ...), so a rerun
(a stop at HEAVY-PAUSE, an infrastructure failure, or an OFF marker hit) is a new
run with its own folder, never a reuse of an id. Writes the key to paths.arm_key (refuses to overwrite)
and prints its sha256 for PREREG.md.

rerun: the next sealed id for the slot of a run that must be rerun; prints the id
only (never an arm). It refuses unless the run is its slot's current attempt and
was stopped at HEAVY-PAUSE (rerun twice at most), an infrastructure failure (the
slot's first; a second drops the task, no third attempt) or an OFF leak hit (rerun
once): a graded run stands, whatever its result.
The driver and the collector apply the same rules (ctsab/analysis.py:replay).

order: after signing. The task order, and which of a task's two runs goes
first, come from the seed alone, repeat-major (every task's repeat 1 before
any repeat 2). It prints run ids only, never arms, so the operator stays blind.

hashes: sha256 of the private manifest (the task list), the sealed key, the
statements, the treatment, and the public files the protocol fixes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import secrets
import sys

from . import analysis
from .common import harness_root, load_config, load_manifest, need, new_run_id, read_json, sha256_file, sha256_tree


def seal(cfg: dict, tasks: list[str], repeats: int, spares: int = 4) -> dict:
    path = need(cfg, "paths.arm_key")
    if os.path.exists(path):
        raise SystemExit(f"refusing to overwrite the sealed key at {path}")
    known = {t["id"] for t in load_manifest(cfg)["tasks"]}
    unknown = [t for t in tasks if t not in known]
    if unknown:
        raise SystemExit(f"not in the manifest: {unknown}")
    runs, used = {}, set()

    def fresh() -> str:
        while True:
            rid = new_run_id()
            if rid not in used:
                used.add(rid)
                return rid

    for t in tasks:
        for rep in range(1, repeats + 1):
            ids = [fresh(), fresh()]
            on_first = secrets.randbits(1) == 1
            for rid, arm in zip(ids, ("ON", "OFF") if on_first else ("OFF", "ON")):
                runs[rid] = {"task": t, "repeat": rep, "arm": arm, "slot": rid, "attempt": 1}
                for k in range(spares):
                    runs[fresh()] = {"task": t, "repeat": rep, "arm": arm, "slot": rid, "attempt": k + 2}
    key = {"version": 1, "runs": dict(sorted(runs.items()))}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "x") as fh:
        json.dump(key, fh, indent=1, sort_keys=True)
        fh.write("\n")
    os.chmod(path, 0o400)
    return {"arm_key": path, "sha256": sha256_file(path), "runs": len(runs)}


def order(cfg: dict, seed_hex: str, repeat: int | None = None) -> list[dict]:
    key = read_json(need(cfg, "paths.arm_key"))
    rng = random.Random(int(hashlib.sha256(bytes.fromhex(seed_hex)).hexdigest(), 16))
    by_rep: dict[int, dict[str, list[str]]] = {}
    for rid, row in sorted(key["runs"].items()):
        if row.get("attempt", 1) != 1:
            continue                                   # spares run only through `rerun`
        by_rep.setdefault(row["repeat"], {}).setdefault(row["task"], []).append(rid)
    plan, n = [], 0
    for rep in sorted(by_rep):
        if repeat and rep != repeat:
            continue
        tasks = sorted(by_rep[rep])
        rng.shuffle(tasks)
        for t in tasks:
            ids = sorted(by_rep[rep][t])
            rng.shuffle(ids)
            for rid in ids:
                n += 1
                plan.append({"n": n, "repeat": rep, "task": t, "run_id": rid})
    return plan


def rerun(cfg: dict, run_id: str) -> dict:
    """The next unused sealed id in run_id's slot, only when the rerun rules allow one (PREREG 6:
    run_id is the slot's current attempt and was an infrastructure failure, not the slot's second, or an
    OFF leak hit, not already rerun). Prints no arm."""
    key = read_json(need(cfg, "paths.arm_key"))["runs"]
    row = key.get(run_id)
    if not row:
        raise SystemExit(f"run {run_id} is not in the sealed key")
    arch = need(cfg, "paths.archive_dir")
    if not os.path.isdir(os.path.join(arch, run_id)):
        raise SystemExit(f"run {run_id} has no archive: nothing to rerun")
    slot = row.get("slot", run_id)
    rp = analysis.replay(analysis.slot_attempts(arch, slot))
    cur = rp["final"]
    if cur is None or cur["rid"] != run_id:
        raise SystemExit(f"run {run_id} is not its slot's current attempt"
                         + (f" ({cur['rid']} is)" if cur else "") + ": only that one can be rerun")
    if not rp["may_rerun"]:
        raise SystemExit(f"run {run_id}: no rerun: {rp['why']}")
    later = sorted((r["attempt"], rid) for rid, r in key.items()
                   if r.get("slot") == slot and r["attempt"] > row.get("attempt", 1))
    for attempt, rid in later:
        if not os.path.exists(os.path.join(arch, rid)):
            return {"rerun_id": rid, "task": row["task"], "attempt": attempt, "supersedes": run_id}
    raise SystemExit(f"slot of {run_id} has no sealed spare left: the protocol drops the task")


def hashes(cfg: dict) -> dict:
    root = harness_root()
    p = cfg["paths"]
    out = {
        "task_list_manifest": sha256_file(p["manifest"]),
        "statements_tree": sha256_tree(os.path.join(os.path.dirname(p["manifest"]), "statements"))
        if os.path.isdir(os.path.join(os.path.dirname(p["manifest"]), "statements")) else None,
        "sealed_arm_key": sha256_file(p["arm_key"]) if os.path.exists(p["arm_key"]) else None,
        "treatment_SHA256SUMS": sha256_file(os.path.join(p["treatment_dir"], "SHA256SUMS")),
        "on_variant_SHA256SUMS": sha256_file(os.path.join(p["on_variant"], "SHA256SUMS")) if p.get("on_variant") else None,
        "oracle_validation": sha256_file(p["oracle_validation"])
        if p.get("oracle_validation") and os.path.exists(p["oracle_validation"]) else None,
    }
    if p.get("on_variant"):                  # pre-registration 2: the code that installs and renders ON's variant
        out["ctsab/driver.py"] = sha256_file(os.path.join(root, "ctsab", "driver.py"))
    for rel in ("ctsab/analysis.py", "ctsab/stats.py", "briefs/brief.tmpl.md", "briefs/on-sentence.txt",
                "graders/readiness.md", "graders/two-places.md", "hooks/guard.py", "sandbox/arm.sb.tmpl",
                "config/markers.txt", "config/scrub-words.txt", "ctsab/freeze.py", "ctsab/oracle.py",
                "ctsab/sandbox.py", "ctsab/repo_setup.py"):
        out[rel] = sha256_file(os.path.join(root, rel))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="schedule")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seal")
    s.add_argument("--config", required=True)
    s.add_argument("--tasks", required=True)
    s.add_argument("--repeats", type=int, default=1)
    s.add_argument("--spares", type=int, default=4, help="sealed rerun ids per slot")
    r = sub.add_parser("rerun")
    r.add_argument("--config", required=True)
    r.add_argument("--run-id", required=True)
    o = sub.add_parser("order")
    o.add_argument("--config", required=True)
    o.add_argument("--seed", required=True)
    o.add_argument("--repeat", type=int)
    h = sub.add_parser("hashes")
    h.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if a.cmd == "seal":
        print(json.dumps(seal(cfg, [t.strip() for t in a.tasks.split(",") if t.strip()], a.repeats, a.spares), indent=1))
    elif a.cmd == "rerun":
        print(json.dumps(rerun(cfg, a.run_id), indent=1))
    elif a.cmd == "order":
        print(json.dumps(order(cfg, a.seed, a.repeat), indent=1))
    else:
        print(json.dumps(hashes(cfg), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
