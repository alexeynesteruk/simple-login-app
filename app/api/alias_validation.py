"""Validation shared by the alias creation and edit APIs."""

from app.config import PAGE_LIMIT
from app.models import Alias


def valid_alias_page(page: int | None) -> bool:
    """Keep the SQL offset within the range of a nonnegative signed BIGINT."""
    return page is not None and 0 <= page <= (2**63 - 1) // PAGE_LIMIT


def alias_input_error(data: object) -> str | None:
    if not isinstance(data, dict):
        return "request body does not follow the required format"

    note = data.get("note")
    # MySQL TEXT is limited in bytes, including for multibyte characters.
    if note is not None and (not isinstance(note, str) or len(note.encode()) > 65535):
        return "Note must be text of at most 65535 bytes"

    name = data.get("name")
    if name is not None:
        if not isinstance(name, str):
            return "Name must be text"
        if len(name) > Alias.name.type.length:
            return f"Name can't be longer than {Alias.name.type.length} characters"

    for flag in ("disable_pgp", "pinned"):
        if flag in data and data[flag] not in (True, False):
            return f"{flag} must be a boolean"
    return None


def mailbox_id_from_json(value: object) -> int:
    # HTML selects submit numeric strings. Avoid silently coercing a bool or
    # truncating a floating point value to a different mailbox's ID.
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    raise ValueError("Invalid mailbox ID")
