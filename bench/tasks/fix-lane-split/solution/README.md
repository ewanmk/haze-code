# tasklane

A task tracker that keeps everything in one JSON file.

    node bin/tasklane.js add "Water the plants" --tag home --due 2026-03-02 --repeat weekly
    node bin/tasklane.js list
    node bin/tasklane.js list status:open tag:home
    node bin/tasklane.js done 1
    node bin/tasklane.js stats
    node bin/tasklane.js run examples/monday.txt

Global options: `--file tasks.json` (default `tasklane.json`) and `--today YYYY-MM-DD`.

`run` executes one command per line in a single session (batch mode). Lines starting with `#` are ignored and
`echo some text` prints a heading.

## Layout

* `src/core.js`: public entry point of the core
* `src/core/`: `dates.js`, `query.js`, `store.js`, `recurrence.js`, `format.js`
* `src/service.js`: the operations behind the commands
* `src/report.js`: statistics and the weekly report
* `src/persist.js`: reading and writing the JSON file
* `src/config.js`: settings
* `src/cli.js`: argument handling

Queries are described in `docs/queries.md`.
