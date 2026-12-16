# Held-out set 2 (confirmation tasks): selection rule, written 2026-12-12 before any candidate is inspected
Redacted copy for publication (PREREG-2 section 3): the repository's and product's names, commit ids, issue numbers, a product directory glob, a product socket name, an internal component name and a product error message removed; each removal is marked [redacted: ...]. The private original's sha256 is 497947c0b5f62fe73868ced43b87601bc1e3717ea1fc4c8779cd40691444430b (PREREG-2 section 11).

PRIVATE. This set is for confirming a screened variant, never for screening. No agent run of any arm or
variant touches these tasks until the founder signs the new pre-registration. Nothing below uses an agent
outcome on these tasks: selection is static (git, issue text, test files, review history) plus the oracle
validation (does the fix's own test pass at the fix and fail at the parent).

## Window and source

[redacted: repository name] first-parent merges after pool 1's END ([redacted: commit id], the last before 2026-11-17T00:00Z) up to
[redacted: commit id] (origin/main 2026-12-12). rows.json: 1,479 commits, 431 past the first static screen
(extract.py). No go.mod / go.sum / package-lock change in the window, so one dependency install covers
every base.

## Static screens (pool 1's, with the size band widened for difficulty)

1. A changed test file and a changed product file in the same area; at least one existing product file
   modified.
2. Product lines 20 to 600 (pool 1: 20 to 300). Desktop [redacted: product directory glob] count as test support.
3. Oracle-clean hidden test files only (pool 1's flags drop a file: source-lift, source-read, render,
   not-darwin, real-tmux, cmd-[redacted: product name], new-symbol, imports-new-module); at least one clean file.
4. Title excludes: batch-land, revert, rename, typecheck, lint, CI/red-main/census/audit/ratchet/smoke,
   docs, look-only UI (pool 1's EXT and CI patterns).
5. A statable source: a linked issue that is not thin (pool 1's thin rule) or a PR body with a Goal / What
   the user saw section. Issues already used by pool 1 (its 20 tasks, the pilot and the 9 trial issues) are
   excluded.

## Difficulty (fixed now, applied to everything that passes the screens)

Points, summed:
- product lines: 20-59 = 0, 60-149 = 1, 150-299 = 2, 300-600 = 3
- product files changed: 1 = 0, 2-3 = 1, 4+ = 2
- distinct areas among product files: 2+ = +1
- review rounds (pushes after the PR's first review comment or verdict, from GitHub): 0 = 0, 1-2 = 1, 3+ = 2
- the hidden tests assert through an existing exported API (no new test file on a new symbol): +1

Quality (pool 1's score, unchanged): issue statable, has a Goal, no leak of file names or 2+ identifiers
into the statement source, multi-slice issues down-weighted, timing/spawn tests down-weighted.

Ranking: quality score >= pool 1's cut (3.0) first, then difficulty points descending, ties by merge time
(older first). Take the top 90 into oracle validation on the host. One task per issue; at most 6 tasks
whose product files share one Go package or desktop directory (so no single component dominates).

## Oracle validation and statements (pool 1's process)

On the host: the hidden tests fail at the parent and pass at the fix, 3 of 3 executions, with the shared
dependency install. Keep the first 60 that pass, in rank order. Then the fairness audit (the hidden tests'
names and helpers are reachable from the statement and the parent tree; invented-strings check), and the
statements by the isolated writer plus 2 screeners (claude -p, never subagents), as for pool 1.

## Difficulty target and what is not done

The aim is OFF resolving roughly 30-50% (pool 1: 70%). This is a projection from the static difficulty,
not a selection on outcomes: no OFF pilot on these tasks is used to drop tasks, because a set filtered on
OFF failures would regress toward OFF's mean on fresh attempts and favour any variant. The confirmation's
OFF baseline is fresh and paired.

## Addendum 2026-12-12 08:10Z (after 16 oracle verdicts and 13 invented-strings audits; no agent run on any pool-2 task)

The invented-strings audit (pool 1's rule: a task whose fail-to-pass row pins a string the fix made up and the
issue and goal never state is dropped, never patched) dropped 5 of the first 13 oracle-verified tasks, and the
oracle 3 of 16. At that rate the top 90 yields about 45, so "keep the first 60 that pass the oracle, then audit"
would leave well under 60. Changed, before any further audit and using no agent outcome:
1. Oracle validation runs down all 100 ranked rows (the 10 "pool" rows after the top 90, in rank order).
2. The invented-strings audit runs on every oracle-verified row as it verifies; a task enters the set only after
   both, in rank order, up to 60.
3. If fewer than 40 survive both, the component cap (6) is raised to 8 and score.py's ranking is rerun; the new rows
   are appended after rank 100 in the new rank order, never interleaved with rows already judged.
4. The confirmation's n is whatever survives (40 to 60); its pre-registration states n and the interval width it
   gives before any run.
Audit judgements (each with its reason) go to pool2/audit.json; benign hits (a test's own title, a comment) keep the task.

## Addendum 2, 2026-12-12 ~20:30Z (after 48 oracle verdicts and 42 audits; still no agent run of any arm on any pool-2 task)

The invented-strings scanner sees only made-up-looking tokens (6+ characters, an underscore or inner capital, or a string
literal) that the fix added and the parent never holds. It does not see clause (b) of the rule (a red row tied to one
implementation: source-text reads, injected seams or parameters the fix invented, call shapes, a laid rig that lifts a
fix-only function), nor short words, numbers or names that exist elsewhere in the parent in another role. So every
oracle-verified row now also gets an independent read-only review against the same rule, before it can enter:
reviewers read each red row's body and helpers at the fix and check every dependency against the parent tree and the
statement inputs; a skeptic then tries to refute each proposed change; a change applies only when the skeptic confirms it
and the seat has checked the evidence. Reviews read git objects only (no checkout, no test run, no agent run of any arm);
their full output is kept as pool2/review-N.json and the accepted changes are listed in pool2/audit.py.
Review 1 (all 42 rows judged so far): the 13 drops stand; 14 keeps become drops (13 by clause (b) or an invented interface
the scanner could not see); 15 kept. The rule itself is unchanged.

## Addendum 3, same time (fallback, fixed before the remaining rows are judged; uses no agent outcome)

At review 1's rate (15 of the first 48 ranked rows) the 100 ranked rows yield about 31, and addendum 1's step 3 (component
cap 6 -> 8) adds only 9 rows (109 ranked), so the set would still be under 40. Therefore, after step 3:
4. If fewer than 40 survive, the component cap is lifted (no cap; the same-issue rule stays). The rows this adds get ranks
   after the cap-8 rows, in score.py's order, never interleaved with rows already ranked (172 rows in all).
5. If still fewer than 40, the confirmation runs on what survives, and its pre-registration states n and the interval width
   that n gives; no further source is added after any confirmation run starts.
Every row, in rank order, passes the oracle, the scanner and the independent review; the first 60 that pass all three form
the set.

## Addendum 4, 2026-12-12 ~21:45Z (order only, plus one uniform check; uses no agent outcome; no arm has run on any pool-2 task)

The laptop oracle is paused by other jobs' load (load1 ~105). The independent review reads git objects only, so it now runs
ahead of the oracle on rows the oracle has not reached (ranks 49-100 first, then 101-172). Before the oracle, it judges every
candidate test (the record's oracle_tests), and each proposed drop names its failing tests; after the oracle, the drop applies
only if a skeptic-confirmed failing test is in the row's oracle_red. The scanner still runs after the oracle verifies a row; a
scanner flag on a reviewed keep is judged as before, and a scanner drop goes to an independent drop review. The set is
unchanged: the first 60 rows, in rank order, that pass the oracle, the scanner and the review.
Before the set is frozen, every kept row (review 1's included) gets one more independent read, by a reviewer looking only for a
red row that fails the rule; its proposed drops apply under the same skeptic and seat checks.

## Note, 2026-12-13 ~07:10Z (record only; no rule changes)

- **Ranks 1–100 are done.** The host oracle (ranks 49–100 in about 90 min, beside screening arms) found 81 verified and 19 dropped.
- **Scanner batch 5** (`invented-strings-b5.json`, 39 rows):
  - 19 rows clean.
  - 15 flags judged benign: test titles, a test-only label, or a pattern the issue states.
  - 5 drops: [redacted: issue number], [redacted: issue number], [redacted: issue number], [redacted: issue number], [redacted: issue number]. Each one was already a confirmed review drop, so no drop review was needed.
- **Survivors of the oracle, scanner, review and second read: 32 of ranks 1–100.** That is under 40, so addenda 1 and 3 apply: the oracle now runs the 72 rows ranked 101–172 (`extra-candidates.json`, sha256 f3ac5bb4…, unchanged since it was staged on 12-12) on the host, with `--target 1000`, so every extra row is checked. The set is still the first 60, in rank order, that pass all four checks.

## Note, 2026-12-13 ~08:25Z: the set (record only; no rule changes)

- **Oracle, ranks 101–172** (host): 50 verified, 22 dropped. Across all 172 rows: 131 verified, 41 dropped.
- **Scanner batch 6** (`invented-strings-b6.json`, 50 rows): 34 rows clean; 8 flags benign; 8 drops. Every one of those 8 drops was already a confirmed review drop.
- **Second read** of [redacted: issue number], the one keep without one (`second-read-c.json`). It confirmed a failing test, but that test is an oracle-excluded row: it errors at the base, so it is never graded and is not a red row. Under addendum 4 the task stays kept.
- **The set: 56 tasks**, every row in rank order that passed the oracle, the scanner, the review and the second read: 46 node and 10 Go. Fewer than 60 passed, so all of them are in, and per addendum 3, step 5, the confirmation's n is 56. It is fixed in `set.json`, with the hashes of the manifest, audit, merged candidates and merged scans.
- **Statements next:** the same `bin/write-statements` as pool 1 (same `statements.py`, `writer.md` and `screener.md` bytes) runs on the host on account 5, against the pool 2 clone.

## Note, 2026-12-13 ~09:40Z: statements (record only)

- **Statements:** `bin/write-statements` ran on the host on account 5. 258 calls, 3.9M tokens.
  - **40 ok,** of which 16 were rewritten once from screener notes.
  - **16 dropped:** 11 failed screening and then had their rewrite refused or failed the script check; 5 failed screening again after a rewrite.
  - Pool 1 passed 22 of 30. The list is `statements-ok.txt`; the statements are in `statements/`.
- **The confirmation set is these 40,** per addendum 3, step 5. All 172 ranked rows have been judged, so no source remains.
- **Freeze inputs:** `augment2.py` (`tools/augment.py` with pool 2 paths) wrote `verdicts-frozen.json` for the 40, with no row-file problems, no cross-surface rows and no base-pinned files.
- **In progress:** `bin/oracle-validate` is running on the host, at nice 19 beside screening (`confirm/validate-loop.sh`).
- **Founder audit:** 5 statements, chosen by sha256 of `set.json`'s hash and each key, are in `confirm/statement-audit-5.md`.

## Note, 2026-12-13 ~11:15Z: validated and frozen (record only)

- `bin/oracle-validate` (host, arms' prepared checkout and sandbox, 3x at base and fix): 39 of the 40 ok.
- [redacted: issue number] failed: its pass-to-pass rows fail 3/3 at the base under the arms' sandbox (EPERM on `/tmp/[redacted: product socket name]`; the [redacted: internal component name] "[redacted: product error message]"). No arm could pass it, so it is dropped, as pool 1 dropped two such tasks.
- `bin/freeze-manifest` froze the 39: `confirm/run-manifest.json`, sha256 d22c34da…, random task ids, statements copied in. A laptop copy is in `confirm/frozen-host/`.
- The founder audit was redrawn from the 39 by the manifest's hash (one earlier pick, [redacted: issue number], had dropped): `confirm/statement-audit-5.md`.
- **n = 39** (addendum 3, step 5).
