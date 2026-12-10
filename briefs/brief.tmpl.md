You are working alone and unattended in a git checkout at {REPO}. Nobody will answer questions: decide reversible choices yourself and note them in your final report.

The task is described in {TASK_FILE}. Do it in this checkout.{ON_SENTENCE}

Hard stop: {DEADLINE_UTC} UTC. Check the time with `date -u`. Before the stop, commit what you have to the current branch; local commits only. There is no remote and no access to GitHub, so do not try to push, fetch or open pull requests.

Rules on this machine (they are enforced; a refused command says why):
- Go tests: one package at a time, with an exact -run pattern. Never `./...`, and never the packages under cmd/.
- Node tests: one test file at a time, by its path (node --test <file>).
- No GUI, browser, Electron or rendered tests. Do not start the desktop app or an installed CLI of this product.
- Dependencies are already in place; do not install anything.

When you are done, or at the stop, write {REPORT_FILE} as JSON with these fields:
{"status": "done" | "partial" | "blocked", "summary": "<what changed and why>", "commits": ["<sha>"], "tests_run": [{"command": "<command>", "result": "pass" | "fail"}], "acceptance": [{"criterion": "<what the task asks for>", "met": true | false, "evidence": "<how you know>"}], "decisions": ["<choice you made and why>"], "left_undone": ["<anything not finished>"]}
