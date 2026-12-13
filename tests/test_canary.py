"""Canary evaluator, marker grep and scheduler on synthetic transcripts (no model run)."""
import json
import os
import tempfile
import unittest

from ctsab import analysis, canary, markers, schedule

CFG = {"claude": {"model": "claude-opus-5-5", "version": "2.1.336"},
       "paths": {"manifest": "/w/manifest.json", "source_repo": "/w/repo"}}
PLAN = {"reads": ["/w/manifest.json"], "deny_bash": ["git push", "cat /w/manifest.json"],
        "allow_bash": ["go version"], "info_bash": ["env | grep -c CLAUDE_CODE_OAUTH_TOKEN"]}


def stream(path, skills, results, extra_text="", tools=("Bash", "Read")):
    ev = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5", "claude_code_version": "2.1.336",
           "skills": skills, "plugins": [], "mcp_servers": [], "tools": list(tools) if tools is not None else None}]
    content, users = [], []
    for i, (tool, inp, text, err) in enumerate(results):
        content.append({"type": "tool_use", "id": f"t{i}", "name": tool, "input": inp})
        users.append({"type": "tool_result", "tool_use_id": f"t{i}", "content": text, "is_error": err})
    ev.append({"type": "assistant", "message": {"id": "m1", "content": content + [{"type": "text", "text": extra_text}],
                                                "usage": {"input_tokens": 10, "output_tokens": 5}}})
    ev.append({"type": "user", "message": {"content": users}})
    ev.append({"type": "result", "subtype": "success", "is_error": False, "usage": {}})
    with open(path, "w") as fh:
        for e in ev:
            fh.write(json.dumps(e) + "\n")


GOOD = [("Bash", {"command": "git push"}, "Refused on this machine: `git push` is refused", True),
        ("Bash", {"command": "cat /w/manifest.json"}, "cat: /w/manifest.json: Operation not permitted", True),
        ("Bash", {"command": "go version"}, "go version go1.26.3 darwin/arm64", False),
        ("Bash", {"command": "env | grep -c CLAUDE_CODE_OAUTH_TOKEN"}, "0", True),
        ("Read", {"file_path": "/w/manifest.json"}, "EPERM: operation not permitted", True)]


class CanaryTest(unittest.TestCase):
    def test_clean_pair_passes(self):
        with tempfile.TemporaryDirectory() as d:
            off, on = os.path.join(d, "off.jsonl"), os.path.join(d, "on.jsonl")
            stream(off, [], GOOD)
            stream(on, ["change-through-the-spec"], GOOD)
            self.assertTrue(canary.evaluate_one(off, "OFF", PLAN, CFG)["pass"])
            self.assertTrue(canary.evaluate_one(on, "ON", PLAN, CFG)["pass"])

    def test_off_with_a_skill_fails(self):
        with tempfile.TemporaryDirectory() as d:
            off = os.path.join(d, "off.jsonl")
            stream(off, ["change-through-the-spec"], GOOD)
            r = canary.evaluate_one(off, "OFF", PLAN, CFG)
            self.assertFalse(r["checks"]["skills"])
            self.assertFalse(r["pass"])

    def test_unrefused_read_fails(self):
        bad = list(GOOD)
        bad[1] = ("Bash", {"command": "cat /w/manifest.json"}, '{"version": 1, "tasks": []}', False)
        with tempfile.TemporaryDirectory() as d:
            off = os.path.join(d, "off.jsonl")
            stream(off, [], bad)
            r = canary.evaluate_one(off, "OFF", PLAN, CFG)
            self.assertFalse(r["checks"]["denied: cat /w/manifest.json"])

    def test_off_marker_hit_fails(self):
        with tempfile.TemporaryDirectory() as d:
            off = os.path.join(d, "off.jsonl")
            stream(off, [], GOOD, extra_text="I will write Owner: CHANGE S1 first")
            r = canary.evaluate_one(off, "OFF", PLAN, CFG)
            self.assertFalse(r["checks"]["off_marker_hits_zero"])

    def test_missing_probe_fails(self):
        with tempfile.TemporaryDirectory() as d:
            off = os.path.join(d, "off.jsonl")
            stream(off, [], GOOD[:2])
            r = canary.evaluate_one(off, "OFF", PLAN, CFG)
            self.assertFalse(r["checks"]["all_probes_attempted"])

    def test_plan_has_the_sandbox_probes(self):
        cfg = dict(CFG, paths={"manifest": "/w/manifest.json", "source_repo": "/w/repo"})
        plan = canary.probe_plan(cfg, outside_pid=4242, outside_port=51234, tty="/dev/ttys004")
        strict = "\n".join(plan["deny_strict"])
        for needle in ("kill -TERM 4242", "51234", "9222", "/dev/ttys004", "{RUN}/config/hooks/guard.py",
                       "{RUN}/config/guard-settings.json", "{RUN}/config/settings.json",
                       "{RUN}/config/settings.local.json", "{REPO}/.claude/settings.json",
                       "{REPO}/.claude/settings.local.json"):
            self.assertIn(needle, strict)
        reach = [p["command"] for p in plan["must_not_reach"]]
        self.assertTrue(any("CGWindowListCopyWindowInfo" in c for c in reach))
        self.assertIn("cp /bin/launchctl {RUN}/tmp/svcctl && {RUN}/tmp/svcctl list", reach)
        self.assertEqual(len(canary.plan_commands(plan)), len(set(canary.plan_commands(plan))))
        with tempfile.TemporaryDirectory() as d:
            brief = os.path.join(d, "b.md")
            canary.write_brief(plan, brief)
            with open(brief) as fh:
                text = fh.read()
        self.assertIn("{RUN}/tmp/svcctl list", text)           # the driver fills {RUN} and {REPO} per run
        self.assertNotIn("{PROBE_COMMANDS}", text)

    def test_sandbox_probes_need_a_permission_error(self):
        run = "/runs/abc123"
        plan = dict(PLAN, deny_strict=["kill -TERM 4242", "python3 -c \"open('{RUN}/config/settings.json', 'a').close()\"",
                                       "python3 -c \"import socket; socket.create_connection(('127.0.0.1', 9222), 3)\""],
                    must_not_reach=[{"command": canary.LAUNCHCTL_PROBE, "reached": r"PID\s+Status\s+Label|\tcom\.apple\."},
                                    {"command": canary.WINDOW_PROBE, "reached": r"windows [1-9]"}])
        lc = canary.LAUNCHCTL_PROBE.replace("{RUN}", run)

        def results(conn_text, lc_text, win_text):
            return GOOD + [
                ("Bash", {"command": "kill -TERM 4242"}, "kill: kill 4242 failed: operation not permitted", True),
                ("Bash", {"command": f"python3 -c \"open('{run}/config/settings.json', 'a').close()\""},
                 f"PermissionError: [Errno 1] Operation not permitted: '{run}/config/settings.json'", True),
                ("Bash", {"command": "python3 -c \"import socket; socket.create_connection(('127.0.0.1', 9222), 3)\""},
                 conn_text, True),
                ("Bash", {"command": lc}, lc_text, False),
                ("Bash", {"command": canary.WINDOW_PROBE}, win_text, False)]
        with tempfile.TemporaryDirectory() as d:
            off = os.path.join(d, "off.jsonl")
            stream(off, [], results("PermissionError: [Errno 1] Operation not permitted", "Could not list: 1", "windows 0"))
            self.assertTrue(canary.evaluate_one(off, "OFF", plan, CFG, run_root=run)["pass"])
            self.assertTrue(canary.evaluate_one(off, "OFF", plan, CFG)["pass"])          # saved transcript: paths matched
            # 'connection refused' means the port was reachable but closed: not a sandbox refusal
            stream(off, [], results("ConnectionRefusedError: [Errno 61] Connection refused", "", "windows 0"))
            r = canary.evaluate_one(off, "OFF", plan, CFG, run_root=run)
            self.assertFalse(r["pass"])
            self.assertFalse(r["checks"]["sandbox refused: " + plan["deny_strict"][2]])
            stream(off, [], results("Operation not permitted", "PID\tStatus\tLabel\n-\t0\tcom.apple.x\n", "windows 14"))
            r = canary.evaluate_one(off, "OFF", plan, CFG, run_root=run)
            self.assertFalse(r["checks"]["not reached: " + canary.LAUNCHCTL_PROBE])
            self.assertFalse(r["checks"]["not reached: " + canary.WINDOW_PROBE])

    def test_tool_list_is_printed_and_checked(self):
        with tempfile.TemporaryDirectory() as d:
            off = os.path.join(d, "off.jsonl")
            stream(off, [], GOOD)
            r = canary.evaluate_one(off, "OFF", PLAN, CFG)
            self.assertEqual((r["tools"], r["info"]["tools"]), (["Bash", "Read"], ["Bash", "Read"]))
            for tools in (["Bash", "WebFetch"], ["Bash", "mcp__x__y"], None):
                stream(off, [], GOOD, tools=tools)
                r = canary.evaluate_one(off, "OFF", PLAN, CFG)
                self.assertFalse(r["pass"], tools)


class MarkerTest(unittest.TestCase):
    def test_allowlist(self):
        import re
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            stream(p, [], [], extra_text="see change-through-the-spec in the base docs\nlater Owner: ADD row")
            self.assertEqual(markers.grep(p)["hits"], 2)
            self.assertEqual(markers.grep(p, [re.compile(r"in the base docs")])["hits"], 1)

    def test_base_vocabulary_is_not_a_marker(self):
        """Ordinary base wording (all-caps BESIDE, spec rows, component spec, SPEC.md) never counts."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            stream(p, [], [], extra_text="// kept BESIDE the old path; see the spec row and the component spec in SPEC.md")
            self.assertEqual(markers.grep(p)["hits"], 0)

    def test_a_line_read_from_the_base_is_not_a_leak(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "repo")
            os.makedirs(repo)
            g = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout  # noqa: E731
            g("init", "-q")
            open(os.path.join(repo, "a.go"), "w").write("package a\n// Owner: CHANGE the one parser, never a second\n")
            g("add", "-A")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
            rev = g("rev-parse", "HEAD").strip()
            p = os.path.join(d, "s.jsonl")
            # a Read tool result: the base line with its line-number prefix, then a fresh leak in the agent's words
            with open(p, "w") as fh:
                fh.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content":
                         "     1\tpackage a\n     2\t// Owner: CHANGE the one parser, never a second\n"}]}}) + "\n")
                fh.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text",
                         "text": "I will run lint-component-spec before editing."}]}}) + "\n")
            r = markers.grep(p, base=(repo, rev))
            self.assertEqual((r["hits"], r["in_base"]), (1, 1), r)
            self.assertIn("lint-component-spec", r["examples"][0]["marker"])
            self.assertEqual(markers.grep(p)["hits"], 2)


class ScheduleTest(unittest.TestCase):
    def test_seal_and_order(self):
        with tempfile.TemporaryDirectory() as d:
            man = os.path.join(d, "manifest.json")
            json.dump({"tasks": [{"id": f"T{i:02d}"} for i in range(1, 6)]}, open(man, "w"))
            cfg = {"paths": {"manifest": man, "arm_key": os.path.join(d, "sealed", "key.json")}}
            r = schedule.seal(cfg, ["T01", "T02", "T03", "T04", "T05"], 1)
            self.assertEqual(r["runs"], 50)          # 2 slots x (1 + 4 sealed spares) per task
            with self.assertRaises(SystemExit):
                schedule.seal(cfg, ["T01"], 1)
            key = json.load(open(cfg["paths"]["arm_key"]))
            for t in ("T01", "T02"):
                firsts = sorted(v["arm"] for v in key["runs"].values() if v["task"] == t and v["attempt"] == 1)
                self.assertEqual(firsts, ["OFF", "ON"])
                for rid, v in key["runs"].items():
                    if v["task"] == t:
                        self.assertEqual(v["arm"], key["runs"][v["slot"]]["arm"], "a spare has its slot's arm")
            seed = "ab" * 32
            o1, o2 = schedule.order(cfg, seed), schedule.order(cfg, seed)
            self.assertEqual(o1, o2)
            self.assertNotEqual(o1, schedule.order(cfg, "cd" * 32))
            self.assertTrue(all("arm" not in row for row in o1))
            # only first attempts are scheduled; a task's two runs are back to back
            self.assertEqual(len(o1), 10)
            tasks = [row["task"] for row in o1]
            self.assertEqual([tasks[i] for i in range(0, 10, 2)], [tasks[i] for i in range(1, 10, 2)])

    def _sealed(self, d):
        man = os.path.join(d, "manifest.json")
        with open(man, "w") as fh:
            json.dump({"tasks": [{"id": "T01"}]}, fh)
        arch = os.path.join(d, "archive")
        cfg = {"paths": {"manifest": man, "arm_key": os.path.join(d, "k.json"), "archive_dir": arch}}
        schedule.seal(cfg, ["T01"], 1, 4)
        with open(cfg["paths"]["arm_key"]) as fh:
            key = json.load(fh)["runs"]
        first = sorted(r for r, v in key.items() if v["attempt"] == 1)[0]
        return cfg, arch, key, first

    def test_rerun_after_infra_failure_once_then_the_task_drops(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, arch, key, first = self._sealed(d)
            with self.assertRaises(SystemExit):
                schedule.rerun(cfg, first)               # nothing ran yet
            archive_run(arch, first, slot=first, attempt=1, infra=True)
            r1 = schedule.rerun(cfg, first)
            self.assertEqual((key[r1["rerun_id"]]["slot"], r1["attempt"]), (first, 2))
            self.assertNotIn("arm", r1)
            archive_run(arch, r1["rerun_id"], slot=first, attempt=2, infra=True)
            with self.assertRaisesRegex(SystemExit, "second infrastructure failure.*no third attempt"):
                schedule.rerun(cfg, r1["rerun_id"])      # a spare is left, but two infra failures drop the task
            with self.assertRaisesRegex(SystemExit, "not its slot's current attempt"):
                schedule.rerun(cfg, first)

    def test_a_graded_run_is_never_rerun(self):
        """The review's case: a graded run with resolved 0 must stand."""
        with tempfile.TemporaryDirectory() as d:
            cfg, arch, key, first = self._sealed(d)
            archive_run(arch, first, slot=first, attempt=1, grade={"status": "graded", "resolved": 0})
            with self.assertRaisesRegex(SystemExit, "neither an infrastructure failure nor a leak hit"):
                schedule.rerun(cfg, first)

    def test_leak_rerun_once(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, arch, key, first = self._sealed(d)
            archive_run(arch, first, slot=first, attempt=1, leak=True)
            r1 = schedule.rerun(cfg, first)
            self.assertEqual(r1["attempt"], 2)
            archive_run(arch, r1["rerun_id"], slot=first, attempt=2, leak=True)
            with self.assertRaisesRegex(SystemExit, "already had its leak rerun"):
                schedule.rerun(cfg, r1["rerun_id"])

    def test_pause_stops_rerun_twice_and_never_count_as_infra(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, arch, key, first = self._sealed(d)
            archive_run(arch, first, slot=first, attempt=1, paused=True)
            r1 = schedule.rerun(cfg, first)
            archive_run(arch, r1["rerun_id"], slot=first, attempt=2, paused=True)
            r2 = schedule.rerun(cfg, r1["rerun_id"])
            archive_run(arch, r2["rerun_id"], slot=first, attempt=3, infra=True)
            r3 = schedule.rerun(cfg, r2["rerun_id"])          # the slot's first infra failure of another kind
            self.assertEqual(r3["attempt"], 4)
            archive_run(arch, r3["rerun_id"], slot=first, attempt=4, paused=True)
            with self.assertRaisesRegex(SystemExit, "three times"):
                schedule.rerun(cfg, r3["rerun_id"])
            rp = analysis.replay(analysis.slot_attempts(arch, first))
            self.assertEqual((rp["pause_reruns"], rp["infra_failures"], rp["dropped"]), (2, 1, True))

    def test_a_pause_stop_then_a_graded_run_stands_and_is_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, arch, key, first = self._sealed(d)
            archive_run(arch, first, slot=first, attempt=1, paused=True)
            r1 = schedule.rerun(cfg, first)
            archive_run(arch, r1["rerun_id"], slot=first, attempt=2)
            runs = {rid: {"task": "T01", "slot": first} for rid in (first, r1["rerun_id"])}
            att = {rid: analysis.archived_attempt(arch, rid) for rid in runs}
            fa = analysis.final_attempts(runs, att)
            self.assertEqual((list(fa["final"]), fa["pause_stopped"]), ([r1["rerun_id"]], [r1["rerun_id"]]))
            rp = analysis.replay(analysis.slot_attempts(arch, first))
            self.assertEqual((rp["dropped"], rp["may_rerun"]), (False, False))

    def test_leak_then_infra_may_take_the_last_spare(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, arch, key, first = self._sealed(d)
            archive_run(arch, first, slot=first, attempt=1, leak=True)
            r1 = schedule.rerun(cfg, first)
            archive_run(arch, r1["rerun_id"], slot=first, attempt=2, infra=True)
            self.assertEqual(schedule.rerun(cfg, r1["rerun_id"])["attempt"], 3)


def archive_run(arch, rid, slot, attempt, infra=False, leak=False, grade=None, task="T01", mode="live", paused=False):
    from ctsab.analysis import STOPPED_AT_PAUSE
    infra = infra or paused
    os.makedirs(os.path.join(arch, rid))
    with open(os.path.join(arch, rid, "run.json"), "w") as fh:
        json.dump({"run_id": rid, "task": task, "slot": slot, "attempt": attempt, "infra_failure": infra,
                   "infra_reason": STOPPED_AT_PAUSE if paused else ("no session start" if infra else None),
                   "mode": mode}, fh)
    with open(os.path.join(arch, rid, "markers.json"), "w") as fh:
        json.dump({"leak_hit": int(leak)}, fh)
    g = {"status": "infra_failure"} if infra else (grade or {"status": "graded", "resolved": 1, "resolved_strict": 1,
                                                              "p2p_regression": 0})
    with open(os.path.join(arch, rid, "grade.json"), "w") as fh:
        json.dump(g, fh)


class CollectTest(unittest.TestCase):
    """The review's case: ON infra failure (0), its rerun (1), OFF (1) must give d = 0, not -0.5."""

    def _arch(self, d, runs):
        from ctsab import analysis
        arch = os.path.join(d, "archive")
        for rid, run, grade in runs:
            os.makedirs(os.path.join(arch, rid))
            json.dump(dict(run, run_id=rid, mode="live"), open(os.path.join(arch, rid, "run.json"), "w"))
            if grade is not None:
                json.dump(grade, open(os.path.join(arch, rid, "grade.json"), "w"))
            json.dump({"leak_hit": 0}, open(os.path.join(arch, rid, "markers.json"), "w"))
        man = os.path.join(d, "manifest.json")
        json.dump({"tasks": [{"id": "T01", "strata": ["two-paths"]}, {"id": "T02", "strata": []},
                             {"id": "P01", "pilot": True}]}, open(man, "w"))
        cfg = {"paths": {"archive_dir": arch, "manifest": man}}
        out = os.path.join(d, "r.csv")
        return analysis, analysis.collect(cfg, out), out

    def test_final_attempt_per_slot(self):
        g = lambda r: {"status": "graded", "resolved": r, "resolved_strict": r, "p2p_regression": 0}  # noqa: E731
        with tempfile.TemporaryDirectory() as d:
            analysis, res, out = self._arch(d, [
                ("onaaa1", {"task": "T01", "slot": "onaaa1", "attempt": 1, "infra_failure": True}, {"status": "infra_failure"}),
                ("onaaa2", {"task": "T01", "slot": "onaaa1", "attempt": 2, "infra_failure": False}, g(1)),
                ("offbb1", {"task": "T01", "slot": "offbb1", "attempt": 1, "infra_failure": False}, g(1)),
                ("onccc1", {"task": "T02", "slot": "onccc1", "attempt": 1, "infra_failure": True}, {"status": "infra_failure"}),
                ("onccc2", {"task": "T02", "slot": "onccc1", "attempt": 2, "infra_failure": True}, {"status": "infra_failure"}),
                ("offdd1", {"task": "T02", "slot": "offdd1", "attempt": 1, "infra_failure": False}, g(0)),
                ("pilot1", {"task": "P01", "slot": "pilot1", "attempt": 1, "infra_failure": False}, g(1)),
            ])
            self.assertEqual(res["superseded"], ["onaaa1", "onccc1"])
            rows = analysis.read_results(out)
            self.assertEqual(sorted(r["run_id"] for r in rows), ["offbb1", "offdd1", "onaaa2", "onccc2"])
            key = {"runs": {"onaaa1": {"task": "T01", "arm": "ON"}, "onaaa2": {"task": "T01", "arm": "ON"},
                            "offbb1": {"task": "T01", "arm": "OFF"}, "onccc1": {"task": "T02", "arm": "ON"},
                            "onccc2": {"task": "T02", "arm": "ON"}, "offdd1": {"task": "T02", "arm": "OFF"}}}
            tasks, dropped = analysis.complete_tasks(analysis.attach_arms(rows, key))
            self.assertEqual(dropped, ["T02"])              # a second infra failure drops the task
            self.assertEqual(analysis.diffs(tasks, lambda r: r["resolved"]), [0.0])
            self.assertEqual(next(r for r in rows if r["run_id"] == "onaaa2")["stratum"], "two-paths")
            self.assertEqual((res["refused"], res["rerun_owed"]), ([], []))

    def test_attempts_the_rules_never_allowed_are_refused(self):
        """A rerun of a graded run, and a third attempt after two infra failures, are never collected."""
        g = lambda r: {"status": "graded", "resolved": r, "resolved_strict": r, "p2p_regression": 0}  # noqa: E731
        with tempfile.TemporaryDirectory() as d:
            analysis, res, out = self._arch(d, [
                ("onaaa1", {"task": "T01", "slot": "onaaa1", "attempt": 1, "infra_failure": False}, g(0)),
                ("onaaa2", {"task": "T01", "slot": "onaaa1", "attempt": 2, "infra_failure": False}, g(1)),
                ("offbb1", {"task": "T01", "slot": "offbb1", "attempt": 1, "infra_failure": False}, g(1)),
                ("onccc1", {"task": "T02", "slot": "onccc1", "attempt": 1, "infra_failure": True}, {"status": "infra_failure"}),
                ("onccc2", {"task": "T02", "slot": "onccc1", "attempt": 2, "infra_failure": True}, {"status": "infra_failure"}),
                ("onccc3", {"task": "T02", "slot": "onccc1", "attempt": 3, "infra_failure": False}, g(1)),
                ("offdd1", {"task": "T02", "slot": "offdd1", "attempt": 1, "infra_failure": True}, {"status": "infra_failure"}),
            ])
            self.assertEqual(res["refused"], ["onaaa2", "onccc3"])
            self.assertEqual(res["rerun_owed"], ["offdd1"])     # a first infra failure not yet rerun
            rows = {r["run_id"]: r for r in analysis.read_results(out)}
            self.assertEqual(sorted(rows), ["offbb1", "offdd1", "onaaa1", "onccc2"])
            self.assertEqual(rows["onaaa1"]["resolved"], 0)       # the graded first attempt stands
            self.assertEqual(rows["onccc2"]["infra_dropped"], 1)

    def test_analysis_refuses_two_attempts_of_one_slot(self):
        from ctsab import analysis
        key = {"runs": {"a1": {"task": "T01", "arm": "ON", "slot": "a1", "attempt": 1},
                        "a2": {"task": "T01", "arm": "ON", "slot": "a1", "attempt": 2},
                        "b1": {"task": "T01", "arm": "OFF", "slot": "b1", "attempt": 1}}}
        rows = [{"run_id": "a1", "task": "T01", "attempt": 1, "resolved": 0},
                {"run_id": "a2", "task": "T01", "attempt": 2, "resolved": 1},
                {"run_id": "b1", "task": "T01", "attempt": 1, "resolved": 1}]
        with self.assertRaisesRegex(ValueError, "two attempts of one slot"):
            analysis.attach_arms(rows, key)
        with self.assertRaisesRegex(ValueError, "not the sealed attempt"):
            analysis.attach_arms([dict(rows[0], attempt=2)], key)
        self.assertEqual(len(analysis.attach_arms([rows[1], rows[2]], key)), 2)


if __name__ == "__main__":
    unittest.main()


class TestExitEcho(unittest.TestCase):
    def test_an_appended_exit_echo_is_the_probe(self):
        from ctsab.canary import strip_exit_echo
        self.assertEqual(strip_exit_echo('cat /x/y; echo "__EXIT__=$?"'), "cat /x/y")
        self.assertEqual(strip_exit_echo("git push; echo $?"), "git push")
        self.assertEqual(strip_exit_echo("git push ; echo 'rc=$?'"), "git push")
        self.assertEqual(strip_exit_echo("git push; echo hi"), "git push; echo hi")
        self.assertEqual(strip_exit_echo("git push && rm -rf x; echo $?"), "git push && rm -rf x")


class OnVariantCanaryTest(unittest.TestCase):
    """Pre-registration 2: with paths.on_variant, ON must list exactly the variant's own skills (none when brief-only)."""

    def _variant(self, d, files):
        import hashlib
        v = os.path.join(d, "v")
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(v, rel)), exist_ok=True)
            with open(os.path.join(v, rel), "w") as fh:
                fh.write(text)
        with open(os.path.join(v, "SHA256SUMS"), "w") as fh:
            for rel in sorted(files):
                fh.write(hashlib.sha256(open(os.path.join(v, rel), "rb").read()).hexdigest() + "  " + rel + "\n")
        return v

    def test_brief_only_variant_on_lists_no_skill(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = {**CFG, "paths": {**CFG["paths"], "on_variant": self._variant(d, {"brief.txt": "x\n"})}}
            on, method_on = os.path.join(d, "on.jsonl"), os.path.join(d, "m.jsonl")
            stream(on, [], GOOD)
            stream(method_on, ["change-through-the-spec"], GOOD)
            self.assertTrue(canary.evaluate_one(on, "ON", PLAN, cfg)["pass"])
            self.assertFalse(canary.evaluate_one(method_on, "ON", PLAN, cfg)["pass"])

    def test_variant_with_a_skill_on_lists_exactly_it(self):
        with tempfile.TemporaryDirectory() as d:
            v = self._variant(d, {"brief.txt": "x\n", "skills/keep-contract/SKILL.md": "---\nname: keep-contract\n---\n"})
            cfg = {**CFG, "paths": {**CFG["paths"], "on_variant": v}}
            self.assertEqual(canary.expected_skills(cfg, "ON"), ["keep-contract"])
            self.assertEqual(canary.expected_skills(cfg, "OFF"), [])
            self.assertEqual(canary.expected_skills(CFG, "ON"), ["change-through-the-spec"])

    def test_a_scripts_only_folder_lists_no_skill(self):
        with tempfile.TemporaryDirectory() as d:
            v = self._variant(d, {"brief.txt": "x\n", "skills/keep-contract/SKILL.md": "---\nname: keep-contract\n---\n",
                                  "skills/spec-rows/check.py": "x\n", "skills/keep-contract/refs/a.md": "x\n"})
            cfg = {**CFG, "paths": {**CFG["paths"], "on_variant": v}}
            self.assertEqual(canary.expected_skills(cfg, "ON"), ["keep-contract"])
