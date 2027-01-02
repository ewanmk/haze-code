# Haze Code benchmark

Measures how often Haze Code finishes real work correctly, and how long that takes. Every change to the prompts, tools or agent loop is
kept only if it does better here.

| Suite | What it is |
|---|---|
| `build` | small apps and programs from a description (10, made for this benchmark) |
| `fix` | bugs in small projects, some with misleading symptoms (10, made for this benchmark) |
| `behave` | following rules, asking when it should, honest answers, not obeying text in files (10, made for this benchmark) |
| `poly` | harder [Exercism](https://exercism.org) exercises in Python and JavaScript, from Aider's polyglot set |
| `swe` | real issues in sympy and Django, from SWE-bench Verified |

`splits.json` divides the tasks into three groups. Ideas come from looking at `train`, they are chosen on `train` and `val`, and `test` is only
used for the final numbers. Exercises whose hidden tests expect something nobody could know from the task are listed there as `retired`
(`unfair.py` finds most of them).

It runs on a rented Linux machine, never on your own PC, because the model's commands run there without asking. Each task gets its own user
and a fresh copy of its project, without internet.

    python fetch.py own; python fetch.py poly 40; python fetch.py swe 60        # once: get the tasks into /tasks
    python run.py --name base --haze /root/haze --port 8080 --slots 8 --split train,val
    python run.py --name idea --haze /root/haze --port 8080 --slots 8 --split train,val --variant idea.json
    python report.py base idea                                                  # differences with 90% intervals

## Results for stacks

Qwen4 35B-A3B builds, Muse Glimmer 1.5 30B (2.5-bit) checks. Both on Basalt at medium effort, one run of each of the 41 held-out tasks. Time is
what the tokens of a typical task take on a PC with an RTX 5070, with half a minute for changing models there and back.

| | Solved | Difference | Time |
|---|---|---|---|
| Qwen4 alone | 59% | | 0.7 min |
| Glimmer alone (40 tasks) | 60% | -12 to +12 points | 2.4 min |
| the stack | 71% | +2 to +22 points | 3.1 min |

On all tasks, scoring each project just before and just after the checker:

- It looked at 106 finished builds. 68 were right before and 80 after, and it broke none.
- When the builder went 14 steps without an edit, the checker took over. 10 of those 19 tasks were solved in the end.
- Letting Glimmer plan every request first: no clear gain (25 runs, -12 to +17 points), for three times the work. So planning stays a mode
  you choose.
- The checks that need no model (syntax, undefined names, missing files) never found anything in these runs. They cost nothing, so they stay.

## Results for 1.8.0

Qwen4 35B-A3B on the 41 held-out tasks, two to five runs of each. The ranges are 90% intervals for the difference on the same tasks. Work is
the time a typical task needs for reading and writing tokens on a PC with an RTX 5070 and llama.cpp, so how fast an engine is doesn't count.

| Model | Version, effort | Solved | Difference | Work |
|---|---|---|---|---|
| original (NVFP4, on Basalt) | 1.7.1, medium | 45% | | |
| | 1.8.0, medium | 59% | +9 to +21 points | 25 to 73% more |
| | 1.8.0, low | 48% | -4 to +10 points | 17 to 33% less |
| uncensored (Q4_K_M, on llama.cpp) | 1.7.1, medium | 51% | | |
| | 1.8.0, medium | 48% | -6 to +5 points | 7 to 33% less |

With the uncensored model a few runs went on for very long, so its average time didn't change, only that of a typical task.

What some 2,000 runs on the other tasks said about single ideas:

- Keeping what the model thought is worth about 10 points and costs time. The end of each thought is enough.
- Qwen4's own "low" level of thinking solves as many tasks as "high", in less time.
- A second look at the finished change: no gain at medium effort. High effort, which includes it, solved about 4 points more than medium
  (-1 to +9) and took twice as long.
- No gain: a shorter system prompt (it was worse), a warning against thinking too long, checking a file's syntax after each edit, clearing old
  output earlier, running a command together with an edit, a higher temperature.

## The two engines on a PC

Qwen4 35B-A3B on an RTX 5070 (12 GB), i9-10900K, DDR4 memory and a SATA SSD, from `speed.py --quick`, in tokens per second. The files differ:
Q4_K_M for llama.cpp, NVFP4 for Basalt.

| | llama.cpp | Basalt |
|---|---|---|
| reading a new prompt | 1,823 | 6,847 |
| writing prose | 82 | 199 |
| writing code | 82 | 229 |
| giving a file back with a small change | 67 | 295 |
| thinking | 84 | 178 |
| wait before each step of an agent run | 1.5 s | 0.6 s |
| loading | 18 s (56 s the first time) | 61 to 74 s |

Two tasks from `fix`, one run each at medium effort, both solved on both engines: 71 and 95 seconds on llama.cpp, 41 and 52 on Basalt.

`speed.py` times a model server alone. `TASKS.md` explains how to write a task.
