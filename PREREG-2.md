# Pre-registration 2: does a screened instruction make a coding agent fix real bugs more often, on fresh tasks?

Drafted 2026-12-13 by the operator; signed by the founder the same day (signature below). It follows the registered A/B of 2026-12-10 (tag `prereg-2026-12-10`, result `results-2026-12-11`: NO LARGE BENEFIT, -5.0 points [-15.5, +5.5]). Everything this file does not change is as that pre-registration ("PREREG 1") states, at its tag. "Pool 1" means PREREG 1's tasks (its 20 main tasks, pilot and gold set); "pool 2" means this run's held-out set. Task ids such as T18 are per pool: in section 10 they are the registered A/B's, elsewhere pool 2's.

## 1. Question and the one number

- **Question.** Given a coding agent and a real past bug, does adding a contract-preservation check (variant `v1-contract`, section 4) to the agent's brief raise the rate at which its fix passes the real fix's hidden tests?
- **The arms.** OFF is PREREG 1's OFF, unchanged. ON is OFF plus the variant's text (section 4).
- **Primary metric, smallest effect of interest (+20 points) and decision rules:** as PREREG 1 §1, unchanged (`ctsab/analysis.py:classify`).
- **Pre-written conclusions** (copied unchanged into the write-up; PREREG 1's, with the variant in place of the method):
  - YES: "With the v1-contract instruction, agents resolved more tasks: +D points [L, U] on N real fixes, one repository, one model."
  - HARM: "With the v1-contract instruction, agents resolved fewer tasks: D points [L, U]."
  - NO LARGE BENEFIT / INCONCLUSIVE: "No difference detected: D points [L, U]. This rules out a gain larger than U points; smaller effects remain possible."
- **Adoption rule, set before signing by the founder.** If the class is YES and ON costs at most 1.3x OFF's tokens per resolved task, the variant's text becomes part of the fleet's default instructions. Otherwise nothing changes, and the result is published as is.
- **Every outcome is published,** together with the screening record of every variant tried (section 10).

## 2. Size, power and order

- **n = 39 tasks.** 56 of the 172 ranked rows passed the oracle, the scanner, the review and the second read. 40 of those passed the statement step, and 39 passed oracle validation on the arms' prepared checkout (section 3).
- **Runs per arm:** 2 per task, chosen by the founder, so 4n = 156 runs. Every task's repeat 1 runs before any repeat 2 (`bin/schedule order`, repeat-major).
- **Power** (simulated with PREREG 1's analysis code by `confirm/power.py`, private until the results and then published with its output; sha256 of both in section 11; OFF at 40%; task difficulty logit SD 1.5 or 3.0; 1,000 draws per cell). This run is the 40 x 2 row, at n = 39:

| Tasks x runs per arm | CI half-width (points) | A true +20 reads YES | A true 0 reads YES |
|---|---|---|---|
| 40 x 1 | 15–19 | 56–72% | 1–2% |
| 60 x 1 | 12–15 | 74–90% | 2–3% |
| 40 x 2 | 10.5–13 | 84–95% | 2% |
| 60 x 2 | 8.5–11 | 95–99% | 2–3% |

  The pilot and pool 1 suggest the SD 3.0 rows: in the registered A/B, OFF and ON agreed on 19 of 20 tasks.
- **Budget.** In screening, one run cost about 0.25–0.35% of an account-week, so 156 runs need about 40–55%. Two accounts carry the run, as the founder chose: account 5 and account 3, each stopped at 49% of its own week (PREREG 1 §6's ceiling). An account carries sealed runs only after the canary has passed with that account's own configuration and token (section 9); an infrastructure failure that names the account (no session start, or an API or account error) holds that account until the operator restarts the queue, so an account problem cannot drop task after task. Each run starts on the first usable account, account 5 then account 3, that is below its ceiling; when none can run, the queue waits for a reset. It logs why an account refused a run (at its ceiling, with its weekly use, or its quota unreadable), and it stops for the operator after three rounds in a row in which no account could run and a quota was unreadable. The account never depends on the arm: the queue (`tools/main_run.py`, section 11) does not know the arm, and the model and CLI are the same on both.
- **Seed, order and sealed key:** as PREREG 1 §2. The seed is this file's sha256 at its signed tag. The key covers 39 tasks x 2 slots x 2 repeats, with 4 spare ids per slot (780 ids); sha256 `51e0aed0027d83517f72f11bc52e8bcea9ad4e1b20b1ca640a13c09e34a4ffc0`.

## 3. Tasks: held-out set 2

- **Population.** Bug fixes merged into the same private repository after pool 1's window: first-parent merges after 2026-11-17T00:00Z up to the 2026-12-12 tip. One dependency install fits every base. These bases come after the method existed, so some hold component specs and its traces. Both arms see the same base.
- **Selection.** A private plan, written 2026-12-12 before any candidate was inspected, fixed the screens and the ranking. Its sha256 at signing is in section 11; a copy redacted to PREREG 1's level of detail (the repository's and product's names, commit ids, issue and PR numbers, file paths and internal component names removed, each removal marked) is published with the results, and the screening plan (section 10) likewise. The screens are PREREG 1's screening script's, with the product-size band widened from pool 1's 20–300 lines to 20–600. Unlike pool 1, whose order was set by hand, pool 2 is ranked by a fixed score: first the candidates at or above a quality cut, then the rest, each group by difficulty points (product lines, files, areas, review rounds, and whether the hidden tests assert through an existing API). The quality score rewards a source that states the problem and a goal, and weighs against one that leaks file names or identifiers into the statement's source, against slices of a larger issue and against timing tests. The score is the one pool 1's screening script computed, unchanged, and it also adds a bonus when the fix's description uses the method's target wording (one place, one owner, two paths and the like), so fixes of the kind the method aims at rank higher; smaller terms weigh language, size, partial oracles and CI-only subjects. It orders candidates and excludes none. Both arms get the same tasks, so this shapes the population the result describes, not the comparison. One task per issue. At most 6 tasks share one component.
- **Added during inspection, by dated addenda to that plan, each before any agent run of any arm on a pool 2 task and none using an agent outcome:** checking every ranked row, not the first 90 (2026-12-12 08:10Z, after 16 oracle verdicts); the component cap raised to 8 and then lifted while fewer than 40 survived, with the added rows ranked after every row already judged (08:10Z and ~20:30Z); check 3 (~20:30Z, after 48 oracle verdicts) and check 4 (~21:45Z).
- **Kept only if**, in rank order, all five hold:
  1. **Oracle.** PREREG 1's oracle checks: ranks 1–48 on the operator's laptop, the rest on the main-run host. Every kept task was then validated again on the host, inside the arms' sandbox (`bin/oracle-validate`).
  2. **Scanner.** The invented-strings scanner (PREREG 1 §3).
  3. **Review.** An independent read-only review against the same rule, covering both clauses: an unstated string the fix invented, and a red row tied to one implementation. A proposed drop applies only if a skeptic confirms it, the operator checks the evidence, and a confirmed test is among the row's red rows.
  4. **Second read.** Every kept task gets a second independent read under the same terms.
  5. **Statement.** PREREG 1's statement step: a statement passes the writer, the script check and both screeners.

  A failing task is dropped, never patched. The first 60 that passed checks 1–4 formed the set; 56 did. Statements then passed for 40 of the 56 (pool 1: 22 of 30). All 172 ranked rows were judged, so no source is left. One of the 40 then failed `bin/oracle-validate`: its pass-to-pass rows need a socket under `/tmp`, which the arms' sandbox refuses, so no arm could pass it. It was dropped, as two such tasks were in pool 1. sha256 of the frozen run manifest (39 tasks): `d22c34da3347b74d50c32b3af6e89cfddf34b0ccc3b277fb9b6840c9e3c8478f`.
- **No OFF pilot on these tasks.** Selecting on OFF failures would regress toward OFF's mean and favour any variant. The aim is OFF at roughly 30–50%, a projection from the static difficulty only.
- **Statements, the frozen oracle and cross-surface rows:** as PREREG 1 §3. **Exclusions:** PREREG 1 §3's, as far as the screens, the oracle checks, the scanner and the reviews enforce them (container-only, rendered or source-lifting tests, tests that call symbols the fix added, flaky oracles, test-only or CI-only fixes, earlier trials' issues, invented strings). Slices of a larger issue and timing tests are weighed against in the ranking, not excluded. No check was made for a source issue that states the method's own rule; ON here is not the method, and such an issue would reach both arms alike.
- **Statement audit:** the founder audited 5 statements, drawn by the sha256 of "<manifest sha256>:<task key>" (pool 2's T18, T19, T26, T29 and T38; redrawn from the 39 after one earlier pick failed oracle validation), and found no problem. Strata are not used.
- **Frozen list:** private. Hashes are in section 11.

## 4. The arms

As PREREG 1 §4, with one change: ON adds the variant's text, not the method. Verbatim (`variants/v1-contract/brief.txt`, sha256 `c4e76c38e33d7babb366f812377f4a2784b57098ed8f1cc37368cab8e3bb2b1d`; its SHA256SUMS, sha256 `8e4c2d0e6c4652a068baa846f9bb18297be91dcc311ee7c2af97d2ba1564d959`):

```text
Before you report done, check that you kept the code's existing contract:
1. Take the existing test files of every source file you changed, exactly as they are at the commit you started from (git show <start>:<path> into a scratch folder), and run those original tests against your changed code. If one fails for a reason other than the bug the task describes, you changed an interface that callers rely on: change your code, not those tests.
2. Write your new tests the way the existing test file already does: through its existing helpers, passing only options and dependencies that already existed. If your fix only works when a test passes a new option or a real collaborator, move the state into the module you are changing (or give the new option a default there), so that the existing interface is enough.
3. Keep the types of injected dependencies, the shapes of callback payloads and exported signatures as they were, unless the task asks you to change them.
```

ON's brief is OFF's brief with this text in the arm's slot, rendered by the same function that rendered it in the screening runs, so the text is byte-identical to theirs. The config's `paths.on_variant` names the variant folder, and the harness at this file's tag checks its SHA256SUMS on every run. Every run, in either arm, first checks every file the variant pins, so a changed variant stops both arms alike. Two rounds of two independent reviews of this harness change each found no blocking issue; their confirmed findings are fixed or recorded here, and the full test suite passes on the host. ON adds no skill, CLAUDE.md line or plugin. If the text asks for subagents, they are part of ON's treatment.

## 5. Leak proof and safety

As PREREG 1 §5. OFF is never given the variant's text; it appears only in ON's brief (and in this public file). The method-marker grep of OFF transcripts still runs; it looks for the method's words, not the variant's. Before the first run, the canary runs again on the host with this configuration: ON must list exactly the variant's skills (none for a text-only variant), and OFF none.

## 6. Runs and failures

As PREREG 1 §6: the same host type, caps, 90-minute stop, infrastructure-failure and rerun rules, 49% ceiling (for each account), and no interim look by arm.

## 7. Grading

- **Primary:** mechanical, as PREREG 1 §7, except its blind check of each failed oracle for correct work it rejected, which is not run (below).
- **Secondaries, one Holm family of two:** (S2) false completion, mechanical; (S3) log tokens processed, ON minus OFF.
- **Dropped, as the founder chose:** the blind graders (S1, one job in two places, and merge readiness). They measured the method's own target, not the variant's, and cost about 4 grader sessions per run. The blind check of failed oracles is also a model grader and is not run either. PREREG 1 listed it, but its run never implemented or reported it; that omission is now stated in its results.
- **Descriptive:** regressions (pass-to-pass failures), cost per resolved task, wall hits, leak and pause counts. PREREG 1's manipulation checks are not reported. The first (ON opened the method's skill before its first edit) does not apply. The second (a failing test before the first product edit) was never implemented, and PREREG 1's results did not report it either; that omission is also now stated there.

## 8. Analysis

`ctsab/analysis.py` and `ctsab/stats.py` at PREREG 1's hashes, unchanged: per-task d over each arm's runs, a paired t-interval and an exact sign-flip p. It runs as `bin/analyze --results results.csv --arm-key arm-key.json --n-planned 39`. The sensitivities are PREREG 1 §8's less the Newcombe paired score CI with McNemar's p, which the script computes only with one run per arm per task; strata are not used. The script's printed output keeps some of PREREG 1's lines that do not apply here: its fleet-rule line about the method (section 1's adoption rule replaces it), its "Holm over three" header with an empty S1 row (Holm runs over S2 and S3), its stratum lines (no task carries a stratum), and its merge-readiness and blinding lines (no blind graders ran). The confirmation keeps its own archive, apart from screening's.

## 9. Before the first run

- The canary is clean on this configuration, with each account's configuration and token, before that account carries any sealed run (`tools/confirm_run.py canary --account N`: it runs `bin/canary` with that account's token, keeps the report, and clears the account only on a pass, by the report's sha256). It runs after signing, so no agent session touches a pool 2 checkout before the signature. It checks the variant's install and pins (ON lists the variant's skills, none here), not its brief text, whose rendering the harness's tests cover; screening ran the same text through the harness's screening path. If it fails, nothing runs on that account, and any fix is a dated amendment, signed again before the first run.
- Every pool 2 oracle was validated again on the host, inside the arms' sandbox (`bin/oracle-validate`; record in section 11).
- The statements pass both screeners.
- The queue refuses to start, and stops before any run, unless `bin/schedule hashes` and both configurations match the values in section 11.

No pilot: screening ran this variant on the host (section 10).

## 10. How the variant was chosen, and accepted limits

- **Screening was exploratory and not blind.** It ran on 11 of the 20 tasks the registered A/B had used: the 7 that at least one arm failed, and 4 guards drawn by a seeded draw from the 13 both arms fixed. OFF was re-run alongside. A private plan, written before the first screening run, held the rule; it was extended by dated addenda (sha256 in section 11; a redacted copy is published with the results, as in section 3). A fixed rule decided which variant passed:
  - it resolves at least 2 counted targets: tasks plain OFF failed in all 3 of its attempts. T05, also 0 of 3, was excluded in advance, because its oracle feeds a data shape the product never produces;
  - it resolves T17 in at least 1 of 2 attempts;
  - it resolves every guard task in at least 1 of 2 attempts;
  - its median tokens are at most 2.5x OFF's.
- **Variants tried** (S0–S2 complete, all 58 runs graded). Resolved attempts per task, with the registered A/B's task ids. Plain OFF is the registered A/B's OFF run plus S0's two; the counted targets are T02, T06, T11 and T22:

| Variant | T02 | T06 | T11 | T22 | T17 | T18 | T05 | Guards T12 / T15 / T21 / T23 | Median tokens vs plain OFF | Result |
|---|---|---|---|---|---|---|---|---|---|---|
| plain OFF | 0/3 | 0/3 | 0/3 | 0/3 | 2/3 | 1/3 | 0/3 | 1/1 each | 1.0x | reference |
| v1-contract | 2/2 | 0/2 | 0/2 | 2/2 | 2/2 | 2/2 | 0/2 | 2/2, 2/2, 1/2, 2/2 | 0.76x | passes all four rules |
| v2-checklist-review (one reviewer subagent, fixed checklist) | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 | 2/2 | 0/2 | 2/2, 2/2, 1/2, 2/2 | 1.04x | dropped: rules 1 and 2 |
| v3-contract-review (v1 + v2) | not run: the plan runs it only if both v1 and v2 show something | | | | | | | | | not run |
| v4-two-attempts (S4: two independent attempts by subagents, keep the one passing more tests) | 2 runs, both with an empty patch: the agent started its subagents in the background and ended its turn, and `claude -p` stopped them 10 minutes later | | | | | | | | | not judged: the text could not work as written; stopped after 2 runs |
| v4b-two-attempts-wait (S4b: v4, told to wait for both subagents) | – | – | – | – | 1/1 | – | 0/2 | –, –, –, 1/1 | 2.08x (4 runs) | not judged: stopped after 4 of 22 runs when the founder chose to confirm v1 |

  Choosing the best of several on used tasks overstates its effect there. That is why the confirmation runs on fresh tasks and why only this run's estimate is the result.
- **Screening deviations, each dated in the screening plan or the selection plan:**
  - S4 was added after S0 met its trigger. S4 and S4b ran after S0–S2, at a different time of day.
  - The pool 2 oracle ran beside screening arms from 2026-12-13 05:00Z; pool 2's statement writer and screener sessions (no-tool `claude -p`, account 5) ran beside them about 08:25–09:40Z, and pool 2's `bin/oracle-validate` about 09:40–11:15Z.
  - S4 was stopped after 2 runs, because v4's text let the agent end its session before its subagents returned. S4b re-ran it with step 2 corrected, as a new pinned variant (2026-12-13 ~13:45Z).
  - S4b was stopped unfinished after 4 of its 22 runs (2026-12-13 16:35Z), when the founder chose to confirm v1 rather than wait for it. v1 was the only variant that passed the rule.
- **Population limits:** pool 2 bases postdate the method. As in PREREG 1: one private repository, one model, plain Claude Code.

## 11. Hashes at signing

`bin/schedule hashes` on the host (the queue checks it at start), plus the queue, its configuration and the private plans:

| Item | sha256 |
|---|---|
| Run manifest (private task list, 39 tasks) | `d22c34da3347b74d50c32b3af6e89cfddf34b0ccc3b277fb9b6840c9e3c8478f` |
| Statements | `55f88f6cbaf2b8660bb26fd5017e458a08f17c8091426869ed74d782c434db36` |
| Sealed arm key | `51e0aed0027d83517f72f11bc52e8bcea9ad4e1b20b1ca640a13c09e34a4ffc0` |
| The variant: `brief.txt`, its SHA256SUMS | `c4e76c38e33d7babb366f812377f4a2784b57098ed8f1cc37368cab8e3bb2b1d`, `8e4c2d0e6c4652a068baa846f9bb18297be91dcc311ee7c2af97d2ba1564d959` |
| Treatment SHA256SUMS (PREREG 1's method; unused by these arms; still hashed by `bin/schedule hashes`) | `8cc5d926d3f8c7c57254da55f703b3f0833e785e829b40595f882af499223f02` |
| `ctsab/driver.py` (adds `paths.on_variant`) | `cf70f7b7b580950882c64588907035086ac6f4819c1c70f9f742b697077c279d` |
| `ctsab/analysis.py`, `ctsab/stats.py` (PREREG 1's) | `58f2a05b98f62f24c3ee062ad3c99a5ddf6a7bd907efc68ea1b821f5159274d7`, `69b5a9e145f70f72b8226db3c2feb28108ddda0feaaeb72370c5d26fd47ac31b` |
| `briefs/brief.tmpl.md`, `briefs/on-sentence.txt` (PREREG 1's; the sentence is unused here) | `ad73272e1ffc4a12261d4b38a735a387e67ccb32aa7c7c38e6d362be9dd5da07`, `ba9405c59d72e3fa82e9a3720c0c115afb2210625ce0c13595d52ddbb2ffc307` |
| `hooks/guard.py`, `sandbox/arm.sb.tmpl`, `config/markers.txt`, `config/scrub-words.txt` (PREREG 1's) | `efc8477b03965d92f865dea7c5747e79ced326ea9f1e7c0b77f512430bf85d84`, `e51b89445c48a0478b65c6500106bfccc43ed00cfcac02cc87bf263d635e6db5`, `e5dd08581c7a4f49b8081a79e9db3cfd79a81fc72b19b8d11ecae0400671a9fc`, `d88eecddea730a6e4a1c714f88d1c4a3cc441b1800ab86e42600ed1c6697e906` |
| `ctsab/freeze.py`, `ctsab/oracle.py`, `ctsab/sandbox.py`, `ctsab/repo_setup.py` (PREREG 1's) | `a1ef5471e848cc77170716a0b57fe150d8baf087433ea4eb773c8c1b3562e52b`, `a8bed82a9946e5f53d3c8053cfeb29da849085f5cf93b2e52cf55299d754e55c`, `5478fea3ed46f834d27be1aace4cd4bbde2d086294f482c645234904bcde0107`, `6e24b069230b91cf09470d5d11d067509b70f361db2bc581fb11357ca11b80c1` |
| Oracle validation record (main-run host, inside the arms' sandbox: 39 of the 40 ok, one dropped, section 3) | `2b4ee7fa6630ef9019183778a08b53ad01239795b031dc6a4ae221e9f7c9c52a` |
| `bin/schedule hashes` as recorded at signing: the rows above that it holds, plus PREREG 1's two grader prompts (unused here). Published beside this file as `PREREG-2-hashes-at-signing.json`; the queue refuses to start, and stops before any run, unless the harness reproduces it | `2a2848ef2502f27be2e97b3ceee8621e3a1439359b9ca1593d3ef0f03df0d2cb` |
| The queue: `tools/main_run.py` (runs the sealed ids in the signed order through `bin/run-arm` on the first usable account below its ceiling; asks `bin/schedule rerun` after an infrastructure failure or OFF leak; holds an account after an account-level failure; logs no arm, except that a leak flag, as in PREREG 1, can only come from an OFF run), `tools/confirm_run.py` (the same on this run's folder and pinned configurations, with the canary and hash gates) and their tests `tools/test_main_run_accounts.py` (26 tests; 13 mutants of the two files each caught). Private until the results, then published with them; they hold no private path | `f6f994100804d54df6135a0a4295522292e736d9ca045a56d1dede7041b563bc`, `f1634e1a791c7babee97cca6d0a9e14abcbfc1886a755c81eec787c6fb8181d9`, `970f8a6390366817309fcb4eb4f4f4ab06169dfd410ad107c9a051b27f2ef2fd` |
| The run's configuration, one per account, identical but for the budget block (private) | `3b914149ace852b0542a3fa36ab49915db1038a6317b59c0ba28b77e856fa31c` (account 5), `ec8ff640a630e84318655bcdacf00d28fb1d6081a100a206d48dbd012c4bfdce` (account 3) |
| The private plans: pool 2's selection plan and the screening plan, each with its addenda as of signing (redacted copies are published with the results, section 3) | `497947c0b5f62fe73868ced43b87601bc1e3717ea1fc4c8779cd40691444430b`, `254625ad556c3db4609c9ce05d4245c623699d593481342df188a000dc240c69` |
| The power simulation `confirm/power.py` and its output `confirm/power.txt` (private until the results, then published) | `7706fe3cd1f434be59e29d203710673703051fc19ee90694e28efb5ce237930d`, `9dfca1ab4bbe178203ba30fd3753155581a9994bf0ef956aa22d02f8511fad0c` |

PREREG 1 §11 said its queue (`tools/main_run.py`, sha256 `fe55f8cf…`) would be published with its results. It was not, because that version holds a private home path. It stays private (hash only); this run's queue holds no such path.

## Signature

Signed: `Michael Serrano`   Date: `2026-12-13T16:34Z` (the founder's choices and sign-off, on the draft)   Tag: `prereg2-2026-12-13`

The operator completed this text at `2026-12-13T17:36Z`. The founder's sign-off authorised filling in the hashes, the final screening counts and his recorded choices. The text also carries fixes from two independent reviews, made after his sign-off and listed in the tag's message; none changes a choice of his.
