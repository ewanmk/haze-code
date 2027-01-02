# Delivery files

Deliveries arrive as CSV with these columns:

| column   | meaning                                             |
|----------|-----------------------------------------------------|
| note     | delivery note reference, e.g. `DN-2207`             |
| line     | line number on that note                            |
| sku      | product code                                        |
| qty      | units delivered                                     |
| date     | delivery date, `YYYY-MM-DD`                         |
| po       | purchase order number, may be empty                 |
| supplier | supplier id, optional if `--supplier` is given      |

Every row is one stock movement. It is identified by the delivery note reference plus the line number, so the
same note can be imported again (for example after the warehouse adds the lines that were missing) and only the
new lines are booked. Suppliers' systems are sloppy about letter case, spaces and leading zeros: `dn-2207` line `01`
is the same line as `DN-2207` line `1`. Two different lines of a note may well carry the same product and quantity.

Goods booked against a purchase order also count towards what that order has received.
