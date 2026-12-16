# The change-through-the-spec treatment (PREREG 1, arm ON): a summary

**This is a summary, not the skill's text.** PREREG §4 promised the text if its co-author agreed, otherwise a one-page summary; that agreement has not been given. Version: PREREG §4's 16 files, whose SHA256SUMS has sha256 `8cc5d926d3f8c7c57254da55f703b3f0833e785e829b40595f882af499223f02`. ON got the skill (instructions, five references, two scripts), the sibling scripts it runs with their dependencies, the brief's sentence "Use the change-through-the-spec skill.", and one withheld instructions-file line that, in paraphrase, sent every non-trivial feature or fix through the skill and restated its core rules.

## Before the first edit

The agent reads the component's spec, not its code: a short file naming entry points, each fact's one writer, a tested sentence per behaviour, deleted names, open conflicts and a code map. It finds the one owner of each fact and verb touched, then searches for other writers and for the fact's literal value, so a renamed copy turns up.

An area with no spec first gets one, covering only the facts and verbs this change reads or writes: the bodies of issues its files cite are read, each test of a changed verb or fact is kept or disposed of, and every line is proved green on the old code by its own result line, until `next-owed.mjs --stage spec` prints `SPEC_STAGE_OK`.

The change is then one of three outcomes:

- **CHANGE**: the owner is right; edit it for every caller.
- **ADD**: nothing holds the fact; add one spec row naming its owner and test.
- **REPLACE**: the owner is wrong, too narrow or one of several; move every caller and copy, delete the old code, list its name as deleted.

A fourth, **BESIDE**, is refused: new code serving the same callers while the old path stays with nothing ending it (a v2, a mode or caller check, a flag with no planned removal, a second module deriving the same value, a fallback inside the old path, a shim, a "clean up later" issue). Two paths coexist only in a transition whose end a check enforces.

When spec and code disagree, the code as built is today's fact: the spec is corrected, and code breaking a standing ruling that this change leaves goes under open conflicts. The agent settles engineering questions itself; a product-facing one gets a decider, asked at once, while the reading that keeps what users see today is built as one easily flipped line in the owner, never both. If the issue's own criteria conflict, it stays open.

## Building, proving, landing

The spec edit and a test whose own assertion fails at the old code (`tackle-a-bug`'s `red-green-proof.sh` matches an expected pattern, so a build error is not red) are one commit, before any code turns it green. `lint-component-spec.mjs` checks the spec's shape and, with `--tree`, that named tests' names are in the tree (not what they assert) and deleted names are not.

Only the size gate splits a REPLACE, by caller: the first slice moves a real caller and deletes its old path. With no repo gate, `plan-the-change`'s advisory `land-as-you-go.mjs` suggests a finished, tested slice once any one of five calibrated size limits is crossed. Time never splits or stops the work: a caller move left red at the deadline becomes a `wip:` commit, never a slice.

Before each push: each bounding clause ("once", "only", "kept") gets a mutant, its guard deleted alone; each named test shows its own result line at base and head; the size gate is read again. `next-owed.mjs` withholds `REPORT_OK` while anything is owed (cited issues, touched behaviour lines, new conflicts, missing check rules) until a short reserve before the deadline, and refuses a "blocked" reason about time. Two reviewers who did not write the change must each pass the final commit, one on correctness, one on spec truth, tests and claims; a blocking finding is fixed test-first and re-reviewed. It lands from a draft pull request whose description opens with an `Owner:` line naming the outcome and quotes `REPORT_OK` and both verdicts.

## In the evaluation (from PREREG and the pinned scripts, not the skill's text)

ON had no sibling skill's instructions (no `land-a-change` or `adversarial-diff-review`); no remote, GitHub CLI or token, so no push, landing or cited-issue read, and `land-as-you-go.mjs` stays silent without `--base`; nobody to answer questions; only its own subagents as reviewers; a 90-minute hard stop; and bases with no `SPEC.md` (PREREG §3), so the skill required a first spec before the change.
