"""Opening the database and the few helpers every service needs."""
from datetime import date

from vendor.tinytable import Database

from .errors import NotFound


def open_database(path=None):
    return Database(path)


def require(database, table, record_id):
    record = database.table(table).get(record_id)
    if record is None:
        raise NotFound(f"no {table[:-1]} with id {record_id}")
    return record


def day(text):
    return date.fromisoformat(text)
