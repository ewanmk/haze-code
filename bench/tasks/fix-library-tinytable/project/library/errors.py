class LibraryError(Exception):
    """Something the member or librarian may not do."""


class NotFound(LibraryError):
    pass
