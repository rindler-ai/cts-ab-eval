"""Make one run's checkout: the frozen base, prepared the same way for both arms.

1. Fetch ONLY the base commit's history from the private source (the one clone,
   over file:// so git packs reachable objects only; or a per-task bundle).
   No remote, no other refs, and the fix commit must be absent.
2. Apply the declared, identical-in-both-arms preparation and commit it with a
   fixed identity and date, so the prepared base has the same sha every time:
   delete paths (the base's project skills), regex edits (the base's lines that
   say to drive the app or the live CLI), and live-state hooks replaced by one
   no-op.
3. Clone dependency folders in with `cp -cR` (APFS clone, no copy, no symlink),
   after checking the lockfile they were installed from matches the base.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from .common import ConfigError, sha256_file

NEUTRAL_GIT = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
}


class SetupError(Exception):
    pass


def git(repo: str, *args: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    e = dict(os.environ)
    e.update(NEUTRAL_GIT)
    e.setdefault("GIT_CONFIG_GLOBAL", "/dev/null")
    if env:
        e.update(env)
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, env=e)
    if check and p.returncode != 0:
        raise SetupError(f"git {' '.join(args[:3])} failed: {p.stderr.strip()[:400]}")
    return p


# ------------------------------------------------------------------ host git on the agent's repo
#
# After a run, the host runs git on a repository the agent could write (.git/config, .gitattributes,
# .git/info). Nothing configured there may run on the host: these git calls name the git dir and
# the work tree explicitly, read no global or system config, and override every setting that runs a
# program or changes what a patch looks like. A filter, an fsmonitor or a config include cannot be
# neutralised by an override (filter names are free), so archiving refuses a repo that sets one.

AGENT_GIT_CONFIG = (
    "core.fsmonitor=false", "core.hooksPath=/dev/null", "core.untrackedCache=false",
    "core.attributesFile=/dev/null", "core.excludesFile=/dev/null", "core.pager=cat",
    "core.autocrlf=false", "core.safecrlf=false", "protocol.allow=never",
    "color.ui=false", "diff.noprefix=false", "diff.mnemonicPrefix=false", "diff.relative=false",
    "log.showSignature=false",
)
NO_DIFF_PROGRAMS = ("--no-ext-diff", "--no-textconv", "--no-color")
UNSAFE_KEY = re.compile(r"^(filter\..+|include\..+|includeif\..+)$")
FALSY = {"", "false", "no", "off", "0"}


def agent_git(repo: str, *args: str, env: dict | None = None, check: bool = True,
              text: bool = True) -> subprocess.CompletedProcess:
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update(NEUTRAL_GIT)
    e.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_ATTR_NOSYSTEM": "1",
              "GIT_OPTIONAL_LOCKS": "0"})
    if env:
        e.update(env)
    cmd = ["git", f"--git-dir={os.path.join(repo, '.git')}", f"--work-tree={repo}"]
    for kv in AGENT_GIT_CONFIG:
        cmd += ["-c", kv]
    p = subprocess.run(cmd + list(args), cwd=repo, capture_output=True, env=e, text=text,
                       **({"errors": "replace"} if text else {}))
    if check and p.returncode != 0:
        err = p.stderr if text else p.stderr.decode("utf-8", "replace")
        raise SetupError(f"git {' '.join(args[:3])} failed: {err.strip()[:400]}")
    return p


def check_agent_repo(repo: str) -> list[str]:
    """Refuse (SetupError) a repo whose git dir or config could make host git run the agent's code: .git
    not a plain folder, a config file that is a link, a filter, an fsmonitor, or a config include.
    Returns the config files read."""
    gitdir = os.path.join(repo, ".git")
    if os.path.islink(gitdir) or not os.path.isdir(gitdir):
        raise SetupError("refusing to archive: .git is not a plain folder")
    files = [p for p in (os.path.join(gitdir, "config"), os.path.join(gitdir, "config.worktree")) if os.path.lexists(p)]
    bad = []
    for path in files:
        if os.path.islink(path) or not os.path.isfile(path):
            raise SetupError(f"refusing to archive: .git/{os.path.basename(path)} is not a plain file")
        p = subprocess.run(["git", "config", "--file", path, "--no-includes", "--list", "-z"], cwd="/",
                           capture_output=True, text=True, errors="replace",
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_CONFIG_NOSYSTEM": "1",
                                "GIT_CONFIG_GLOBAL": "/dev/null", "HOME": "/nonexistent"})
        if p.returncode != 0:
            raise SetupError(f"refusing to archive: .git/{os.path.basename(path)} is unreadable: {p.stderr.strip()[:200]}")
        for item in p.stdout.split("\0"):
            if not item:
                continue
            key, _, value = item.partition("\n")
            key = key.lower()
            if UNSAFE_KEY.match(key) or (key == "core.fsmonitor" and value.strip().lower() not in FALSY):
                bad.append(key)
    if bad:
        raise SetupError(f"refusing to archive: the repo's git config sets {', '.join(sorted(set(bad)))}, which "
                         "host git would run; the run folder is left for a person to look at")
    return files


def git_bytes(repo: str, *args: str) -> bytes:
    """A git read on the agent's repo whose output is file content (no newline translation)."""
    return agent_git(repo, *args, text=False).stdout


def fetch_base(cfg: dict, task: dict, repo: str) -> None:
    os.makedirs(repo, exist_ok=True)
    git(repo, "init", "-q", "-b", "work")
    base = task["base"]
    if task.get("bundle"):
        bundle = task["bundle"]
        want = task.get("bundle_sha256")
        if want and sha256_file(bundle) != want:
            raise SetupError("bundle hash does not match the manifest")
        git(repo, "fetch", "-q", "--update-head-ok", "--no-tags", bundle, f"{task.get('bundle_ref', base)}:refs/heads/work")
    else:
        src = cfg["paths"]["source_repo"]
        git(repo, "fetch", "-q", "--update-head-ok", "--no-tags", f"file://{src}", f"{base}:refs/heads/work")
    git(repo, "checkout", "-q", "-f", "work")


def verify_frozen(task: dict, repo: str) -> dict:
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    if head != task["base"] and not head.startswith(task["base"]):
        raise SetupError(f"HEAD {head[:12]} is not the base")
    if git(repo, "cat-file", "-e", f"{task['fix']}^{{commit}}", check=False).returncode == 0:
        raise SetupError("the fix commit is present in the run's clone")
    remotes = git(repo, "remote").stdout.split()
    if remotes:
        raise SetupError(f"clone has remotes: {remotes}")
    refs = git(repo, "for-each-ref", "--format=%(refname)").stdout.split()
    if refs != ["refs/heads/work"]:
        raise SetupError(f"unexpected refs: {refs}")
    hooks_path = git(repo, "config", "--get", "core.hooksPath", check=False).stdout.strip()
    if hooks_path:
        raise SetupError("core.hooksPath is set in the clone")
    return {"head": head, "fix_absent": True, "refs": refs, "remotes": remotes}


def _neutralize_hooks(repo: str, settings_rel: str, patterns: list[str], noop: str) -> list[str]:
    path = os.path.join(repo, settings_rel)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    changed = []
    for event, entries in (data.get("hooks") or {}).items():
        for ent in entries:
            for h in ent.get("hooks", []):
                cmd = h.get("command", "")
                if any(re.search(p, cmd) for p in patterns):
                    changed.append(f"{event}: {os.path.basename(cmd.split()[0].strip(chr(34)))}")
                    h["command"] = noop
    for key in ("enabledPlugins", "extraKnownMarketplaces"):
        if key in data:
            data.pop(key)
            changed.append(f"removed {key}")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    return changed


def prepare(cfg: dict, repo: str) -> dict:
    """Apply the declared preparation and commit it deterministically."""
    rs = cfg.get("repo_setup", {})
    summary: dict = {"deleted": [], "edits": [], "hooks_neutralized": []}
    for rel in rs.get("delete_paths", []):
        if os.path.lexists(os.path.join(repo, rel)):
            git(repo, "rm", "-r", "-q", "--", rel)
            summary["deleted"].append(rel)
    for ed in rs.get("line_edits", []):
        path = os.path.join(repo, ed["file"])
        if not os.path.exists(path):
            summary["edits"].append({"file": ed["file"], "count": 0})
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        new, n = re.subn(ed["regex"], ed.get("replace", ""), text, flags=re.MULTILINE)
        if n:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(new)
        summary["edits"].append({"file": ed["file"], "count": n, "id": ed.get("id")})
        if ed.get("required") and n == 0:
            raise SetupError(f"required line edit {ed.get('id')} matched nothing in {ed['file']}")
    if rs.get("neutralize_hooks"):
        summary["hooks_neutralized"] = _neutralize_hooks(
            repo, rs.get("settings_file", ".claude/settings.json"), rs["neutralize_hooks"], rs.get("noop_hook_command", "true"))
    git(repo, "add", "-A")
    ident = rs.get("identity", {"name": "Setup", "email": "setup@localhost", "date": "2026-11-01T00:00:00Z"})
    env = {"GIT_AUTHOR_NAME": ident["name"], "GIT_AUTHOR_EMAIL": ident["email"],
           "GIT_COMMITTER_NAME": ident["name"], "GIT_COMMITTER_EMAIL": ident["email"],
           "GIT_AUTHOR_DATE": ident["date"], "GIT_COMMITTER_DATE": ident["date"]}
    staged = git(repo, "diff", "--cached", "--quiet", check=False).returncode != 0
    if staged:
        git(repo, "commit", "-q", "--no-verify", "-m", rs.get("commit_message", "Local setup for this machine"), env=env)
    summary["prepared_base"] = git(repo, "rev-parse", "HEAD").stdout.strip()
    summary["committed"] = staged
    return summary


def clone_dependencies(cfg: dict, repo: str) -> list[dict]:
    out = []
    for c in cfg.get("repo_setup", {}).get("copies", []):
        src, dest = os.path.realpath(os.path.expanduser(c["src"])), os.path.join(repo, c["dest"])
        if c.get("lockfile"):
            repo_lock = os.path.join(repo, c["lockfile"])
            src_lock = os.path.realpath(os.path.expanduser(c["src_lockfile"]))
            if sha256_file(repo_lock) != sha256_file(src_lock):
                raise SetupError(f"lockfile at the base differs from the one {c['dest']} was installed from")
        if not os.path.isdir(src):
            raise SetupError(f"dependency source missing for {c['dest']}")
        if os.path.lexists(dest):
            raise SetupError(f"{c['dest']} already exists in the clone")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        p = subprocess.run(["/bin/cp", "-cR", src, dest], capture_output=True, text=True)
        if p.returncode != 0:
            raise SetupError(f"cp -cR failed for {c['dest']}: {p.stderr.strip()[:200]}")
        if os.path.islink(dest):
            raise SetupError(f"{c['dest']} is a symlink")
        ignored = git(repo, "check-ignore", "-q", c["dest"], check=False).returncode == 0
        if not ignored:
            with open(os.path.join(repo, ".git", "info", "exclude"), "a") as fh:
                fh.write(f"/{c['dest'].strip('/')}/\n")
        out.append({"dest": c["dest"], "ignored_by_repo": ignored})
    return out


def worktree_clean(repo: str) -> bool:
    return git(repo, "status", "--porcelain").stdout.strip() == ""


def make_checkout(cfg: dict, task: dict, repo: str) -> dict:
    """The arm's checkout: the base only (fix absent, no remote), prepared, dependencies cloned in.
    bin/oracle-validate builds its base tree with this same function."""
    if "base" not in task or "fix" not in task:
        raise ConfigError("task needs base and fix")
    fetch_base(cfg, task, repo)
    frozen = verify_frozen(task, repo)
    prep = prepare(cfg, repo)
    want = task.get("prepared_base")
    if want and prep["prepared_base"] != want:
        raise SetupError(f"prepared base {prep['prepared_base'][:12]} differs from the manifest's {want[:12]}")
    deps = clone_dependencies(cfg, repo)
    if not worktree_clean(repo):
        raise SetupError("checkout is not clean after setup")
    return {"frozen": frozen, "prep": prep, "deps": deps}


def prepared_commit(cfg: dict, sha: str, repo: str) -> dict:
    """Any commit of the source clone given the arms' same preparation and dependencies (oracle
    validation at the fix: what a run that made exactly the fix would be graded on)."""
    fetch_base(cfg, {"base": sha}, repo)
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    if head != sha:
        raise SetupError(f"HEAD {head[:12]} is not {sha[:12]}")
    prep = prepare(cfg, repo)
    deps = clone_dependencies(cfg, repo)
    if not worktree_clean(repo):
        raise SetupError("checkout is not clean after setup")
    return {"prep": prep, "deps": deps}


def remove_tree(path: str, must_be_under: str) -> None:
    real, root = os.path.realpath(path), os.path.realpath(must_be_under)
    if not real.startswith(root.rstrip("/") + "/") or real == root:
        raise SetupError(f"refusing to remove {path}: not under {must_be_under}")
    shutil.rmtree(real)
