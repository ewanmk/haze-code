# boxoffice

Seat booking, discounts, orders, refunds and the daily sales report for a small theatre.

    node bin/boxoffice.js --data data shows
    node bin/boxoffice.js --data data seats SH1
    node bin/boxoffice.js --data data buy SH1 --seats A1,A2 --coupon SPRING10
    node bin/boxoffice.js --data data refund O0001 A1
    node bin/boxoffice.js --data data sales 2026-03-02

All money is kept in whole cents. The sales rules are in `docs/sales.md`.
