"""Driver decisions on synthetic transcripts and archives (no sandbox, no model)."""
import json
import os
import tempfile
import unittest

from ctsab import driver, transcript

INIT = {"type": "system", "subtype": "init", "model": "m", "skills": [], "plugins": [], "mcp_servers": []}


def write_stream(path, events):
    with open(path, "w") as fh:
        for e in events:
            fh.write(json.dumps(e) + "\n")


def bash_edit():
    """An edit made through Bash (sed), never through an edit tool."""
    return {"type": "assistant", "message": {"id": "m1", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "sed -i '' 's/a - b/a + b/' calc.go"}}]}}


def result(is_error, text="", subtype=None):
    return {"type": "result", "subtype": subtype or ("error_during_execution" if is_error else "success"),
            "is_error": is_error, "result": text}


class ClassifyTest(unittest.TestCase):
    def summary(self, events):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            write_stream(p, events)
            return transcript.summarize(p)

    def test_bash_edit_then_api_error_is_graded(self):
        """The review's case: files edited with sed, then an API error. Real work: graded, never rerun."""
        s = self.summary([INIT, bash_edit(), result(True, "API Error: 529 overloaded")])
        self.assertTrue(s["api_error"])
        self.assertFalse(s["edited"])                       # no edit tool was used ...
        c = driver.classify(s, {}, {"patch_bytes": 812, "commits": 0})
        self.assertEqual((c["infra_failure"], c["has_edit"]), (False, True))   # ... but the patch says it edited
        c = driver.classify(s, {}, {"patch_bytes": 0, "commits": 1})
        self.assertFalse(c["infra_failure"])               # a commit counts as an edit too

    def test_api_or_account_error_without_edit_is_infra(self):
        for text in ("API Error: 500 Internal server error", "Invalid API key · Please run /login",
                     "Claude AI usage limit reached", "Credit balance is too low"):
            with self.subTest(text=text):
                s = self.summary([INIT, result(True, text)])
                c = driver.classify(s, {}, {"patch_bytes": 0, "commits": 0})
                self.assertEqual((c["infra_failure"], c["infra_reason"]), (True, "API or account error"))
        s = self.summary([INIT, {"type": "assistant", "error": "authentication_failed", "message": {"content": []}}])
        self.assertTrue(driver.classify(s, {}, {"patch_bytes": 0, "commits": 0})["infra_failure"])

    def test_other_errors_without_edit_are_agent_failures(self):
        for ev in (result(True, "", "error_max_turns"), result(True, "Tool execution failed"), result(False, "done")):
            with self.subTest(ev=ev):
                s = self.summary([INIT, bash_edit(), ev])
                c = driver.classify(s, {}, {"patch_bytes": 0, "commits": 0})
                self.assertFalse(c["infra_failure"])
                self.assertIsNone(c["infra_reason"])

    def test_no_session_start(self):
        s = self.summary([])
        c = driver.classify(s, {}, {"patch_bytes": 0, "commits": 0})
        self.assertEqual((c["infra_failure"], c["infra_reason"]), (True, "no session start"))
        self.assertFalse(driver.classify(s, {}, {"patch_bytes": 10, "commits": 0})["infra_failure"])

    def test_wall_kill_is_never_infra(self):
        s = self.summary([INIT, result(True, "API Error: Request timed out")])
        self.assertFalse(driver.classify(s, {"killed_at_wall": True}, {"patch_bytes": 0, "commits": 0})["infra_failure"])

    def test_stopped_at_pause_is_infra_edit_or_not(self):
        s = self.summary([INIT, bash_edit()])
        for arch in ({"patch_bytes": 0, "commits": 0}, {"patch_bytes": 812, "commits": 2}):
            c = driver.classify(s, {"stopped_at_pause": True}, arch)
            self.assertEqual((c["infra_failure"], c["infra_reason"]), (True, driver.STOPPED_AT_PAUSE))

    def test_cli_died_with_an_api_error_on_stderr(self):
        s = self.summary([INIT, bash_edit()])                # no result event at all
        arch = {"patch_bytes": 0, "commits": 0}
        self.assertFalse(driver.classify(s, {}, arch, "TypeError: x is undefined")["infra_failure"])
        self.assertTrue(driver.classify(s, {}, arch, "Error: API Error: Connection error.")["infra_failure"])


class SuperviseTest(unittest.TestCase):
    """HEAVY-PAUSE stops the arm's process group at once (the laptop owner's rule), unless switched off."""

    def run_sleeper(self, cfg, kill_s):
        import subprocess
        proc = subprocess.Popen(["/bin/sleep", "30"], start_new_session=True, stdin=subprocess.DEVNULL)
        try:
            return driver.supervise(proc, cfg, "sleep", cap_s=kill_s, kill_s=kill_s, poll_s=0.05)
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_pause_stops_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            pause = os.path.join(d, "HEAVY-PAUSE")
            open(pause, "w").close()
            sup = self.run_sleeper({"paths": {"heavy_pause": pause}}, kill_s=20)
            self.assertTrue(sup["stopped_at_pause"])
            self.assertFalse(sup["killed_at_wall"])
            self.assertLess(sup["elapsed_s"], 10)
            self.assertIsNotNone(sup["exit_code"])

    def test_pause_only_recorded_when_switched_off(self):
        with tempfile.TemporaryDirectory() as d:
            pause = os.path.join(d, "HEAVY-PAUSE")
            open(pause, "w").close()
            sup = self.run_sleeper({"paths": {"heavy_pause": pause}, "run": {"stop_at_pause": False}}, kill_s=0.5)
            self.assertFalse(sup["stopped_at_pause"])
            self.assertTrue(sup["killed_at_wall"])
            self.assertEqual(sup["heavy_pause_seen_at_s"], 0)

    def test_no_pause_runs_to_the_wall(self):
        with tempfile.TemporaryDirectory() as d:
            sup = self.run_sleeper({"paths": {"heavy_pause": os.path.join(d, "absent")}}, kill_s=0.5)
            self.assertEqual((sup["stopped_at_pause"], sup["killed_at_wall"], sup["heavy_pause_seen_at_s"]),
                             (False, True, None))


class MemCapTest(unittest.TestCase):
    """A process the agent started that grows past run.proc_mem_cap_mb is killed; the agent goes on."""

    def run_parent(self, cfg, mb):
        import subprocess
        import sys
        child = f"b = b'x' * ({mb} << 20); import time; time.sleep(30)"
        proc = subprocess.Popen(["/bin/sh", "-c", f'"{sys.executable}" -c "{child}"; sleep 30'],
                                start_new_session=True, stdin=subprocess.DEVNULL)
        try:
            return driver.supervise(proc, cfg, "sh", cap_s=4, kill_s=4, poll_s=0.1)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()

    def test_a_process_past_the_cap_is_killed_and_the_run_goes_on(self):
        with tempfile.TemporaryDirectory() as d:
            sup = self.run_parent({"paths": {"heavy_pause": os.path.join(d, "absent")},
                                   "run": {"proc_mem_cap_mb": 100}}, mb=300)
            self.assertEqual(len(sup["mem_kills"]), 1, sup["mem_kills"])
            self.assertIn("b'x'", sup["mem_kills"][0]["command"])
            self.assertGreater(sup["mem_kills"][0]["rss_mb"], 100)
            self.assertTrue(sup["killed_at_wall"])         # the parent (the "agent") ran on to the wall
            self.assertGreater(sup["workload_peak_mb"], 100)

    def test_no_cap_only_measures(self):
        with tempfile.TemporaryDirectory() as d:
            sup = self.run_parent({"paths": {"heavy_pause": os.path.join(d, "absent")}}, mb=150)
            self.assertEqual(sup["mem_kills"], [])
            self.assertGreater(sup["workload_peak_mb"], 100)

    def test_past_the_total_cap_the_largest_process_is_killed_and_the_run_goes_on(self):
        import subprocess
        import sys
        big = "b = b'x' * (300 << 20); import time; time.sleep(30)"
        small = "b = b'x' * (120 << 20); import time; time.sleep(30)"
        script = f'"{sys.executable}" -c "{small}" & "{sys.executable}" -c "{big}" & sleep 30'
        with tempfile.TemporaryDirectory() as d:
            proc = subprocess.Popen(["/bin/sh", "-c", script], start_new_session=True, stdin=subprocess.DEVNULL)
            try:
                sup = driver.supervise(proc, {"paths": {"heavy_pause": os.path.join(d, "absent")},
                                              "run": {"proc_mem_cap_mb": 1000, "total_mem_cap_mb": 350}},
                                       "sh", cap_s=4, kill_s=4, poll_s=0.1)
            finally:
                try:
                    os.killpg(proc.pid, 9)
                except (ProcessLookupError, PermissionError):     # macOS: a group of only zombies is EPERM
                    pass
                proc.wait()
            self.assertEqual(len(sup["mem_kills"]), 1, sup["mem_kills"])
            kill = sup["mem_kills"][0]
            self.assertEqual(kill["over"], "total")
            self.assertGreater(kill["rss_mb"], 250)            # the largest, not the first found
            self.assertGreater(kill["total_mb"], 350)
            self.assertTrue(sup["killed_at_wall"])             # the "agent" ran on to the wall

    def test_a_per_process_kill_is_labelled(self):
        with tempfile.TemporaryDirectory() as d:
            sup = self.run_parent({"paths": {"heavy_pause": os.path.join(d, "absent")},
                                   "run": {"proc_mem_cap_mb": 100, "total_mem_cap_mb": 100000}}, mb=300)
            self.assertEqual([k["over"] for k in sup["mem_kills"]], ["process"])


class SweepTest(unittest.TestCase):
    """After a run, nothing it started survives: a child in its own group (GNU timeout) is found by its
    working folder or command line inside the run folder; a process outside the run is left alone."""

    def spawn(self, args, cwd):
        import subprocess
        p = subprocess.Popen(args, cwd=cwd, start_new_session=True, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        return p

    def test_sweeps_by_folder_and_command_line_only(self):
        import sys
        import time
        with tempfile.TemporaryDirectory() as run, tempfile.TemporaryDirectory() as other:
            os.makedirs(os.path.join(run, "repo"))
            by_cwd = self.spawn(["/bin/sleep", "30"], cwd=os.path.join(run, "repo"))
            by_cmd = self.spawn([sys.executable, "-c", "import time; time.sleep(30)", os.path.join(run, "x")],
                                cwd=other)
            outside = self.spawn(["/bin/sleep", "31"], cwd=other)
            time.sleep(0.3)
            swept = driver.sweep_run(run, grace_s=5)
            for p in (by_cwd, by_cmd):
                self.assertIsNotNone(p.wait(timeout=5))
            self.assertIsNone(outside.poll())
            self.assertEqual(len(swept), 2, swept)

    def test_nothing_left_sweeps_nothing(self):
        with tempfile.TemporaryDirectory() as run:
            self.assertEqual(driver.sweep_run(run, grace_s=1), [])


class RerunGateTest(unittest.TestCase):
    """The driver will not start a later attempt the rerun rules do not allow (even without bin/schedule)."""

    def test_gate(self):
        from tests.test_canary import archive_run
        from ctsab.common import ConfigError
        with tempfile.TemporaryDirectory() as d:
            arch = os.path.join(d, "archive")
            cfg = {"paths": {"archive_dir": arch}}
            driver.check_rerun(cfg, {"slot": "aaaaa1", "attempt": 1})          # a first attempt always starts
            with self.assertRaisesRegex(ConfigError, "no archived first attempt"):
                driver.check_rerun(cfg, {"slot": "aaaaa1", "attempt": 2})
            archive_run(arch, "aaaaa1", slot="aaaaa1", attempt=1, grade={"status": "graded", "resolved": 0})
            with self.assertRaisesRegex(ConfigError, "it stands, no rerun"):
                driver.check_rerun(cfg, {"slot": "aaaaa1", "attempt": 2})
            archive_run(arch, "bbbbb1", slot="bbbbb1", attempt=1, infra=True)
            driver.check_rerun(cfg, {"slot": "bbbbb1", "attempt": 2})
            archive_run(arch, "bbbbb2", slot="bbbbb1", attempt=2, infra=True)
            with self.assertRaisesRegex(ConfigError, "no third attempt"):
                driver.check_rerun(cfg, {"slot": "bbbbb1", "attempt": 3})


if __name__ == "__main__":
    unittest.main()


class VariantTest(unittest.TestCase):
    """Screening variants: an OFF run plus pinned brief text, CLAUDE.md and skills; the registered arms unchanged."""

    @staticmethod
    def _variant(root, files):
        import hashlib
        v = os.path.join(root, "v1-contract")
        for rel, text in files.items():
            p = os.path.join(v, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(text)
        with open(os.path.join(v, "SHA256SUMS"), "w") as fh:
            for rel in sorted(files):
                fh.write(hashlib.sha256(open(os.path.join(v, rel), "rb").read()).hexdigest() + "  " + rel + "\n")
        return v

    def test_variant_installs_pinned_files_and_appends_its_brief(self):
        with tempfile.TemporaryDirectory() as d:
            v = self._variant(d, {"brief.txt": "Keep the existing contract.\n", "CLAUDE.md": "rule\n",
                                  "skills/keep-contract/SKILL.md": "---\nname: keep-contract\n---\n"})
            cfgdir = os.path.join(d, "config")
            os.makedirs(cfgdir)
            got = driver.install_variant(v, cfgdir)
            self.assertEqual(sorted(got), ["CLAUDE.md", "skills/keep-contract/SKILL.md"])
            self.assertTrue(os.path.exists(os.path.join(cfgdir, "skills", "keep-contract", "SKILL.md")))
            self.assertEqual(driver.variant_text(v), "\n\nKeep the existing contract.")
            self.assertEqual(driver.variant_text(None), "")

    def test_a_changed_file_or_the_method_skill_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            v = self._variant(d, {"brief.txt": "x\n"})
            with open(os.path.join(v, "brief.txt"), "a") as fh:
                fh.write("edited\n")
            with self.assertRaises(driver.repo_setup.SetupError):
                driver.variant_text(v)
        with tempfile.TemporaryDirectory() as d:
            v = self._variant(d, {"brief.txt": "x\n", f"skills/{driver.SKILL_NAME}/SKILL.md": "m\n"})
            os.makedirs(os.path.join(d, "config"))
            with self.assertRaises(driver.repo_setup.SetupError):
                driver.install_variant(v, os.path.join(d, "config"))
        with tempfile.TemporaryDirectory() as d:
            v = self._variant(d, {"CLAUDE.md": "x\n"})
            os.makedirs(os.path.join(d, "config"))
            with self.assertRaises(driver.repo_setup.SetupError):
                driver.install_variant(v, os.path.join(d, "config"))


class OnVariantTest(unittest.TestCase):
    """Pre-registration 2: with paths.on_variant, a sealed ON run is OFF plus that pinned variant, never the method;
    without it, both registered arms render exactly as before."""

    def _setup(self, d, on_variant):
        import hashlib
        tdir = os.path.join(d, "treatment")                      # the method's treatment: never used when a variant is set
        rel = f"skills/{driver.SKILL_NAME}/SKILL.md"
        os.makedirs(os.path.join(tdir, os.path.dirname(rel)))
        with open(os.path.join(tdir, rel), "w") as fh:
            fh.write("method\n")
        with open(os.path.join(tdir, "SHA256SUMS"), "w") as fh:
            fh.write(hashlib.sha256(open(os.path.join(tdir, rel), "rb").read()).hexdigest() + "  " + rel + "\n")
        cfg = {"paths": {"runs_root": os.path.join(d, "runs"), "treatment_dir": tdir}}
        if on_variant:
            cfg["paths"]["on_variant"] = VariantTest._variant(d, {"brief.txt": "Keep the existing contract.\n"})
        return cfg

    def _brief_and_files(self, cfg, arm, variant=None, run_id="abc123"):
        run = driver.Run(cfg, run_id)
        files = driver.write_config_dir(cfg, run, arm, variant)["treatment_files"]
        return driver.render_brief(cfg, run, arm, "12:00", variant=variant), files, run

    def _sentence(self):
        return open(os.path.join(driver.harness_root(), "briefs", "on-sentence.txt")).read().strip()

    def test_on_with_a_variant_gets_the_variant_and_not_the_method(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self._setup(d, on_variant=True)
            on, files, run = self._brief_and_files(cfg, "ON")
            self.assertIn("\n\nKeep the existing contract.", on)
            self.assertNotIn(self._sentence(), on)
            self.assertNotIn(driver.SKILL_NAME, on)
            self.assertEqual(files, [])
            self.assertFalse(os.path.exists(os.path.join(run.config, "skills")))
            # ON's brief is byte-identical to a screening OFF run of the same variant (same run folder)
            off_v, _, _ = self._brief_and_files(cfg, "OFF", variant=cfg["paths"]["on_variant"])
            self.assertEqual(on, off_v)
            # OFF is untouched by the ON variant
            off, off_files, _ = self._brief_and_files(cfg, "OFF")
            self.assertNotIn("Keep the existing contract.", off)
            self.assertEqual(off_files, [])

    def test_without_a_variant_the_registered_arms_are_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self._setup(d, on_variant=False)
            on, files, _ = self._brief_and_files(cfg, "ON")
            off, _, _ = self._brief_and_files(cfg, "OFF")
            self.assertEqual(on, off.replace("Do it in this checkout.", "Do it in this checkout. " + self._sentence(), 1))
            self.assertEqual(files, [f"skills/{driver.SKILL_NAME}/SKILL.md"])

    def test_a_changed_on_variant_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self._setup(d, on_variant=True)
            with open(os.path.join(cfg["paths"]["on_variant"], "brief.txt"), "a") as fh:
                fh.write("edited\n")
            with self.assertRaises(driver.repo_setup.SetupError):
                self._brief_and_files(cfg, "ON")

    def test_on_installs_the_variants_claude_md_and_skills_exactly_as_screening_does(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self._setup(d, on_variant=False)
            cfg["paths"]["on_variant"] = VariantTest._variant(d, {
                "brief.txt": "Keep the existing contract.\n", "CLAUDE.md": "rule\n",
                "skills/keep-contract/SKILL.md": "---\nname: keep-contract\n---\n", "skills/keep-contract/check.py": "x\n"})
            on, on_files, on_run = self._brief_and_files(cfg, "ON", run_id="aaa111")
            scr, scr_files, scr_run = self._brief_and_files(cfg, "OFF", variant=cfg["paths"]["on_variant"], run_id="bbb222")
            self.assertEqual(sorted(on_files), ["CLAUDE.md", "skills/keep-contract/SKILL.md", "skills/keep-contract/check.py"])
            self.assertEqual(on_files, scr_files)

            def tree(root):                  # CLAUDE.md and the skills/ tree: what a variant can install
                out = []
                for dp, _, fs in os.walk(root):
                    for f in fs:
                        rel = os.path.relpath(os.path.join(dp, f), root)
                        if rel == "CLAUDE.md" or rel.startswith("skills/"):
                            with open(os.path.join(dp, f), "rb") as fh:
                                out.append((rel, fh.read()))
                return sorted(out)
            self.assertEqual(tree(on_run.config), tree(scr_run.config))
            self.assertFalse(os.path.exists(os.path.join(on_run.config, "skills", driver.SKILL_NAME)))
            self.assertEqual(on.replace("aaa111", "bbb222"), scr)
            # OFF (no --variant) gets none of it
            off, off_files, off_run = self._brief_and_files(cfg, "OFF", run_id="ccc333")
            self.assertEqual(off_files, [])
            self.assertEqual(tree(off_run.config), [])
            self.assertNotIn("Keep the existing contract.", off)

    def test_a_bad_or_empty_on_variant_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self._setup(d, on_variant=False)
            cfg["paths"]["on_variant"] = os.path.join(d, "missing")
            with self.assertRaises(driver.ConfigError):
                driver.on_variant(cfg)
            with self.assertRaises(driver.ConfigError):
                driver.on_variant_sums(cfg)
            p = os.path.join(d, "c.json")
            with open(p, "w") as fh:
                json.dump({"paths": {"on_variant": ""}}, fh)
            with self.assertRaises(driver.ConfigError):
                driver.load_config(p)
            self.assertIsNone(driver.on_variant({"paths": {"on_variant": None}}))
            self.assertIsNone(driver.on_variant_sums({"paths": {"on_variant": None}}))

    def test_a_changed_on_variant_stops_every_run_alike(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self._setup(d, on_variant=True)
            self.assertEqual(len(driver.on_variant_sums(cfg)), 64)
            with open(os.path.join(cfg["paths"]["on_variant"], "brief.txt"), "a") as fh:
                fh.write("edited\n")
            with self.assertRaises(driver.ConfigError):        # raised in run_one before the arm matters
                driver.on_variant_sums(cfg)
