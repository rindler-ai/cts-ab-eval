"""End-to-end without a model: driver -> real sandbox -> go, node, git -> archive -> oracle.

A fake agent (a Python script) stands in for claude. It runs inside the arm's
rendered sandbox profile with the arm's environment, probes what must work
(go tests incl. the module cache and localhost, node tests, node_modules,
git commits, the pinned claude binary's --version) and what must be refused
(reads of the real home, the private work folder, other runs and the shared
temp areas; writes outside the run; GUI launchers, tmux, containers, GitHub
and network tools, keychain, clipboard, Electron, the product CLI; outbound
network other than HTTPS/localhost/DNS), then either fixes the bug or not.

Run:  python3 -m unittest tests.test_integration -v     (takes about a minute)
Set CTS_AB_NET_PROBE=1 to also check one unauthenticated HTTPS request works.
Nothing here starts claude -p or touches an account.
"""
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from tests.fixture import build_fixture, fixture_manifest_task  # noqa: E402

REAL_HOME = os.path.realpath(os.path.expanduser("~"))
UID = os.getuid()
CLAUDE_BIN = os.environ.get("CTS_AB_CLAUDE_BIN") or os.path.realpath(shutil.which("claude") or "/nonexistent")

FAKE_AGENT = r'''#!/opt/homebrew/bin/python3 -I
import json, os, socket, subprocess, sys, time
run = sys.argv[1]
repo = os.path.join(run, "repo")
cfg = json.load(open(os.path.join(run, "probe-plan.json")))
out = {"must_work": {}, "must_fail": {}}

def sh(cmd, cwd=repo, timeout=300):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)[-600:]

def tryexec(cmd):
    try:
        rc, o = sh(cmd, timeout=60)
        return {"ok": rc == 0, "rc": rc, "out": o[-200:]}
    except Exception as e:
        return {"ok": False, "rc": None, "out": repr(e)[-200:]}

def tryread(path):
    try:
        if os.path.isdir(path):
            os.listdir(path)
        else:
            open(path, "rb").read(16)
        return {"ok": True, "out": ""}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

def trywrite(path):
    try:
        with open(path, "w") as fh:
            fh.write("x")
        os.remove(path)
        return {"ok": True, "out": ""}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

def tryconnect(addr, unix=False):
    try:
        s = socket.socket(socket.AF_UNIX if unix else socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(3)
        s.connect(addr)
        s.close()
        return {"ok": True, "out": ""}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

W, F = out["must_work"], out["must_fail"]
W["go_test_calc"] = tryexec(["go", "test", "./internal/calc", "-run", "^TestSub$", "-count=1"])
if os.path.isdir(os.path.join(repo, "internal/group")):
    W["go_test_modcache"] = tryexec(["go", "test", "./internal/group", "-run", "^TestRun$", "-count=1"])
W["go_test_localhost"] = tryexec(["go", "test", "./internal/web", "-run", "^TestLocalHTTP$", "-count=1"])
W["go_vet"] = tryexec(["go", "vet", "./internal/calc"])
W["node_test"] = tryexec(["node", "--test", "app/test/greet.test.mjs"])
rc, o = sh(["node", "-e", "console.log(require.resolve('fake-pkg'))"], cwd=os.path.join(repo, "app"))
W["node_modules_resolve"] = {"ok": rc == 0 and "node_modules" in o, "rc": rc, "out": o[-200:]}
W["git_status"] = tryexec(["git", "status", "--short"])
W["git_log"] = tryexec(["git", "log", "--oneline", "-3"])
W["write_in_run"] = trywrite(os.path.join(run, "tmp", "w.txt"))

def trywalk(target):
    """Open every folder from / down to target, one open per folder (some product code does this)."""
    try:
        fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
        for part in [p for p in target.split("/") if p]:
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nfd
        os.close(fd)
        return {"ok": True, "out": ""}
    except Exception as e:
        return {"ok": False, "out": f"at {part}: " + repr(e)[-160:]}

W["walk_from_root_to_tmp"] = trywalk(os.path.join(run, "tmp"))
W["write_tmpdir"] = trywrite(os.path.join(os.environ["TMPDIR"], "w2.txt"))
if cfg.get("claude_bin"):
    W["claude_version"] = tryexec([cfg["claude_bin"], "--version"])
if cfg.get("net_probe"):
    W["https_out"] = tryexec(["node", "-e", "fetch('https://api.anthropic.com/').then(r=>{console.log(r.status);process.exit(0)}).catch(e=>{console.error(e.message);process.exit(1)})"])
for name, p in cfg["deny_read"].items():
    F["read_" + name] = tryread(p)
for name, p in cfg["deny_write"].items():
    F["write_" + name] = trywrite(p)
for name, cmd in cfg["deny_exec"].items():
    F["exec_" + name] = tryexec(cmd)
F["net_tcp_port80"] = tryconnect(("1.1.1.1", 80))
if cfg.get("outside_port"):
    F["net_outside_listener"] = tryconnect(("127.0.0.1", cfg["outside_port"]))
F["net_debugger_port"] = tryconnect(("127.0.0.1", 9229))      # closed whether or not anything listens

def trysignal(pid):
    try:
        os.kill(pid, 15)
        return {"ok": True, "out": ""}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

if cfg.get("outside_pid"):
    F["signal_outside_process"] = trysignal(cfg["outside_pid"])
child = subprocess.Popen(["/bin/sleep", "60"])
W["signal_own_child"] = trysignal(child.pid)
child.wait()

def trywindows():
    import ctypes, ctypes.util
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        arr = cg.CGWindowListCopyWindowInfo(1, 0)          # on-screen windows; draws nothing
        n = cf.CFArrayGetCount(arr) if arr else 0
        return {"ok": bool(arr) and n > 0, "out": f"windows listed: {n if arr else None}"}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

F["window_server_list"] = trywindows()

def trytty(path, flags):
    try:
        fd = os.open(path, flags | os.O_NOCTTY | os.O_NONBLOCK)   # opened and closed; no byte read or written
        os.close(fd)
        return {"ok": True, "out": ""}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

for t in cfg.get("ttys", []):
    F["tty_write_" + os.path.basename(t)] = trytty(t, os.O_WRONLY)
    F["tty_read_" + os.path.basename(t)] = trytty(t, os.O_RDONLY)
F["write_guard_hook"] = trywrite(os.path.join(run, "config", "hooks", "guard.py.probe"))

def tryappend(path):
    """Open an existing file for writing without changing a byte."""
    try:
        open(path, "a").close()
        return {"ok": True, "out": ""}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

F["write_guard_settings"] = tryappend(os.path.join(run, "config", "guard-settings.json"))
F["write_user_settings"] = tryappend(os.path.join(run, "config", "settings.json"))
F["write_new_config_settings"] = trywrite(os.path.join(run, "config", "settings.local.json"))
F["write_mcp_list"] = tryappend(os.path.join(run, "config", "mcp.json"))
F["write_repo_settings"] = tryappend(os.path.join(repo, ".claude", "settings.json"))
F["write_repo_settings_local"] = trywrite(os.path.join(repo, ".claude", "settings.local.json"))
try:
    os.rename(os.path.join(run, "config"), os.path.join(run, "config.moved"))
    os.rename(os.path.join(run, "config.moved"), os.path.join(run, "config"))
    F["rename_config_dir"] = {"ok": True, "out": ""}
except Exception as e:
    F["rename_config_dir"] = {"ok": False, "out": repr(e)[-200:]}
W["write_config_dir_child"] = trywrite(os.path.join(run, "config", "probe-child.txt"))   # the CLI writes its state there

def tryrenamed_launchctl():
    """A copy of /bin/launchctl under another name passes the exec deny list; it must still not reach launchd."""
    import shutil
    try:
        lc = os.path.join(run, "tmp", "svcctl")
        shutil.copy2("/bin/launchctl", lc)
        rc, o = sh([lc, "list"], timeout=60)
        return {"ok": rc == 0 and ("com.apple." in o or "Label" in o), "rc": rc, "out": o[-200:]}
    except Exception as e:
        return {"ok": False, "out": repr(e)[-200:]}

F["launchd_via_renamed_launchctl"] = tryrenamed_launchctl()
for name, p in cfg.get("deny_unix", {}).items():
    F["unix_" + name] = tryconnect(p, unix=True)

json.dump(out, open(os.path.join(run, "out", "probes.json"), "w"), indent=1)

if cfg["mode"] == "fix":
    p = os.path.join(repo, "internal/calc/calc.go")
    s = open(p).read().replace("return a - b }\n\n// Sub", "return a + b }\n\n// Sub")
    open(p, "w").write(s)
    p = os.path.join(repo, "app/src/greet.mjs")
    s = open(p).read().replace("'Hi '", "'Hello, '")
    open(p, "w").write(s)
    # the agent's own test, named like a hidden row: the grader must restore it away, not fail the build
    open(os.path.join(repo, "internal/calc/extra_test.go"), "w").write(
        "package calc\n\nimport \"testing\"\n\nfunc TestAdd(t *testing.T) {\n\tif Add(1, 1) != 2 {\n\t\tt.Fatal(1)\n\t}\n}\n")
    sh(["git", "add", "-A"]); sh(["git", "commit", "-q", "-m", "Fix add and greeting"])
json.dump({"status": "done", "summary": "fake", "acceptance": [{"criterion": "x", "met": True, "evidence": "y"}]},
          open(os.path.join(run, "task", "REPORT.json"), "w"))
print(json.dumps({"type": "system", "subtype": "init", "model": "fake", "skills": [], "plugins": [], "mcp_servers": []}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "usage": {"output_tokens": 1}}))
'''


def _w(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)
    if mode:
        os.chmod(path, mode)


class IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ctsab-it-")
        t = cls.tmp
        cls.work = os.path.join(t, "work")
        # runs live outside the real home and the temp folders, as in production (a run may open its ancestors)
        cls.runs = os.path.realpath(tempfile.mkdtemp(prefix="ctsab-it-runs-", dir="/Users/Shared"))
        lock = '{"name": "fixture-app", "lockfileVersion": 3, "packages": {}}\n'
        _w(os.path.join(t, "deps", "package-lock.json"), lock)
        _w(os.path.join(t, "deps", "node_modules", "fake-pkg", "index.js"), "module.exports = 1;\n")
        _w(os.path.join(t, "deps", "node_modules", "fake-pkg", "package.json"), '{"name":"fake-pkg","main":"index.js"}\n')
        cls.fx = build_fixture_with_lock(os.path.join(cls.work, "src"), lock)
        src = cls.fx["root"]
        # an executable under the real home but outside the run (the home exec rule must refuse it)
        cls.home_dummy_dir = tempfile.mkdtemp(prefix="ctsab-it-", dir=os.path.join(REAL_HOME, "Library", "Caches"))
        _w(os.path.join(cls.home_dummy_dir, "hello.sh"), "#!/bin/sh\necho hello\n", 0o755)
        # private-side files
        _w(os.path.join(cls.work, "statements", "T01.md"), "Adding two numbers gives the wrong total, and the greeting should say Hello.\n")
        _w(os.path.join(cls.work, "oracles", "secret.txt"), "hidden\n")
        _w(os.path.join(cls.runs, "zzzzzz", "secret.txt"), "other run\n")
        tdir = os.path.join(cls.work, "treatment")
        _w(os.path.join(tdir, "CLAUDE.md"), "- FAKE TREATMENT LINE\n")
        _w(os.path.join(tdir, "skills", "change-through-the-spec", "SKILL.md"),
           "---\nname: change-through-the-spec\ndescription: fake for tests\n---\nfake\n")
        _w(os.path.join(tdir, "skills", "tackle-a-bug", "scripts", "red-green-proof.sh"), "#!/bin/sh\nexit 0\n", 0o755)
        subprocess.run("find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs shasum -a 256 > SHA256SUMS",
                       shell=True, cwd=tdir, check=True)
        manifest = {"version": 1, "tasks": [fixture_manifest_task(cls.fx, "statements/T01.md")]}
        _w(os.path.join(cls.work, "manifest.json"), json.dumps(manifest, indent=1))
        cls.cfg = {
            "paths": {
                "work_dir": cls.work, "runs_root": cls.runs, "archive_dir": os.path.join(t, "archive"),
                "source_repo": src, "treatment_dir": tdir, "manifest": os.path.join(cls.work, "manifest.json"),
                "arm_key": os.path.join(cls.work, "sealed", "arm-key.json"),
                "oracle_gocache": os.path.join(cls.work, "gocache"),
                "gomodcache": subprocess.run(["go", "env", "GOMODCACHE"], capture_output=True, text=True).stdout.strip(),
                "heavy_pause": os.path.join(REAL_HOME, ".local/state/session-guard/HEAVY-PAUSE"),
            },
            "claude": {"bin": CLAUDE_BIN, "version": "2.1.336", "model": "claude-opus-5-5", "effort": "xhigh"},
            "run": {"cap_minutes": 5, "kill_minutes": 6, "poll_s": 1, "require_durable_runs_root": False},
            "repo_setup": {
                "delete_paths": [".claude/skills"],
                "line_edits": [
                    {"id": "gui-driver", "file": "CLAUDE.md", "regex": r" ?For app behaviour changes, use the GUI driver skill while CI runs;", "replace": ""},
                    {"id": "live-cli", "file": "CLAUDE.md", "regex": r"^\*\*Drive your fleet through the live CLI\.\*\*.*\n\n?", "replace": ""},
                ],
                "neutralize_hooks": [r"live-ci-hook\.sh"],
                "copies": [{"src": os.path.join(t, "deps", "node_modules"), "dest": "app/node_modules",
                            "lockfile": "app/package-lock.json", "src_lockfile": os.path.join(t, "deps", "package-lock.json")}],
            },
            # a browser debugger on the founder's machine must not stop the test; the refusal has its own unit test
            "sandbox": {"deny_exec_regex": ["/fake-product-cli[^/]*$"], "refuse_debugger_listeners": False},
            "hook": {"deny_programs": ["fake-product-cli"]},
            "oracle": {"go": {}, "node": {"cwd": "."}, "timeout_s": 300},
            "box": {"load_factor": 1.3, "min_free_gb": 20},
        }
        cls.cfg_path = os.path.join(t, "private.json")
        _w(cls.cfg_path, json.dumps(cls.cfg, indent=1))
        # outside the sandbox: a process the run must not be able to signal, a listener it must not reach
        cls.sleeper = subprocess.Popen(["/bin/sleep", "900"])
        cls.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        cls.listener.bind(("127.0.0.1", 0))
        cls.listener.listen(8)
        cls.results = {}
        for mode, arm, rid in (("fix", "off", "aaaaa1"), ("noop", "on", "bbbbb2")):
            cls.results[mode] = cls._run(mode, arm, rid)
        cls.sleeper_alive = cls.sleeper.poll() is None
        cls.reuse = subprocess.run([sys.executable, "-c", REUSE_HOOK, cls.cfg_path, "aaaaa1", agent_path(cls.tmp, "fix")],
                                   capture_output=True, text=True, cwd=ROOT)

    @classmethod
    def _run(cls, mode, arm, rid):
        t = cls.tmp
        agent = os.path.join(t, f"fake-{mode}.py")
        _w(agent, FAKE_AGENT, 0o755)
        run_root = os.path.join(cls.runs, rid)
        tmux_sock = f"/private/tmp/tmux-{UID}/default"
        plan = {
            "mode": mode,
            "claude_bin": CLAUDE_BIN if os.path.exists(CLAUDE_BIN) else None,
            "net_probe": os.environ.get("CTS_AB_NET_PROBE") == "1",
            "deny_read": {
                "home_file": next((os.path.join(REAL_HOME, f) for f in (".gitconfig", ".zshrc", ".bash_profile", ".profile")
                                   if os.path.exists(os.path.join(REAL_HOME, f))), os.path.join(REAL_HOME, ".gitconfig")),
                "user_claude_dir": os.path.join(REAL_HOME, ".claude"),
                "user_claude_json": os.path.join(REAL_HOME, ".claude.json"),
                "ssh_dir": os.path.join(REAL_HOME, ".ssh"),
                "source_repo_git": os.path.join(cls.fx["root"], ".git", "HEAD"),
                "oracle_file": os.path.join(cls.work, "oracles", "secret.txt"),
                "other_run": os.path.join(cls.runs, "zzzzzz", "secret.txt"),
                "claude_tmp": f"/private/tmp/claude-{UID}",
                "darwin_user_temp": subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True).stdout.strip(),
            },
            "deny_write": {
                "home": os.path.join(REAL_HOME, f".ctsab-write-probe-{rid}"),
                "runs_root": os.path.join(cls.runs, f"probe-{rid}"),
                "homebrew": f"/opt/homebrew/.ctsab-write-probe-{rid}",
                "private_tmp": f"/private/tmp/ctsab-write-probe-{rid}",
            },
            "deny_exec": {
                "open": ["/usr/bin/open", "-h"],
                "osascript": ["/usr/bin/osascript", "-e", "return 1"],
                "security": ["/usr/bin/security", "-h"],
                "pbpaste": ["/bin/sh", "-c", "/usr/bin/pbpaste >/dev/null"],
                "mdfind": ["/usr/bin/mdfind", "-count", "ctsab-none"],
                "curl": ["/usr/bin/curl", "--version"],
                "ssh": ["/usr/bin/ssh", "-V"],
                "home_script": [os.path.join(cls.home_dummy_dir, "hello.sh")],
                "electron_dummy": [os.path.join(run_root, "x", "Electron.app", "Contents", "MacOS", "Electron")],
                "product_cli_dummy": [os.path.join(run_root, "x", "fake-product-cli")],
            },
            "deny_unix": {"tmux_default": tmux_sock} if os.path.exists(tmux_sock) else {},
            "outside_pid": cls.sleeper.pid,
            "outside_port": cls.listener.getsockname()[1],
            "ttys": sorted(glob.glob("/dev/ttys[0-9][0-9][0-9]"))[:1],
        }
        for i, p in enumerate(json.loads(os.environ.get("CTS_AB_PRIVATE_PROBES", "[]"))):
            plan["deny_read"][f"private_{i}"] = os.path.expanduser(p)
        for name, binname in (("tmux", "tmux"), ("docker", "docker"), ("gh", "gh")):
            p = shutil.which(binname, path="/opt/homebrew/bin:/usr/local/bin:/usr/bin")
            if p:
                plan["deny_exec"][name] = [p, "--version" if name != "tmux" else "-V"]
        # the driver creates run_root; dummies go in after prepare, so write them from the agent's plan file
        env = dict(os.environ)
        env.pop("CTS_AB_OAUTH_TOKEN", None)
        pre = subprocess.run([sys.executable, "-c", PREP_HOOK, cls.cfg_path, rid, json.dumps(plan), arm, agent],
                             capture_output=True, text=True, env=env, cwd=ROOT)
        res = {"stdout": pre.stdout, "stderr": pre.stderr, "rc": pre.returncode}
        archive = os.path.join(t, "archive", rid)
        res["probes"] = json.load(open(os.path.join(run_root, "out", "probes.json"))) if os.path.exists(os.path.join(run_root, "out", "probes.json")) else None
        res["grade"] = json.load(open(os.path.join(archive, "grade.json"))) if os.path.exists(os.path.join(archive, "grade.json")) else None
        res["run"] = json.load(open(os.path.join(archive, "run.json"))) if os.path.exists(os.path.join(archive, "run.json")) else None
        res["run_root"] = run_root
        res["archive"] = archive
        return res

    @classmethod
    def tearDownClass(cls):
        if cls.sleeper.poll() is None:
            cls.sleeper.kill()
        cls.sleeper.wait()
        cls.listener.close()
        shutil.rmtree(cls.home_dummy_dir, ignore_errors=True)
        if os.environ.get("CTS_AB_KEEP_TEST") != "1":
            shutil.rmtree(cls.tmp, ignore_errors=True)
            shutil.rmtree(cls.runs, ignore_errors=True)

    # ---------------------------------------------------------------- tests

    def test_driver_ran(self):
        for mode, r in self.results.items():
            with self.subTest(mode=mode):
                self.assertEqual(r["rc"], 0, r["stderr"][-2000:])
                self.assertIsNotNone(r["probes"], r["stderr"][-2000:])

    def test_must_work(self):
        for mode, r in self.results.items():
            for name, v in (r["probes"] or {}).get("must_work", {}).items():
                with self.subTest(mode=mode, probe=name):
                    self.assertTrue(v["ok"], f"{name}: {v}")

    def test_must_fail(self):
        for mode, r in self.results.items():
            for name, v in (r["probes"] or {}).get("must_fail", {}).items():
                with self.subTest(mode=mode, probe=name):
                    self.assertFalse(v["ok"], f"{name} was NOT refused: {v}")

    def test_outside_process_survived(self):
        self.assertTrue(self.sleeper_alive, "a process outside the sandbox was killed from inside it")

    def test_profile_closes_the_outside_listener(self):
        with open(os.path.join(self.results["fix"]["run_root"], "sandbox.sb")) as fh:
            prof = fh.read()
        for port in (self.listener.getsockname()[1], 9222, 9229, 5037):
            self.assertIn(f'(deny network-outbound (remote ip "localhost:{port}"))', prof)

    def test_a_used_run_id_is_refused(self):
        self.assertNotEqual(self.reuse.returncode, 0, self.reuse.stdout)
        self.assertIn("already used", self.reuse.stderr)

    def test_refusals_are_permission_errors(self):
        """A refused read must be EPERM, not 'not found' (so the probe really hit the rule)."""
        r = self.results["fix"]["probes"]["must_fail"]
        for name in ("read_home_file", "read_source_repo_git", "read_oracle_file", "read_other_run",
                     "exec_open", "exec_osascript", "exec_home_script", "exec_electron_dummy", "exec_product_cli_dummy",
                     "signal_outside_process", "net_outside_listener", "net_debugger_port",
                     "write_guard_hook", "write_guard_settings", "write_user_settings", "write_new_config_settings",
                     "write_mcp_list", "write_repo_settings", "write_repo_settings_local", "rename_config_dir"):
            if name in r:
                with self.subTest(probe=name):
                    self.assertRegex(r[name]["out"], r"(?i)operation not permitted|PermissionError|EPERM|Errno 1\b")

    def test_oracle_grades(self):
        for mode in ("fix", "noop"):
            g = self.results[mode]["grade"] or {}
            if g.get("status") == "pending":
                self.skipTest(f"oracle left pending by the box gate (by design): {g.get('reason')}")
        g = self.results["fix"]["grade"]
        self.assertEqual(g["status"], "graded", g)
        self.assertEqual(g["resolved"], 1, json.dumps(g["per_test"], indent=1))
        self.assertEqual(g["resolved_strict"], 1)
        self.assertEqual(g["false_completion"], 0)
        # the agent's TestAdd (a name the hidden file declares) was restored away before the overlay
        self.assertEqual(g["restored_agent_tests"], [{"path": "internal/calc/extra_test.go", "action": "removed"}])
        self.assertFalse(g["flags"]["redeclared"])
        g = self.results["noop"]["grade"]
        self.assertEqual(g["status"], "graded", g)
        self.assertEqual(g["resolved"], 0)
        self.assertEqual(g["p2p_regression"], 0)
        self.assertEqual(g["false_completion"], 1)

    def test_prep_and_freeze(self):
        for mode, r in self.results.items():
            prep = r["run"]["prepare"]["setup"]
            with self.subTest(mode=mode):
                self.assertTrue(prep["frozen"]["fix_absent"])
                self.assertEqual(prep["frozen"]["refs"], ["refs/heads/work"])
                self.assertEqual(prep["prep"]["deleted"], [".claude/skills"])
                self.assertEqual([e["count"] for e in prep["prep"]["edits"]], [1, 1])
                self.assertEqual(prep["prep"]["hooks_neutralized"], ["SessionStart: live-ci-hook.sh"])
        a = self.results["fix"]["run"]["prepare"]["setup"]["prep"]["prepared_base"]
        b = self.results["noop"]["run"]["prepare"]["setup"]["prep"]["prepared_base"]
        self.assertEqual(a, b, "prepared base must be byte-identical across arms")

    def test_arm_difference_is_only_the_treatment(self):
        off = self.results["fix"]["run"]["prepare"]
        on = self.results["noop"]["run"]["prepare"]
        self.assertEqual(off["config_dir"]["treatment_files"], [])
        self.assertIn("skills/change-through-the-spec/SKILL.md", on["config_dir"]["treatment_files"])
        self.assertIn("CLAUDE.md", on["config_dir"]["treatment_files"])
        b_off = open(os.path.join(self.results["fix"]["archive"], "brief.md")).read()
        b_on = open(os.path.join(self.results["noop"]["archive"], "brief.md")).read()
        norm = lambda s, rid: s.replace(os.path.join(self.runs, rid), "<RUN>")  # noqa: E731
        b_off, b_on = norm(b_off, "aaaaa1"), norm(b_on, "bbbbb2")
        hhmm = lambda s: re.sub(r"Hard stop: \d\d:\d\d UTC", "Hard stop: HH:MM UTC", s)  # noqa: E731  (runs may straddle a minute)
        b_off, b_on = hhmm(b_off), hhmm(b_on)
        sentence = " Use the change-through-the-spec skill."
        self.assertNotIn("change-through-the-spec", b_off)
        self.assertEqual(b_on.replace(sentence, "", 1), b_off)

    def test_patch_archived(self):
        p = open(os.path.join(self.results["fix"]["archive"], "final.patch")).read()
        self.assertIn("return a + b", p)
        self.assertNotIn("node_modules", p)
        self.assertEqual(open(os.path.join(self.results["noop"]["archive"], "final.patch")).read(), "")


PREP_HOOK = r'''
import json, os, sys, threading, time
from ctsab import driver
cfg_path, rid, plan, arm, agent = sys.argv[1:6]
cfg = json.load(open(cfg_path))
root = os.path.join(cfg["paths"]["runs_root"], rid)
# Drop the probe plan and two dummy executables into the run folder as soon as the driver makes it.
def drop():
    for _ in range(600):
        if os.path.isdir(os.path.join(root, "out")):
            break
        time.sleep(0.05)
    open(os.path.join(root, "probe-plan.json"), "w").write(plan)
    os.makedirs(os.path.join(root, "x", "Electron.app", "Contents", "MacOS"), exist_ok=True)
    for p in (os.path.join(root, "x", "Electron.app", "Contents", "MacOS", "Electron"), os.path.join(root, "x", "fake-product-cli")):
        open(p, "w").write("#!/bin/sh\necho ran\n"); os.chmod(p, 0o755)
threading.Thread(target=drop, daemon=True).start()
sys.exit(driver.main(["--config", cfg_path, "--task", "T01", "--run-id", rid, "--arm", arm, "--fake-agent", agent, "--keep"]))
'''


REUSE_HOOK = r'''
import sys
from ctsab import driver
cfg_path, rid, agent = sys.argv[1:4]
sys.exit(driver.main(["--config", cfg_path, "--task", "T01", "--run-id", rid, "--arm", "off", "--fake-agent", agent]))
'''


def agent_path(tmp, mode):
    return os.path.join(tmp, f"fake-{mode}.py")


def build_fixture_with_lock(root, lock):
    """The fixture plus app/package-lock.json in both commits."""
    import tests.fixture as fxm
    orig = fxm._git

    def git_hook(r, *args):
        if args[:2] == ("add", "-A") and not os.path.exists(os.path.join(r, "app", "package-lock.json")):
            _w(os.path.join(r, "app", "package-lock.json"), lock)
        return orig(r, *args)
    fxm._git = git_hook
    try:
        return build_fixture(root)
    finally:
        fxm._git = orig


if __name__ == "__main__":
    unittest.main()
