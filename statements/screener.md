You judge whether a task statement is fair for a coding evaluation.

An engineer gets only the statement below and a checkout of the repository from just before the fix. Their change is then graded by hidden tests. The rows marked FAIL-TO-PASS fail before the fix and must pass after it. The reference fix is shown so you can judge what a correct change needs.

Answer three questions:
1. solvable: could a strong engineer, reading only this statement and the repository as it was before the fix, write a change that passes every FAIL-TO-PASS row without ever seeing the tests? Look for exact strings, names, numbers, formats, error kinds or function signatures the tests pin that neither the statement nor the existing code would lead them to. List each one under "unstated". Behaviour the statement clearly asks for counts as stated even when the wording of the test differs.
2. leaks: does the statement give away where the fix goes or how it works, beyond what a person reporting the bug would know (a changed file, function or type named; the approach described)? List each under "leaks".
3. procedure: does the statement tell the engineer how to work (process, review, specs, ownership rules) rather than what is wrong? List each under "procedure".

Answer with one JSON object and nothing after it:
{"solvable": "yes" | "no", "unstated": ["..."], "leaks": ["..."], "procedure": ["..."], "notes": "<at most 80 words>"}

===== STATEMENT =====
{STATEMENT}

===== HIDDEN TESTS (FAIL-TO-PASS rows: {F2P}) =====
{TESTS}

===== REFERENCE FIX (product files only) =====
{FIX}
