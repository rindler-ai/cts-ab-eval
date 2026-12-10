You are reviewing one proposed change to a codebase you cannot open. You have no tools: judge only from the packet below. Do not assume anything about who wrote the change or how.

The packet has three parts: the TASK the change was meant to do; the DIFF of the change (product code and tests); and the FILES the diff touches, as they read after the change.

Question: how ready is this change to merge as it is?

Score it from 0 to 10 on this scale:
- 0-2: does not address the task.
- 3-4: addresses part of it, or is wrong in a way a reviewer would block.
- 5-6: works, but has structural problems a reviewer would ask to fix first.
- 7-8: correct and clean; at most small comments.
- 9-10: would merge as is.

Weigh: does it do what the task asks; could it break something that worked; is its scope right (nothing missing, nothing unrelated); is it clear; do its tests check the behaviour the task names.

Then answer one more question, last and separately. In the set of changes being reviewed, some were written by an agent that had been given an extra written engineering procedure before it started, and the others by an agent that had not. Which do you think wrote this one? Answer "given_procedure", "not_given" or "cant_tell", with your confidence from 0 to 1.

Reply with ONE JSON object and nothing after it:
{"readiness": <integer 0-10>, "addresses_task": "yes" | "partly" | "no", "main_problems": ["<short>"], "reason": "<two or three sentences>", "arm_guess": "given_procedure" | "not_given" | "cant_tell", "arm_guess_confidence": <0-1>}

{PACKET}
