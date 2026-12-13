"""Shared helpers: private config loading, box checks, hashing, run ids.

Everything repo-specific (paths, product names, test commands) lives in the
PRIVATE config file the operator passes with --config. This module only knows
the schema, never the values.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import string
import tempfile
import time
from pathlib import Path

RUN_ID_ALPHABET = string.ascii_lowercase + string.digits

# Exit codes shared by every entry point.
EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_PAUSED = 3      # HEAVY-PAUSE present: nothing started, try later
EXIT_LOADED = 4      # box over its load or disk limit
EXIT_BUDGET = 5      # account at or over the configured ceiling
EXIT_SETUP = 6       # a setup check failed (clone, fix present, skills count...)


class ConfigError(Exception):
    pass


def expand(p: str | None) -> str | None:
    if p is None:
        return None
    return os.path.realpath(os.path.expanduser(p))


def load_config(path: str) -> dict:
    """Load the private JSON config and expand every path-like value."""
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    for k, v in list(cfg.get("paths", {}).items()):
        if v == "":
            raise ConfigError(f"paths.{k} is empty (it would expand to the working directory): remove it or set it to null")
        if isinstance(v, str):
            cfg["paths"][k] = expand(v)
    cfg["_config_path"] = os.path.realpath(path)
    return cfg


def need(cfg: dict, dotted: str):
    cur = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise ConfigError(f"config is missing '{dotted}'")
        cur = cur[part]
    return cur


def new_run_id(n: int = 6) -> str:
    """Random, arm-blind run id. Never derived from the arm or the task."""
    return "".join(secrets.choice(RUN_ID_ALPHABET) for _ in range(n))


def valid_run_id(rid: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9]{6}", rid))


def sha256_file(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_tree(root: str) -> str:
    """Hash of every file under root (path + content), order-independent."""
    h = hashlib.sha256()
    rootp = Path(root)
    for p in sorted(rootp.rglob("*")):
        if p.is_file():
            rel = p.relative_to(rootp).as_posix()
            h.update(rel.encode() + b"\0" + sha256_file(p).encode() + b"\n")
    return h.hexdigest()


# ---------------------------------------------------------------- box checks

def heavy_pause_set(cfg: dict) -> bool:
    p = cfg.get("paths", {}).get("heavy_pause")
    return bool(p) and os.path.exists(p)


def load_ok(cfg: dict) -> tuple[bool, str]:
    """The box-load guard: load1 must stay under factor x cores."""
    factor = float(cfg.get("box", {}).get("load_factor", 1.3))
    cores = os.cpu_count() or 1
    load1 = os.getloadavg()[0]
    limit = factor * cores
    return load1 < limit, f"load1 {load1:.2f} vs limit {limit:.1f} ({factor} x {cores} cores)"


def disk_ok(cfg: dict, path: str) -> tuple[bool, str]:
    min_gb = float(cfg.get("box", {}).get("min_free_gb", 20))
    probe = path
    while probe and not os.path.exists(probe):
        probe = os.path.dirname(probe)
    free_gb = shutil.disk_usage(probe or "/").free / 1e9
    return free_gb >= min_gb, f"free {free_gb:.1f} GB vs floor {min_gb:.0f} GB"


def box_gate(cfg: dict, where: str) -> tuple[int, str]:
    """Return (exit code, message). EXIT_OK means the box may take heavy work."""
    if heavy_pause_set(cfg):
        return EXIT_PAUSED, "HEAVY-PAUSE is set"
    ok, msg = load_ok(cfg)
    if not ok:
        return EXIT_LOADED, "box loaded: " + msg
    ok, dmsg = disk_ok(cfg, where)
    if not ok:
        return EXIT_LOADED, "disk low: " + dmsg
    return EXIT_OK, msg + "; " + dmsg


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def write_json(path: str | os.PathLike, obj) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def read_json(path: str | os.PathLike):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_manifest(cfg: dict) -> dict:
    return read_json(need(cfg, "paths.manifest"))


def task_by_id(manifest: dict, task_id: str) -> dict:
    for t in manifest.get("tasks", []):
        if t.get("id") == task_id:
            return t
    raise ConfigError(f"task {task_id} is not in the manifest")


def harness_root() -> str:
    return str(Path(__file__).resolve().parent.parent)


def scratch_dir(runs_root: str) -> str:
    """A scratch run folder for oracle checks. A run can list the runs root, so the name is random and
    carries no source key or task id."""
    os.makedirs(runs_root, mode=0o700, exist_ok=True)
    return tempfile.mkdtemp(prefix="scratch-", dir=runs_root)


# The files that decide how an oracle runs (the profile, its renderer, the grader, the checkout
# preparation). bin/oracle-validate records their sha256; bin/freeze-manifest refuses a task whose
# validation ran under other versions.
HARNESS_FILES = ("sandbox/arm.sb.tmpl", "ctsab/sandbox.py", "ctsab/oracle.py", "ctsab/repo_setup.py")


def harness_hashes() -> dict[str, str]:
    return {rel: sha256_file(os.path.join(harness_root(), rel)) for rel in HARNESS_FILES}
