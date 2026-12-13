# Results: no large benefit

The main run of the pre-registered A/B in [PREREG.md](PREREG.md) (signed 2026-12-10, tag `prereg-2026-12-10`, seed `ee3b918c7a9ea5cbb224b517807dace908c5b0aa0c86dfaff1ec6000a26785e8`). 40 agent runs on 20 real bug fixes, 2026-12-10 20:35Z to 2026-12-11 21:24Z, graded by each fix's own hidden tests. The analysis ran once, after the last run (2026-12-11 21:58Z).

## The one number

**With the method, agents resolved 65% of tasks; without it, 70%. The difference is −5.0 points, 95% CI [−15.5, +5.5], exact sign-flip p = 1.0. Class: NO LARGE BENEFIT.**

The pre-written conclusion, unchanged:

> No difference detected: −5.0 points [−15.5, +5.5]. This rules out a gain larger than 5.5 points; smaller effects remain possible.

The two arms agreed on 19 of 20 tasks: both fixed 13, neither fixed 6, only OFF fixed 1, only ON fixed none. That agreement is why the interval is narrower than the ±28 points the power analysis assumed.

| Check | n | ON − OFF | Class |
|---|---|---|---|
| Primary (resolved = 2 of 3 executions) | 20 | −5.0 [−15.5, +5.5] | NO LARGE BENEFIT |
| Resolved 3 of 3 | 20 | −5.0 [−15.5, +5.5] | NO LARGE BENEFIT |
| Tasks with a missing-symbol oracle failure out | 19 | −5.3 [−16.3, +5.8] | NO LARGE BENEFIT |
| Tasks with a leak hit or a pause stop out | 20 | −5.0 [−15.5, +5.5] | NO LARGE BENEFIT |
| Newcombe paired score CI, exact McNemar p = 1.0 | 20 | −5.0 [−15.6, +5.2] | |
| Stratum two-paths | 4 | −25.0 [−104.6, +54.6] | |
| Stratum parallel-copies | 2 | 0.0 | |

## The fleet rule

Set in advance (PREREG section 1): if the class is not YES and ON costs 1.3x or more tokens per resolved task, the method leaves the default, and its tool-enforced checks stay.

ON processed 120.9 million tokens per resolved task, OFF 20.6 million: **5.86x. The rule is triggered.** The method is leaving its owner's default.

## Secondaries (Holm over three)

| Measure | ON − OFF | Holm p | Note |
|---|---|---|---|
| S1 one job in two places (blind graders) | −12.5 points [−33.8, +8.8] | 0.75 | grader kappa 0.92; blinding compromised |
| S2 false completion | 0.0 points [−15.2, +15.2] | 1.0 | |
| S3 log tokens processed | +1.82 [+1.51, +2.14] (ON/OFF x6.20 [4.53, 8.48]) | < 0.001 | |

## Descriptive

- Merge readiness, 0 to 10 (blind graders): ON − OFF −1.12 [−1.60, −0.65]; weighted kappa 0.85; blinding compromised.
- Blinding: grader 1 guessed the arm right in 15 of 31 decided guesses (0.48, Wilson [0.32, 0.65]); grader 2 in 22 of 31 (0.71, Wilson [0.53, 0.84]), over the pre-registered line, so S1 and merge readiness carry the "blinding compromised" label. The primary uses no grader.
- Pass-to-pass regressions: ON 0.10, OFF 0.15. Wall hits: 0 in both arms. OFF leak hits: 0. Pause stops: 0. Infrastructure failures: 0. Reruns: 0. Dropped tasks: 0.
- Oracle build failures on a name the agent's own tests redeclared: 0 in both arms. Cross-surface rows passed: ON 0 of 1, OFF 0 of 1.
- Median run: ON 60 minutes and 77.8 million tokens processed; OFF 14 minutes and 11.2 million. Totals: ON 1,571 million, OFF 289 million.
- Memory caps (section 6): runs `qxxs9k` (1 kill) and `pybjsd` (5 kills) had node test processes the agent started stopped at the 6,144 MB per-process cap (6.5 to 14 GB). Both runs went on and were graded.

## Per task

| Task | Stratum | ON fixed | OFF fixed | ON tokens (M) | OFF tokens (M) | ON min | OFF min |
|---|---|---|---|---|---|---|---|
| T02 | - | no | no | 90.6 | 8.0 | 59 | 11 |
| T03 | two-paths | yes | yes | 32.3 | 8.9 | 31 | 11 |
| T04 | two-paths | yes | yes | 74.3 | 9.2 | 60 | 13 |
| T05 | - | no | no | 72.7 | 11.5 | 58 | 14 |
| T06 | - | no | no | 76.2 | 19.0 | 49 | 17 |
| T07 | - | yes | yes | 98.3 | 4.9 | 70 | 8 |
| T09 | - | yes | yes | 68.0 | 5.4 | 66 | 8 |
| T10 | two-paths | yes | yes | 81.9 | 12.6 | 66 | 13 |
| T11 | parallel-copies | no | no | 81.4 | 25.2 | 76 | 25 |
| T12 | - | yes | yes | 83.1 | 14.7 | 61 | 19 |
| T14 | - | yes | yes | 76.3 | 13.9 | 46 | 13 |
| T15 | - | yes | yes | 79.2 | 4.9 | 54 | 9 |
| T16 | - | yes | yes | 67.7 | 13.8 | 39 | 14 |
| T17 | two-paths | no | yes | 140.1 | 10.9 | 77 | 13 |
| T18 | - | no | no | 38.2 | 7.8 | 44 | 14 |
| T19 | - | yes | yes | 83.5 | 8.9 | 84 | 14 |
| T21 | - | yes | yes | 116.2 | 22.7 | 83 | 16 |
| T22 | - | no | no | 51.6 | 52.5 | 50 | 43 |
| T23 | - | yes | yes | 39.5 | 8.3 | 45 | 10 |
| T24 | parallel-copies | yes | yes | 119.9 | 25.5 | 61 | 22 |

## Deviations and notes, in full

1. **Scrubber fix after registration (secondaries only).** `bin/grade-blind` refused run `q1aoek` with "scrubber changed code": a line held an inline `/** @type */` cast before a trailing marker comment, and the safety check split the line a second time, differently. The fix (`ctsab/scrub.py`, with a test that fails on the signed version) compares the code from the first split instead. On all 40 main-run patches the grader packet and its report are byte-identical to the signed scrubber's for the 39 runs it accepted; only `q1aoek` changed, from a refusal to a packet (2 trailing comments removed, 0 markers left). The post-run job was stopped before it collected or analyzed anything, then restarted, so the analysis still ran once. The primary never uses the scrubber.
2. **No second repeat.** Section 2 allows another 40 runs only if budget remains, decided before any result is seen. It was decided at 21:31Z, before collection, and recorded in [results/repeat2-decision.txt](results/repeat2-decision.txt): the first repeat used about 37 points of the eval account's week, and 26 remained under the 49% ceiling.
3. **The operator saw one run's arm.** While reading the memory-cap kills of run `pybjsd` mid-run, the operator printed a field that shows its arm. No grade or outcome of any run was read before the analysis.
4. **The account ceiling never stopped the queue.** Account use per 10 minutes is in [results/account-usage.log](results/account-usage.log) (the week reset at 06:00Z on 12-11).
5. **The host** was the one dedicated EC2 Mac declared in section 6, released after the copy-back. Before the main run its oracle validation was 24 of 24 identical to the freeze, and the canary passed on its third attempt (section 10).

## Corrections, 2026-12-13

Found while preparing [pre-registration 2](PREREG-2.md). None changes the primary result or its class.

- **The blind check of failed oracles did not run.** PREREG §7 says every failed oracle also gets one blind check for correct work it rejected (reported, never changing the primary). It was never implemented, and this report did not say so.
- **The manipulation checks were not reported.** PREREG §7 lists two as descriptive. The first (ON opened the skill before its first edit) was recorded in each run's record by the driver but never tallied or reported here. The second (a failing test before the first product edit) was never implemented.
- **The queue was not published.** PREREG §11 says `tools/main_run.py` (sha256 `fe55f8cf…`) would be published with the results. That version holds a private home path, so it stays private; its hash is as signed.
- **The skill was not published.** PREREG §4 says the skill's text is published with the results if its co-author agrees, otherwise a one-page summary of it. Neither has been published yet. The summary (or the text, with that agreement) will be published with pre-registration 2's results.

## Check it yourself

- [results/arm-key.json](results/arm-key.json) is the sealed key. Its sha256, `95332c546abfde404a78dd45385f88e7923f0545b224f763f18de4e9d851d879`, is the one in PREREG section 2.
- [results/order.json](results/order.json) is the run order from the seed (`bin/schedule order --seed <seed>`); [results/main-log.jsonl](results/main-log.jsonl) is the driver's log of every run; [results/post-log.jsonl](results/post-log.jsonl) is the blind grading and analysis log.
- `bin/analyze --results results/results.csv --arm-key results/arm-key.json` reprints [results/report.txt](results/report.txt) byte for byte (`ctsab/analysis.py` sha256 `58f2a05b…`, unchanged since signing). [results/report.json](results/report.json) holds every number above.
- Transcripts, patches and grader packets hold private source and are not published.
