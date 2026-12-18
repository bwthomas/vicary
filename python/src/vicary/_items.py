"""One reading of "a list of strings" for every option that takes one."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping

logger = logging.getLogger(__name__)


def string_items(where: str, value: object, *, only_strings: bool = True) -> tuple:
    """``value``'s items as a tuple, for any option that expects a list of strings.

    Any iterable but a bare string is accepted (list, tuple, set, generator). A mapping is
    a mistake worth a warning but not a refusal: its values are used, and they must all be
    strings. A bare string, bytes or a non-iterable raises ``TypeError``. With
    ``only_strings`` the items must be strings too; a caller that checks each item against a
    pattern passes ``False`` and keeps its own message. Messages name types, never the
    payload, which may be a student's essay.
    """
    if isinstance(value, (str, bytes, bytearray)):
        raise TypeError(f"{where} must be a list of strings, not one {type(value).__name__}")
    if isinstance(value, Mapping):
        logger.warning("%s is a mapping, not a list; using its values", where)
        items = tuple(value.values())
        if not all(isinstance(item, str) for item in items):
            raise TypeError(f"{where} is a mapping whose values must all be strings")
        return items
    if not isinstance(value, Iterable):
        raise TypeError(f"{where} must be a list of strings, not {type(value).__name__}")
    items = tuple(value)
    if only_strings:
        kinds = sorted({type(item).__name__ for item in items if not isinstance(item, str)})
        if kinds:
            raise TypeError(f"{where} must hold only strings, got {', '.join(kinds)}")
    return items
