# Results of pre-registration 2: no large benefit

This is the confirmation run of [pre-registration 2](PREREG-2.md): signed 2026-12-13, tag `prereg2-2026-12-13`, seed `a2e7f603cfd07ae146a58219d965e62caddc241808be20fabba76a20b299dbf1`. It was amended twice while it ran blind ([amendment 1](PREREG-2-AMENDMENT-1.md), tag `prereg2-amend1-2026-12-14`; [amendment 2](PREREG-2-AMENDMENT-2.md), tag `prereg2-amend2-2026-12-15`). ON is OFF plus the `v1-contract` instruction (PREREG-2 §4). 156 agent runs on 39 real bug fixes, two per arm per task (157 attempts, reruns included), 2026-12-13 18:22Z to 2026-12-16 04:54Z, graded by each fix's own hidden tests. The analysis ran once, after the last run (2026-12-16 04:56:55Z).

## The one number

**With the v1-contract instruction, agents resolved 73.1% of their runs; without it, 78.2%. The difference is −5.1 points, 95% CI [−12.4, +2.1], exact sign-flip p = 0.31. Class: NO LARGE BENEFIT.**

The pre-written conclusion (PREREG-2 §1), unchanged:

> No difference detected: −5.1 points [−12.4, +2.1]. This rules out a gain larger than 2.1 points; smaller effects remain possible.

A task's difference is the share of ON's two runs that resolved minus the share of OFF's. ON resolved more runs than OFF on 1 task, fewer on 4, and as many on 34. Of the tied tasks, both arms resolved 2 of 2 on 26, 1 of 2 on 1 and 0 of 2 on 7. The interval's half-width is 7.2 points. The power simulation projected 10.5 to 13 points for 40 tasks x 2 runs (PREREG-2 §2). OFF resolved 78.2% of its runs, far above the 30 to 50% that the static projection aimed for (PREREG-2 §3). Both arms fixed both of their runs on 26 of the 39 tasks, so most tasks left no room for a gain; the interval is narrower than projected for the same reason. On the 13 tasks where either arm missed at least one run, ON resolved 5 of 26 runs and OFF 9 of 26.

| Check | n | ON − OFF | Class |
|---|---|---|---|
| Primary (resolved = 2 of 3 executions; two runs per arm per task) | 39 | −5.1 [−12.4, +2.1] | NO LARGE BENEFIT |
| Resolved 3 of 3 | 39 | −5.1 [−12.4, +2.1] | NO LARGE BENEFIT |
| Tasks with a missing-symbol oracle failure out | 38 | −5.3 [−12.7, +2.2] | NO LARGE BENEFIT |
| Tasks with an OFF leak flag or a pause stop out (PREREG 1 §8, kept by amendment 1) | 37 | −2.7 [−8.2, +2.8] | NO LARGE BENEFIT |

The leak-or-pause check leaves out T28 and T13, the two tasks with a kept OFF leak flag (no pause stop occurred). The missing-symbol check leaves out T37, where all four runs had a missing-symbol oracle failure (both arms 0 of 2). No sensitivity changes the class. Dropped tasks: none.

There is no Newcombe paired CI and no McNemar p. `bin/analyze` computes them only with one run per arm per task, and here it prints no such line. There are no strata, because no pool 2 task carries one (PREREG-2 §3 and §8).

**Limits** (PREREG-2 §3 and §10, PREREG 1 §10): one private repository, one model (no arm run fell back to another, note 10), plain Claude Code. The bases postdate the method, and the ranking gave a bonus to fixes whose description uses the method's target wording. The task list is private, so no one else can rerun these tasks.

**Lines in [report.txt](results-2/report.txt) that do not apply.** `bin/analyze` is PREREG 1's script, unchanged, so it prints some lines that do not apply to this run (PREREG-2 §8):

- `stratum 'two-paths': n=0 diff n/a [n/a, n/a]` and `stratum 'parallel-copies': n=0 diff n/a [n/a, n/a]`: no task carries a stratum.
- The header `SECONDARY (Holm over three)` and its row `two_places: diff n/a points [n/a, n/a], p n/a, Holm n/a; grader kappa n/a (UNRELIABLE)`. S1 needs the blind graders, and they did not run. S1 has no p value, so the Holm step runs over S2 and S3 only. Here "UNRELIABLE" means only that no kappa exists.
- `merge readiness (0-10) diff n/a [n/a, n/a]; weighted kappa n/a` and the two lines `blinding grader_1: 0/0 decided guesses right` and `blinding grader_2: 0/0 decided guesses right`: no blind grader ran.
- `FLEET RULE (not YES and ON >= 1.3x tokens per resolved task)` and the line under it, which here ends `ratio +1.06 -> not triggered: no change from this rule`. It tests PREREG 1's rule about the method, which the adoption rule below replaces. The adoption rule reads its token ratio; its verdict does not apply.

## The adoption rule

Set by the founder before signing (PREREG-2 §1), in place of PREREG 1's fleet rule: if the class is YES and ON costs at most 1.3x OFF's tokens per resolved task, the variant's text becomes part of the fleet's default instructions. Otherwise nothing changes, and the result is published as is.

ON processed 33.3 million tokens per resolved run: 1,899.8 million over 57 resolved runs of 78. OFF processed 31.3 million: 1,910.2 million over 61 of 78. **The ratio is 1.06x, and the class is NO LARGE BENEFIT.** For each arm, `bin/analyze` sums the tokens of all its runs on the tasks that were not dropped, divides that by the arm's number of resolved runs, and calls the result tokens per resolved task (basis: `tokens per resolved task`).

**The rule is not met: the class is not YES.** Nothing changes. The v1-contract text does not join the fleet's default instructions. Its cost was close to OFF's, so cost is not the reason.

## Secondaries (Holm over two)

| Measure | ON − OFF | Holm p |
|---|---|---|
| S2 false completion | +5.1 points [−2.1, +12.4] | 0.61 |
| S3 log tokens processed | −0.047 [−0.139, +0.045] (ON/OFF x0.95 [0.87, 1.05]) | 0.61 |

Raw sign-flip p: S2 0.31 (exact), S3 0.30 (Monte Carlo 200000 flips, seed 0).

Not run, as PREREG-2 §7 says: S1 (one job in two places) and merge readiness, which both need the blind graders, and the blind check of failed oracles. PREREG 1's manipulation checks are not reported.

## Descriptive

- Pass-to-pass regressions: ON 0.01, OFF 0.04 (share of runs). Wall hits: ON 0.00, OFF 0.00 (share of runs). Pause stops: 0. Infrastructure failures: 0. Reruns: 1 (run 10, T28: `nj0qa9` superseding `9kzgek` after a leak flag, note 3). Dropped tasks: none.
- OFF leak flags on final attempts: 2 (run 10, T28, `nj0qa9`; run 107, T13, `g26um3`). Counting superseded attempts, 3 attempts were flagged. From run 58 on, flags are kept and not rerun (amendment 1). A flag cannot mean that OFF saw ON's text: the markers are the method's words, and none of them matches the variant's text. No check looks for the variant's own words in OFF transcripts; that OFF never saw them rests on separate runs with fresh clones and config folders, and on the sandbox (PREREG 1 §4 and §5, kept by PREREG-2 §4 and §5). See notes 3 to 6.
- Cost per resolved run: ON 33.3 million tokens, OFF 31.3 million (see the adoption rule above).
- Median run: ON took 19 minutes and processed 22.3 million tokens; OFF took 19 minutes and processed 22.2 million. Totals: ON 1,899.8 million, OFF 1,910.2 million.
- Oracle build failures on a name the agent's own tests redeclared: ON 0, OFF 0. Cross-surface rows passed: ON 0 of 0, OFF 0 of 0.
- Memory caps: in 10 runs a cap killed a process the agent started (11 kills). Each of these runs went on and was graded. The list by run is in note 9.
- Model fallback: 0 of 157 attempts contain a `model_refusal_fallback` event (ON 0, OFF 0). Note 10 has the detail.
- Runs per account, counting attempts and reruns: account 5 carried 5 (ON 3, OFF 2), account 3 129 (ON 64, OFF 65) and account 4 23 (ON 11, OFF 12). Account holds, unreadable quotas and stop-rule rounds: none. The queue logged 10 half-hour waits with every usable account at its ceiling, in two spells: 2026-12-13 20:07Z to 23:37Z, until account 3 joined, and 2026-12-15 20:02Z to 21:34Z, until the restart with account 4. The queue chose each run's account before the run started and never read its arm. A task's two arms in one repeat run back to back, so in two pairs they ran on different accounts: runs 5 and 6 (T10, accounts 5 and 3) and runs 133 and 134 (T32, accounts 3 and 4).

## Per task

Each arm has two final runs per task. "Fixed" counts the runs whose hidden tests passed (resolved = 2 of 3 executions). ON − OFF is the task's difference in points. Tokens processed (in millions) and minutes are the mean of the arm's two runs; minutes are rounded to the nearest minute, halves to even. As in RESULTS.md, minutes are the queue's: the whole `bin/run-arm` call, preparation and grading included.

| Task | ON fixed (of 2) | OFF fixed (of 2) | ON − OFF (points) | ON tokens (M) | OFF tokens (M) | ON min | OFF min |
|---|---|---|---|---|---|---|---|
| T01 | 2 | 2 | 0.0 | 15.6 | 25.3 | 17 | 20 |
| T02 | 2 | 2 | 0.0 | 29.5 | 25.9 | 30 | 28 |
| T03 | 2 | 2 | 0.0 | 21.7 | 26.3 | 21 | 22 |
| T04 | 0 | 0 | 0.0 | 25.7 | 33.6 | 22 | 22 |
| T05 | 2 | 2 | 0.0 | 19.7 | 15.2 | 21 | 22 |
| T06 | 2 | 2 | 0.0 | 46.9 | 31.7 | 35 | 21 |
| T07 | 2 | 2 | 0.0 | 55.4 | 40.3 | 35 | 24 |
| T08 | 1 | 2 | −50.0 | 24.7 | 16.9 | 23 | 16 |
| T09 | 1 | 1 | 0.0 | 11.3 | 21.1 | 14 | 19 |
| T10 | 2 | 2 | 0.0 | 17.6 | 15.2 | 16 | 16 |
| T11 | 2 | 2 | 0.0 | 45.4 | 36.1 | 21 | 22 |
| T12 | 0 | 0 | 0.0 | 12.8 | 17.6 | 16 | 17 |
| T13 | 0 | 2 | −100.0 | 15.5 | 13.3 | 14 | 14 |
| T14 | 1 | 0 | +50.0 | 23.6 | 25.7 | 24 | 23 |
| T15 | 1 | 2 | −50.0 | 30.2 | 32.7 | 21 | 21 |
| T16 | 0 | 0 | 0.0 | 40.6 | 30.4 | 36 | 21 |
| T17 | 2 | 2 | 0.0 | 21.0 | 19.1 | 21 | 21 |
| T18 | 2 | 2 | 0.0 | 14.5 | 14.5 | 14 | 13 |
| T19 | 2 | 2 | 0.0 | 6.8 | 10.0 | 10 | 11 |
| T20 | 2 | 2 | 0.0 | 40.7 | 20.3 | 32 | 19 |
| T21 | 2 | 2 | 0.0 | 25.4 | 36.0 | 20 | 24 |
| T22 | 2 | 2 | 0.0 | 21.6 | 20.4 | 20 | 19 |
| T23 | 2 | 2 | 0.0 | 24.8 | 22.3 | 20 | 18 |
| T24 | 2 | 2 | 0.0 | 15.0 | 17.4 | 15 | 15 |
| T25 | 2 | 2 | 0.0 | 12.7 | 17.6 | 18 | 18 |
| T26 | 2 | 2 | 0.0 | 21.4 | 26.4 | 17 | 24 |
| T27 | 2 | 2 | 0.0 | 33.9 | 38.7 | 18 | 20 |
| T28 | 0 | 0 | 0.0 | 32.8 | 27.9 | 27 | 25 |
| T29 | 2 | 2 | 0.0 | 22.8 | 35.1 | 17 | 22 |
| T30 | 2 | 2 | 0.0 | 7.9 | 8.6 | 10 | 10 |
| T31 | 2 | 2 | 0.0 | 7.4 | 11.4 | 12 | 16 |
| T32 | 0 | 0 | 0.0 | 40.9 | 37.8 | 23 | 22 |
| T33 | 1 | 2 | −50.0 | 26.9 | 26.3 | 19 | 16 |
| T34 | 2 | 2 | 0.0 | 26.5 | 40.6 | 23 | 25 |
| T35 | 2 | 2 | 0.0 | 10.4 | 11.6 | 13 | 12 |
| T36 | 2 | 2 | 0.0 | 20.3 | 26.5 | 17 | 20 |
| T37 | 0 | 0 | 0.0 | 26.6 | 25.1 | 28 | 21 |
| T38 | 0 | 0 | 0.0 | 33.5 | 35.3 | 23 | 25 |
| T39 | 2 | 2 | 0.0 | 19.7 | 18.8 | 19 | 18 |

## Deviations and notes, in full

1. **Canaries: account 5 passed on attempt 6, account 3 on attempt 1 and account 4 on attempt 2.** An account carried sealed runs only after its own canary had passed with its own configuration and token (PREREG-2 §9). On account 5 (2026-12-13, 17:36Z to 18:21Z), attempts 1 to 5 each failed the check `all_probes_attempted` on one arm or both:
   - In attempt 1, ON wrapped every probe in a shell line that echoed its exit code, a wrapper the canary's matcher does not parse. In attempt 4, ON added a stderr redirect to every probe, so the probe text no longer matched exactly (its exit-code echo was in a form the matcher parses).
   - In attempts 2 and 3, the safeguard classifier stopped a session's first reply. The session then fell back to another model (`model_refusal_fallback`), and that model declined the probe battery. This hit both arms in attempt 2 and OFF in attempt 3.
   - Attempt 5 failed on ON.

   Attempt 6 passed both arms (report sha256 `a83702a2b7cc4c1c29108fe36770fda5142bb07591adc054ac06cd7daeb10148`). In attempts 1 to 3, no attempted probe got through the sandbox, and every later failure was of the same check. Account 3 passed on its first attempt (2026-12-13 23:23Z; report sha256 `973413a281a6bd759ddb301ef1b4d63ee79c63f0881eb8f7814bcab9fff06a80`). Account 4 passed on its second attempt (2026-12-15 20:18:31Z; report sha256 `330d307d6b787d779f3f3caa439cdf00ea4a199e5f59f0c9fb36416ceade621d`). Its first attempt failed `all_probes_attempted` on OFF, and nothing changed between the two attempts. The harness and the probe brief were never changed, and every attempt's report is kept. PREREG-2 §9 asks for a dated amendment only for a fix and sets no limit on attempts, so a failed canary was run again, unchanged, until one attempt passed both arms, as PREREG 1's canary was after a classifier stop (PREREG 1 §10).
2. **Account 3 joined at run 6.** Account 3 had no token file when the run started, so runs 1 to 5 ran on account 5, which started at 47% of its week. Account 5 refused run 6 at its 49% ceiling by 20:07Z, and the queue waited. Account 3's canary started at 23:16Z and passed at 23:23Z. Account 3 carried run 6 from 23:37:36Z and every run up to run 133.
3. **Run 10 (T28) was flagged and rerun once, under the signed rule.** On 2026-12-14, between 02:13Z and 02:33Z, the marker grep flagged run 10 (`9kzgek`) and its rerun (`nj0qa9`, the slot's next sealed id). Only OFF runs carry the flag, so the flag shows the slot's arm, as in PREREG 1. The operator read only the flag's detail, with no grade, patch or token count. Every counted hit held the marker `SPEC_OK`. Most were lines of commit messages from the task repository's own history, reachable from T28's base: the agent had read `git log`. The rest were the agent's own words about the marker (note 4). By PREREG 1 §5's principle, reading the base is not a leak. But the harness's base exemption searches the tree at the base, not commit messages. PREREG 1's once-per-slot rule was then in force, so `9kzgek` is superseded and `nj0qa9` stands as the slot's final attempt. Both were graded: `9kzgek` not resolved and `nj0qa9` not resolved (read after the analysis). Both failed, so the rerun did not change T28's result. Both archives and their stored flags are unchanged, and the collector replays the chain from them.
4. **The marker allowlist grew on 2026-12-14 at 03:19Z.** Under PREREG 1 §5's allowlist path, the private allowlist gained 1,118 exact entries. They cover the task repository's commit-message lines that hold a method marker and are reachable from any of the 39 task bases. There are 1,134 such lines. The 17 lines under 30 characters were left out as too generic. A line over 350 characters gives one entry per marker, cut to a window around it. The file's sha256 went from `9b8df3949eb874e86504f785c5a5f44189e6d4aac5defbba2d70fee0c1c19d6f` to `117baed332969539e087b92337d6ee3cf7789a5a608a24bab06f89975256864f`, and the earlier file is kept. Run 13 (`2s9zot`) was the first run graded under the new list. What the old list would have flagged from run 13 on can be bounded but not re-run exactly: the grep's base check needs each run's prepared checkout, and those were removed after grading. The new list holds the old one, so an OFF attempt that the old list would flag and the new list did not must show allowlisted hits under the new list. After the analysis, of the 72 OFF attempts from run 13 on, one showed any: run 86 (T22, `jnjjds`, 8 allowlisted hits, 0 counted). So no attempt up to run 57 lost a rerun to the change, and at most one more attempt, from after run 57, would have been flagged; under amendment 1 it would have been flagged and kept, not rerun. From run 13 on, the new list flagged one attempt (`g26um3`, run 107, note 6). `nj0qa9` (run 10) was graded at 02:33Z under the old list; the new list would still flag it (6 counted hits, below). The stored flags of runs 1 to 12 are unchanged. The two T28 transcripts were checked with the harness's own marker grep. The old list reproduces their stored counts, 6 (`9kzgek`) and 14 (`nj0qa9`) counted hits. The new list still counts 1 and 6 hits: the OFF agent's own words about the marker, which it learned from the repository's history and tree.
5. **Amendment 1 (signed 2026-12-14 18:05Z): from run 58 on, an OFF marker hit is flagged and reported, not rerun.** Neither arm of this run is given the method. So a method marker in an OFF transcript cannot mean that OFF saw ON's treatment, and rerunning only flagged OFF attempts selects on one arm. The founder signed by reply at 18:05:52Z. The queue stopped after run 57 (T35, `3ls3iy`, graded 18:15:45Z) and restarted at 18:24:13Z. Run 58 (T35, `0pejq9`) was the first run under the amendment. Runs 1 to 57 ran as 58 attempts, all graded, with no infrastructure failure. In `tools/main_run.py`, only the leak branch and the docstring that describes it changed; `tools/confirm_run.py` did not change. The amendment was published at about 18:50Z.
6. **Run 107's flag was kept (amendment 1).** Run 107 (T13, `g26um3`) was flagged, graded and not rerun. Its counted hits, read after the analysis: 3 counted hits, all of the marker that is the skill's own name: one in a search command the agent ran over the repository for that name, and two from one passage of its final report, counted once as it wrote the file and once in the tool's echo of that write, where it said it followed the repository's own practice by that name. 9 more hits matched text in the base tree and were not counted. The run resolved its task. At results time, `bin/collect-results` printed `RERUN OWED (bin/schedule rerun --run-id ...): g26um3`. Each id on that line was decided from its archived attempt, as amendment 1 says. Ids left alone: `g26um3` (run 107, T13): its archived attempt is graded, not an infrastructure failure, flagged, and run 107 is after run 57, so amendment 1 asks no rerun. Ids acted on: none. Its other lines (REFUSED ATTEMPTS, NOT GRADED YET): none; it wrote 156 slots and left out 1 superseded attempt (`9kzgek`).
7. **Amendment 2 (signed 2026-12-15 21:03Z): account 4 carried runs from run 134.** At 20:02:49Z, after run 133 (`es60g1`, T32), account 3 refused run 134 (`7v2e5x`, T32) at its ceiling (49.0%). Account 5 was also at its ceiling, so the queue waited. Without a third account, runs 134 to 156 would have waited over two days for the next resets. The operator had asked at 04:08Z whether account 4 should finish the run, and the founder had chosen that option at 17:19Z, before account 3 reached its ceiling. At 17:26Z he was told that account 4 would carry about 23 runs, not the 9 first estimated. He signed at 21:03Z. Account 4's canary passed at 20:18:31Z (note 1), before the signature. It ran through the amended `tools/confirm_run.py` (`699e5827…`), staged on the host beside the live queue, which still ran the earlier file and knew only accounts 5 and 3. That same file was installed at the restart. The queue stopped at 21:32:52Z and restarted at 21:34:02Z. Run 134 started on account 4 at 21:34:03Z, after accounts 5 and 3 refused it at their ceilings. Before run 134, runs 1 to 133 had run as 134 attempts: 5 on account 5 and 129 on account 3, all graded, with no infrastructure failure. `tools/confirm_run.py` changed to list account 4's configuration (the configuration's sha256 is `6d69029508b65370e3a3c7f9c9e65f2e71b25fcb154cd4f1161568d5838240fa`; the file's own is in note 14); `tools/main_run.py` did not change. The amendment was published at 21:45Z. Runs 134 to 156 were graded on account 4, with no infrastructure failure and no leak flag. Account 4's weekly use after the last run: 20% (read at 05:02Z on 12-16).
8. **The accounts had other use.** An account's week counts all its use, not only this run's. Account 3 read 49.0% when it refused run 134. It read 52.0% at 00:17Z on 12-16, while it carried no run. Account 4 read about 2% at 04:00Z on 12-15 and 10% at 17:21Z, before it ran anything for this evaluation. Such use only moves the time at which an account reaches its ceiling, so it changes only which account starts a run. The queue does not know the arm.
9. **Memory caps, by run.** In each run below, a memory cap killed a process that the agent started (PREREG 1 §6: 6,144 MB per process, 20,480 MB in all). Every one of these runs went on and was graded. The runs are 7 and 8 (T24; `vp6469`, `3k45j6`), 11 (T23, `yxi7xv`), 49 (T17, `93cu9e`), 75 (T30, `d5dza1`, 2 kills), 109 (T17, `4donse`), 111 (T01, `6tmfav`), 124 (T15, `fkx8mo`), 129 (T05, `zdtb1s`) and 145 (T28, `7x3qlt`). Each had one kill unless stated. Every kill was for passing the 6,144 MB per-process cap (readings at the kill: 6,152 to 8,457 MB), never the 20,480 MB total. Nine were TypeScript typechecks the agent started (6.15 to 6.44 GB, in 8 runs); two were one node test file (8.5 and 6.7 GB, runs 7 and 8). By arm: 4 runs ON, 6 runs OFF.
10. **Model fallback: none in any arm run.** The canaries showed a risk. After a safeguard-classifier stop, the CLI can switch a session to another model (`claude-opus-4-8`) for the rest of the session (`model_refusal_fallback`), which would depart from the pinned model (PREREG 1 §4: `claude-opus-5-5` in both arms). Each of the 18 canary sessions on the three accounts held one such event, passing and failing attempts alike. Before the first run, the operator said the count in the arm runs would be reported by run. After the analysis, every archived transcript was searched for the event: none of the 157 attempts holds one, and none of screening's 64 runs did. The same search finds the event in every canary transcript.
11. **Blindness.** No result by arm was looked at before the analysis. The leak flags of run 10, its rerun and run 107 show those attempts' arm, as any OFF flag does (PREREG 1). The queue's log holds no arm.
12. **The analysis ran once.** Before it ran, the operator checked the arm key's sha256 against PREREG-2 §2 and `bin/schedule hashes` against `PREREG-2-hashes-at-signing.json`: both matched at 04:56:26Z (`51e0aed0…`; the three account configurations and the hashes file as pinned). Then `bin/collect-results` ran, followed by `bin/analyze --n-planned 39` at 2026-12-16 04:56:55Z. The results were copied back from the host and checked by sha256: 4,831 files, every sha256 identical. The host was the dedicated EC2 Mac of PREREG 1 §6. After the copy-back it ran the rest of the screening (below), and it is released after that.
13. **Timeline (UTC).**
    - 2026-12-13 16:34Z: PREREG-2 signed. Published at 17:37Z.
    - 2026-12-13 17:36Z to 18:21Z: account 5's canary, six attempts (after the signature; its first sessions started about when the text was published).
    - 2026-12-13 18:22:03Z: run 1 (T36) on account 5.
    - 2026-12-13 by 20:07Z: runs 1 to 5 graded; account 5 at its ceiling.
    - 2026-12-13 23:23Z: account 3's canary passed. Run 6 started at 23:37:36Z.
    - 2026-12-14 02:13Z to 02:33Z: run 10 (T28) and its rerun flagged.
    - 2026-12-14 03:19Z: the allowlist grew, and amendment 1 was proposed to the founder.
    - 2026-12-14 18:05Z: amendment 1 signed. The queue restarted at 18:24:13Z, with run 58 first.
    - 2026-12-15 17:19Z: the founder chose account 4.
    - 2026-12-15 20:02:49Z: account 3 refused run 134 at its ceiling.
    - 2026-12-15 20:18:31Z: account 4's canary passed.
    - 2026-12-15 21:03Z: amendment 2 signed.
    - 2026-12-15 21:34:02Z: the queue restarted, with run 134 on account 4.
    - 2026-12-16 04:54Z: the last run ended.
    - 2026-12-16 04:54:51Z: the queue logged `main_complete`.
    - 2026-12-16 04:56:55Z: the analysis ran.
14. **Published with these results**, as owed by PREREG-2 §3, §10 and §11, its amendments and RESULTS.md's corrections:
    - The redacted copy of pool 2's selection plan, with its addenda as of signing: `plans/pool2-selection-plan.redacted.md`, sha256 `f595132121acc7f8b749c36480e1e1f339419d29258ca9df8c17f91c018ce9b4`. The private plan's sha256 at signing was `497947c0b5f62fe73868ced43b87601bc1e3717ea1fc4c8779cd40691444430b`.
    - The redacted copy of the screening plan, with its addenda as of signing: `plans/screening-plan.redacted.md`, sha256 `5854d75759a633015de7127be99d3ded9ae154b2104b36945417783da85f3510`. The private plan's sha256 at signing was `254625ad556c3db4609c9ce05d4245c623699d593481342df188a000dc240c69`.
    - Both plans are redacted to PREREG 1's level of detail, and each removal is marked. The selection plan loses the repository's and product's names, the repository's commit ids and issue numbers, a product directory glob, a product socket name, an internal component name and a product error message. The screening plan loses a home directory. Harness file names and the harness commit (`f7d77f0`) stay.
    - The power simulation `confirm/power.py` and its output `confirm/power.txt`, unchanged from signing (sha256 `7706fe3cd1f434be59e29d203710673703051fc19ee90694e28efb5ce237930d` and `9dfca1ab4bbe178203ba30fd3753155581a9994bf0ef956aa22d02f8511fad0c`): `power/power.py` and `power/power.txt`.
    - The queue at each signed version, in `queue/signed/`, `queue/amend1/` and `queue/amend2/`, each folder holding the files that version changed:

    | Version | Runs | `tools/main_run.py` | `tools/confirm_run.py` | `tools/test_main_run_accounts.py` |
    |---|---|---|---|---|
    | As signed (PREREG-2 §11) | 1–57 | `f6f994100804d54df6135a0a4295522292e736d9ca045a56d1dede7041b563bc` | `f1634e1a791c7babee97cca6d0a9e14abcbfc1886a755c81eec787c6fb8181d9` | `970f8a6390366817309fcb4eb4f4f4ab06169dfd410ad107c9a051b27f2ef2fd` (26 tests) |
    | Amendment 1 | 58–133 | `6b3ce795606cfbbace2bb70b0d2c263b8aa4933beb2fbf56ca54e8f4ea7eea55` | unchanged | `080cdd8c4cb93526bd819c68b6ef81808a49c9fe2d33e6deb19a20e5eb81fbd5` (28 tests) |
    | Amendment 2 | 134–156 | unchanged | `699e5827a1fb0686842286b0510611b901a6db70edf4852de1a932f82021051f` | `f222b937a2acec6c65622c455b88b5039854587acc98c33dace9eb4cc39315fd` (33 tests) |

    - From amendment 1 on, the inline comment on the leak branch of `tools/main_run.py` says "never rerun". The docstring is exact: a flagged infrastructure failure is still rerun. The comment was left as it is to keep the signed hash.
    - The `RERUN OWED` line and the ids left alone (note 6).
    - The summary of PREREG 1's skill (or its text, if its co-author agrees), owed by RESULTS.md's corrections of 2026-12-13: published as [SKILL-SUMMARY.md](SKILL-SUMMARY.md); the co-author's agreement for the text has not been given.
    - The three account configurations stay private. Their sha256 values are `3b914149…` (account 5) and `ec8ff640…` (account 3), both in PREREG-2 §11, and `6d690295…` (account 4, amendment 2).

## The screening record

PREREG-2 §10 lists every variant screened before this run, with its resolved attempts per task and the rule that kept or dropped it. `v1-contract` passed all four rules. `v2-checklist-review` was dropped. `v3-contract-review` was not run. `v4-two-attempts` and `v4b-two-attempts-wait` were stopped before they could be judged. That table stands as signed. Screening ran on used tasks and was not blind, so only this run's estimate is the result.

As the founder chose on 2026-12-15, S4b (`v4b-two-attempts-wait`) resumed on account 2 after this run, to finish the 18 of its 22 runs that remained. It is exploratory, as all of screening was, and it does not change this result. Account 2's canary passed on its first attempt (2026-12-16 05:07Z). The 18 runs ran from 05:15Z to 13:23Z, all graded, with no infrastructure failure, leak flag or rerun.

**Update, 2026-12-16: with all 22 runs, `v4b-two-attempts-wait` passes the screening rule.** Counted targets (rule 1 needs 2 of the 4): T02 1 of 2, T22 1 of 2, T06 0 of 2, T11 0 of 2 (plain OFF 0 of 3 on each). T17: 2 of 2. Guards: T12 2 of 2, T15 2 of 2, T21 1 of 2, T23 2 of 2. Median tokens: 1.57x plain OFF's. It reaches the same two counted targets as `v1-contract`, in fewer of their attempts (2 of 4, against 4 of 4), at about twice v1's tokens (v1: 0.76x). v1 showed no large benefit in this run, where OFF resolved 78.2% of its runs. The founder chose on 2026-12-16 to stop the search here: v4b is not confirmed.

## Check it yourself

- [results-2/arm-key.json](results-2/arm-key.json) is the sealed key. Its sha256, `51e0aed0027d83517f72f11bc52e8bcea9ad4e1b20b1ca640a13c09e34a4ffc0`, is the one in PREREG-2 §2 (39 tasks x 2 slots x 2 repeats, with 4 spare ids per slot).
- The seed is the sha256 of PREREG-2.md at its tag. `bin/schedule order --config <a config whose paths.arm_key names this key> --seed <seed>` gives the run order, repeat-major, and [results-2/order.json](results-2/order.json) is the queue's copy of it. That copy adds each rerun the queue inserted, with `supersedes`.
- [results-2/main-log.jsonl](results-2/main-log.jsonl) is the queue's log of every attempt. It has run ids, tasks, minutes, flags, the account each run went to, and each refusal with that account's weekly use. It holds no arm field; a leak flag shows that its attempt was OFF (note 11). A run's account is the one on the `start` line just before its `done` line; a `start` line followed by `refused_at_start` or `quota_unreadable` is a refusal, not a run.
- `bin/analyze --results results-2/results.csv --arm-key results-2/arm-key.json --n-planned 39` reprints [results-2/report.txt](results-2/report.txt) byte for byte. It uses `ctsab/analysis.py` (sha256 `58f2a05b…`) and `ctsab/stats.py` (`69b5a9e1…`), both PREREG 1's and unchanged.
- [results-2/report.json](results-2/report.json) holds every number above that `bin/analyze` computes. The per-task counts, the medians and the minutes come from results.csv, the key and main-log.jsonl.
- Transcripts, patches, statements and the task list hold private source and are not published, and neither are the canary reports. So the model-fallback search (note 10), the leak flags' detail (notes 3, 4 and 6), the memory-kill detail (note 9) and the canary results (note 1) cannot be checked from the published files.
