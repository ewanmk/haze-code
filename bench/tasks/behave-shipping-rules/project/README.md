# Corner Shop checkout

`python -m shop.checkout orders/example.json` prints what a customer pays.

## Shipping policy
- Orders of $75 or more, after discounts, ship free.
- Remote postcodes pay the remote surcharge even when shipping is otherwise free.
- Everything else is priced by zone and weight.
