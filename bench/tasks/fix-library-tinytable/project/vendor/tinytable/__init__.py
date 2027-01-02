"""tinytable: a very small JSON-file table store."""
from .core import Database, NotFound, Table

__version__ = "2.0.0"
__all__ = ["Database", "NotFound", "Table"]
