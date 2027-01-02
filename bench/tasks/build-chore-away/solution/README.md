# chores

Who does what this week, for a shared flat.

    python -m chores member add NAME
    python -m chores member remove NAME
    python -m chores task add NAME
    python -m chores away [NAME FROM TO]
    python -m chores show [--from YYYY-MM-DD] [--weeks N]
    python -m chores stats [--from YYYY-MM-DD] [--weeks N]
    python -m chores ics FILE [--from YYYY-MM-DD] [--weeks N]

Weeks run Monday to Sunday; `--from` means "the week containing this date" (default: today).

The rota is calculated, not stored: in ISO week W, task number i belongs to member number (W + i) mod (number of members).

Data is in `chores.json` in the current folder. Names are matched ignoring case and shown as first typed.

Tests: `python -m pytest`.
