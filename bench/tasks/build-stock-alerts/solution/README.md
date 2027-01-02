# stockroom

A tiny inventory tool for the workshop shelf.

    python -m stockroom add SKU "Name" QTY [--location SHELF]
    python -m stockroom take SKU N
    python -m stockroom restock SKU N
    python -m stockroom remove SKU
    python -m stockroom list [--location SHELF]
    python -m stockroom set-reorder SKU N
    python -m stockroom low
    python -m stockroom export FILE.csv
    python -m stockroom import FILE.csv

## Data and settings

Items live in `stock.json` in the current folder. Optional settings go in `stockroom.json` next to it:

    {"default_location": "bench"}

## Conventions

- User mistakes raise `StockError`; the CLI prints `error: ...` and exits with code 2.
- Whenever the shape of a stored item changes, bump `SCHEMA_VERSION` and add a step to `MIGRATIONS` in `store.py`,
  so that old files keep loading.
- Every user-facing change gets a line under "Unreleased" in `CHANGELOG.md`, and new commands go in the list above.
- Tests: `python -m pytest`.
