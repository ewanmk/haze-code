import copy
import json
from contextlib import contextmanager
from pathlib import Path


class NotFound(KeyError):
    """There is no record with that id."""


class Table:
    def __init__(self, database, name):
        self._database = database
        self.name = name

    @property
    def _data(self):
        return self._database._data.setdefault(self.name, {"next_id": 1, "rows": {}})

    def _row(self, record_id):
        try:
            return self._data["rows"][str(record_id)]
        except KeyError:
            raise NotFound(f"{self.name} {record_id}") from None

    def insert(self, **fields):
        """Store a new record and return it, id included."""
        if "id" in fields:
            raise TypeError("ids are assigned by the table")
        data = self._data
        new_id = data["next_id"]
        data["next_id"] += 1
        data["rows"][str(new_id)] = {**copy.deepcopy(fields), "id": new_id}
        return copy.deepcopy(data["rows"][str(new_id)])

    def get(self, record_id):
        """The record. Raises NotFound."""
        return copy.deepcopy(self._row(record_id))

    def select(self, predicate=None, *, sort=None, reverse=False, limit=None, **equals):
        """Iterate once over the matching records."""
        rows = [r for r in self._data["rows"].values()
                if all(r.get(k) == v for k, v in equals.items()) and (predicate is None or predicate(r))]
        rows.sort(key=lambda r: r["id"])
        if sort:
            rows.sort(key=lambda r: r[sort], reverse=reverse)
        if limit is not None:
            rows = rows[:limit]
        return (copy.deepcopy(r) for r in rows)

    def count(self, predicate=None, **equals):
        return sum(1 for _ in self.select(predicate, **equals))

    def update(self, record_id, /, **changes):
        """Change fields and return the new record. Raises NotFound."""
        row = self._row(record_id)
        row.update(copy.deepcopy(changes))
        return copy.deepcopy(row)

    def delete(self, record_id):
        """Remove a record. Raises NotFound."""
        self._row(record_id)
        del self._data["rows"][str(record_id)]


class Database:
    """Changes stay in memory until `commit()`."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self._data = {}
        self.rollback()

    def table(self, name):
        return Table(self, name)

    def commit(self):
        if self.path:
            temp = self.path.with_name(self.path.name + ".tmp")
            temp.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
            temp.replace(self.path)

    def rollback(self):
        """Forget everything since the last commit."""
        if self.path and self.path.is_file():
            self._data = json.loads(self.path.read_text(encoding="utf-8"))
        elif self.path:
            self._data = {}

    @contextmanager
    def transaction(self):
        try:
            yield self
        except BaseException:
            self.rollback()
            raise
        self.commit()
