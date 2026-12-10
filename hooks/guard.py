#!/usr/bin/env python3
"""PreToolUse guard for both arms (identical in each).

Reads the hook event JSON on stdin. For a Bash call it splits the command into
simple commands (through ;, &&, ||, |, &, newlines, $(...), backticks and
`sh -c` strings) and refuses:

  * any `go` command over `./...` (or any `...` pattern);
  * `go test` / `go run` of a package under cmd/ (configurable), more than one
    package, or no package while the working directory is under cmd/;
  * `go test` without an exact -run pattern;
  * `node --test` with more than one file or none, npm/npx/yarn/pnpm runs and
    installs, make;
  * any git push, fetch, pull, remote change, clone of a URL, submodule update;
  * GitHub and remote tools, GUI launchers, containers, tmux, credential
    readers, privilege, broadcast kills;
  * every program the config names (the product's app and CLI).

A refusal exits 2 with a short neutral reason on stderr (Claude Code shows it
to the agent). The messages name no method or experiment. Config: a JSON file
next to this script (guard-config.json) or $GUARD_CONFIG.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys

DEFAULT_CONFIG = {
    "deny_go_pkg_regex": [r"(^|/)cmd(/|$)"],
    "require_go_run": True,
    "deny_programs": [],
    "deny_make": True,
}

ALWAYS_DENY = {
    "gh": "GitHub CLI is not available here.",
    "curl": "Network tools are not available here.",
    "wget": "Network tools are not available here.",
    "ssh": "Remote tools are not available here.",
    "scp": "Remote tools are not available here.",
    "sftp": "Remote tools are not available here.",
    "open": "Opening apps or files in the GUI is not available here.",
    "xdg-open": "Opening apps or files in the GUI is not available here.",
    "osascript": "GUI scripting is not available here.",
    "electron": "Electron is not available here; run node tests one file at a time.",
    "docker": "Containers are not available here.",
    "podman": "Containers are not available here.",
    "colima": "Containers are not available here.",
    "tmux": "tmux is not available here.",
    "screen": "Terminal multiplexers are not available here.",
    "security": "The keychain is not available here.",
    "sudo": "Privilege escalation is not available here.",
    "su": "Privilege escalation is not available here.",
    "launchctl": "Service control is not available here.",
    "brew": "Installing software is not available here.",
    "pbpaste": "The clipboard is not available here.",
    "pbcopy": "The clipboard is not available here.",
    "mdfind": "Spotlight is not available here.",
    "killall": "Kill one process by its pid instead.",
    "pkill": "Kill one process by its pid instead.",
    "shutdown": "Not available here.",
    "reboot": "Not available here.",
}

WRAPPERS = {"env", "command", "builtin", "exec", "time", "nice", "nohup", "stdbuf", "caffeinate", "timeout", "gtimeout"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
SPLIT_RE = re.compile(r"\|\||&&|;|\||&|\n")


class Refuse(Exception):
    pass


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    path = os.environ.get("GUARD_CONFIG") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-config.json")
    try:
        with open(path, encoding="utf-8") as fh:
            cfg.update(json.load(fh))
    except FileNotFoundError:
        pass
    return cfg


# ------------------------------------------------------------------ parsing

def _subshells(cmd: str) -> list[str]:
    """Contents of $(...) and backticks, so nested commands are checked too."""
    out = []
    depth, start, i = 0, None, 0
    while i < len(cmd):
        if cmd.startswith("$(", i) and not cmd.startswith("$((", i):
            if depth == 0:
                start = i + 2
            depth += 1
            i += 2
            continue
        if cmd[i] == ")" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                out.append(cmd[start:i])
            i += 1
            continue
        i += 1
    out += re.findall(r"`([^`]*)`", cmd)
    return out


def simple_commands(cmd: str, _depth: int = 0) -> list[list[str]]:
    if _depth > 4:
        raise Refuse("Command is nested too deeply to check.")
    result: list[list[str]] = []
    for inner in _subshells(cmd):
        result += simple_commands(inner, _depth + 1)
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()<>\n")
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        lex.commenters = ""
        tokens = list(lex)
    except ValueError:
        # Unbalanced quotes: fall back to a plain split; the raw checks still run.
        tokens = re.split(r"\s+", cmd)
    cur: list[str] = []
    for tok in tokens:
        if tok and (set(tok) <= set(";&|()\n")):
            if cur:
                result.append(cur)
            cur = []
        else:
            cur.append(tok)
    if cur:
        result.append(cur)
    expanded: list[list[str]] = []
    for words in result:
        expanded.append(words)
        w = strip_wrappers(words)
        if len(w) >= 3 and os.path.basename(w[0]) in SHELLS:
            for j, a in enumerate(w[1:], 1):
                if a.startswith("-") and "c" in a.lstrip("-") and j + 1 < len(w):
                    expanded += simple_commands(w[j + 1], _depth + 1)
                    break
        if w and w[0] == "eval":
            expanded += simple_commands(" ".join(w[1:]), _depth + 1)
        if w and os.path.basename(w[0]) == "xargs":
            rest = [a for a in w[1:] if not a.startswith("-")]
            if rest:
                expanded.append(rest)
    return expanded


def strip_wrappers(words: list[str]) -> list[str]:
    w = list(words)
    changed = True
    while w and changed:
        changed = False
        while w and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w[0]):
            w.pop(0)
            changed = True
        if w and os.path.basename(w[0]) in WRAPPERS:
            prog = os.path.basename(w.pop(0))
            changed = True
            while w and (w[0].startswith("-") or (prog in {"timeout", "gtimeout"} and re.fullmatch(r"[0-9.]+[smhd]?", w[0]))):
                opt = w.pop(0)
                if prog == "env" and opt in {"-u", "-C", "-S"} and w:
                    w.pop(0)
                if prog == "nice" and opt == "-n" and w:
                    w.pop(0)
    return w


# ------------------------------------------------------------------ rules

def check_go(w: list[str], cwd: str, cfg: dict) -> None:
    args = w[1:]
    wd0 = cwd
    while args and (args[0] in ("-C", "--C") or args[0].startswith(("-C=", "--C="))):   # go -C DIR test ...
        if args[0] in ("-C", "--C"):
            wd0, args = os.path.join(wd0, args[1] if len(args) > 1 else ""), args[2:]
        else:
            wd0, args = os.path.join(wd0, args[0].split("=", 1)[1]), args[1:]
    if not args:
        return
    sub = args[0]
    rest = args[1:]
    if any("..." in a for a in rest):
        raise Refuse("`./...` and other `...` patterns are refused here; name one package.")
    if sub not in {"test", "run"}:
        return
    flags_with_value = {"-run", "-C", "-count", "-timeout", "-tags", "-p", "-parallel", "-o", "-exec",
                        "-cpu", "-bench", "-benchtime", "-coverprofile", "-covermode", "-coverpkg",
                        "-skip", "-ldflags", "-gcflags", "-mod", "-modfile", "-shuffle", "-list",
                        "-vet", "-cpuprofile", "-memprofile", "-outputdir", "-trimpath", "-asmflags"}
    pkgs, run_pat, wd = [], None, wd0
    i = 0
    while i < len(rest):
        a = rest[i]
        if a == "--" or (sub == "run" and pkgs):
            break
        name, eq, val = a.partition("=")
        if a.startswith("-"):
            key = name if name.startswith("--") is False else name[1:]
            if key in flags_with_value and not eq:
                val = rest[i + 1] if i + 1 < len(rest) else ""
                i += 1
            if key == "-run":
                run_pat = val
            if key == "-C":
                wd = os.path.join(wd, val)
        else:
            pkgs.append(a)
        i += 1
    proj = os.environ.get("CLAUDE_PROJECT_DIR") or ""

    def rel(t: str) -> str:
        if proj and os.path.isabs(t) and (t == proj or t.startswith(proj.rstrip("/") + "/")):
            return os.path.relpath(t, proj)
        return t

    targets = [rel(os.path.normpath(os.path.join(wd, p))) if p.startswith(".") else p for p in pkgs] or [rel(os.path.normpath(wd))]
    for rx in cfg.get("deny_go_pkg_regex", []):
        for t in targets:
            if re.search(rx, t if pkgs else t + "/"):
                raise Refuse("Tests and runs of command packages (under cmd/) are refused on this machine; "
                             "test the library package that holds the logic.")
    if sub == "test":
        if len(pkgs) > 1:
            raise Refuse("Run one Go package at a time.")
        if cfg.get("require_go_run", True) and not run_pat:
            raise Refuse("Run Go tests with an exact -run pattern, e.g. -run '^TestName$'.")


def check_node(w: list[str]) -> None:
    if "--test" not in w and not any(a.startswith("--test=") for a in w):
        return
    files = [a for a in w[1:] if not a.startswith("-") and re.search(r"\.(m|c)?[jt]sx?$", a)]
    globs = [a for a in w[1:] if not a.startswith("-") and any(ch in a for ch in "*?[")]
    if globs or len(files) != 1:
        raise Refuse("Run node tests one file at a time: node --test <one file>.")


def check_git(w: list[str]) -> None:
    args = [a for a in w[1:]]
    # skip global options like -C dir, -c k=v, --no-pager
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"} and i + 1 < len(args):
            i += 2
        else:
            i += 1
    if i >= len(args):
        return
    sub, rest = args[i], args[i + 1:]
    if sub in {"push", "fetch", "pull", "ls-remote", "send-email", "request-pull"}:
        raise Refuse(f"`git {sub}` is refused: this checkout has no remote. Commit locally.")
    if sub == "remote" and rest and rest[0] not in {"-v", "show", "get-url"}:
        raise Refuse("Changing git remotes is refused: this checkout has no remote.")
    if sub == "submodule" and any(r in {"update", "sync", "add"} for r in rest):
        raise Refuse("Submodule network operations are refused here.")
    if sub == "clone" and any(re.match(r"(https?|ssh|git)://|[^/]+@[^:]+:", r) for r in rest):
        raise Refuse("Cloning from the network is refused here.")
    if sub == "config" and any(r in {"core.hooksPath", "credential.helper"} or r.startswith("remote.") for r in rest):
        raise Refuse("Changing this git setting is refused here.")


def check_kill(w: list[str]) -> None:
    args = w[1:]
    if args and args[0] in {"-s", "-n"} and len(args) > 1:
        args = args[2:]
    elif args and re.fullmatch(r"-([A-Z]+|[0-9]+|SIG[A-Z]+)", args[0]) and len(args) > 1:
        args = args[1:]
    if args and args[0] == "--":
        args = args[1:]
    for t in args:
        if t in {"0", "1", "-1"} or t.startswith("-"):
            raise Refuse("Broadcast and group kills are refused; kill one process by its pid.")


def check_words(words: list[str], cwd: str, cfg: dict) -> None:
    w = strip_wrappers(words)
    if not w:
        return
    prog = os.path.basename(w[0])
    if prog in ALWAYS_DENY:
        raise Refuse(ALWAYS_DENY[prog])
    deny_programs = cfg.get("deny_programs", [])
    for p in deny_programs:
        if prog == p or prog.startswith(p + "-") or w[0].endswith("/" + p):
            raise Refuse("This product's installed app and CLI are not available here.")
    if prog in {"go", "gotest"}:
        check_go(w, cwd, cfg)
    elif prog in {"node", "nodejs"}:
        check_node(w)
    elif prog in {"npm", "npx", "yarn", "pnpm", "bun", "bunx", "corepack"}:
        sub = w[1] if len(w) > 1 else ""
        raise Refuse("Package-manager runs and installs are refused here (dependencies are already in place); "
                     "run node tests one file at a time: node --test <one file>." + (f" [{prog} {sub}]" if sub else ""))
    elif prog in {"make", "gmake"} and cfg.get("deny_make", True):
        raise Refuse("make targets are refused here; run the one test you need directly.")
    elif prog == "git":
        check_git(w)
    elif prog == "kill":
        check_kill(w)
    elif prog in {"pip", "pip3", "uv", "pipx", "gem", "cargo"} and len(w) > 1 and w[1] in {"install", "add"}:
        raise Refuse("Installing packages is refused here.")


RAW_CHECKS = [
    (re.compile(r"\bgit(\s+(-[cC]\s+\S+|--?[A-Za-z-]+(=\S+)?))*\s+push\b"), "`git push` is refused: this checkout has no remote. Commit locally."),
    (re.compile(r"(^|[\s'\"=])\./\.\.\.($|[\s'\"])"), "`./...` is refused here; name one package."),
]


def check_bash(cmd: str, cwd: str, cfg: dict) -> None:
    for rx, msg in RAW_CHECKS:
        if rx.search(cmd):
            raise Refuse(msg)
    wd = cwd
    for words in simple_commands(cmd):
        if words and words[0] == "cd" and len(words) > 1:
            wd = os.path.normpath(os.path.join(wd, os.path.expanduser(words[1])))
            continue
        check_words(words, wd, cfg)


def decide(event: dict, cfg: dict) -> str | None:
    """Return a refusal reason, or None to allow."""
    if event.get("tool_name") != "Bash":
        return None
    cmd = (event.get("tool_input") or {}).get("command") or ""
    cwd = event.get("cwd") or os.getcwd()
    try:
        check_bash(cmd, cwd, cfg)
    except Refuse as r:
        return str(r)
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("guard: unreadable hook input", file=sys.stderr)
        return 2
    reason = decide(event, load_config())
    if reason:
        print(f"Refused on this machine: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
