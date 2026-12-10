"""Freeze the run manifest (the private task list whose sha256 goes in PREREG.md).

    bin/freeze-manifest --config PRIVATE.json --verdicts VERDICTS.json --select K1,K2,... \
        --statements DIR --validated VALIDATION.json [--pilot K1,K2,K3,K4] --out RUN-MANIFEST.json

VERDICTS is the private oracle-verdict file: {"entries": {<key>: {status, parent_sha, fix_sha,
oracle_files, oracle_support_files, row_files, base_pinned_files, cross_surface_rows, oracle_red,
guard_tests, base_pass_moved_to_guards, strata, ...}}}. Only entries with status "verified" are
accepted. Each selected key gets a random task id (T01..), so the ids carry no order from the
source. Statement files are read from DIR/<key>.md and copied to statements/<task id>.md.

The hidden oracle a task carries is exactly what was verified:
  - files: the fix's test files and support files, laid over the run's tree at the FIX version;
  - files_at_base: the files that hold rows found red only at the base with the overlay (not in
    the fix's own test files), laid over at the BASE version, the version those rows were proved on;
  - checks: fail_to_pass = oracle_red; pass_to_pass = guard_tests + base_pass_moved_to_guards,
    less any fail_to_pass row and any excluded row. Go tests are grouped by package, node tests by file.
Every row names its file (row_files); a row whose file is not laid over by the oracle is an
error, never a guess, because the grader would otherwise run the agent's copy of that file.
Rows listed in cross_surface_rows are graded but scoped out of the primary (PREREG 7).

--validated is the record bin/oracle-validate wrote: a task is frozen only if the sha256 of its
oracle block is there with a pass at the base (every primary fail-to-pass row red, every
pass-to-pass row green) and at the fix (every row green 3 of 3), both on the arms' prepared
checkout, and only if the sandbox profile, its renderer, the grader and the checkout preparation
it ran under (common.HARNESS_FILES) are the current files. The validated prepared base goes into
the task record, so an arm whose checkout comes out otherwise does not start.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys

from .common import harness_hashes, load_config, need, sha256_bytes

STRATA = ("two-paths", "parallel-copies")


def _is_test(f: str) -> bool:
    return f.endswith("_test.go") or ".test." in os.path.basename(f)


def _leaf(name: str) -> str:
    return name.split("::", 1)[1] if "::" in name else name


def _looks_go(name: str) -> bool:
    return re.fullmatch(r"Test\w+(/.*)?", _leaf(name)) is not None


def _file_of(entry: dict, name: str) -> str | None:
    """The file that declares a row. An entry that records row_files must name every row there:
    no fallback (the fallback is how a row in another package once got its oracle file's package)."""
    if "row_files" in entry:
        return (entry.get("row_files") or {}).get(name)
    pt = (entry.get("per_test") or {}).get(name) or {}
    if isinstance(pt, dict) and pt.get("file"):
        return pt["file"]
    if "::" in name:
        return name.split("::", 1)[0]
    if isinstance(pt, dict) and pt.get("promoted"):
        return None                       # found red by a neighbour run, so not in the oracle file by construction
    files = [f for f in entry.get("oracle_files", []) if _is_test(f) and f.endswith(".go") == _looks_go(name)]
    return files[0] if len(files) == 1 else None


def overlay_sets(entry: dict) -> tuple[list[str], list[str]]:
    """(files laid over at the fix version, files laid over at the base version)."""
    at_fix = list(dict.fromkeys(list(entry.get("oracle_files") or []) + list(entry.get("oracle_support_files") or [])))
    at_base = [f for f in dict.fromkeys(entry.get("base_pinned_files") or []) if f not in at_fix]
    return at_fix, at_base


def rows_for(entry: dict) -> tuple[list[str], list[str]]:
    """(fail-to-pass, pass-to-pass). A row the verdict excluded (red at the base by an error, not an
    assertion, or mixed) is never graded, even when the candidate also listed it as a guard."""
    red = list(dict.fromkeys(entry.get("oracle_red") or []))
    excluded = set(entry.get("excluded") or {})
    p2p = [n for n in dict.fromkeys(list(entry.get("guard_tests") or []) + list(entry.get("base_pass_moved_to_guards") or []))
           if n not in red and n not in excluded]
    return red, p2p


def checks_for(entry: dict) -> list[dict]:
    at_fix, at_base = overlay_sets(entry)
    laid = set(at_fix) | set(at_base)
    cross = set(entry.get("cross_surface_rows") or [])
    red, p2p = rows_for(entry)
    unknown = cross - set(red) - set(p2p)
    if unknown:
        raise ValueError(f"cross_surface_rows names rows the oracle does not hold: {sorted(unknown)[:3]}")
    out: dict[tuple, dict] = {}
    for role, names in (("fail_to_pass", red), ("pass_to_pass", p2p)):
        for n in names:
            f = _file_of(entry, n)
            if f is None:
                raise ValueError(f"cannot tell which file holds test {n!r}")
            if f not in laid:
                raise ValueError(f"test {n!r} lives in {f}, which the oracle does not lay over "
                                 "(the grader would run the agent's copy)")
            scope = "cross_surface" if n in cross else "primary"
            if f.endswith(".go"):
                key = ("go", "./" + os.path.dirname(f), role, scope)
                row = out.setdefault(key, {"kind": "go", "package": key[1], "tests": [], "role": role, "scope": scope})
            else:
                key = ("node", f, role, scope)
                row = out.setdefault(key, {"kind": "node", "file": f, "tests": [], "role": role, "scope": scope})
            row["tests"].append(_leaf(n))
    if not any(c["role"] == "fail_to_pass" and c["scope"] == "primary" for c in out.values()):
        raise ValueError("no primary fail-to-pass test")
    return sorted(out.values(), key=lambda c: (c["kind"], c.get("package") or c.get("file"), c["role"], c["scope"]))


def _show(src: str, sha: str, rel: str) -> bytes:
    return subprocess.run(["git", "-C", src, "show", f"{sha}:{rel}"], capture_output=True, check=True).stdout


QUOTED = re.compile(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"")
TEMPLATE = re.compile(r"`((?:[^`\\]|\\.)*\$\{(?:[^`\\]|\\.)*)`")


def row_present(kind: str, text: str, name: str) -> bool:
    """The row's name is declared in the file text that will be laid over: literally, or as a
    template literal whose ${...} parts the run filled in."""
    if kind == "go":
        return re.search(r"^func " + re.escape(name.split("/")[0]) + r"\(", text, re.M) is not None
    lit = name.split("${")[0][:60]
    if lit and any(q + lit in text for q in ('"', "'", "`")):
        return True
    for m in TEMPLATE.finditer(text):
        parts = re.split(r"\$\{[^}]*\}", m.group(1))
        if len(parts) > 1 and re.fullmatch(".+?".join(re.escape(p) for p in parts), name, re.S):
            return True
    # a name built by concatenation ("... ended " + kind + " with ..."): its first literal piece
    for m in QUOTED.finditer(text):
        piece = next(g for g in m.groups() if g is not None)
        if len(piece) >= 12 and name.startswith(piece) and re.search(r"\+\s*$", text[m.end():m.end() + 3]):
            return True
    return False


def oracle_block(src: str, entry: dict) -> dict:
    """The task's hidden oracle, from the private source clone. Checks every row is in its laid file."""
    at_fix, at_base = overlay_sets(entry)
    checks = checks_for(entry)
    hashes, texts = {}, {}
    for f in at_fix:
        blob = _show(src, entry["fix_sha"], f)
        hashes[f], texts[f] = sha256_bytes(blob), blob.decode("utf-8", "replace")
    base_hashes = {}
    for f in at_base:
        blob = _show(src, entry["parent_sha"], f)
        base_hashes[f], texts[f] = sha256_bytes(blob), blob.decode("utf-8", "replace")
    for c in checks:
        files = [c["file"]] if c["kind"] == "node" else [f for f in texts if f.endswith(".go")
                                                       and "./" + os.path.dirname(f) == c["package"]]
        for t in c["tests"]:
            if not any(row_present(c["kind"], texts[f], t) for f in files):
                raise ValueError(f"test {t!r} is not declared in the laid-over {c.get('file') or c['package']}")
    return {"files": at_fix, "file_sha256": hashes, "files_at_base": at_base, "base_file_sha256": base_hashes,
            "checks": checks}


def oracle_sha256(block: dict) -> str:
    return hashlib.sha256(json.dumps(block, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def strata_of(entry: dict) -> list[str]:
    return sorted(s for s in (entry.get("strata") or []) if s in STRATA)


def task_record(src: str, entry: dict, task_id: str, key: str) -> dict:
    block = oracle_block(src, entry)
    return {"id": task_id, "source_key": str(key), "base": entry["parent_sha"], "fix": entry["fix_sha"],
            "oracle": block, "oracle_sha256": oracle_sha256(block), "strata": strata_of(entry)}


def validation_problem(validation: dict, key: str, digest: str, current: dict | None = None) -> str | None:
    """Why the record does not show this oracle validated as it will be graded (None: it does): the oracle
    hash, ok, and the harness files (profile, renderer, grader, checkout preparation) it ran under."""
    row = (validation.get("tasks") or {}).get(str(key)) or {}
    if row.get("oracle_sha256") != digest:
        return "its oracle was not validated as frozen (run bin/oracle-validate)"
    if not row.get("ok"):
        return "its oracle validation is not ok"
    current = harness_hashes() if current is None else current
    ran = row.get("harness_sha256")
    if not ran:
        return "its validation recorded no harness hashes (validated before the prepared-base check; run bin/oracle-validate --redo)"
    changed = sorted(f for f in set(current) | set(ran) if current.get(f) != ran.get(f))
    if changed:
        return f"validated under other versions of {', '.join(changed)} (run bin/oracle-validate --redo)"
    if not row.get("prepared_base"):
        return "its validation recorded no prepared base (run bin/oracle-validate --redo)"
    return None


def validated_ok(validation: dict, key: str, digest: str) -> bool:
    return validation_problem(validation, key, digest) is None


def freeze(cfg: dict, verdicts: dict, select: list[str], statements: str, pilot: set[str], out_path: str,
           validation: dict) -> dict:
    src = need(cfg, "paths.source_repo")
    if os.path.exists(out_path):
        raise SystemExit(f"refusing to overwrite {out_path}")
    entries = verdicts.get("entries", {})
    ids = [f"T{i:02d}" for i in range(1, len(select) + 1)]
    order = list(select)
    for i in range(len(order) - 1, 0, -1):          # Fisher-Yates from the OS random source
        j = secrets.randbelow(i + 1)
        order[i], order[j] = order[j], order[i]
    tasks = []
    for tid, key in zip(ids, order):
        e = entries.get(str(key))
        if not e or e.get("status") != "verified":
            raise SystemExit(f"{key}: not a verified entry")
        st_src = os.path.join(statements, f"{key}.md")
        if not os.path.exists(st_src):
            raise SystemExit(f"{key}: no statement at {st_src}")
        rec = task_record(src, e, tid, key)
        problem = validation_problem(validation, key, rec["oracle_sha256"])
        if problem:
            raise SystemExit(f"{key}: {problem}")
        # every arm's checkout must come out as the prepared base the oracle was validated on
        rec.update(statement_file=f"statements/{tid}.md", pilot=str(key) in pilot,
                   prepared_base=validation["tasks"][str(key)]["prepared_base"])
        tasks.append((rec, st_src))
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(os.path.join(out_dir, "statements"), exist_ok=True)
    for rec, st_src in tasks:
        shutil.copyfile(st_src, os.path.join(out_dir, rec["statement_file"]))
    man = {"version": 2, "note": "PRIVATE. The frozen task list; only its sha256 is published.",
           "tasks": sorted((r for r, _ in tasks), key=lambda t: t["id"])}
    with open(out_path, "x") as fh:
        json.dump(man, fh, indent=1, sort_keys=True)
        fh.write("\n")
    return {"tasks": len(tasks), "out": out_path}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="freeze-manifest")
    ap.add_argument("--config", required=True)
    ap.add_argument("--verdicts", required=True)
    ap.add_argument("--select", required=True)
    ap.add_argument("--statements", required=True)
    ap.add_argument("--validated", required=True, help="the record bin/oracle-validate wrote")
    ap.add_argument("--pilot", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    with open(a.verdicts) as fh:
        verdicts = json.load(fh)
    with open(a.validated) as fh:
        validation = json.load(fh)
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
    res = freeze(cfg, verdicts, split(a.select), a.statements, set(split(a.pilot)), a.out, validation)
    print(json.dumps(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
