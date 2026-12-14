"""Dietary preference vocabulary, normalization, NL extraction, and venue evidence checks.

Dietary constraints are hard filters: a venue is only treated as compliant when the
search provider's own listing carries explicit evidence for *every* requested tag.
Unknown tags are rejected (never silently dropped).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import get_args

from app.schemas.trip import DietaryTag

SUPPORTED_DIETARY_TAGS: tuple[DietaryTag, ...] = get_args(DietaryTag)
MAX_DIETARY_TAGS = 5
MAX_DIETARY_INPUT_ITEMS = 10

DIETARY_LABELS: dict[DietaryTag, str] = {
    "vegetarian": "Vegetarian",
    "vegan": "Vegan",
    "halal": "Halal",
    "kosher": "Kosher",
    "gluten_free": "Gluten-free",
}

_ALIASES: dict[str, DietaryTag] = {
    "vegetarian": "vegetarian",
    "veg": "vegetarian",
    "pure veg": "vegetarian",
    "pure-veg": "vegetarian",
    "vegan": "vegan",
    "plant based": "vegan",
    "plant-based": "vegan",
    "halal": "halal",
    "kosher": "kosher",
    "gluten free": "gluten_free",
    "gluten-free": "gluten_free",
    "gluten_free": "gluten_free",
    "glutenfree": "gluten_free",
    "celiac": "gluten_free",
    "coeliac": "gluten_free",
}

# Negation guards: "non-veg", "non veg", "not vegetarian" must never imply a vegetarian filter.
_NEG = r"(?<![\w-])(?<!non-)(?<!non )(?<!not )(?<!no )"
_TEXT_PATTERNS: tuple[tuple[DietaryTag, re.Pattern[str]], ...] = (
    ("vegetarian", re.compile(_NEG + r"(?:vegetarian|pure[- ]veg|veg)(?![\w-])", re.I)),
    ("vegan", re.compile(_NEG + r"(?:vegan|plant[- ]based)(?![\w-])", re.I)),
    ("halal", re.compile(_NEG + r"halal(?![\w-])", re.I)),
    ("kosher", re.compile(_NEG + r"kosher(?![\w-])", re.I)),
    ("gluten_free", re.compile(r"(?<![\w-])(?:gluten[- ]?free|celiac|coeliac)(?![\w-])", re.I)),
)

# Tags whose evidence also satisfies another tag (every vegan dish is vegetarian).
_IMPLIED_BY: dict[DietaryTag, tuple[DietaryTag, ...]] = {"vegetarian": ("vegan",)}


class DietaryPreferenceError(ValueError):
    """Raised when dietary preferences contain unsupported or malformed values."""

    def __init__(self, invalid_values: list[str], message: str | None = None) -> None:
        self.invalid_values = invalid_values
        supported = ", ".join(SUPPORTED_DIETARY_TAGS)
        super().__init__(
            message
            or (
                f"Unsupported dietary preference(s): {', '.join(invalid_values)}. "
                f"Supported values: {supported}."
            )
        )


def canonical_order(tags: Iterable[DietaryTag]) -> list[DietaryTag]:
    """Deduplicate and order tags deterministically (stable cache keys & UI)."""
    present = set(tags)
    return [t for t in SUPPORTED_DIETARY_TAGS if t in present]


def normalize_dietary_tags(raw: object) -> list[DietaryTag]:
    """Normalize explicit user dietary input; raise on anything unsupported."""
    if raw is None or raw == "":
        return []
    items: list[object]
    if isinstance(raw, str):
        items = [part for part in raw.split(",")]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        raise DietaryPreferenceError([], "dietary_preferences must be a list of strings.")

    if len(items) > MAX_DIETARY_INPUT_ITEMS:
        raise DietaryPreferenceError(
            [], f"dietary_preferences accepts at most {MAX_DIETARY_INPUT_ITEMS} values."
        )

    tags: list[DietaryTag] = []
    invalid: list[str] = []
    for item in items:
        if not isinstance(item, str):
            invalid.append(type(item).__name__)
            continue
        key = " ".join(item.strip().lower().replace("_", " ").split())
        if not key:
            continue
        tag = _ALIASES.get(key) or _ALIASES.get(key.replace(" ", "_"))
        if tag is None:
            invalid.append(item.strip()[:40])
        else:
            tags.append(tag)
    if invalid:
        raise DietaryPreferenceError(invalid)
    return canonical_order(tags)


def extract_dietary_tags_from_text(text: str) -> list[DietaryTag]:
    """Detect dietary requirements mentioned in free text (prompt, notes, interests)."""
    if not text:
        return []
    return canonical_order(tag for tag, pattern in _TEXT_PATTERNS if pattern.search(text))


def venue_satisfies(evidence: Mapping[str, str], tag: DietaryTag) -> bool:
    """True only if the venue listing explicitly evidences ``tag`` (or a stricter tag)."""
    accepted = (tag, *_IMPLIED_BY.get(tag, ()))
    return any(evidence.get(t) in {"yes", "only"} for t in accepted)


def venue_satisfies_all(evidence: Mapping[str, str], tags: Iterable[DietaryTag]) -> bool:
    """True only if every requested tag is evidenced (empty request is always satisfied)."""
    return all(venue_satisfies(evidence, t) for t in tags)


def matched_tags(evidence: Mapping[str, str], tags: Iterable[DietaryTag]) -> list[DietaryTag]:
    """Return which requested tags are evidenced for a venue."""
    return [t for t in tags if venue_satisfies(evidence, t)]


def describe_tags(tags: Iterable[DietaryTag]) -> str:
    """Human-readable label list, e.g. 'Vegetarian and Halal'."""
    labels = [DIETARY_LABELS[t] for t in canonical_order(tags)]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + f" and {labels[-1]}"
