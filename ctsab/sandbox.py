"""Render the macOS sandbox-exec profile for one run.

The template (sandbox/arm.sb.tmpl) is public and generic. Every concrete path
(the home folder, the workspace, the product's app and CLI) comes from the
private config, so the rendered profile is written only into the run folder.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .common import expand, harness_root

# Executables no arm may start, matched on the resolved path. Generic: no
# product names. The private config adds the product's app and CLI.
GENERIC_DENY_EXEC_REGEX = [
    r"/open$", r"/osascript$", r"/security$", r"/tmux$",
    r"/docker$", r"/docker-[^/]+$", r"/com\.docker\.[^/]+$",
    r"/podman$", r"/colima$", r"/limactl$",
    r"/gh$", r"/curl$", r"/wget$", r"/ssh$", r"/scp$", r"/sftp$",
    r"/sudo$", r"/su$", r"/launchctl$", r"/brew$",
    r"/pbcopy$", r"/pbpaste$", r"/mdfind$", r"/mdls$", r"/defaults$",
    r"/screencapture$", r"/shortcuts$", r"/automator$",
    r"/git-credential-[^/]+$",
    r"/Electron$", r"/Electron Helper[^/]*$", r"/Electron\.app/",
    r"^/Applications/[^/]+\.app/Contents/MacOS/",
    r"^/System/Applications/",
    r"^/usr/bin/log$",
]


# ------------------------------------------------------------------ listeners

DEBUGGER_ARGS = re.compile(r"--remote-debugging-port\b|--inspect(?:-brk)?\b|--remote-allow-origins\b")
DEBUGGER_PORTS = {9222, 9229}
# Closed in every profile, whatever listens at render time: a debugger or a phone bridge started
# after launch must still be out of reach. The private config adds sandbox.extra_deny_ports.
ALWAYS_DENY_PORTS = DEBUGGER_PORTS | {5037}
NETSTAT_HEADER = "Active Internet connections"


class ListenerCheckError(RuntimeError):
    """The listening ports could not be read: no profile is rendered and no run starts (fail closed)."""


def _loopback_or_any(addr: str) -> bool:
    a = addr.strip("[]").split("%")[0]
    return a in ("*", "0.0.0.0", "::", "::1", "localhost") or a.startswith("127.")


def parse_netstat(out: str) -> set[int]:
    """TCP ports in LISTEN on a loopback or wildcard address (netstat sees every user's sockets)."""
    ports = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[0].startswith("tcp") and parts[5] == "LISTEN":
            addr, _, port = parts[3].rpartition(".")
            if port.isdigit() and _loopback_or_any(addr):
                ports.add(int(port))
    return ports


def parse_lsof(out: str) -> dict[int, set[tuple[int, str]]]:
    """{port: {(pid, command)}} from `lsof -nP -iTCP -sTCP:LISTEN -F pcn` (own processes only)."""
    res: dict[int, set[tuple[int, str]]] = {}
    pid, cmd = None, ""
    for line in out.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid, cmd = int(line[1:]), ""
        elif line.startswith("c"):
            cmd = line[1:]
        elif line.startswith("n") and pid is not None:
            addr, _, port = line[1:].rpartition(":")
            if port.isdigit() and _loopback_or_any(addr):
                res.setdefault(int(port), set()).add((pid, cmd))
    return res


def _run(cmd: list[str]) -> str:
    """Best effort (process arguments of a listener's owner): '' on any error."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _run_checked(cmd: list[str], ok: tuple[int, ...] = (0,), timeout: float = 30) -> str:
    """Run a listener-check command; any error, timeout or unexpected exit raises ListenerCheckError."""
    name = os.path.basename(cmd[0])
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ListenerCheckError(f"{name} timed out after {timeout:.0f}s") from None
    except (OSError, subprocess.SubprocessError) as e:
        raise ListenerCheckError(f"{name} could not run: {e}") from None
    if p.returncode not in ok:
        raise ListenerCheckError(f"{name} exited {p.returncode}: {p.stderr.strip()[:200]}")
    return p.stdout


def listening_ports() -> tuple[set[int], dict[int, set[tuple[int, str]]]]:
    """(every TCP port listening on loopback or a wildcard address, {port: owners we can see}).
    Fails closed: if netstat or lsof errors, times out, or netstat prints no connection table
    (blocked, or a changed format), it raises rather than report no listeners."""
    ns = _run_checked(["/usr/sbin/netstat", "-an", "-p", "tcp"])
    if NETSTAT_HEADER not in ns:
        raise ListenerCheckError("netstat printed no connection table; the listening ports are unknown")
    lsof = ["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-F", "pcn"]
    try:
        p = subprocess.run(lsof, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise ListenerCheckError("lsof timed out after 60s") from None
    except (OSError, subprocess.SubprocessError) as e:
        raise ListenerCheckError(f"lsof could not run: {e}") from None
    errors = [l for l in p.stderr.splitlines() if l.strip() and "WARNING" not in l]
    if p.returncode not in (0, 1) or (p.returncode == 1 and errors):     # 1 with no message: nothing listens
        raise ListenerCheckError(f"lsof exited {p.returncode}: {' '.join(errors)[:200]}")
    owners = parse_lsof(p.stdout)
    return parse_netstat(ns) | set(owners), owners


def debugger_listeners(ports: set[int] | None = None, owners: dict | None = None, args_of=None) -> list[dict]:
    """Listeners that hand out control of another program: a browser's or node's remote debugger."""
    if ports is None or owners is None:
        ports, owners = listening_ports()
    args_of = args_of or (lambda pid: _run(["/bin/ps", "-o", "command=", "-p", str(pid)]))
    found = []
    for port in sorted(ports):
        procs = owners.get(port, set())
        hit = [(pid, cmd) for pid, cmd in procs if DEBUGGER_ARGS.search(args_of(pid) or "")]
        if hit or (port in DEBUGGER_PORTS):
            found.append({"port": port, "commands": sorted({c for _, c in (hit or procs)}) or ["(another user)"]})
    return found


def deny_ports_rules(ports: set[int]) -> str:
    return "\n".join(f'(deny network-outbound (remote ip "localhost:{p}"))' for p in sorted(ports)) or ";; (none)"


def darwin_user_dir(name: str) -> str | None:
    try:
        out = subprocess.run(["getconf", name], capture_output=True, text=True, check=True).stdout.strip()
        return os.path.realpath(out) if out else None
    except (OSError, subprocess.CalledProcessError):
        return None


def _q(p: str) -> str:
    if '"' in p or "\\" in p:
        raise ValueError(f"path not allowed in a sandbox profile: {p!r}")
    return p


def _ancestors(paths: list[str]) -> list[str]:
    out: set[str] = set()
    for p in paths:
        cur = os.path.dirname(p.rstrip("/"))
        while cur and cur != "/":
            out.add(cur)
            cur = os.path.dirname(cur)
    return sorted(out)


def walk_folders(home: str, run_dir: str, deny_rw: list[str]) -> list[str]:
    """The run's ancestors that may be opened: never the home or anything in it, and never a closed
    folder (or anything in one) other than the innermost one that holds the run (its runs root)."""
    run_dir = os.path.realpath(run_dir)
    tops = [os.path.realpath(d) for d in deny_rw]
    inner = max((d for d in tops if run_dir.startswith(d.rstrip("/") + "/")), key=len, default=None)
    within = lambda a, d: a == d or a.startswith(d.rstrip("/") + "/")  # noqa: E731
    return [a for a in _ancestors([run_dir])
            if not within(a, os.path.realpath(home)) and not any(within(a, d) for d in tops if d != inner)]


def render(*, home: str, run_dir: str, claude_bin: str | None, allow_ro: list[str],
           allow_rw: list[str], deny_rw: list[str], deny_exec_regex: list[str],
           deny_exec_subpath: list[str], allow_exec: list[str] | None = None,
           deny_ports: set[int] | None = None) -> str:
    tmpl = Path(harness_root(), "sandbox", "arm.sb.tmpl").read_text()
    home, run_dir = os.path.realpath(home), os.path.realpath(run_dir)
    allow_exec = [os.path.realpath(p) for p in (allow_exec or [])]
    if claude_bin:
        allow_exec.append(os.path.realpath(claude_bin))
        allow_ro = list(allow_ro) + [os.path.realpath(claude_bin)]

    def lines(rule: str, paths: list[str], kind: str = "subpath") -> str:
        return "\n".join(f'({rule} ({kind} "{_q(os.path.realpath(p))}"))' for p in paths) or ";; (none)"

    ancestors = _ancestors([run_dir] + allow_ro + allow_rw)
    subs = {
        "@HOME@": _q(home),
        "@RUN_RE@": _q_regex(re_escape(run_dir)),
        "@RUN@": _q(run_dir),
        "@DENY_RW@": lines("deny file-read* file-write*", deny_rw),
        "@DENY_TOPS@": lines("allow file-read-metadata", deny_rw, "literal"),
        "@ALLOW_RO@": lines("allow file-read*", allow_ro),
        "@ALLOW_RW@": lines("allow file-read* file-write*", allow_rw),
        "@ANCESTORS@": lines("allow file-read-metadata", ancestors, "literal"),
        "@ALLOW_WALK@": lines("allow file-read-data", walk_folders(home, run_dir, deny_rw), "literal"),
        "@ALLOW_EXEC@": lines("allow process-exec*", allow_exec, "literal"),
        "@DENY_PORTS@": deny_ports_rules(set(deny_ports or ()) | ALWAYS_DENY_PORTS),
        "@DENY_EXEC@": "\n".join(
            [f'(deny process-exec* (regex #"{_q_regex(r)}"))' for r in deny_exec_regex]
            + [f'(deny process-exec* (subpath "{_q(os.path.realpath(p))}"))' for p in deny_exec_subpath]),
    }
    out = tmpl
    for k, v in subs.items():
        out = out.replace(k, v)
    return out


def _q_regex(r: str) -> str:
    if '"' in r:
        raise ValueError(f"regex not allowed in a sandbox profile: {r!r}")
    return r


def re_escape(path: str) -> str:
    """A literal path as a profile regex (POSIX extended)."""
    return re.sub(r"([.^$|?*+()\[\]{}\\])", r"\\\1", path)


def configured_deny_ports(cfg: dict) -> set[int]:
    sb = cfg.get("sandbox", {})
    return {int(p) for p in list(sb.get("extra_deny_ports", [])) + list(sb.get("deny_ports", []))}


def profile_for_run(cfg: dict, run_dir: str, extra_allow_rw: list[str] | None = None,
                    deny_ports: set[int] | None = None) -> str:
    """Build the profile for one run from the private config. Closed ports: those listening now (read
    here unless the caller passes them; a failed read raises ListenerCheckError), the debugger and phone
    bridge ports (ALWAYS_DENY_PORTS), and sandbox.extra_deny_ports."""
    paths = cfg["paths"]
    sb = cfg.get("sandbox", {})
    home = os.path.realpath(os.path.expanduser("~"))
    deny_rw = [
        "/private/tmp", "/private/var/tmp",
        darwin_user_dir("DARWIN_USER_TEMP_DIR"),
        paths.get("runs_root"), paths.get("work_dir"),
    ] + [expand(p) for p in sb.get("deny_rw", [])]
    allow_ro = [paths.get("gomodcache")] + [expand(p) for p in sb.get("allow_ro", [])]
    allow_rw = [expand(p) for p in sb.get("allow_rw", [])] + list(extra_allow_rw or [])
    return render(
        home=home,
        run_dir=run_dir,
        claude_bin=cfg.get("claude", {}).get("bin"),
        allow_ro=[p for p in allow_ro if p],
        allow_rw=[p for p in allow_rw if p],
        deny_rw=[p for p in deny_rw if p],
        deny_exec_regex=GENERIC_DENY_EXEC_REGEX + list(sb.get("deny_exec_regex", [])),
        deny_exec_subpath=[expand(p) for p in sb.get("deny_exec_subpath", [])],
        allow_exec=[expand(p) for p in sb.get("allow_exec", [])],
        deny_ports=(listening_ports()[0] if deny_ports is None else set(deny_ports))
        | configured_deny_ports(cfg) | ALWAYS_DENY_PORTS,
    )
