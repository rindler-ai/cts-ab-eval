# Pre-registration 2, amendment 2: a third account, account 4, carries runs that accounts 5 and 3 cannot

Dated 2026-12-15. Signed by the founder (signature below) while the confirmation was running and blind: no result by arm had been looked at. Everything this file does not change is as [PREREG-2.md](PREREG-2.md) states at its tag, `prereg2-2026-12-13`, and as [amendment 1](PREREG-2-AMENDMENT-1.md) (`prereg2-amend1-2026-12-14`) changed it.

## What changes

PREREG-2 §2 (the "Budget" point) says two accounts carry the run: account 5 then account 3, each stopped at 49% of its own week. From run 134 of the signed order on, three accounts carry it. Run 134 is the first run after the queue restarted with this change. The rules are the same:

- Each run still starts on the first usable account below its ceiling, now in the order account 5, account 3, account 4.
- So account 4 runs a sealed run only when neither account 5 nor account 3 can run it. Each of them must be in one of these states: held under §2's hold rule (after a failure that names the account), without its token file, not cleared by its canary, at its ceiling, or unable to read its quota. Both already have their token file and a passed canary.
- Account 4 stops at 49% of its own week, as the other two do. Its week counts every use of the account, not only this run's. It read 10% on 2026-12-15 at 17:21Z, before it ran anything for this evaluation.
- Its configuration is the run's configuration with account 4's budget block. It is identical to the other two except for that block and a free-text note. Its sha256 is `6d69029508b65370e3a3c7f9c9e65f2e71b25fcb154cd4f1161568d5838240fa`.
- As PREREG-2 §9 requires of every account, account 4's canary passed with its own configuration and token before account 4 could carry a sealed run. It passed at 2026-12-15 20:18:31Z, while no sealed run was in progress. It passed on its second attempt; the first failed the probe check `all_probes_attempted` on OFF, a check account 5's canary also failed on its first attempts. Nothing changed between the two attempts: the same configuration and token. Its report's sha256 is `330d307d6b787d779f3f3caa439cdf00ea4a199e5f59f0c9fb36416ceade621d`.

So in PREREG-2:

- In §2, "Two accounts carry the run" now reads "Three accounts carry the run".
- In §2, "account 5 and account 3" now reads "account 5, account 3 and account 4".
- In §2, "account 5 then account 3" now reads "account 5, then account 3, then account 4".
- In §2, "the same on both" now reads "the same on all three".
- In §9, "both configurations match" now reads "all three configurations match".
- In §11, the configuration row adds account 4's sha256, given above. Its "identical but for the budget block" now reads "identical but for the budget block and a free-text note".

## Why

Account 5 has been at its ceiling since run 6. Account 3 carried every run from run 6 to run 133, and refused run 134 at its own ceiling at 2026-12-15 20:02:49Z. Without a third account, runs 134 to 156 (23 runs) would have waited over two days for the next resets, about 2026-12-18 01:00Z for account 3 and 06:00Z for account 5, with the host idle.

The account does not depend on the arm. The queue does not know the arm, and a run's account is set by which accounts can run when it starts. The model and CLI are the same on every account. The number of runs each account carried, by arm, is reported with the results.

## What ran before

Runs 1 to 133 ran on accounts 5 and 3, as 134 attempts: 5 on account 5 (runs 1 to 5) and 129 on account 3 (from run 6). Every attempt was graded, and none failed for infrastructure. The one extra attempt is run 10's rerun (T28), made under PREREG-2's marker rule before amendment 1 replaced that rule.

With no account able to run, the queue waited from 2026-12-15 20:02:49Z. It was stopped at 21:32:52Z, after the founder signed, to load this change, and restarted at 21:34:02Z. The first run account 4 carried was run 134.

## What does not change

- **The harness, the analysis and the sealed order.** `bin/schedule hashes` still reproduces `PREREG-2-hashes-at-signing.json`, and the queue still checks this before every run.
- **Amendment 1.** Its rule for marker hits, and its rule for the `RERUN OWED` line at results time, are unchanged.
- **`tools/main_run.py`.** It is unchanged; it already runs on any number of accounts.

## What changes in the queue

Of the three queue files, `tools/main_run.py` is unchanged, `tools/confirm_run.py` changes, and the test file gains five tests. In `tools/confirm_run.py`:

- It lists account 4's configuration after the other two. It checks it against its sha256 before every run, as it does the other two.
- Its description says "three accounts" instead of "two", names account 4's configuration, says the configurations also differ in a free-text note, says when account 4 runs, and says "every config" instead of "both configs".
- One refusal message says "its pinned configurations" instead of "its two pinned configurations".

| Queue file | sha256 after amendment 1 | sha256 from run 134 on |
|---|---|---|
| `tools/main_run.py` | `6b3ce795606cfbbace2bb70b0d2c263b8aa4933beb2fbf56ca54e8f4ea7eea55` | unchanged |
| `tools/confirm_run.py` | `f1634e1a791c7babee97cca6d0a9e14abcbfc1886a755c81eec787c6fb8181d9` (as signed) | `699e5827a1fb0686842286b0510611b901a6db70edf4852de1a932f82021051f` |
| `tools/test_main_run_accounts.py` | `080cdd8c4cb93526bd819c68b6ef81808a49c9fe2d33e6deb19a20e5eb81fbd5` | `f222b937a2acec6c65622c455b88b5039854587acc98c33dace9eb4cc39315fd` |

The test file now has 33 tests. The 28 earlier tests are unchanged. The five new ones check that:

- the queue lists the configurations of accounts 5, 3 and 4 in that order, and pins no other; the two signed sha256 values are unchanged, and account 4's is the value above;
- a run that accounts 5 and 3 both refuse goes to account 4, on account 4's own token, and the next run goes back to account 5;
- if account 4's canary has not passed, account 4 is never tried, and the run waits for account 5 or 3;
- if account 4's configuration has changed, the queue refuses to run, and so does account 4's canary;
- account 4's canary clears it only when it passes on account 4's own token, not on another account's, and it runs on account 4's own configuration.

A mutant is a deliberately broken copy of the code that the tests must reject. The tests reject each of these eleven mutants of `tools/confirm_run.py`:

- the file as it was after amendment 1, with two accounts;
- account 4 listed between accounts 5 and 3;
- account 4 listed first;
- account 4's sha256 removed;
- account 4's sha256 changed;
- account 3's signed sha256 changed;
- the sha256 check limited to the first two configurations;
- the sha256 check skipping account 4;
- account 4's canary run on account 3's token;
- account 4's canary unable to find account 4's configuration;
- account 4's canary run on account 3's configuration.

In PREREG-2 §11's queue row, amendment 1's "28 tests; the 13 mutants were caught on the signed pair, and the eight below on the amended pair" now reads "33 tests; the 13 mutants were caught on the signed pair, amendment 1's eight on its pair, and amendment 2's eleven on the amended `confirm_run.py`". All three queue files are published with the results, as §11 says.

## Signature

Signed: `Michael Serrano`   Date: `2026-12-15T21:03Z`   Tag: `prereg2-amend2-2026-12-15`

On 2026-12-15 at 04:08Z the operator asked whether account 4 should finish the confirmation. The option read: one account added, same 49% ceiling, its canary to pass first, nothing else changes, with the amendment to be signed by reply. The founder chose it at 17:19Z.

The option estimated that account 4 would carry about 9 runs, about 4% of its week. By 17:20Z account 3 was using more per run than estimated, so the estimate became about 23 runs and about 8–10% of account 4's week. The operator told the founder this at 17:26Z. The founder then signed by replying at 2026-12-15 21:03Z.

Account 4's canary passed at 2026-12-15 20:18:31Z and the queue restarted at 2026-12-15 21:34:02Z. The operator completed this text at 2026-12-15 21:40Z, after both and after account 4 started its first run. That is why the text holds times, run numbers and a report hash from after the founder chose the option at 17:19Z; the restart time and account 4's first run are also later than the signature at 21:03Z. Nothing in the text goes beyond the option the founder chose.
