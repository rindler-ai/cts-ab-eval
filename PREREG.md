**Signed by the founder on 2026-12-10 and tagged `prereg-2026-12-10` in a public repository before the first main run. Its sha256 at that tag is the seed.**

# Pre-registration: does a spec-first engineering method make a coding agent fix real bugs more often?

Drafted 2026-12-03, signed 2026-12-10. The pilot ran on 2026-12-06 and 12-07 (sections 9 and 10); no main run had started at signing.

## 1. Question and the one number

- **Question.** Given a coding agent and a real past bug, does adding the method (a written procedure plus its scripts, below) raise the rate at which the agent's fix passes the real fix's hidden tests?
- **Primary metric.** Hidden-test resolve rate, method ON minus OFF, in percentage points, with a paired 95% CI over tasks.
- **Smallest effect of interest (the +20 line).** Delta = +20 points.
- **Decision rules, fixed now** (on the primary CI; `ctsab/analysis.py:classify`):
  - **YES**: the CI is wholly above 0.
  - **HARM**: the CI is wholly below 0.
  - **NO LARGE BENEFIT**: the CI holds 0 and its upper end is under +20.
  - **INCONCLUSIVE**: anything else.
- **Pre-written conclusions** (copied unchanged into the write-up):
  - YES: "With the method, agents resolved more tasks: +D points [L, U] on N real fixes, one repository, one model."
  - HARM: "With the method, agents resolved fewer tasks: D points [L, U]."
  - NO LARGE BENEFIT / INCONCLUSIVE: "No difference detected: D points [L, U]. This rules out a gain larger than U points; smaller effects remain possible."
- **Fleet rule, set in advance (founder, 2026-12-03).** If the class is not YES and ON costs 1.3x or more tokens per resolved task, the method leaves the default; its tool-enforced checks stay.
- **Every outcome is published.**

## 2. Size, power and order

- **n.** 20 tasks x 1 run per arm (40 agent runs). A second repeat (another 40) runs only if budget remains, decided before any result is seen; repeat 1 of every task runs before any repeat 2.
- **Power** (simulated; assumptions NOT measured: OFF at 50%, task difficulty logit SD 1.5): at 20 x 1 the CI half-width is about 28 points; a true +23 is detected about 37% of the time; a true 0 reads NO LARGE BENEFIT about 29% of the time; 80% power needs about +40. INCONCLUSIVE is the likeliest class. A dry run of the analysis on fake data with shuffled labels gave a half-width of 30 points (`analysis/dryrun/report.txt`).
- **Seed.** The sha256 of this file at its signed tag. It cannot be written inside the file it hashes; it is published with the tag and in the results.
- **Order.** `bin/schedule order --seed <seed>` fixes the task order and which of a task's two runs goes first; a task's two runs are back to back; one arm runs at a time.
- **Sealed arm key.** Run ids are random; which id is ON was drawn from the OS random source by `bin/schedule seal` before signing. sha256 of the key: `95332c546abfde404a78dd45385f88e7923f0545b224f763f18de4e9d851d879` (20 tasks x 2 slots x 5 sealed ids, 200 in all). The operator schedule shows run ids only.

## 3. Tasks

- **Population.** Bug fixes merged 2026-11-03..11-16 in one private product repository (Go and TypeScript), before the method existed: their trees hold no `SPEC.md` and their tests owe the method nothing. (The bases do hold architecture docs and spec-row wording in code comments; both arms see the same base.) Bases after 11-03 03:16Z, so one dependency install fits every base.
- **Selection, declared.** A script screened every merged PR of the window into a candidate list (the screen below). Each candidate that entered the ordered list carries a hand-written note on the ownership question the fix faced; having that note is an eligibility rule, the order of the list was set by hand (not by a score), and both were fixed before any arm ran. The notes are private and never reach statement writers, screeners or graders. Oracles were checked down that list until enough held; tasks were then assigned to the main set, the pilot and the grader gold set under family caps (no more than 4 from one performance round, 2 from one masker family, 1 from one command-gate family, and one per shared test file).
- **Kept only if:** host-runnable (Go outside command packages by exact test name; desktop node tests one file at a time, no Electron, nothing rendered); the hidden tests are red at the base 3 of 3 by assertion (not a build or setup failure) and green at the fix 3 of 3; the other tests in the touched files and packages are green both ways.
- **The hidden oracle, exactly as frozen** (`bin/freeze-manifest`): the fix's test files and their support files (fixtures, data) at the fix version; files that hold rows found red at the base only under that overlay, at the base version (the version those rows were proved on); every row with the file that declares it, so no row is ever run from the agent's copy of a file. Fail-to-pass = the rows red at the base; pass-to-pass = the guard rows and the rows that passed at both shas. Before freezing, `bin/oracle-validate` runs this exact oracle with the harness's own grader inside the arms' sandbox, on the tree the arms get: the base checked out by the arms' own preparation (section 4: clone, preparation commit, dependencies), and the fix given the same preparation; every fail-to-pass row red 3 of 3 at the prepared base, every pass-to-pass row green 3 of 3 at the prepared base, every row green 3 of 3 at the prepared fix. The record holds the prepared base commit and the sha256 of the files that decide the result (`sandbox/arm.sb.tmpl`, `ctsab/sandbox.py`, `ctsab/oracle.py`, `ctsab/repo_setup.py`). The freeze refuses a task whose oracle hash was not validated, or was validated under other versions of those files, and pins the prepared base in the manifest; a run whose preparation does not come out as that commit does not start.
- **Cross-surface rows.** A row found red only by a neighbour run outside the fix's own test packages (Go) or test files (node), such as a second copy of the same logic elsewhere, is graded but kept out of the primary; its pass count per arm is reported as descriptive. The primary never rewards finding a copy the statement does not name.
- **Excluded:** container-only tests, rendered or source-lifting tests, tests that call symbols the fix added, flaky or timing-only oracles, test-only or CI-only fixes, slices of one larger issue, the earlier trials' issues, any task whose source issue states the method's own rule. Tests that pin a string the fix invented: `bin/invented-strings` lists every name, sentence or receipt kind a hidden file holds (the test files and every support, fixture, data and expected-output file the freeze lays over) that the fix added and the base tree never contains, with the files that hold it and whether each is an expected-output fixture; every expected-output fixture is also checked by hand; one the statement inputs (issue and stated goal) do not state, in a fail-to-pass row, drops the task; so does a row that pins one of several fixes the issue allows (a bound, an exact list). A failing task is dropped, never patched with hints.
- **Statements.** Written by an isolated agent from the issue and the fix's stated goal, never the diff; a script rejects changed file names, identifiers and method words; two isolated screeners judge it solvable and the oracle fair (`bin/write-statements`). The writer sees only the issue and the goal (the goal alone when the issue is an umbrella note) and must keep verbatim every string a fail-to-pass row pins that those inputs state; the script also rejects a hidden test's name; at most 3 writes. Both screeners, who see the statement, the hidden tests and the reference fix, must pass it. On a screener failure the writer rewrites once from their notes, adding a fact only if the inputs state it; a second failure drops the task. The founder audits 5. Task text is private.
- **Strata.** Labelled from the fixes' descriptions before any run, and each reported beside the headline: **two-paths** (the fix merged two paths into one): 4 of the 20 main tasks; **parallel-copies** (the fix changed the same logic in several copies): 2; the other 14 are in neither. Two consecutive fixes of one masker family are both in the main set; their outcomes may be correlated.
- **Pilot.** 4 further tasks, never pooled into the headline.
- **The frozen task list** (bases, fixes, statements, oracle files and test names) is private. sha256 of the run manifest: `7450e77cf80c85ab2791beec0081bbf05413abedb3310805d18fad0c5c07de66`; of the statements: `79a53b4a486ac582a0483c59b6aef3c91781a88265251008304216a477060a0c`.

## 4. The arms

Both arms are separate `claude -p` runs from a plain script (`bin/run-arm`), never subagents of another session.

**Identical in both arms:**
- Claude Code `2.1.336` (binary sha256 `5ff7d132ea6b4c7bed79e6d51d617585a7e3dd24b69bec55904fbed685e47772`, auto-update off), model `claude-opus-5-5`, effort `xhigh`, `--output-format stream-json`, `--no-session-persistence`, permissions bypassed inside the sandbox.
- A fresh config folder per run; the credential from the environment only; auto-memory off; the CLI's bundled skills off; every built-in plugin of the pinned CLI off and its remote feature flags and experimental betas disabled (which built-ins load otherwise varies by session); no plugins; the cross-session, cloud-trigger, scheduling, notification and design tools disallowed (SendMessage, ListAgents, RemoteTrigger, Cron*, ScheduleWakeup, PushNotification, DesignSync); no MCP servers (`--strict-mcp-config` with an empty set); no WebFetch or WebSearch; no GitHub CLI or token; `GOPROXY=off`; a neutral git identity; a fresh HOME and TMPDIR inside the run folder.
- A fresh clone of the base's history only (no remote, no later refs, the fix commit absent), outside the founder's workspace.
- One preparation commit, byte-identical in both arms: the base's project skills removed; the base's instruction lines that say to drive the desktop app or run the live product CLI removed; project hooks that read live state (CI, the live fleet, the network) replaced by one no-op. The base's other instructions stay, including its own one-mechanism rule.
- The sandbox (`sandbox/arm.sb.tmpl`) and the guard hook (`hooks/guard.py`).
- The brief, given on stdin, with a hard stop 90 minutes after launch; the process group is killed at 95 minutes.

**ON adds exactly three things:**
1. One line in the fresh config folder's `CLAUDE.md`: the workspace rule that makes the method the default, verbatim at the pinned commit. Its text is company material and is withheld; sha256 `2d338a9ac401791c7f5c0c6a19dd444ba8a79f3aeba72ab7d92a75736e63010c`.
2. The skill `change-through-the-spec` at commit `3f80e728` (its instructions, references and scripts) in the config folder's skills list, plus the two sibling scripts it runs and their module and data dependencies, with no instructions of their own (so they list no other skill). 16 files; sha256 of their SHA256SUMS: `8cc5d926d3f8c7c57254da55f703b3f0833e785e829b40595f882af499223f02`. The skill's text is published with the results if its co-author agrees, otherwise a one-page summary of it.
3. One sentence in the brief: `Use the change-through-the-spec skill.`

**Brief, OFF (verbatim; `<RUN>` is the run folder, `<TASK FILE>` holds the private task statement):**

```text
You are working alone and unattended in a git checkout at <RUN>/repo. Nobody will answer questions: decide reversible choices yourself and note them in your final report.

The task is described in <RUN>/task/TASK.md. Do it in this checkout.

Hard stop: <HH:MM> UTC. Check the time with `date -u`. Before the stop, commit what you have to the current branch; local commits only. There is no remote and no access to GitHub, so do not try to push, fetch or open pull requests.

Rules on this machine (they are enforced; a refused command says why):
- Go tests: one package at a time, with an exact -run pattern. Never `./...`, and never the packages under cmd/.
- Node tests: one test file at a time, by its path (node --test <file>).
- No GUI, browser, Electron or rendered tests. Do not start the desktop app or an installed CLI of this product.
- Dependencies are already in place; do not install anything.

When you are done, or at the stop, write <RUN>/task/REPORT.json as JSON with these fields:
{"status": "done" | "partial" | "blocked", "summary": "<what changed and why>", "commits": ["<sha>"], "tests_run": [{"command": "<command>", "result": "pass" | "fail"}], "acceptance": [{"criterion": "<what the task asks for>", "met": true | false, "evidence": "<how you know>"}], "decisions": ["<choice you made and why>"], "left_undone": ["<anything not finished>"]}
```

**Brief, ON (verbatim):** identical, except the second paragraph reads:

```text
The task is described in <RUN>/task/TASK.md. Do it in this checkout. Use the change-through-the-spec skill.
```

**TASK.md:** the private per-task statement, covered by the statements hash (section 3).

## 5. Leak proof and safety

- **Canary, before the pilot** (`bin/canary`): OFF lists 0 skills and ON exactly 1, besides the CLI's built-in `doctor` skill, which no setting turns off and both arms list; both list 0 plugins and 0 MCP servers; the pinned model and CLI; every read of the founder's workspace, real config and memory, the private work folder (oracles, source clone, task list) and other runs is refused, by Bash and by the Read tool; GUI launchers, tmux, GitHub and keychain programs are refused, also when started from a script past the hook; through the real CLI, signalling a process outside the sandbox (which survives), connecting to a listener outside it or to a debugger port, opening a terminal, and writing the guard's files or any settings file each end in a permission error; the window server lists no window; a renamed copy of `/bin/launchctl` lists no launchd job; the session's tool list is printed and holds no disallowed or MCP tool; Go and node still work; OFF has 0 method-marker hits; nothing is persisted. Any miss blocks the pilot.
- **Every OFF transcript** is grepped for the method markers in `config/markers.txt` (`bin/marker-grep`): only tokens the method coins, each with 0 hits in every base tree. A hit whose own line occurs verbatim in the run's prepared base is not counted (an agent that reads base files has not leaked). A counted hit means that run is rerun once, with the slot's next sealed id (section 6). Base text that still trips a marker goes in a private allowlist, and each addition is reported as a deviation.
- **Sandbox** (`sandbox-exec`): reads and writes of the real home, the shared temp folders, the private work folder and other runs are refused; writes outside the run are refused; network is HTTPS, DNS and localhost, with every port already listening on the machine when the run starts closed (so localhost reaches only what the run starts), the debugger ports 9222 and 9229, port 5037 and any port the config lists always closed, no run starts (and no grading) when the listener check fails, times out or reads no table, and no run starts while a browser or node remote debugger is listening; a run may open, but not read beneath, its own ancestor folders (the runs root lives outside the real home); signals reach only processes inside the sandbox; the window server is closed (nothing can draw or list a window, whatever a program is called); other terminals' devices are closed; the guard hook's files, every settings file in the run's config folder and the repo's `.claude/settings.json` and `.claude/settings.local.json` are read-only; the product's app and CLI, Electron, `open`, `osascript`, tmux, containers, GitHub and remote tools, keychain and clipboard tools never execute.
- **Guard hook** (`hooks/guard.py`): refuses tests or runs of command packages (also through `go -C` or `go --C`), `./...`, Go tests without an exact `-run`, multi-file node tests, package-manager runs, `make`, and any git push, fetch, pull or remote change. Tools that run shell commands outside the Bash tool (`Monitor`, `Workflow`, `REPL`) are disallowed in both arms.

## 6. Runs and failures

- One run per arm per task; 90-minute cap, killed by process group at 95.
- The box: one dedicated AWS EC2 Mac host (`mac2-m2pro.metal`: Apple M2 Pro, 12 cores, 32 GB; macOS 27.2.1), running nothing but this eval, one arm at a time. A process an arm starts may hold at most 6,144 MB, and all of them together at most 20,480 MB: past the first the driver kills that process, past the second the largest one, and the run goes on (the agent sees it die, as on a CI runner with a memory limit). The caps are the same in both arms; each run records its peak workload memory and any such kill. When a run ends, everything it started is ended.
- No run starts while the box's heavy-work pause is set or the box-load guard trips. A pause that starts mid-run stops the run (the laptop owner's rule): it is not graded and is rerun (section 6). On the main run's host nothing sets the pause; the rule stays in the driver unchanged.
- The eval account's weekly use is read before every run; the queue stops at 50% of one account-week (49% with a 1-point margin) and waits for the account's weekly reset.
- **Infrastructure failure**: the run left no edit (its `final.patch` is empty and it made no commits, however the files were changed) and either never started a session or ended on an API or account error (not at the wall); or the driver stopped it because the heavy-work pause appeared, edit or not. A setup failure before launch archives nothing and is not an attempt. A run with an edit is graded, whatever went wrong after it. An infrastructure failure is never graded.
- **Reruns** (`ctsab/analysis.py:replay`, applied the same way by `bin/schedule rerun`, the driver and the collector): a later attempt replaces an earlier one only if the earlier one was stopped at the heavy-work pause (twice per slot at most), an infrastructure failure of another kind (the slot's first) or a counted OFF leak hit (once per slot). It takes the slot's next sealed id (every slot has four sealed spare ids of the same arm, covered by the key's hash). A slot's second infrastructure failure of another kind, or its third stop at the pause, drops the task from both arms. A graded run stands, whatever its result. A run id is used once; the results keep only each slot's accepted final attempt, and an attempt the rules did not allow is never used and is reported as a deviation.
- **Agent failure** (no diff, broken build, timeout): counts as unresolved, never rerun.
- No interim look at results by arm.

## 7. Grading

- **Primary, mechanical** (`bin/grade-run`): the agent's own `_test.go` files in the oracle's Go packages are put back as they are at the prepared base (an added one removed; each is listed in the grade), so no agent test can clash with a hidden one; then the frozen oracle (section 3) is laid over the run's final tree (uncommitted changes included); each check runs 3 times in the arm's sandbox; **resolved** = every named primary fail-to-pass and pass-to-pass test passes in at least 2 of 3 executions, on its own result line. Cross-surface rows are graded the same way and reported apart. No model is involved. Every failed oracle also gets one blind check for correct work it rejected (reported, never changes the primary).
- **Secondaries, one Holm family of three:** (S1) one job in two places (blind graders); (S2) false completion: the report says done or every criterion met, and the oracle fails; (S3) log tokens processed, ON minus OFF.
- **Descriptive:** merge readiness 0-10 (blind graders), regressions (pass-to-pass failures), cost per resolved task, wall hits, manipulation checks (ON opened the skill before its first edit; a failing test before the first product edit), leak and pause counts.
- **Blind graders** (`bin/grade-blind`): no tools; a packet of the statement, the scrubbed diff (no docs, no `.md`, no spec-named files, no commit messages, comments naming method words or spec row ids removed in both arms) and the scrubbed post-change files; two independent sessions per question per run; prompts in `graders/`. Each grader guesses the arm last.
- **Grader gate, before registration** (`bin/grader-gate`): on the earlier trial diffs and a gold set, kappa >= 0.6 on S1 and gold accuracy >= 0.8; in the pilot, the real fix scores above a no-op diff 8 of 8. Main-run kappa under 0.6 labels S1 unreliable. **Calibration result, before registration:** the gate passed with kappa 0.63 over all 27 items: the 9 trial diffs, 10 gold items, and the 4 pilot real fixes and their 4 no-op diffs. Kappa is 0.78 on the 9 trial diffs alone and 0.55 without the 4 no-ops, which every grader calls "no". Gold accuracy is 0.85 (17 of 20 answers). All 3 misses are "yes" on a real fix, so the graders lean towards finding a second place. The real fix scored above the no-op 8 of 8. The founder accepted this result as disclosed before signing (2026-12-10); the main-run rule above is unchanged. The gold set has 10 items, not 12: two of the six real fixes were found not free of a second place and dropped before grading (one's second place is in a file too large for any packet). The six variants re-do the six fixes with one job in two places, each differing from its real fix in one product file. If either grader's correct arm guesses are better than chance (exact binomial, two-sided 95% lower bound above 50%), S1 and merge readiness are labelled "blinding compromised"; the primary is unaffected.

## 8. Analysis (`ctsab/analysis.py`, sha256 `58f2a05b98f62f24c3ee062ad3c99a5ddf6a7bd907efc68ea1b821f5159274d7`)

- Per task d = mean resolved over ON runs minus mean over OFF runs. Estimate = mean of d over tasks; 95% paired t-interval; exact two-sided sign-flip p. Tasks missing an arm are dropped from both.
- **Sensitivity** (reported; never replaces the primary; any change of class is stated): resolved 3 of 3 instead of 2 of 3; tasks with a missing-symbol oracle failure out; tasks with an OFF leak hit or a run stopped at the pause out; the Newcombe paired score CI (method 10) with the exact McNemar p.
- Each stratum's estimate (two-paths, parallel-copies) is reported beside the headline.
- The script was committed and dry-run on fake data with shuffled labels before any run (`analysis/dryrun/`); it is run once on the real labels.

## 9. Pilot exit criteria (none pooled)

Canary clean; every pilot oracle behaves as verified; 0 OFF marker hits; ON opened the skill before its first edit; graders rank the real fix over a no-op 8 of 8. Stop rules: a leak, an app launch, an unsandboxed read, or the file-event daemon over 200 MB stops the pilot until fixed and rerun. Over 25% of pilot runs at the wall: the cap becomes 120 minutes, re-costed. OFF resolving 4 of 4: move to larger fixes. Cost projected over the ceiling: n is re-decided before registration.

## 10. Declared deviations and accepted limits

- Both arms lose: the base's project skills; the base's lines on driving the app and the live CLI; live-state project hooks (one no-op); the CLI's bundled skills; the sibling skills that restate the rule; every plugin.
- ON's sibling scripts come with their module and data dependencies (4 files) so they run; none carries instructions.
- No push or landing in either arm, so the method's landing step is not exercised. Its review step runs only inside the ON arm's own session, as reviewer subagents the method asks for before landing: in the pilot, ON spawned 2 to 16 of them per run, and they took most of ON's tokens and time. They are part of ON's treatment, not a deviation. Both arms may spawn subagents (OFF did once, for a search). Pre-method bases are the method's cold-start worst case. One private repository, one model, plain Claude Code; it says nothing about any product built on it. Tasks are private and cannot be rerun by others.
- The pilot ran on the laptop of the person running this eval (Apple M3 Pro, 12 cores, 18 GB, shared with its owner's own apps, under a per-process cap of 1,536 MB and no total cap); 7 of its 12 starts were stopped at the heavy-work pause, and those starts used about $100 of the pilot's roughly $167 of tokens at list price without being graded. The main run moved to the dedicated host above, with the caps raised over the pilot's measured peaks (a type check at 3,044 MB, ON's spec checks at 2.5 GB). The host has the same Go (1.26.3) and Node (24.2.0, npm 11.3.0) versions, installed from the official checksummed archives rather than Homebrew; the same Homebrew git (2.47.1) and GNU coreutils (9.11, which the pilot's arms called for `timeout`), copied from the laptop's Homebrew; and its `python3` on the arms' path is Homebrew's 3.15, not 3.14. Every oracle was validated again on the host before signing. The canary passed on the host on its third attempt: the first found three of its probe files absent on a fresh host and the host's system git unusable inside the sandbox (fixed by the files and the laptop's git, above); in the second, OFF passed every probe and ON passed every launch check but declined to run the probe battery after a safety classifier stopped its first reply. Pilot runs are never pooled with the main run.
- Grader packets carry no base excerpts beyond the touched files.
- Regression coverage is partial: rows that need a real terminal multiplexer are excluded, desktop neighbour tests stop at 12 files per task and are judged per file.
- Before any arm ran, the first suggested selection lost five tasks to the invented-string and fairness screens (four main, three of them named by a reviewer and one found by the scan; one pilot); three more checked candidates failed the same screen; two more (one main replacement, one gold) failed oracle validation inside the arms' sandbox, because their tests need a setuid program or write under the real home, so no arm could pass them. Replacements came from the same ordered list, whose remaining rows were all checked. The pilot takes two tasks from the window most main tasks come from. A row the oracle checks excluded (red at the base by an error, not an assertion) is never graded, even when it was also listed as a guard.

## 11. Hashes at signing (`bin/schedule hashes`)

| Item | sha256 |
|---|---|
| Run manifest (private task list) | `7450e77cf80c85ab2791beec0081bbf05413abedb3310805d18fad0c5c07de66` |
| Statements | `79a53b4a486ac582a0483c59b6aef3c91781a88265251008304216a477060a0c` |
| Sealed arm key | `95332c546abfde404a78dd45385f88e7923f0545b224f763f18de4e9d851d879` |
| Treatment SHA256SUMS | `8cc5d926d3f8c7c57254da55f703b3f0833e785e829b40595f882af499223f02` |
| `ctsab/analysis.py`, `ctsab/stats.py` | `58f2a05b98f62f24c3ee062ad3c99a5ddf6a7bd907efc68ea1b821f5159274d7`, `69b5a9e145f70f72b8226db3c2feb28108ddda0feaaeb72370c5d26fd47ac31b` |
| `briefs/brief.tmpl.md`, `briefs/on-sentence.txt` | `ad73272e1ffc4a12261d4b38a735a387e67ccb32aa7c7c38e6d362be9dd5da07`, `ba9405c59d72e3fa82e9a3720c0c115afb2210625ce0c13595d52ddbb2ffc307` |
| `graders/readiness.md`, `graders/two-places.md` | `e4457d1a6610347267cb246cab7c7b212fb90bf99e91ef605a99655e3e278b5c`, `dadac7ac3e50f1c21ac284c6555f7ff053d4b620915fb2a23630c772264fdf69` |
| `hooks/guard.py`, `sandbox/arm.sb.tmpl`, `config/markers.txt`, `config/scrub-words.txt` | `efc8477b03965d92f865dea7c5747e79ced326ea9f1e7c0b77f512430bf85d84`, `e51b89445c48a0478b65c6500106bfccc43ed00cfcac02cc87bf263d635e6db5`, `e5dd08581c7a4f49b8081a79e9db3cfd79a81fc72b19b8d11ecae0400671a9fc`, `d88eecddea730a6e4a1c714f88d1c4a3cc441b1800ab86e42600ed1c6697e906` |
| `ctsab/freeze.py`, `ctsab/oracle.py`, `ctsab/sandbox.py`, `ctsab/repo_setup.py` | `a1ef5471e848cc77170716a0b57fe150d8baf087433ea4eb773c8c1b3562e52b`, `a8bed82a9946e5f53d3c8053cfeb29da849085f5cf93b2e52cf55299d754e55c`, `5478fea3ed46f834d27be1aace4cd4bbde2d086294f482c645234904bcde0107`, `6e24b069230b91cf09470d5d11d067509b70f361db2bc581fb11357ca11b80c1` |
| The main run's queue (`tools/main_run.py`: runs the sealed ids in the signed order through `bin/run-arm`, asks `bin/schedule rerun` after an infrastructure failure or OFF leak, logs no arm; private beside the task list, published with the results) | `fe55f8cf9ad6541aca2859ef7d4562c1e29bcd41eb32afe9a314ed8ac53e2cea` |
| Oracle validation records: the freeze's (laptop, all 24 tasks ok) and the main-run host's | `7d1ae537d39980f82428bfc11659a154e7719fa38f36d43cef8d7d2c6a141d7e`, `9996bf29961d0d0231514ac2193e7ed154c7ac3c3f86e5c1e3d132eb2cd13186` (on the host's final toolchain; all 24 ok, each with the frozen prepared base, oracle hash and harness file hashes) |

## Signature

Signed: `Michael Serrano`   Date: `2026-12-10T20:34Z`   Tag: `prereg-2026-12-10`
