# punch

Freelance time tracking from the terminal.

    python -m punch start PROJECT [--note TEXT]
    python -m punch stop
    python -m punch log PROJECT "2026-03-02 09:00" "2026-03-02 10:30" [--note TEXT]
    python -m punch status
    python -m punch rate PROJECT AMOUNT
    python -m punch invoice PROJECT --month YYYY-MM
    python -m punch report [--month YYYY-MM]

Data is kept in `punch.json` (or the file named by `PUNCH_FILE`). Settings live in `punch.ini` next to the data file:

    [punch]
    round_minutes = 15
    currency = EUR

`round_minutes` is how billable time is rounded: every entry is rounded **up** to the next multiple (0 = no rounding).
An entry that crosses midnight belongs to the day it started.

Tests: `python -m pytest`.
