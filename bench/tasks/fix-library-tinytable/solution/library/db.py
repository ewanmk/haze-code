"""Opening the database and the few helpers every service needs."""
from datetime import date

from vendor.tinytable import Database, NotFound as MissingRecord

from .errors import NotFound


def open_database(path=None):
    return Database(path)


def require(database, table, record_id):
    try:
        return database.table(table).get(record_id)
    except MissingRecord:
        raise NotFound(f"no {table[:-1]} with id {record_id}") from None


def day(text):
    return date.fromisoformat(text)
