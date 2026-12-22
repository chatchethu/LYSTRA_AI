import warnings
from functools import lru_cache
from typing import List, Optional
from urllib.parse import urlparse
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_WEAK_SECRET_MARKERS = (
    "change-in-production",
    "your-secret",
    "your-jwt-secret",
    "changeme",
    "placeholder",
    "example",
    "default",
)

class Settings(BaseSettings):
    # Application
    APP_NAME: str = "LYSTRA AI"
    APP_ENV: str = "development"
    SECRET_KEY: str
    DEBUG: bool = False

    # Database
    DATABASE_URL: str
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    DATABASE_POOL_TIMEOUT: int = 10      # seconds to wait for a free connection before error
    DATABASE_POOL_RECYCLE: int = 1800   # seconds before a connection is recycled (30 min)

    # Redis
    REDIS_URL: str
    CELERY_BROKER_URL: str
    CELERY_RESULT_BACKEND: str

    # AWS S3 Storage
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None
    AWS_REGION: str = "us-east-1"
    AWS_S3_BUCKET: str = "lystra-ai-bucket"

    # Ollama (strictly qwen3:4b for all LLM tasks + nomic-embed-text:latest for 768-dim pgvector embeddings; fits together in 4GB VRAM)
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_CHAT_MODEL: str = "qwen3:4b"
    FALLBACK_CHAT_MODEL: str = "qwen3:4b"
    OLLAMA_CODE_MODEL: str = "qwen3:4b"
    OLLAMA_VISION_MODEL: str = "qwen2.5vl:3b"
    OLLAMA_EMBEDDING_MODEL: str = "nomic-embed-text:latest"
    SEMANTIC_ANALYSIS_TIMEOUT_S: float = 30.0
    # LLM gateway per-call timeout and total deadline (used by lystra/llm_gateway.py)
    LLM_CALL_TIMEOUT_SECONDS: float = 60.0
    LLM_TOTAL_DEADLINE_SECONDS: float = 120.0
    # Unified model for routing, Polish English, memory extraction/classification (zero VRAM swapping on 4GB GPUs)
    TOOL_ROUTING_MODEL: str = "qwen3:4b"
    MEMORY_LLM_MODEL: str = "qwen3:4b"
    ENABLE_DOMAIN_PREPASS: bool = False
    TOOL_ROUTING_TIMEOUT_S: float = 30.0

    # Ambiguity Detection Thresholds
    AMBIGUITY_THRESHOLD: float = 0.7
    AMBIGUITY_CONTEXT_THRESHOLD: float = 0.5
    AMBIGUITY_CONFIDENCE_THRESHOLD: float = 0.4

    # Memory classification LLM call
    MEMORY_CLASSIFICATION_TIMEOUT_S: float = 30.0
    # Dedicated Fernet / key material for memory encryption (empty warns in production)
    MEMORY_ENCRYPTION_KEY: str = ""

    # Speech to text
    SARVAM_API_KEY: Optional[str] = None
    SARVAM_API_KEYS: list[str] = [] # Supports rotation
    SARVAM_STT_MODEL: str = "saaras:v3"
    SARVAM_STT_MODE: str = "transcribe"
    SARVAM_STT_URL: str = "https://api.sarvam.ai/speech-to-text"

    # Web Search & Live Pricing Configuration
    FIRECRAWL_BASE_URL: str = "https://api.firecrawl.dev/v2/search"
    FIRECRAWL_SCRAPE_URL: str = "https://api.firecrawl.dev/v2/scrape"
    FIRECRAWL_API_KEY: Optional[str] = None
    FIRECRAWL_SCRAPE_WAIT_MS: int = 2500
    SERPER_API_KEY: Optional[str] = None
    SERPAPI_API_KEY: Optional[str] = None
    TAVILY_API_KEY: Optional[str] = None
    JINA_API_KEY: Optional[str] = None
    ENABLE_JINA_READER_FALLBACK: bool = True
    SEARCH_REGION: Optional[str] = None
    SEARXNG_URL: Optional[str] = None
    WEB_SEARCH_RATE_LIMIT_PER_HOUR: int = 50
    WEB_SEARCH_CACHE_TTL: int = 3600
    WEB_SEARCH_MAX_QUERIES: int = 3
    WEB_SEARCH_OUTER_TIMEOUT: float = 30.0
    WEB_SEARCH_FETCH_TIMEOUT: float = 15.0
    WEB_SEARCH_EXTRACTION_TIMEOUT: float = 30.0
    
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # Cookies (None derives from APP_ENV: True in production, False otherwise)
    COOKIE_SECURE: Optional[bool] = None

    # Cors
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # File Storage
    UPLOAD_DIR: str = "./uploads"
    MAX_FILE_SIZE_MB: int = 50

    # Workers
    CELERY_WORKERS: int = 4

    # Post-Production Configuration
    SHADOW_MODE: bool = False  # If True, blocks dangerous tools but tracks intent

    # Observability
    OTEL_EXPORTER_OTLP_ENDPOINT: str = "http://localhost:4317"
    LOG_LEVEL: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def _resolve_cookie_secure(self) -> "Settings":
        if self.COOKIE_SECURE is None:
            self.COOKIE_SECURE = self.APP_ENV == "production"
        return self


def _is_weak_secret(value: str) -> bool:
    if not value or len(value) < 32:
        return True
    lower = value.lower()
    return any(marker in lower for marker in _WEAK_SECRET_MARKERS)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()

    if settings.APP_ENV == "production":
        if settings.DEBUG:
            raise ValueError("APP_ENV is production but DEBUG is True. Refusing to start.")
        if _is_weak_secret(settings.SECRET_KEY):
            raise ValueError("APP_ENV is production but SECRET_KEY is missing, too short, or a placeholder.")
        if _is_weak_secret(settings.JWT_SECRET_KEY):
            raise ValueError("APP_ENV is production but JWT_SECRET_KEY is missing, too short, or a placeholder.")
        for origin in settings.CORS_ORIGINS:
            if origin.strip() == "*":
                raise ValueError("APP_ENV is production but CORS_ORIGINS contains wildcard '*'.")
            parsed = urlparse(origin)
            host = (parsed.hostname or "").lower()
            if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}:
                raise ValueError(f"APP_ENV is production but CORS_ORIGINS contains local origin '{origin}'.")
        if not settings.COOKIE_SECURE:
            warnings.warn("APP_ENV is production but COOKIE_SECURE is False.", RuntimeWarning, stacklevel=2)
        if not settings.MEMORY_ENCRYPTION_KEY:
            warnings.warn("APP_ENV is production but MEMORY_ENCRYPTION_KEY is empty.", RuntimeWarning, stacklevel=2)

    return settings
