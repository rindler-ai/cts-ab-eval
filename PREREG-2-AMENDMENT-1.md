# Pre-registration 2, amendment 1: an OFF method-marker hit is flagged and reported, not rerun

Dated 2026-12-14. Signed by the founder (signature below) while the confirmation was running and blind: no result by arm had been looked at. Everything this file does not change is as [PREREG-2.md](PREREG-2.md) states at its tag, `prereg2-2026-12-13`.

## What changes

PREREG 1 §5 says a counted OFF marker hit means that run is rerun once with the slot's next sealed id, and PREREG-2 §5 and §6 adopt that rule. From run 58 of the signed order on, that rule no longer applies to this confirmation:

- The marker grep still runs on every OFF transcript, and a counted hit is still stored as that run's leak flag, exactly as before.
- A marker hit asks for no rerun. A flagged attempt that was graded stands as the slot's attempt. A flagged attempt that is also an infrastructure failure (for example, a stop at the heavy-work pause) is rerun or dropped as any infrastructure failure is, under the unchanged rule.
- The flag is reported with the results: the descriptive leak count, and the pre-registered sensitivity analysis with tasks that have an OFF leak hit or a run stopped at the pause left out (PREREG 1 §8, `leak_or_pause_out`).

The rerun rules for infrastructure failures and for stops at the pause are unchanged.

## Why

In this confirmation neither arm is given the method. ON's brief adds the `v1-contract` text (PREREG-2 §4), and OFF gets nothing extra. The markers are words the method coins, so a hit in an OFF transcript cannot mean that OFF saw ON's treatment. The words are in the task repository itself: its own commit history, reachable from the task bases, holds them. The one flagged slot so far used them that way.

Under the signed rule, only flagged OFF attempts were replaced, and never the matching ON attempts. That selects on one arm only, and it can tilt the comparison either way. Rerunning neither arm removes the selection. The pre-registered sensitivity analysis still shows the result without the flagged tasks.

## What ran before

Runs 1 to 57 of 156 ran under the signed rule, as 58 attempts, all graded, with no infrastructure failures. The queue was stopped after run 57 to load this change and was restarted at `2026-12-14T18:24Z`.

Two OFF attempts were flagged, both in one slot: run 10, task T28, and its rerun. Under the signed rule, the first attempt was rerun once. The rerun stands as that slot's final attempt and the first attempt stays superseded, as the signed rule decided. No other attempt was flagged.

A related deviation is recorded and will be reported with the results. On 2026-12-14 at 03:19Z, under PREREG 1 §5's allowlist path, the private marker allowlist gained 1,118 exact entries covering the task repository's commit-message lines that hold a marker and are reachable from the task bases. There are 1,134 such lines. The 17 lines under 30 characters were left out as too generic. A line over 350 characters gives one entry per marker it holds, cut to a window around that marker, so the 1,117 lines kept give 1,118 entries. Runs from run 13 on were checked against the new list, and the stored flags of runs 1 to 12 are unchanged.

## What does not change

- **The harness.** `bin/schedule hashes` still reproduces `PREREG-2-hashes-at-signing.json`, and the queue still checks this before every run. The harness still prints its own leak-rerun hint in a flagged run's log and would still grant a leak rerun if asked; the queue no longer asks.
- **The analysis.** `bin/collect-results` at the tag writes each slot's final attempt, including a flagged attempt that no rerun followed. It also prints one `RERUN OWED` line and exits 1. That line lists every final attempt the tag's rules would still let be rerun, so after this amendment it holds:
  - every flagged, graded attempt from run 58 on, which is expected and not acted on;
  - any infrastructure failure or pause stop whose rerun never ran, which is acted on as PREREG 1 §6 says.

  The operator decides each id on that line from its archived attempt, not from the queue's log. An id is left alone only if three things hold: its attempt was graded (it is not an infrastructure failure, a stop at the pause included); it carries the leak flag; and it ran from run 58 on. Every other id is acted on as PREREG 1 §6 says. The line, and the ids left alone, are published with the results. The `NOT GRADED YET` and `REFUSED ATTEMPTS` lines keep their meaning. `bin/analyze` runs as PREREG-2 §8 says, with `--n-planned 39`.
- **The queue, except in one place.** In `tools/main_run.py`, an OFF leak hit is logged as `leak_flag_kept` and no longer asks `bin/schedule rerun`; infrastructure failures still do. `tools/confirm_run.py` is unchanged. In PREREG-2 §11's row for the queue, "asks `bin/schedule rerun` after an infrastructure failure or OFF leak" now reads "asks `bin/schedule rerun` after an infrastructure failure". "26 tests; 13 mutants of the two files each caught" now reads "28 tests; the 13 mutants were caught on the signed pair, and the eight below on the amended pair".

| Queue file | sha256 at signing (PREREG-2 §11) | sha256 from run 58 on |
|---|---|---|
| `tools/main_run.py` | `f6f994100804d54df6135a0a4295522292e736d9ca045a56d1dede7041b563bc` | `6b3ce795606cfbbace2bb70b0d2c263b8aa4933beb2fbf56ca54e8f4ea7eea55` |
| `tools/confirm_run.py` | `f1634e1a791c7babee97cca6d0a9e14abcbfc1886a755c81eec787c6fb8181d9` | unchanged |
| `tools/test_main_run_accounts.py` | `970f8a6390366817309fcb4eb4f4f4ab06169dfd410ad107c9a051b27f2ef2fd` | `080cdd8c4cb93526bd819c68b6ef81808a49c9fe2d33e6deb19a20e5eb81fbd5` |

The test file now has 28 tests: one replaces the old leak-rerun test, and two are new.

- **The replacement:** a flagged, graded run is logged once and stands, and the next run follows with no rerun.
- **The two new tests:** a flagged infrastructure failure is logged once and still gets its rerun; when that rerun is refused, the task is dropped.

The tests catch each of eight mutants:

- the signed queue itself;
- a leak rerun put back;
- the flag's log line removed;
- the infrastructure rerun removed;
- the flag logged for every run;
- the infrastructure branch made an `else` of the flag;
- the drop skipped for a flagged run;
- the flag skipped for an infrastructure failure.

All three files are published with the results, as PREREG-2 §11 says.

## Signature

Signed: `Michael Serrano`   Date: `2026-12-14T18:05Z`   Tag: `prereg2-amend1-2026-12-14`

The founder signed by replying "sign the amendment" to the operator's proposal of 2026-12-14T03:19Z. The proposal said that from then on a method-marker hit would trigger no rerun, the flag would be kept and reported, the leak-or-pause-out sensitivity would still be reported, and T28 would stay as the signed rule decided it. His reply authorised the operator to make the queue change and to write this text. The operator completed this text at `2026-12-14T18:36Z`, after the change was written, tested and reviewed in two independent review rounds. That is why the hashes, the run counts and the restart time are later than the signature. Nothing in the text goes beyond the proposal.
