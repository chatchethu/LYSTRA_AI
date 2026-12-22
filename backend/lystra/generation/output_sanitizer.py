"""Lightweight post-generation output sanitizer (UTF-8 & stray markdown cleanup).

Operates strictly OUTSIDE fenced code blocks and `<canvas>...</canvas>` blocks so
code snippets and real URLs are never corrupted.
"""

from __future__ import annotations

import re

# Matches stray percent-encoded UTF-8 variation selectors (e.g., `%EF%B8%8F`)
# when NOT part of an http(s) URL query/path.
_STRAY_EMOJI_ENCODING_RE = re.compile(r"(?i)(%ef%b8%8f|%ef%b8%8e|%e2%80%8d)+")
_FENCED_OR_URL_RE = re.compile(
    r"(```[\s\S]*?```|`[^`\n]+`|https?://[^\s)>\]\"']+)",
)
_BROKEN_LABEL_BOLD_RE = re.compile(r"(?m)^([A-Za-z][A-Za-z0-9 &/'-]{1,40}:)\*(?!\*)")


def _clean_plain_segment(segment: str) -> str:
    if not segment:
        return segment
    # Decode stray emoji variation selectors (e.g. U+FE0F emitted as %EF%B8%8F)
    cleaned = _STRAY_EMOJI_ENCODING_RE.sub(
        lambda m: "\ufe0f" if "%ef%b8%8f" in m.group(0).lower() else "",
        segment,
    )
    # Fix broken single trailing asterisks on label headings (e.g., `Rationale:*` -> `**Rationale:**`)
    cleaned = _BROKEN_LABEL_BOLD_RE.sub(r"**\1**", cleaned)
    return cleaned


def sanitize_output_text(text: str) -> str:
    """Clean stray percent-encoded emoji selectors and broken bold labels safely."""
    if not text:
        return text
    parts = _FENCED_OR_URL_RE.split(text)
    for idx in range(0, len(parts), 2):
        parts[idx] = _clean_plain_segment(parts[idx])
    return "".join(parts)
