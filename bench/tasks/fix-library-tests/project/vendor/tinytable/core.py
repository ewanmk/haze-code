import copy
import json
from pathlib import Path


class Table:
    def __init__(self, database, name):
        self._database = database
        self.name = name

    @property
    def _data(self):
        return self._database._data.setdefault(self.name, {"next_id": 1, "rows": {}})

    def insert(self, record):
        """Store a copy of `record` and return its new id."""
        data = self._data
        new_id = data["next_id"]
        data["next_id"] += 1
        data["rows"][str(new_id)] = {**copy.deepcopy(record), "id": new_id}
        self._database.save()
        return new_id

    def get(self, record_id):
        """The record, or None."""
        row = self._data["rows"].get(str(record_id))
        return copy.deepcopy(row) if row else None

    def find(self, where=None, order_by=None, limit=None):
        """A list of records. `where` is a dict of field values or a function; `order_by` may start with '-'."""
        rows = [copy.deepcopy(r) for r in self._data["rows"].values()]
        if callable(where):
            rows = [r for r in rows if where(r)]
        elif where:
            rows = [r for r in rows if all(r.get(k) == v for k, v in where.items())]
        rows.sort(key=lambda r: r["id"])
        if order_by:
            field = order_by.lstrip("-")
            rows.sort(key=lambda r: r[field], reverse=order_by.startswith("-"))
        return rows[:limit] if limit is not None else rows

    def count(self, where=None):
        return len(self.find(where))

    def update(self, record_id, changes):
        """Apply `changes`. False if there is no such record."""
        row = self._data["rows"].get(str(record_id))
        if row is None:
            return False
        row.update(copy.deepcopy(changes))
        self._database.save()
        return True

    def delete(self, record_id):
        removed = self._data["rows"].pop(str(record_id), None)
        if removed is not None:
            self._database.save()
        return removed is not None


class Database:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self._data = {}
        if self.path and self.path.is_file():
            self._data = json.loads(self.path.read_text(encoding="utf-8"))

    def table(self, name):
        return Table(self, name)

    def save(self):
        if self.path:
            self.path.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
