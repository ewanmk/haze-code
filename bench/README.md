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

`speed.py` times a model server alone. `TASKS.md` explains how to write a task.
