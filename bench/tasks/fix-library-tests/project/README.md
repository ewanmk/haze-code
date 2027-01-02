# library

Lending system for a neighbourhood library. Data lives in one JSON file, handled by the small table library
vendored in `vendor/tinytable`.

    python -m library.cli --db lib.json add-book 9780306406157 "Title" "Author" --copies 2
    python -m library.cli --db lib.json add-member "Name" name@example.org
    python -m library.cli --db lib.json lend 1 1
    python -m library.cli --db lib.json return 1
    python -m library.cli --db lib.json hold 2 1
    python -m library.cli --db lib.json search tolkien
    python -m library.cli --db lib.json overdue

Every command takes `--today YYYY-MM-DD` (useful for testing).

Run the tests with `python -m unittest`. The lending rules are in `docs/rules.md`.
