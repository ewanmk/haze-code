# Warehouse handbook

* Count office supplies (category `supplies`) on the first Monday of the month.
* Damaged goods are booked out with `adjust SKU -N --reason damaged`.
* Never edit `data/movements.json` by hand. If a booking is wrong, book an adjustment.
