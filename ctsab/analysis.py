"""The pre-registered analysis. Run once on real labels, after every run is graded.

    bin/collect-results --config PRIVATE.json --out results.csv     # blind: no arms in it
    bin/analyze --results results.csv --arm-key arm-key.json [--json report.json]
    bin/analyze-dryrun                                              # fake data, shuffled labels

Primary: per task d = mean resolved (ON runs) - mean resolved (OFF runs); the
estimate is the mean of d over tasks, with a paired t 95% CI and an exact
sign-flip p. Classes (fixed in advance, Delta = +20 points):
  YES                the CI is wholly above 0
  HARM               the CI is wholly below 0
  NO LARGE BENEFIT   the CI holds 0 and its upper end is under +20
  INCONCLUSIVE       anything else
Secondaries, Holm-adjusted as one family of three: one job in two places
(blind graders), false completion, log tokens processed. Everything else is
descriptive. Sensitivity: 3-of-3 passes; missing-symbol failures out;
leak-hit or pause-hit pairs out; Newcombe paired CI.
Fleet rule (founder, 12-03): if the class is not YES and ON costs 1.3x or
more tokens per resolved task, the method leaves the default.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import sys
from collections import defaultdict

from . import stats

DELTA_POINTS = 20.0
LEVEL = 0.95
COST_RULE_RATIO = 1.3
SECONDARY_FAMILY = ["two_places", "false_completion", "log_tokens"]
KAPPA_MIN = 0.6
STRATA = ("two-paths", "parallel-copies")

FIELDS = ["run_id", "task", "stratum", "attempt", "resolved", "resolved_strict", "missing_symbol", "redeclared", "leak_hit",
          "pause_hit", "infra_dropped", "false_completion", "p2p_regression", "wall_hit", "tokens_processed",
          "cross_surface_rows", "cross_surface_passed",
          "readiness_1", "readiness_2", "two_places_1", "two_places_2", "guess_1", "guess_2"]


# ------------------------------------------------------------------ io

def _num(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except ValueError:
        return v
    return int(f) if f.is_integer() else f


def read_results(path: str) -> list[dict]:
    with open(path, newline="") as fh:
        return [{k: (_num(v) if k not in ("run_id", "task", "stratum", "guess_1", "guess_2") else v)
                 for k, v in row.items()} for row in csv.DictReader(fh)]


def attach_arms(rows: list[dict], key: dict) -> list[dict]:
    """Arms from the sealed key. Each slot gives at most one row (its final attempt, chosen by the
    collector under the rerun rules), and a row's attempt is the one the key sealed for its id."""
    runs = key.get("runs", {})
    out, seen = [], {}
    for r in rows:
        k = runs.get(r["run_id"])
        if not k:
            raise ValueError(f"run {r['run_id']} is not in the arm key")
        if k["task"] != r["task"]:
            raise ValueError(f"run {r['run_id']}: task mismatch with the arm key")
        slot = (k["task"], k.get("slot") or r["run_id"])
        if slot in seen:
            raise ValueError(f"runs {seen[slot]} and {r['run_id']} are two attempts of one slot; "
                             "bin/collect-results keeps only the final attempt the rerun rules accept")
        seen[slot] = r["run_id"]
        if "attempt" in k and r.get("attempt") not in (None, "") and int(r["attempt"]) != int(k["attempt"]):
            raise ValueError(f"run {r['run_id']}: attempt {r['attempt']} is not the sealed attempt {k['attempt']}")
        r = dict(r)
        r["arm"] = k["arm"].upper()
        r["leak_hit"] = int(bool(r.get("leak_hit")))
        out.append(r)
    return out


# ------------------------------------------------------------------ task-level differences

def by_task(rows: list[dict]) -> dict[str, dict[str, list[dict]]]:
    t: dict[str, dict[str, list[dict]]] = defaultdict(lambda: {"ON": [], "OFF": []})
    for r in rows:
        t[r["task"]][r["arm"]].append(r)
    return t


def complete_tasks(rows: list[dict]) -> tuple[dict, list[str]]:
    tasks = by_task(rows)
    dropped = [k for k, v in tasks.items() if not v["ON"] or not v["OFF"]
               or any(r.get("infra_dropped") for r in v["ON"] + v["OFF"])]
    return {k: v for k, v in tasks.items() if k not in dropped}, sorted(dropped)


def diffs(tasks: dict, value, exclude=None) -> list[float]:
    out = []
    for k in sorted(tasks):
        v = tasks[k]
        if exclude and exclude(v):
            continue
        on = [value(r) for r in v["ON"]]
        off = [value(r) for r in v["OFF"]]
        on, off = [x for x in on if x is not None], [x for x in off if x is not None]
        if on and off:
            out.append(stats.mean(on) - stats.mean(off))
    return out


def estimate(d: list[float], scale: float = 100.0) -> dict:
    ci = stats.paired_t_ci(d, LEVEL)
    sf = stats.sign_flip_p(d)
    res = {"n_tasks": len(d), "mean": None if ci["mean"] is None else ci["mean"] * scale,
           "lo": None if ci["lo"] is None else ci["lo"] * scale,
           "hi": None if ci["hi"] is None else ci["hi"] * scale,
           "p_sign_flip": sf["p"], "p_method": sf["method"]}
    return res


def classify(est: dict) -> str:
    lo, hi = est["lo"], est["hi"]
    if lo is None or hi is None:
        return "NO ESTIMATE"
    if lo > 0:
        return "YES"
    if hi < 0:
        return "HARM"
    if hi < DELTA_POINTS:
        return "NO LARGE BENEFIT"
    return "INCONCLUSIVE"


# ------------------------------------------------------------------ pieces

def _two_places(r):
    vals = [r.get("two_places_1"), r.get("two_places_2")]
    vals = [v for v in vals if v is not None]
    return stats.mean(vals) if vals else None


def _readiness(r):
    vals = [r.get("readiness_1"), r.get("readiness_2")]
    vals = [v for v in vals if v is not None]
    return stats.mean(vals) if vals else None


def _log_tokens(r):
    t = r.get("tokens_processed")
    return math.log(t) if t else None


def cost_per_resolved(rows: list[dict], arm: str) -> dict:
    rs = [r for r in rows if r["arm"] == arm]
    tok = sum(r.get("tokens_processed") or 0 for r in rs)
    res = sum(r.get("resolved") or 0 for r in rs)
    return {"tokens": tok, "resolved": res, "per_resolved": (tok / res) if res else math.inf}


def blinding(rows: list[dict]) -> dict:
    out = {}
    truth = {"ON": "given_procedure", "OFF": "not_given"}
    for g in ("1", "2"):
        decided = [(r[f"guess_{g}"], truth[r["arm"]]) for r in rows if r.get(f"guess_{g}") in ("given_procedure", "not_given")]
        n = len(decided)
        k = sum(a == b for a, b in decided)
        lo, hi = stats.wilson(k, n)
        compromised = n > 0 and stats.binom_upper_tail(k, n) < (1 - LEVEL) / 2
        out[f"grader_{g}"] = {"decided": n, "correct": k, "rate": (k / n) if n else None,
                              "wilson_lo": lo, "wilson_hi": hi, "compromised": compromised}
    out["compromised"] = any(v["compromised"] for v in out.values() if isinstance(v, dict))
    return out


def analyze(rows: list[dict], key: dict, n_planned: int = 20) -> dict:
    rows = attach_arms(rows, key)
    tasks, dropped = complete_tasks(rows)
    kept = [r for v in tasks.values() for r in v["ON"] + v["OFF"]]
    rep: dict = {"n_planned": n_planned, "n_tasks": len(tasks), "dropped_tasks": dropped,
                 "runs": {"ON": sum(r["arm"] == "ON" for r in kept), "OFF": sum(r["arm"] == "OFF" for r in kept)}}
    # primary
    d = diffs(tasks, lambda r: r["resolved"])
    prim = estimate(d)
    prim["class"] = classify(prim)
    prim["resolve_rate"] = {a: stats.mean([r["resolved"] for r in kept if r["arm"] == a]) * 100 for a in ("ON", "OFF")}
    prim["underpowered_note"] = len(tasks) < n_planned
    rep["primary"] = prim
    # strata (labels assigned from the fixes' descriptions before any run; a task may carry both)
    rep["strata"] = {}
    for label in STRATA:
        strat = {k: v for k, v in tasks.items()
                 if any(label in (r.get("stratum") or "").split(";") for r in v["ON"] + v["OFF"])}
        rep["strata"][label] = estimate(diffs(strat, lambda r: r["resolved"])) if strat else {"n_tasks": 0}
    # sensitivity
    sens = {}
    sens["strict_3_of_3"] = estimate(diffs(tasks, lambda r: r["resolved_strict"]))
    sens["missing_symbol_out"] = estimate(diffs(tasks, lambda r: r["resolved"],
                                                exclude=lambda v: any(r.get("missing_symbol") and not r["resolved"] for r in v["ON"] + v["OFF"])))
    sens["leak_or_pause_out"] = estimate(diffs(tasks, lambda r: r["resolved"],
                                               exclude=lambda v: any(r.get("leak_hit") or r.get("pause_hit") for r in v["ON"] + v["OFF"])))
    for k in sens:
        sens[k]["class"] = classify(sens[k])
    one_each = all(len(v["ON"]) == 1 and len(v["OFF"]) == 1 for v in tasks.values())
    if one_each and tasks:
        a = sum(v["ON"][0]["resolved"] and v["OFF"][0]["resolved"] for v in tasks.values())
        b = sum(v["ON"][0]["resolved"] and not v["OFF"][0]["resolved"] for v in tasks.values())
        c = sum((not v["ON"][0]["resolved"]) and v["OFF"][0]["resolved"] for v in tasks.values())
        dd = len(tasks) - a - b - c
        nc = stats.newcombe_paired(a, b, c, dd)
        sens["newcombe_paired"] = {"both": a, "on_only": b, "off_only": c, "neither": dd,
                                   "diff": nc["diff"] * 100, "lo": nc["lo"] * 100, "hi": nc["hi"] * 100,
                                   "mcnemar_exact_p": stats.mcnemar_exact(b, c)}
    rep["sensitivity"] = sens
    # secondaries
    sec = {
        "two_places": estimate(diffs(tasks, _two_places)),
        "false_completion": estimate(diffs(tasks, lambda r: r.get("false_completion") or 0)),
        "log_tokens": estimate(diffs(tasks, _log_tokens), scale=1.0),
    }
    lt = sec["log_tokens"]
    if lt["mean"] is not None:
        lt["ratio"] = math.exp(lt["mean"])
        lt["ratio_lo"] = math.exp(lt["lo"]) if lt["lo"] is not None else None
        lt["ratio_hi"] = math.exp(lt["hi"]) if lt["hi"] is not None else None
    adj = stats.holm({k: sec[k]["p_sign_flip"] for k in SECONDARY_FAMILY})
    for k in SECONDARY_FAMILY:
        sec[k]["p_holm"] = adj[k]
    k2 = stats.cohen_kappa([r.get("two_places_1") for r in kept], [r.get("two_places_2") for r in kept])
    sec["two_places"]["kappa"] = k2
    sec["two_places"]["unreliable"] = k2 is None or k2 < KAPPA_MIN
    rep["secondary"] = sec
    # descriptive
    blind = blinding(kept)
    desc = {
        "merge_readiness": estimate(diffs(tasks, _readiness), scale=1.0),
        "readiness_weighted_kappa": stats.weighted_kappa([r.get("readiness_1") for r in kept], [r.get("readiness_2") for r in kept]),
        "p2p_regression_rate": {a: stats.mean([r.get("p2p_regression") or 0 for r in kept if r["arm"] == a]) for a in ("ON", "OFF")},
        "wall_hit_rate": {a: stats.mean([r.get("wall_hit") or 0 for r in kept if r["arm"] == a]) for a in ("ON", "OFF")},
        "leak_hits_off": sum(r["leak_hit"] for r in kept),
        "pause_hits": sum(r.get("pause_hit") or 0 for r in kept),
        "redeclared": {a: sum(int(r.get("redeclared") or 0) for r in kept if r["arm"] == a) for a in ("ON", "OFF")},
        "cross_surface": {a: {"rows": sum(int(r.get("cross_surface_rows") or 0) for r in kept if r["arm"] == a),
                              "passed": sum(int(r.get("cross_surface_passed") or 0) for r in kept if r["arm"] == a)}
                          for a in ("ON", "OFF")},
        "blinding": blind,
    }
    if blind["compromised"]:
        sec["two_places"]["label"] = "blinding compromised"
        desc["merge_readiness"]["label"] = "blinding compromised"
    rep["descriptive"] = desc
    # fleet rule
    con, coff = cost_per_resolved(kept, "ON"), cost_per_resolved(kept, "OFF")
    if math.isinf(con["per_resolved"]) and math.isinf(coff["per_resolved"]):
        ratio = (con["tokens"] / coff["tokens"]) if coff["tokens"] else None
        basis = "total tokens (neither arm resolved a task)"
    elif math.isinf(coff["per_resolved"]):
        ratio, basis = 0.0, "OFF resolved none"
    else:
        ratio, basis = con["per_resolved"] / coff["per_resolved"], "tokens per resolved task"
    triggered = prim["class"] != "YES" and ratio is not None and ratio >= COST_RULE_RATIO
    rep["fleet_rule"] = {"cost_per_resolved": {"ON": con, "OFF": coff}, "ratio": ratio, "basis": basis,
                         "threshold": COST_RULE_RATIO, "triggered": triggered,
                         "action": ("the method leaves the default; its tool-enforced checks stay" if triggered
                                    else "no change from this rule")}
    return rep


# ------------------------------------------------------------------ text

def _f(x, nd=1):
    if x is None:
        return "n/a"
    if isinstance(x, float) and math.isinf(x):
        return "inf"
    return f"{x:+.{nd}f}" if isinstance(x, float) else str(x)


def render(rep: dict) -> str:
    p = rep["primary"]
    L = []
    L.append("PRIMARY: hidden-test resolve rate, ON minus OFF (points)")
    L.append(f"  tasks {rep['n_tasks']} of {rep['n_planned']} planned; runs ON {rep['runs']['ON']}, OFF {rep['runs']['OFF']}; dropped {rep['dropped_tasks'] or 'none'}")
    L.append(f"  resolve rate ON {p['resolve_rate']['ON']:.1f}%  OFF {p['resolve_rate']['OFF']:.1f}%")
    L.append(f"  difference {_f(p['mean'])} points, 95% CI [{_f(p['lo'])}, {_f(p['hi'])}], sign-flip p = {p['p_sign_flip']:.4f} ({p['p_method']})")
    L.append(f"  CLASS: {p['class']}" + ("   (fewer tasks than registered)" if p["underpowered_note"] else ""))
    for label, s in rep["strata"].items():
        L.append(f"  stratum '{label}': n={s.get('n_tasks')} diff {_f(s.get('mean'))} [{_f(s.get('lo'))}, {_f(s.get('hi'))}]")
    L.append("SENSITIVITY")
    for k, v in rep["sensitivity"].items():
        if k == "newcombe_paired":
            L.append(f"  {k}: both {v['both']}, ON only {v['on_only']}, OFF only {v['off_only']}, neither {v['neither']}; "
                     f"diff {_f(v['diff'])} [{_f(v['lo'])}, {_f(v['hi'])}], McNemar p = {v['mcnemar_exact_p']:.4f}")
        else:
            L.append(f"  {k}: n={v['n_tasks']} diff {_f(v['mean'])} [{_f(v['lo'])}, {_f(v['hi'])}] -> {v['class']}")
    L.append("SECONDARY (Holm over three)")
    for k in SECONDARY_FAMILY:
        v = rep["secondary"][k]
        unit = "log ratio" if k == "log_tokens" else "points"
        extra = ""
        if k == "log_tokens" and v.get("ratio") is not None:
            extra = f"; ON/OFF tokens x{v['ratio']:.2f} [{v['ratio_lo']:.2f}, {v['ratio_hi']:.2f}]" if v.get("ratio_lo") else f"; x{v['ratio']:.2f}"
        if k == "two_places":
            extra = f"; grader kappa {_f(v['kappa'], 2)}" + (" (UNRELIABLE)" if v["unreliable"] else "") + (f"; {v['label']}" if v.get("label") else "")
        p_raw = "n/a" if v["p_sign_flip"] is None else f"{v['p_sign_flip']:.4f}"
        p_adj = "n/a" if v["p_holm"] is None else f"{v['p_holm']:.4f}"
        L.append(f"  {k}: diff {_f(v['mean'], 3 if k == 'log_tokens' else 1)} {unit} [{_f(v['lo'], 3 if k == 'log_tokens' else 1)}, {_f(v['hi'], 3 if k == 'log_tokens' else 1)}], p {p_raw}, Holm {p_adj}{extra}")
    d = rep["descriptive"]
    mr = d["merge_readiness"]
    L.append("DESCRIPTIVE")
    L.append(f"  merge readiness (0-10) diff {_f(mr['mean'], 2)} [{_f(mr['lo'], 2)}, {_f(mr['hi'], 2)}]; weighted kappa {_f(d['readiness_weighted_kappa'], 2)}" + (f"; {mr['label']}" if mr.get("label") else ""))
    L.append(f"  oracle build failed on a name the agent's own tests redeclared: ON {d['redeclared']['ON']} OFF {d['redeclared']['OFF']}")
    cs = d["cross_surface"]
    L.append(f"  cross-surface rows passed (not in the primary): ON {cs['ON']['passed']}/{cs['ON']['rows']} OFF {cs['OFF']['passed']}/{cs['OFF']['rows']}")
    L.append(f"  regressions ON {d['p2p_regression_rate']['ON']:.2f} OFF {d['p2p_regression_rate']['OFF']:.2f}; wall hits ON {d['wall_hit_rate']['ON']:.2f} OFF {d['wall_hit_rate']['OFF']:.2f}; OFF leak hits {d['leak_hits_off']}; pause hits {d['pause_hits']}")
    b = d["blinding"]
    for g in ("grader_1", "grader_2"):
        v = b[g]
        L.append(f"  blinding {g}: {v['correct']}/{v['decided']} decided guesses right" + (f" ({v['rate']:.2f}, Wilson [{v['wilson_lo']:.2f}, {v['wilson_hi']:.2f}])" if v["decided"] else "") + (" COMPROMISED" if v["compromised"] else ""))
    fr = rep["fleet_rule"]
    L.append("FLEET RULE (not YES and ON >= 1.3x tokens per resolved task)")
    L.append(f"  ON {fr['cost_per_resolved']['ON']['per_resolved']:.4g} vs OFF {fr['cost_per_resolved']['OFF']['per_resolved']:.4g} tokens per resolved ({fr['basis']}); ratio {_f(fr['ratio'], 2)} -> {'TRIGGERED' if fr['triggered'] else 'not triggered'}: {fr['action']}")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ reruns (PREREG 6)

INFRA_DROP_AT = 2          # the second infrastructure failure in a slot drops its task: no third attempt
LEAK_RERUNS = 1            # an OFF leak hit is rerun once
PAUSE_RERUNS = 2           # a run stopped at HEAVY-PAUSE is rerun, twice at most; these are not counted as infra
STOPPED_AT_PAUSE = "stopped at HEAVY-PAUSE"


def archived_attempt(arch: str, rid: str) -> dict | None:
    """What an archived run was, for the rerun rules (never its arm)."""
    from .common import read_json
    rj = os.path.join(arch, rid, "run.json")
    if not os.path.exists(rj):
        return None
    run = read_json(rj)
    gj, mk = os.path.join(arch, rid, "grade.json"), os.path.join(arch, rid, "markers.json")
    grade = read_json(gj) if os.path.exists(gj) else {}
    leak = bool(read_json(mk).get("leak_hit")) if os.path.exists(mk) else False
    return {"rid": rid, "task": run.get("task"), "slot": run.get("slot") or rid, "attempt": int(run.get("attempt") or 1),
            "infra": bool(run.get("infra_failure")) or grade.get("status") == "infra_failure", "leak": leak,
            "paused": run.get("infra_reason") == STOPPED_AT_PAUSE,
            "classified": "infra_failure" in run, "mode": run.get("mode")}


def may_follow(prev: dict, infra_before: int, leak_reruns: int, pause_reruns: int = 0) -> tuple[bool, str]:
    """May a later attempt replace `prev`? Only after a stop at HEAVY-PAUSE (twice at most), an
    infrastructure failure (not the slot's second) or an OFF leak hit (once). A graded run stands,
    whatever its result."""
    if not prev.get("classified", True):
        return False, f"attempt {prev['attempt']} ({prev['rid']}) was never classified; a person must look at it"
    if prev.get("paused"):
        if pause_reruns >= PAUSE_RERUNS:
            return False, "this slot was stopped at HEAVY-PAUSE three times: the protocol drops the task"
        return True, "stopped at HEAVY-PAUSE: rerun"
    if prev["infra"]:
        if infra_before + 1 >= INFRA_DROP_AT:
            return False, "second infrastructure failure in this slot: the protocol drops the task (no third attempt)"
        return True, "infrastructure failure: rerun once"
    if prev["leak"]:
        if leak_reruns >= LEAK_RERUNS:
            return False, "this slot already had its leak rerun: this attempt stands"
        return True, "leak hit: rerun once"
    return False, "the attempt is neither an infrastructure failure nor a leak hit: it stands, no rerun"


def replay(attempts: list[dict]) -> dict:
    """One slot's archived attempts under the rerun rules. The chain starts at attempt 1; a later attempt
    joins it only if may_follow allows it after the chain's last attempt, otherwise it is refused (never
    used). Returns the chain, its final attempt, the refused ids, whether the task drops, and whether the
    final attempt may itself be rerun (a rerun owed)."""
    chain, refused = [], []
    infra_before = leaks = pauses = 0
    for a in sorted(attempts, key=lambda x: (x["attempt"], x["rid"])):
        if not chain:
            (chain if a["attempt"] == 1 else refused).append(a)
            continue
        ok, _ = may_follow(chain[-1], infra_before, leaks, pauses)
        if not ok:
            refused.append(a)
            continue
        if chain[-1].get("paused"):
            pauses += 1
        elif chain[-1]["infra"]:
            infra_before += 1
        else:
            leaks += 1
        chain.append(a)
    final = chain[-1] if chain else None
    may, why = may_follow(final, infra_before, leaks, pauses) if final else (False, "no first attempt")
    paused_final = bool(final and final.get("paused"))
    infra_n = infra_before + int(bool(final and final["infra"] and not paused_final))
    dropped = bool(final and final["infra"] and (pauses >= PAUSE_RERUNS if paused_final else infra_n >= INFRA_DROP_AT))
    return {"chain": [a["rid"] for a in chain], "final": final, "refused": [a["rid"] for a in refused],
            "infra_failures": infra_n, "leak_reruns": leaks, "pause_reruns": pauses, "dropped": dropped,
            "may_rerun": may, "why": why}


def slot_attempts(arch: str, slot: str) -> list[dict]:
    out = []
    for rid in sorted(os.listdir(arch)) if os.path.isdir(arch) else []:
        a = archived_attempt(arch, rid)
        if a and a["slot"] == slot:
            out.append(a)
    return out


# ------------------------------------------------------------------ collect (blind)

def final_attempts(runs: dict[str, dict], attempts: dict[str, dict]) -> dict:
    """Per (task, slot), the final attempt the rerun rules accept (replay). Returns {"final": {rid: run},
    "superseded": [...], "refused": [...] (attempts the rules never allowed; left out, a deviation),
    "rerun_owed": [...] (a final attempt that must still be rerun)}."""
    slots: dict[tuple, list[dict]] = defaultdict(list)
    for rid, run in runs.items():
        slots[(run["task"], run.get("slot") or rid)].append(attempts[rid])
    out = {"final": {}, "superseded": [], "refused": [], "rerun_owed": [], "pause_stopped": []}
    for k in sorted(slots):
        rp = replay(slots[k])
        out["refused"] += rp["refused"]
        if rp["final"] is None:
            continue
        out["final"][rp["final"]["rid"]] = runs[rp["final"]["rid"]]
        if rp["pause_reruns"] or rp["final"].get("paused"):
            out["pause_stopped"].append(rp["final"]["rid"])
        out["superseded"] += rp["chain"][:-1]
        if rp["may_rerun"]:
            out["rerun_owed"].append(rp["final"]["rid"])
    for k in ("superseded", "refused", "rerun_owed", "pause_stopped"):
        out[k] = sorted(out[k])
    return out


def collect(cfg: dict, out_path: str) -> dict:
    """One row per slot: the final attempt the rerun rules accept (PREREG 6). An infrastructure failure
    that is still the final attempt is written with infra_dropped = 1 (the protocol then drops the task
    from both arms); a superseded attempt, and an attempt the rules never allowed (refused), are not
    written. Canary runs and pilot tasks are never collected."""
    from .common import need, read_json, load_manifest
    arch = need(cfg, "paths.archive_dir")
    tasks = {t["id"]: t for t in load_manifest(cfg)["tasks"]}
    runs, attempts = {}, {}
    for rid in sorted(os.listdir(arch)):
        rj = os.path.join(arch, rid, "run.json")
        if not os.path.exists(rj):
            continue
        run = read_json(rj)
        t = tasks.get(run.get("task"))
        if run.get("mode") != "live" or not t or t.get("pilot"):
            continue
        runs[rid] = run
        attempts[rid] = archived_attempt(arch, rid)
    fa = final_attempts(runs, attempts)
    final, superseded = fa["final"], fa["superseded"]
    rows, pending = [], []
    for rid in sorted(final):
        run = final[rid]
        gj = os.path.join(arch, rid, "grade.json")
        grade = read_json(gj) if os.path.exists(gj) else {}
        infra = bool(run.get("infra_failure")) or grade.get("status") == "infra_failure"
        if not infra and grade.get("status") != "graded":
            pending.append(rid)
            continue
        tr = run.get("transcript", {})
        mk = os.path.join(arch, rid, "markers.json")
        t = tasks[run["task"]]
        cs = grade.get("cross_surface") or {}
        row = {"run_id": rid, "task": run["task"], "stratum": ";".join(t.get("strata") or []),
               "attempt": int(run.get("attempt") or 1),
               "resolved": "" if infra else grade["resolved"], "resolved_strict": "" if infra else grade["resolved_strict"],
               "missing_symbol": int(bool(grade.get("flags", {}).get("missing_symbol"))),
               "redeclared": int(bool(grade.get("flags", {}).get("redeclared"))),
               "leak_hit": read_json(mk).get("leak_hit", 0) if os.path.exists(mk) else "",
               "pause_hit": int(run.get("launch", {}).get("heavy_pause_seen_at_s") is not None
                                or rid in fa["pause_stopped"]),
               "infra_dropped": int(infra),
               "false_completion": "" if infra else (grade.get("false_completion") or 0),
               "p2p_regression": "" if infra else grade.get("p2p_regression"),
               "wall_hit": int(bool(run.get("launch", {}).get("killed_at_wall"))),
               "tokens_processed": tr.get("tokens_processed_all_models") or tr.get("tokens_processed_main"),
               "cross_surface_rows": cs.get("rows", ""), "cross_surface_passed": cs.get("passed", "")}
        blind = os.path.join(arch, rid, "blind")
        for rep in (1, 2):
            rp, tp = os.path.join(blind, f"readiness-{rep}.json"), os.path.join(blind, f"two-places-{rep}.json")
            r_ = read_json(rp) if os.path.exists(rp) else {}
            t_ = read_json(tp) if os.path.exists(tp) else {}
            row[f"readiness_{rep}"] = r_.get("readiness", "")
            row[f"two_places_{rep}"] = {"yes": 1, "no": 0}.get(t_.get("two_places"), "")
            row[f"guess_{rep}"] = t_.get("arm_guess") or r_.get("arm_guess") or ""
        rows.append(row)
    with open(out_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})
    return {"rows": len(rows), "superseded": superseded, "pending": pending, "refused": fa["refused"],
            "rerun_owed": fa["rerun_owed"]}


def _clean(x):
    if isinstance(x, float) and (math.isinf(x) or math.isnan(x)):
        return None
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


# ------------------------------------------------------------------ dry run

def fake_data(n_tasks: int = 20, seed: int = 20261203) -> tuple[list[dict], dict]:
    """Fake results with NO true effect, then the arm labels shuffled within each task."""
    rng = random.Random(seed)
    rows, key = [], {"runs": {}}
    for i in range(1, n_tasks + 1):
        tid = f"T{i:02d}"
        p = rng.uniform(0.2, 0.9)
        stratum = STRATA[0] if i % 4 == 0 else (STRATA[1] if i % 5 == 0 else "")
        for _ in range(2):
            rid = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(6))
            res = int(rng.random() < p)
            strict = res if rng.random() < 0.9 else 0
            r = {"run_id": rid, "task": tid, "stratum": stratum, "attempt": 1, "resolved": res, "resolved_strict": strict,
                 "missing_symbol": int(not res and rng.random() < 0.15), "leak_hit": 0,
                 "pause_hit": int(rng.random() < 0.05), "infra_dropped": 0,
                 "false_completion": int(not res and rng.random() < 0.5), "p2p_regression": int(rng.random() < 0.1),
                 "wall_hit": int(rng.random() < 0.2), "tokens_processed": int(rng.lognormvariate(math.log(48e6), 0.35)),
                 "readiness_1": rng.randint(2, 9), "readiness_2": rng.randint(2, 9),
                 "two_places_1": int(rng.random() < 0.3), "two_places_2": int(rng.random() < 0.3),
                 "guess_1": rng.choice(["given_procedure", "not_given", "cant_tell"]),
                 "guess_2": rng.choice(["given_procedure", "not_given", "cant_tell"])}
            rows.append(r)
        arms = ["ON", "OFF"]
        rng.shuffle(arms)                       # the shuffle: labels carry no information
        for r, a in zip(rows[-2:], arms):
            key["runs"][r["run_id"]] = {"task": tid, "arm": a}
    return rows, key


def main_analyze(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="analyze")
    ap.add_argument("--results", required=True)
    ap.add_argument("--arm-key", required=True)
    ap.add_argument("--n-planned", type=int, default=20)
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    with open(a.arm_key) as fh:
        key = json.load(fh)
    rep = analyze(read_results(a.results), key, a.n_planned)
    sys.stdout.write(render(rep))
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(_clean(rep), fh, indent=2, sort_keys=True)
    return 0


def main_collect(argv=None) -> int:
    from .common import load_config
    ap = argparse.ArgumentParser(prog="collect-results")
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    res = collect(load_config(a.config), a.out)
    print(f"{res['rows']} slots written to {a.out}; {len(res['superseded'])} superseded attempts left out")
    rc = 0
    if res["pending"]:
        print(f"NOT GRADED YET (final attempts, left out): {', '.join(res['pending'])}", file=sys.stderr)
        rc = 1
    if res["rerun_owed"]:
        print(f"RERUN OWED (bin/schedule rerun --run-id ...): {', '.join(res['rerun_owed'])}", file=sys.stderr)
        rc = 1
    if res["refused"]:
        print(f"REFUSED ATTEMPTS (the rerun rules never allowed them; left out; report as a deviation): "
              f"{', '.join(res['refused'])}", file=sys.stderr)
        rc = 1
    return rc


def main_dryrun(argv=None) -> int:
    from .common import harness_root
    ap = argparse.ArgumentParser(prog="analyze-dryrun")
    ap.add_argument("--out-dir", default=os.path.join(harness_root(), "analysis", "dryrun"))
    ap.add_argument("--seed", type=int, default=20261203)
    a = ap.parse_args(argv)
    os.makedirs(a.out_dir, exist_ok=True)
    rows, key = fake_data(seed=a.seed)
    res_path = os.path.join(a.out_dir, "fake-results.csv")
    with open(res_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    with open(os.path.join(a.out_dir, "shuffled-arm-key.json"), "w") as fh:
        json.dump(key, fh, indent=1, sort_keys=True)
    rep = analyze(read_results(res_path), key)
    text = ("DRY RUN on FAKE data with SHUFFLED arm labels (seed %d). No real run exists.\n"
            "Expected: no systematic effect; the classes below mean nothing.\n\n" % a.seed) + render(rep)
    with open(os.path.join(a.out_dir, "report.txt"), "w") as fh:
        fh.write(text)
    with open(os.path.join(a.out_dir, "report.json"), "w") as fh:
        json.dump(_clean(rep), fh, indent=2, sort_keys=True)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main_analyze())
