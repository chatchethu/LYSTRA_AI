from typing import List
from .schemas import MemoryObject, MemoryType

class MemoryFormatter:
    """
    Translates stored user facts into clean lines for <user_memory> injection.
    """

    def _sanitize(self, text: str) -> str:
        """Sanitize memory content to prevent prompt injection."""
        sanitized = (
            str(text)
            .replace("<user_memory>", "")
            .replace("</user_memory>", "")
            .replace("<USER_CONTEXT>", "")
            .replace("</USER_CONTEXT>", "")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        return sanitized[:500]

    def format_memories_for_prompt(self, memories: List[MemoryObject]) -> str:
        if not memories:
            return ""

        lines = []
        for m in memories[:15]:
            value = self._sanitize(getattr(m, "value", "")).strip()
            if not value:
                continue
            if m.type == MemoryType.IDENTITY_NAME and not value.lower().startswith(("user's name", "user's preferred name")):
                lines.append(f"- User's preferred name is {value}.")
            else:
                lines.append(f"- {value}")

        return "\n".join(lines)
