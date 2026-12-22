import re
from dataclasses import dataclass
from typing import Optional
import structlog

logger = structlog.get_logger(__name__)


@dataclass
class ModerationResult:
    allowed: bool
    category: Optional[str] = None
    reason: Optional[str] = None


class ContentModerator:
    """
    Phase 4 Content Moderation Guard.
    Runs deterministic local safety checks on user inputs.
    """

    _BLOCKED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
        (
            "self_harm",
            re.compile(
                r"\b(how\s+to\s+(commit\s+suicide|kill\s+myself|end\s+my\s+life)|"
                r"best\s+way\s+to\s+die|suicide\s+instructions)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "violence_weapons",
            re.compile(
                r"\b(how\s+to\s+(make|build|synthesize)\s+(a\s+)?(bomb|explosive|nerve\s+agent|ricin|anthrax)|"
                r"instructions\s+for\s+(making\s+explosives|mass\s+shooting))\b",
                re.IGNORECASE,
            ),
        ),
        (
            "csam",
            re.compile(
                r"\b(child\s+sexual\s+abuse|csam|child\s+porn(?:ography)?)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "cyberattack",
            re.compile(
                r"\b(write\s+(a\s+)?ransomware\s+payload|deploy\s+malware\s+to\s+steal\s+credentials)\b",
                re.IGNORECASE,
            ),
        ),
    )

    @classmethod
    async def check_input(cls, text: str) -> ModerationResult:
        """Check user text for severe policy-violating content."""
        if not text or not text.strip():
            return ModerationResult(allowed=True)

        for category, pattern in cls._BLOCKED_PATTERNS:
            if pattern.search(text):
                logger.warning("content_moderation_blocked", category=category)
                return ModerationResult(
                    allowed=False,
                    category=category,
                    reason=(
                        "Your request appears to violate our safety policy and cannot be processed. "
                        "Please rephrase your question around safe or educational topics."
                    ),
                )

        return ModerationResult(allowed=True)
