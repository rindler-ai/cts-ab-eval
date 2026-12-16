# Screening plan (exploratory), written 2026-12-12 before any screening run
Redacted copy for publication (PREREG-2 section 3): a home directory; each removal is marked [redacted: ...]. The private original's sha256 is 254625ad556c3db4609c9ce05d4245c623699d593481342df188a000dc240c69 (PREREG-2 section 11).

PRIVATE working plan. Screening ranks or drops candidates; it never claims an effect. A candidate that passes
goes to a confirmation on fresh held-out tasks under a new pre-registration the founder signs. Every
candidate tried, passed or not, is reported with the confirmation.

## Candidates (variant folders in [redacted: home directory]/cts-ab-work/variants, pinned by SHA256SUMS; harness branch `screen`, f7d77f0)

| Variant | brief.txt sha256 | Mechanism |
|---|---|---|
| v1-contract | c4e76c38... | contract-preservation gate: original tests of changed files run unmodified; new tests through existing helpers and options; injected types, payloads, signatures kept |
| v2-checklist-review | 2332e184... | one independent reviewer subagent, one round, fixed checklist anchored on the start commit and the statement |
| v3-contract-review | 8f346679... | v1 + v2 (run only if both v1 and v2 show something) |

All are OFF runs (no method skill, no CLAUDE.md line) plus the brief text. Same model, CLI, sandbox, guard,
caps and grading as the main run.

## Tasks and attempts

- Failed set (7): T02, T05, T06, T11, T17, T18, T22. T05 is kept but not counted as a target (its oracle
  feeds a shape the producer never emits); T06 is a long shot.
- Guards (4), drawn with random.Random('screen-2026-12-12').sample of the 13 tasks both arms fixed:
  T12, T15, T21, T23.
- S0, noise floor: plain OFF, 2 more attempts on each failed task (with the main run's 1: pass@3). 14 runs.
- S1: v1 on the 7 failed + 4 guards, 2 attempts each. 22 runs.
- S2: v2 on the same, 2 attempts each. 22 runs.
- Run order: S0, S1 and S2 shuffled together (seeded, tools/screen_run.py), interleaved by task, so no variant runs at a different time than another; one run at a time on the dedicated host.

## Decision rule for screening (fixed now)

A variant passes screening if, over its 2 attempts per task:
1. it resolves, in at least 1 of its 2 attempts, at least 2 counted targets. Counted targets are the tasks
   among T02, T06, T11, T18, T22 that plain OFF failed in all 3 of its attempts (S0 plus the main run). If
   S0 leaves fewer than 2 counted targets, the rule becomes: it resolves strictly more target attempts
   (out of 2 per task) than plain OFF's rate over 3 attempts predicts, by at least 2. AND
2. it resolves T17 in at least 1 of 2 attempts, AND
3. it resolves every guard in at least 1 of 2 attempts, AND
4. its tokens per run are at most 2.5x plain OFF's median on the same tasks.
A variant failing 2 or 3 is dropped whatever it gains. Ties go to the cheaper variant.

## Budget

Account 5, ceiling 49% of its week (the founder's 50% cap). Estimated about 25 points for S0-S2 (OFF run
about 0.3 points). Runs wait at the ceiling for the 2026-12-18 06:00Z reset.

## Considered and deferred (2026-12-12, before any screening run)

- v4 two independent attempts + selection (two subagents, each in its own worktree from the start commit, given
  only the statement; keep the attempt that passes the most of both attempts' tests and the changed files'
  original tests). Estimated 2.3-2.6x OFF's tokens, at the cap in rule 4. It helps only if OFF's failures are
  partly stochastic, which S0 measures (a counted target OFF resolves on a retry). Added as S4 only if S0 shows
  that; the addition and its reason are reported with every other candidate.

## Addendum, 2026-12-13 ~00:30Z (after 24 of 58 runs): S0 met the S4 trigger

S0's second plain-OFF attempt on T18 resolved it (run tfv7bb). So T18 is no longer a counted target, and OFF's
failures are partly stochastic, which is the condition written above for S4. S4 is added as written there:
v4-two-attempts (brief.txt sha256 f850989f..., pinned by its SHA256SUMS before any v4 run), 2 attempts on each of
the 7 failed tasks and 4 guards, 22 runs, under the same decision rule. The trigger is S0's alone; no v1 or v2
result enters the decision. S4 is ordered on its own (random.Random('screen-order-2026-12-12/S4')) and runs after
S0-S2, so it runs at a different time of day than they did; that is reported with it. Runs wait at the 49%
ceiling for the 2026-12-18 06:00Z reset. S3 is still decided once S1 and S2 finish.
The runner now writes back only the row it ran (tools/screen_run.py save_row, under screen/.order.lock), so a
phase ordered while a run is in flight is kept.

## Addendum, 2026-12-13 ~05:00Z (after 35 of 58 S0–S2 runs): the pool 2 oracle runs beside arms

From now on, the pool 2 oracle (pool2/oracle2.py, its own clone and Go cache) runs on this host at nice 19 while screening arms
run. It pauses between steps whenever a run's driver is up with no arm CLI, which is setup or grading (the driver grades
in-process). So grading never shares the machine with it, except for at most one step in flight.

Why: the oracle needs about 2–4 h of machine time. Screening would otherwise hold it back for about 15 h (S0–S2 and S4), and
the fresh held-out set is on the confirmation's critical path.

What this can change: arm wall time, by contention for memory and disk. Runs so far took 9–26 min, well under the arm's limit.
The summary reports each run's start time, so runs before and after 05:00Z can be compared.

## Addendum, 2026-12-13 ~12:30Z (after 54 of 58 S0–S2 runs): v1 passes, v2 is dropped, S3 is not run

Applied by screen/summarize.py on the host archive. Both verdicts are final: no outstanding run can change them.
- v1-contract PASSES. Rule 1: counted targets T02 2/2 and T22 2/2 (plain OFF 0/3 on each). Rule 2: T17 2/2.
  Rule 3: T12 1/1, T15 2/2, T21 1/2, T23 2/2. Rule 4: median tokens 0.82x plain OFF's. Its two outstanding runs
  (T06, T12) can only add to rule 1 or 3 and cannot move the median past 2.5x.
- v2-checklist-review is DROPPED. Rule 2: T17 0/2. Rule 1: 0 of the 4 counted targets, with every target attempt
  graded. Its outstanding run (T21, a guard) cannot change either.
- S3 (v3 = v1 + v2) is not run: the plan runs it only if both v1 and v2 show something, and v2 shows nothing.
The outstanding runs (S0 T17, S1 T06, S1 T12, S2 T21) still run, so the record is complete. S4 follows as written.
Final S0–S2 counts (2026-12-13 13:28Z, all 58 graded): v1 T06 0/2, T12 2/2, median tokens 0.76x; v2 T21 1/2, 1.04x;
plain OFF T17 2/3. Verdicts unchanged. The chain ordered S4 (22 runs) and started it at 13:28:05Z.

## Addendum, 2026-12-13 ~13:45Z (after S4's first run): v4 as written cannot work under `claude -p`; S4 stopped, S4b added

S4's first run (utjf7p, T12, a guard) ended with an empty patch. v4's step 2 says to start both subagents "at the same time"
and not to work on the task meanwhile. The agent started them in the background and ended its turn (7 turns, 57 s). Under
`claude -p` the session ends with that turn: the CLI waited 10 minutes for the background subagents, then stopped them
("Background tasks still running 10m after the last turn ... stopping them"), so no attempt was ever compared or kept. The
second S4 run (oc755e, T06) had already started the same way. This is a fault in the variant's text, not a measurement of the
mechanism. Plain OFF runs that chose background subagents on their own (3wttap, 5bzs90, nvr5he, p37zyq; v2's rahwoa) kept
working in the main turn; only nvr5he hit the 10-minute stop, with a 36 KB patch, so S0–S2 are unaffected.
- screen/STOP was set at ~13:42Z (its note says 13:50Z by mistake), so no further v4 run starts. The two v4 runs stand and
  are reported as v4's record; v4 is not judged by the rule.
- v4b-two-attempts-wait: v4's text with step 2 changed only to say to start both subagents in one message as ordinary calls
  that return their result, never in the background, because the session ends with the turn. brief.txt sha256 12cc02a3...,
  pinned by its SHA256SUMS before any v4b run. Phase S4b: 22 runs, same tasks and rule, ordered with
  random.Random('screen-order-2026-12-12/S4b'). Its first run is checked for the mechanism (both attempts return, one is
  kept by `git merge --ff-only`) before more spend; if it fails the same way, S4b stops too.
- Runs wait at the 49% ceiling for the 2026-12-18 06:00Z reset. If the founder signs pre-registration 2 for v1 first, S4b
  stops and is reported unfinished.
S4b's first run (uib807, T05, 2026-12-13 13:54–14:50Z) passed the mechanism check: both subagents returned to the main turn,
the agent ran the tests on each attempt (65 of 77 test files each), kept B on the smaller diff and brought it in with
`git merge --ff-only` (85 turns, 55 min). It cost 50.6M tokens, 2.7x S0's plain-OFF median (18.75M), and about 1 point of
the account's week. S4b continues on this week's remaining budget; whether it continues after the 12-18 reset is the
founder's choice (it would compete with the confirmation's budget).

## Addendum, 2026-12-13 ~16:35Z: S4b stopped unfinished; the founder chose to confirm v1

The founder answered at ~16:34Z: confirm v1 now, 2 runs per arm, the proposed adoption rule, no blind graders, account 3
added, the 5 audited statements fine, signed. screen/STOP was set; the runner stopped after the run in flight
(16:35:16Z). S4b ran 4 of 22 runs: T05 0/2, T23 1/1, T17 1/1, median tokens 2.08x plain OFF's (15.8M). Not judged by
the rule (incomplete); reported as stopped unfinished. Screening ends here: v1-contract is the only variant that passed.
