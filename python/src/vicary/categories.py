"""Detector categories: which kinds of PII a host masks, skips or keeps.

Every entity type vicary or the Guardrail arm can mint belongs to one category.
Each category, and each type inside it, is set to one of three modes:

* ``on`` — detect and mask. Every category's default.
* ``skip`` — the detector does not run, as if it did not exist, so another pass
  may still mask that text (a name inside an email with ``contact=skip``).
* ``keep`` — detect, leave the text as written, and exempt it from every later
  pass, so an email with ``contact=keep`` comes through whole.

A type's setting overrides its category's. Settings come from the call site, or
else ``VICARY_CATEGORIES`` (``contact=skip,EMAIL=keep``), or else the defaults.
A name that is no category or type (names are exact: ``contact``, ``EMAIL``), a name
given twice, or a mode that is not one of the three (modes ignore case) is
refused rather than ignored: a typo there would otherwise mask what a host meant
to keep, or keep what it meant to mask, without a word.
"""

from __future__ import annotations

from collections.abc import Mapping

from vicary import _whitespace as _ws
from vicary import config

ON: str = "on"
SKIP: str = "skip"
KEEP: str = "keep"
MODES: tuple[str, ...] = (ON, SKIP, KEEP)

#: Category -> the entity types it switches, as approved for 0.4.0 (D2).
CATEGORIES: dict[str, tuple[str, ...]] = {
    "people": ("NAME", "PERSON"),
    "contact": ("EMAIL", "PHONE"),
    "online": ("URL", "USERNAME", "IP_ADDRESS", "MAC_ADDRESS"),
    "location": ("ADDRESS", "ZIP_CODE", "LOCATION"),
    "identity": ("AGE", "DATE_OF_BIRTH", "US_SOCIAL_SECURITY_NUMBER",
                 "US_PASSPORT_NUMBER", "DRIVER_ID", "LICENSE_PLATE", "STUDENT_ID"),
    "finance": ("CREDIT_DEBIT_CARD_NUMBER", "CREDIT_DEBIT_CARD_CVV",
                "CREDIT_DEBIT_CARD_EXPIRY", "US_BANK_ACCOUNT_NUMBER",
                "US_BANK_ROUTING_NUMBER", "PIN",
                "INTERNATIONAL_BANK_ACCOUNT_NUMBER"),
    "credentials": ("PASSWORD", "AWS_ACCESS_KEY", "AWS_SECRET_KEY"),
    "affiliation": ("ORGANIZATION", "SCHOOL"),
    "vehicle": ("VEHICLE_IDENTIFICATION_NUMBER",),
}

#: Every category's mode when nothing is set.
DEFAULT_CATEGORY_MODES: dict[str, str] = {category: ON for category in CATEGORIES}

#: Entity type -> its category.
CATEGORY_OF: dict[str, str] = {
    kind: category for category, kinds in CATEGORIES.items() for kind in kinds
}


def parse(raw: str, source: str = "categories") -> dict[str, str]:
    """``"contact=skip, EMAIL=keep"`` -> ``{"contact": "skip", "EMAIL": "keep"}``.

    An error names ``source``: the call site's ``categories`` or the environment variable.
    """
    settings: dict[str, str] = {}
    for item in raw.split(","):
        item = _ws.strip(item)
        if not item:
            continue
        key, sep, mode = item.partition("=")
        if not sep:
            raise ValueError(
                f"{source} entry {item!r} is not name=mode"
            )
        key = _ws.strip(key)
        if key in settings:
            raise ValueError(f"{source} names {key!r} twice")
        settings[key] = _ws.strip(mode).lower()
    return settings


def resolve(settings: Mapping[str, str] | str | None = None) -> dict[str, str]:
    """Every entity type's mode, from the call site, the environment or the defaults.

    ``settings`` maps a category (lower case) or an entity type (upper case) to a
    mode; a string is parsed as ``VICARY_CATEGORIES`` is. ``None`` reads the
    environment.
    """
    source = "categories"
    if settings is None:
        settings, source = config.get(config.CATEGORIES_ENV_VAR), config.CATEGORIES_ENV_VAR
    if isinstance(settings, str):
        settings = parse(settings, source)
    elif not isinstance(settings, Mapping):
        raise ValueError(f"categories must be a mapping or a {config.CATEGORIES_ENV_VAR} "
                         f"string, not {type(settings).__name__}")
    category_modes = dict(DEFAULT_CATEGORY_MODES)
    type_modes: dict[str, str] = {}
    for key, mode in settings.items():
        # Keys are exact; a mode is a word, so its case is not a difference.
        mode = mode.lower() if isinstance(mode, str) else mode
        if mode not in MODES:
            raise ValueError(f"detector mode for {key!r} must be one of "
                             f"{', '.join(MODES)}, not {mode!r}")
        if key in CATEGORIES:
            category_modes[key] = mode
        elif key in CATEGORY_OF:
            type_modes[key] = mode
        else:
            raise ValueError(f"{key!r} is no detector category "
                             f"({', '.join(CATEGORIES)}) or entity type "
                             f"({', '.join(CATEGORY_OF)})")
    return {kind: type_modes.get(kind, category_modes[category])
            for kind, category in CATEGORY_OF.items()}


def all_on(modes: Mapping[str, str]) -> bool:
    """Whether ``modes`` is today's behaviour: every type detected and masked."""
    return all(mode == ON for mode in modes.values())
