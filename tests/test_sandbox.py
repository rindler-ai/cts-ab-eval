import os
import subprocess
import tempfile
import unittest

from ctsab import sandbox

NETSTAT = """Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)
tcp4       0      0  127.0.0.1.9222         *.*                    LISTEN
tcp46      0      0  *.5432                 *.*                    LISTEN
tcp6       0      0  ::1.6379               *.*                    LISTEN
tcp4       0      0  192.168.1.20.8080      *.*                    LISTEN
tcp4       0      0  127.0.0.1.50000        127.0.0.1.443          ESTABLISHED
"""
LSOF = "p100\ncGoogle Chrome\nn127.0.0.1:9222\np200\ncpostgres\nn*:5432\np300\ncnode\nn[::1]:9230\n"
ARGS = {100: "/Applications/Chrome --remote-debugging-port=9222", 200: "postgres -D x", 300: "node --inspect=9230 app.js"}


class SandboxTest(unittest.TestCase):
    def test_listeners_on_loopback_or_any(self):
        self.assertEqual(sandbox.parse_netstat(NETSTAT), {9222, 5432, 6379})
        self.assertEqual(set(sandbox.parse_lsof(LSOF)), {9222, 5432, 9230})

    def test_debuggers_named(self):
        ports = sandbox.parse_netstat(NETSTAT) | set(sandbox.parse_lsof(LSOF))
        found = sandbox.debugger_listeners(ports, sandbox.parse_lsof(LSOF), args_of=ARGS.get)
        self.assertEqual([d["port"] for d in found], [9222, 9230])
        self.assertEqual(found[0]["commands"], ["Google Chrome"])

    def test_walk_opens_only_the_runs_own_ancestors(self):
        w = sandbox.walk_folders("/Users/me", "/Users/Shared/agentwork/abc123",
                                 ["/private/tmp", "/private/var/folders/x/T", "/Users/Shared/agentwork", "/Users/me/work"])
        self.assertEqual(w, ["/Users", "/Users/Shared", "/Users/Shared/agentwork"])
        # a run inside the temp folder never opens the temp folder; a run under the home never opens the home
        w = sandbox.walk_folders("/Users/me", "/private/var/folders/x/T/it/runs/abc123",
                                 ["/private/tmp", "/private/var/folders/x/T", "/private/var/folders/x/T/it/runs"])
        self.assertEqual(w, ["/private", "/private/var", "/private/var/folders", "/private/var/folders/x"])
        self.assertEqual(sandbox.walk_folders("/Users/me", "/Users/me/agentwork/abc123", ["/Users/me/agentwork"]),
                         ["/Users"])

    def test_driver_refuses_while_a_debugger_listens(self):
        from unittest import mock
        from ctsab import driver, repo_setup
        owners = {9222: {(100, "Google Chrome")}, 5432: {(200, "postgres")}}
        with mock.patch.object(sandbox, "listening_ports", return_value=({9222, 5432}, owners)), \
                mock.patch.object(sandbox, "_run", side_effect=lambda cmd: ARGS.get(int(cmd[-1]), "")):
            with self.assertRaisesRegex(repo_setup.SetupError, "port 9222: Google Chrome"):
                driver.refuse_debuggers({})
            self.assertEqual(driver.refuse_debuggers({"sandbox": {"refuse_debugger_listeners": False}}), {9222, 5432})
        with mock.patch.object(sandbox, "listening_ports", return_value=({5432}, {5432: {(200, "postgres")}})), \
                mock.patch.object(sandbox, "_run", side_effect=lambda cmd: ARGS.get(int(cmd[-1]), "")):
            self.assertEqual(driver.refuse_debuggers({}), {5432})

    def test_profile_rules(self):
        with tempfile.TemporaryDirectory() as d:
            run = os.path.join(d, "run")
            os.makedirs(run)
            cfg = {"paths": {"runs_root": d, "work_dir": os.path.join(d, "w"), "gomodcache": None}}
            prof = sandbox.profile_for_run(cfg, run, deny_ports={5432, 9222})
        for rule in ('(deny network-outbound (remote ip "localhost:5432"))',
                     '(deny network-outbound (remote ip "localhost:9222"))',
                     '(deny signal)', '(allow signal (target same-sandbox))',
                     '(global-name "com.apple.windowserver.active")'):
            self.assertIn(rule, prof)
        allow_dev = prof[prof.index('(allow file-write*\n  (literal "/dev/null")'):]
        allow_dev = allow_dev[:allow_dev.index("))") + 2]
        self.assertNotIn("ttys", allow_dev, "no terminal device is writable")
        self.assertIn('(deny file-read* file-write* (regex #"^/dev/ttys[0-9]+$")', prof)
        # each port deny comes after the localhost allow (Seatbelt applies the last matching rule)
        self.assertLess(prof.index('(allow network-outbound (remote ip "localhost:*"))'),
                        prof.index('localhost:5432'))
        self.assertLess(prof.index("(deny signal)"), prof.index("(allow signal (target same-sandbox))"))

    def test_settings_and_hook_files_read_only(self):
        """No settings file the CLI reads can be written (disableAllHooks), and the config folder cannot move."""
        import re
        with tempfile.TemporaryDirectory() as d:
            run = os.path.join(d, "run.1")                   # a dot: the regex must escape it
            os.makedirs(run)
            cfg = {"paths": {"runs_root": d, "work_dir": os.path.join(d, "w"), "gomodcache": None}}
            prof = sandbox.profile_for_run(cfg, run, deny_ports=set())
            r = os.path.realpath(run)
        block = prof[prof.index("(deny file-write*\n  (subpath"):]
        block = block[:block.index("))\n") + 2]
        for rule in (f'(subpath "{r}/config/hooks")', f'(literal "{r}/config")', f'(literal "{r}/config/mcp.json")',
                     f'(literal "{r}/repo/.claude/settings.json")', f'(literal "{r}/repo/.claude/settings.local.json")'):
            self.assertIn(rule, block)
        rx = re.search(r'\(regex #"([^"]+)"\)', block).group(1)
        for p in ("settings.json", "settings.local.json", "guard-settings.json", "managed-settings.json"):
            self.assertRegex(f"{r}/config/{p}", rx)
        for p in (".claude.json", "projects/settings.json", "hooks2/x"):
            self.assertNotRegex(f"{r}/config/{p}", rx)
        self.assertNotRegex(f"{r[:-2]}x1/config/settings.json", rx)          # the dot is literal
        # the denies come after the run's own allow (Seatbelt applies the last matching rule)
        self.assertLess(prof.index(f'(allow file-read* file-write* (subpath "{r}"))'), prof.index(block))

    def test_listener_check_fails_closed(self):
        """An error, a timeout, or a netstat that prints nothing never reads as 'no listeners'."""
        from unittest import mock
        ok_ns = subprocess.CompletedProcess([], 0, NETSTAT, "")
        ok_lsof = subprocess.CompletedProcess([], 0, LSOF, "")

        def fake(*answers):
            it = iter(answers)

            def run(cmd, **kw):
                a = next(it)
                if isinstance(a, BaseException):
                    raise a
                return a
            return run
        cases = {
            "netstat timed out": [subprocess.TimeoutExpired("netstat", 30)],
            "netstat could not run": [OSError("no such file")],
            "netstat exited 1": [subprocess.CompletedProcess([], 1, "", "sysctl: denied")],
            "no connection table": [subprocess.CompletedProcess([], 0, "", "")],          # what a blocked netstat prints
            "lsof timed out": [ok_ns, subprocess.TimeoutExpired("lsof", 60)],
            "lsof exited 1": [ok_ns, subprocess.CompletedProcess([], 1, "", "lsof: can't read kernel memory")],
            "lsof exited 2": [ok_ns, subprocess.CompletedProcess([], 2, "", "")],
        }
        for want, answers in cases.items():
            with self.subTest(case=want), mock.patch.object(sandbox.subprocess, "run", side_effect=fake(*answers)):
                with self.assertRaisesRegex(sandbox.ListenerCheckError, want):
                    sandbox.listening_ports()
        with mock.patch.object(sandbox.subprocess, "run", side_effect=fake(ok_ns, ok_lsof)):
            self.assertEqual(sandbox.listening_ports()[0], {9222, 5432, 6379, 9230})
        quiet = subprocess.CompletedProcess([], 1, "", "")                                  # lsof: nothing of ours listens
        with mock.patch.object(sandbox.subprocess, "run", side_effect=fake(ok_ns, quiet)):
            self.assertEqual(sandbox.listening_ports()[0], {9222, 5432, 6379})

    def test_driver_and_grader_refuse_when_the_check_fails(self):
        from unittest import mock
        from ctsab import driver, oracle, repo_setup
        err = sandbox.ListenerCheckError("netstat timed out after 30s")
        with mock.patch.object(sandbox, "listening_ports", side_effect=err):
            with self.assertRaisesRegex(repo_setup.SetupError, "listener check failed.*not starting"):
                driver.refuse_debuggers({})
            with tempfile.TemporaryDirectory() as d:
                cfg = {"paths": {"runs_root": d, "archive_dir": d, "oracle_gocache": os.path.join(d, "gc"),
                                 "gomodcache": os.path.join(d, "mc")}}
                run = driver.Run(cfg, "abc123")
                with mock.patch.object(oracle, "box_gate", return_value=(0, "ok")), \
                        mock.patch.object(oracle, "overlay", side_effect=AssertionError("tree touched")):
                    g = oracle.grade_run(cfg, {}, run, "0" * 40)
        self.assertEqual(g["status"], "pending")
        self.assertIn("listener check failed", g["reason"])

    def test_debugger_and_configured_ports_always_closed(self):
        with tempfile.TemporaryDirectory() as d:
            run = os.path.join(d, "run")
            os.makedirs(run)
            cfg = {"paths": {"runs_root": d, "work_dir": os.path.join(d, "w"), "gomodcache": None},
                   "sandbox": {"extra_deny_ports": [7000, "8123"]}}
            prof = sandbox.profile_for_run(cfg, run, deny_ports=set())        # nothing listening at render time
            bare = sandbox.render(home=d, run_dir=run, claude_bin=None, allow_ro=[], allow_rw=[], deny_rw=[],
                                  deny_exec_regex=[], deny_exec_subpath=[])
        for port in (9222, 9229, 5037, 7000, 8123):
            self.assertIn(f'(deny network-outbound (remote ip "localhost:{port}"))', prof)
        for port in (9222, 9229, 5037):
            self.assertIn(f'(deny network-outbound (remote ip "localhost:{port}"))', bare)

    def test_profile_compiles(self):
        """sandbox-exec accepts the rendered profile (a run of /usr/bin/true under it)."""
        with tempfile.TemporaryDirectory() as d:
            run = os.path.realpath(os.path.join(d, "run"))
            os.makedirs(run)
            cfg = {"paths": {"runs_root": os.path.realpath(d), "work_dir": os.path.join(os.path.realpath(d), "w"),
                             "gomodcache": None}}
            prof = os.path.join(run, "p.sb")
            open(prof, "w").write(sandbox.profile_for_run(cfg, run, deny_ports={5432}))
            p = subprocess.run(["/usr/bin/sandbox-exec", "-f", prof, "/usr/bin/true"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
