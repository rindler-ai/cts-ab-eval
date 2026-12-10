You write the task statement for one bug fix. A software engineer will get your statement and a checkout of the repository from just before the fix, and nothing else. They will not see the bug report below.

Below is the bug report and the stated goal of the change that fixed it. Write what is wrong and what correct behaviour looks like, as a user of the product or a caller of the code would observe it.

Rules:
1. Never name a file, function, method, type, variable, constant, package path or test that the fix changed or added, and never describe how the fix works or where in the code it goes. You may name the product area and what the user sees or runs (a screen, a button, a command, a message, an input).
2. Keep, verbatim, every exact string the report gives as what must be shown, accepted, refused or produced (a message, a command, a value, a label). Quote it exactly, in backticks.
3. Leave out tests, reviews, CI, merge or release process, issue or PR numbers, people, agents, lanes, seats, dates and anything about how to work.
4. Do not add facts the report and goal do not state. If they do not describe a defect clearly enough for an engineer to act on, set "cannot" to true and say why.
5. 80 to 300 words of plain prose. You may end with a short "Expected:" list.

{FEEDBACK}

Answer with one JSON object and nothing after it:
{"statement": "<the statement, markdown allowed>", "cannot": false, "why": ""}

===== BUG REPORT AND STATED GOAL =====
{INPUTS}
