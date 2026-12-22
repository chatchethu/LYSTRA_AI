import re

class SecretScanner:
    """
    CQ-33, CQ-37: Secret Protection and Response Sanitization.
    Scans for and redacts API keys, JWTs, Passwords, DB URLs.
    """
    
    PATTERNS = {
        "JWT": re.compile(r"ey[a-zA-Z0-9_-]{10,}\.ey[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}"),
        "OPENAI_KEY": re.compile(r"sk-[a-zA-Z0-9_-]{24,}"),
        "AWS_ACCESS_KEY": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "GITHUB_TOKEN": re.compile(r"\b(?:ghp_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b"),
        "PEM_PRIVATE_KEY": re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        "DB_URL": re.compile(
            r"(?:postgres|postgresql|mysql|redis|rediss|mongodb|mongodb\+srv)://[^:\s/@]+:[^@\s]+@[^\s/]+"
        ),
    }

    @classmethod
    def sanitize(cls, text: str) -> str:
        if not text:
            return text
            
        sanitized = text
        for name, pattern in cls.PATTERNS.items():
            sanitized = pattern.sub("[REDACTED]", sanitized)
            
        return sanitized

    @classmethod
    def contains_secrets(cls, text: str) -> bool:
        if not text:
            return False
            
        for pattern in cls.PATTERNS.values():
            if pattern.search(text):
                return True
        return False
