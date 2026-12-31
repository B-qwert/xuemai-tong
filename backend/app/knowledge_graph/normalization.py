"""R7 concept-name normalization shared by extraction and semantic gates.

NFKC + casefold, remove whitespace and punctuation/symbols **except** ``+`` and
``#``. Keeping those two symbols distinguishes reviewed technical names such as
``C++`` and ``C#`` from plain ``C`` while leaving every previously produced
normalized key without ``+``/``#`` unchanged (stable concept IDs).
"""

from __future__ import annotations

import unicodedata

_PRESERVED_SYMBOLS = frozenset({"+", "#"})


def normalize_concept(name: str) -> str:
    """Return the canonical matching key; never invent fuzzy identities."""
    if not isinstance(name, str):
        return ""
    value = unicodedata.normalize("NFKC", name).casefold()
    return "".join(
        ch
        for ch in value
        if not ch.isspace()
        and (ch in _PRESERVED_SYMBOLS or not unicodedata.category(ch).startswith(("P", "S")))
    )


def concept_present(normalized_text: str, normalized_name: str) -> bool:
    """True when the normalized name occurs as a whole concept token.

    Chinese names match as contiguous substrings. ASCII names also require a
    non-token boundary so ``C`` cannot match inside ``C++`` or ``SQL`` inside
    ``MySQL``. The caller must normalize both arguments with
    :func:`normalize_concept`.
    """
    if not normalized_text or not normalized_name:
        return False
    if not normalized_name.isascii():
        return normalized_name in normalized_text
    cursor = 0
    while (index := normalized_text.find(normalized_name, cursor)) >= 0:
        end = index + len(normalized_name)
        left = normalized_text[index - 1] if index > 0 else ""
        right = normalized_text[end] if end < len(normalized_text) else ""
        left_blocked = bool(left) and (left.isascii() and (left.isalnum() or left in "_+#"))
        right_blocked = bool(right) and (right.isascii() and (right.isalnum() or right in "_+#"))
        if not left_blocked and not right_blocked:
            return True
        cursor = index + 1
    return False


__all__ = ["concept_present", "normalize_concept"]
