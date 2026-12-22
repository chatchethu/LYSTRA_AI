import base64
import hashlib
import re
import structlog
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from backend.config import get_settings

logger = structlog.get_logger(__name__)

# Process-level cache so PBKDF2 derivation runs once per key material instead of per call.
_FERNET_CACHE: dict[str, Fernet] = {}
_FERNET_TOKEN_RE = re.compile(r"^gAAAAAB[A-Za-z0-9\-_]{80,}={0,2}$")


def _is_fernet_token(value: str) -> bool:
    """Return True only when value matches the structural shape of a Fernet token."""
    return bool(value) and bool(_FERNET_TOKEN_RE.match(value))


def _build_fernet(
    raw_key: str,
    *,
    salt_label: bytes,
    iterations: int = 200_000,
    raw_salt: bool = False,
) -> Fernet:
    """Build or fetch a cached Fernet instance from either a Fernet key or passphrase."""
    salt = salt_label if raw_salt else hashlib.sha256(salt_label).digest()[:16]
    cache_id = hashlib.sha256(
        f"{iterations}:{int(raw_salt)}:".encode("utf-8") + salt_label + b":" + raw_key.encode("utf-8")
    ).hexdigest()
    cached = _FERNET_CACHE.get(cache_id)
    if cached is not None:
        return cached

    stripped = raw_key.strip()
    fernet: Fernet
    # If caller supplied a valid URL-safe base64 32-byte Fernet key directly, use it as-is.
    if len(stripped) == 44:
        try:
            fernet = Fernet(stripped.encode("utf-8"))
            _FERNET_CACHE[cache_id] = fernet
            return fernet
        except (ValueError, UnicodeEncodeError):
            pass

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    derived_key = base64.urlsafe_b64encode(kdf.derive(stripped.encode("utf-8")))
    fernet = Fernet(derived_key)
    _FERNET_CACHE[cache_id] = fernet
    return fernet


class MemoryEncryption:
    def __init__(self, *, strict: bool = True):
        settings = get_settings()
        self.strict = strict
        self.fernet: Fernet | None = None
        self.enabled = False
        self._fallback_fernets: list[Fernet] | None = None
        self._fallback_specs: list[tuple[str, bytes, int, bool]] = []

        mem_key = (getattr(settings, "MEMORY_ENCRYPTION_KEY", "") or "").strip()
        secret_key = (getattr(settings, "SECRET_KEY", "") or "").strip()

        if mem_key:
            key_material = mem_key
            salt_label = b"lystra-memory-encryption-v2"
            if secret_key:
                self._fallback_specs.append((secret_key, b"lystra_memory_salt", 200_000, False))
                self._fallback_specs.append((secret_key, b"lystra_memory_salt", 100_000, True))
                self._fallback_specs.append((secret_key, b"lystra_memory_salt", 100_000, False))
            self._fallback_specs.append((mem_key, b"lystra_memory_salt", 200_000, False))
            self._fallback_specs.append((mem_key, b"lystra_memory_salt", 100_000, True))
        else:
            key_material = secret_key
            salt_label = b"lystra_memory_salt"
            if key_material:
                # Backward-compatible fallbacks for rows written by pre-hardening PBKDF2 (100k iterations / raw salt)
                self._fallback_specs.append((key_material, b"lystra_memory_salt", 100_000, True))
                self._fallback_specs.append((key_material, b"lystra_memory_salt", 100_000, False))
                logger.warning(
                    "memory_encryption_using_secret_key_fallback",
                    hint="Configure dedicated MEMORY_ENCRYPTION_KEY in environment.",
                )

        if not key_material:
            logger.error("memory_encryption_no_key_configured")
            return

        try:
            self.fernet = _build_fernet(key_material, salt_label=salt_label)
            self.enabled = True
        except Exception as e:
            logger.error("memory_encryption_init_failed", error=str(e))
            self.enabled = False

    def _get_fallback_fernets(self) -> list[Fernet]:
        """Lazily derive legacy Fernet instances only when primary decryption fails."""
        if self._fallback_fernets is not None:
            return self._fallback_fernets

        fallbacks: list[Fernet] = []
        seen: set[Fernet] = set()
        if self.fernet is not None:
            seen.add(self.fernet)
        for key_material, salt_label, iterations, raw_salt in self._fallback_specs:
            if not key_material:
                continue
            try:
                candidate = _build_fernet(
                    key_material,
                    salt_label=salt_label,
                    iterations=iterations,
                    raw_salt=raw_salt,
                )
                if candidate not in seen:
                    fallbacks.append(candidate)
                    seen.add(candidate)
            except Exception as e:
                logger.warning("memory_encryption_fallback_init_failed", error=str(e))
        self._fallback_fernets = fallbacks
        return fallbacks

    def encrypt(self, text: str) -> str:
        if not text:
            return text
        if not self.enabled or self.fernet is None:
            if self.strict:
                raise RuntimeError("Memory encryption is not initialized.")
            return text
        if _is_fernet_token(text):
            return text
        try:
            return self.fernet.encrypt(text.encode("utf-8")).decode("ascii")
        except Exception as e:
            logger.error("memory_encryption_failed", error=str(e))
            raise RuntimeError("Failed to encrypt memory content.") from e

    def decrypt(self, encrypted_text: str, *, allow_legacy_plaintext: bool = True) -> str:
        if not encrypted_text:
            return encrypted_text
        if not self.enabled or self.fernet is None:
            if _is_fernet_token(encrypted_text):
                raise RuntimeError("Cannot decrypt memory ciphertext: encryption is not initialized.")
            return encrypted_text

        if not _is_fernet_token(encrypted_text):
            if allow_legacy_plaintext:
                return encrypted_text
            raise ValueError("Memory content is not valid Fernet ciphertext.")

        token_bytes = encrypted_text.encode("utf-8")
        try:
            return self.fernet.decrypt(token_bytes).decode("utf-8")
        except InvalidToken as e:
            for fallback in self._get_fallback_fernets():
                try:
                    return fallback.decrypt(token_bytes).decode("utf-8")
                except InvalidToken:
                    continue
            logger.error("memory_decryption_invalid_token")
            raise ValueError("Memory decryption failed: invalid key or corrupted ciphertext.") from e
        except Exception as e:
            logger.error("memory_decryption_failed", error=str(e))
            raise RuntimeError("Memory decryption failed.") from e
