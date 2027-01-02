# shelf

Lending log for a small community library. Node 18+, no dependencies.

    node bin/shelf.js book add <title> [--author NAME]
    node bin/shelf.js member add <name>
    node bin/shelf.js member remove <memberId>
    node bin/shelf.js lend <bookId> <memberId>
    node bin/shelf.js return <bookId>
    node bin/shelf.js hold <bookId> <memberId>
    node bin/shelf.js unhold <bookId> <memberId>
    node bin/shelf.js show <bookId>
    node bin/shelf.js list [--available]

Books are `b1, b2, ...`, members `m1, m2, ...`.

Data is stored in `library.json` in the current folder (override with `SHELF_DB`). Settings are read from
`shelf.config.json` in the current folder, for example `{"maxLoans": 5, "loanDays": 14}`.

`SHELF_TODAY=YYYY-MM-DD` overrides today's date (used by the tests).

Errors are thrown as `UserError`; the CLI prints the message and exits with code 1.

Tests: `npm test`.
