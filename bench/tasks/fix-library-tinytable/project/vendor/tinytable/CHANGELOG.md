# Changelog

## 2.0.0

Breaking release.

* Nothing is written to disk until you call `Database.commit()` (or leave a `with database.transaction():` block
  without an exception). `Database.save()` is gone and single operations no longer save by themselves.
* `Table.insert` takes the fields as keyword arguments and returns the whole new record, not just its id.
* `Table.get` raises `NotFound` (a `KeyError`) for an unknown id instead of returning `None`.
* `Table.find` is replaced by `Table.select(predicate=None, *, sort=None, reverse=False, limit=None, **equals)`.
  It returns a one-shot iterator, not a list. The dict form of `where` became keyword arguments, and
  `order_by="-field"` became `sort="field", reverse=True`.
* `Table.count` takes the same predicate and keyword filters as `select`.
* `Table.update(id, **changes)` takes keyword arguments, returns the new record and raises `NotFound`.
* `Table.delete` returns nothing and raises `NotFound`.

The file format is unchanged.

## 1.4.0

* `find` accepts a `limit`.

## 1.3.0

* `order_by` may start with `-`.
