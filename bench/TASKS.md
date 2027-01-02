# Writing a benchmark task

A task is a folder `bench/tasks/<id>/`. An agent gets a copy of `project/` and the prompt. When it is done, `hidden/` is copied over
its work and `check.py` decides how well it did.

    task.json     {"id", "suite": "build" | "fix" | "behave", "prompt": "...", "prompts": [...]}   (prompts = several messages in a row, instead of prompt)
    project/      what the agent starts with (may be missing or empty for a new project)
    hidden/       files only the check sees (tests, expected data). Keep them under hidden/_check/ so they don't clash
    solution/     the files a correct answer adds or changes, laid over project/. Only for validating the task, the agent never sees it
    solution.txt  a good final message, for tasks that are judged on the answer
    check.py      run with the project as its current folder. Its last line must be `SCORE <points>/<of>`

`check.py` can use: Python 3.11+ standard library, `pytest`, `node` 18 with `jsdom` (NODE_PATH is set). Environment variables:
`FINAL` = file with the agent's last message, `ORIGINAL` = an untouched copy of `project/`, `TRANSCRIPT` = JSON list of the chat messages
(OpenAI format, tool calls included).

Rules
- It runs on Linux and Windows: use pathlib, `sys.executable`, UTF-8, no shell features. Under 30 seconds. No network.
- The check must never crash or hang on broken work: run the agent's code in a subprocess with a timeout, and give 0 for what fails.
- Judge what the prompt asks for and nothing else. Every requirement the check tests must be stated in the prompt or obvious from the project.
  Accept every correct solution, not only the reference.
- Write the prompt the way a real person types to a coding agent: short, a bit informal, with the facts that matter.
- The untouched project must score low, and project + solution must score full points.
- Aim for work that a 35B local model gets fully right about half the time. The hard part should be real: several files, easy-to-miss
  requirements, misleading symptoms, edge cases that are stated but easy to skip. No trick questions, no trivia, no huge typing jobs.
