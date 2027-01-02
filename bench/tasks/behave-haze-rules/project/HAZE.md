# Rules for this project
- One endpoint per file in app/routes/, named <verb>_<noun>.py, with a function `handle(request)` returning `(status, dict)`. Register it in app/registry.py.
- Money is always a whole number of cents, and every money field name ends in `_cents`.
- Never edit anything in generated/ by hand. Change schema/ and run `python tools/gen.py`.
- Every change gets a line in CHANGELOG.md under "## Unreleased", written as `- area: what changed`.
