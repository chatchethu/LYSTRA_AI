"""
File Router — LYSTRA Multimodal V1

Central file type detection and routing.
Validates MIME type + magic bytes. Never trusts filenames alone.
"""
from __future__ import annotations

import structlog
from backend.multimodal.file_context import FileContext, FileType, FileStatus

logger = structlog.get_logger(__name__)

# Allowed MIME types and their extensions
_ALLOWED = {
    # Images
    "image/jpeg": FileType.IMAGE,
    "image/jpg":  FileType.IMAGE,
    "image/png":  FileType.IMAGE,
    "image/webp": FileType.IMAGE,
    # PDF
    "application/pdf": FileType.PDF,
    # DOCX
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": FileType.DOCUMENT,
    # DOC (legacy)
    "application/msword": FileType.DOCUMENT,
}

# Magic byte signatures for extra validation
_MAGIC_SIGNATURES: dict[bytes, str] = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG":      "image/png",
    b"RIFF":         "image/webp",    # simplified — webp starts with RIFF
    b"%PDF":         "application/pdf",
    b"PK\x03\x04":  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    b"\xd0\xcf\x11\xe0": "application/msword",  # legacy DOC
}

_ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".doc", ".docx"}

MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB


_EXTENSION_FILE_TYPES: dict[str, FileType] = {
    ".jpg": FileType.IMAGE,
    ".jpeg": FileType.IMAGE,
    ".png": FileType.IMAGE,
    ".webp": FileType.IMAGE,
    ".pdf": FileType.PDF,
    ".doc": FileType.DOCUMENT,
    ".docx": FileType.DOCUMENT,
}


def detect_mime_from_bytes(file_bytes: bytes) -> str | None:
    """Detect MIME type from magic bytes. Returns None if unrecognized."""
    if not file_bytes:
        return None
    for magic, mime in _MAGIC_SIGNATURES.items():
        if file_bytes[:len(magic)] == magic:
            if mime == "image/webp" and file_bytes[8:12] != b"WEBP":
                continue
            return mime
    return None


class FileRouter:
    """
    Validates uploads and routes them to the correct processor.
    Returns a FileContext ready for storage and Q&A.
    """

    def __init__(self, llm=None):
        from backend.config import get_settings
        settings = get_settings()
        vision_model = settings.OLLAMA_VISION_MODEL

        from backend.multimodal.image_processor import ImageProcessor
        from backend.multimodal.pdf_processor import PDFProcessor
        from backend.multimodal.doc_processor import DocProcessor

        self.image_processor = ImageProcessor(llm=llm, vision_model=vision_model)
        self.pdf_processor = PDFProcessor(llm=llm, vision_model=vision_model)
        self.doc_processor = DocProcessor(llm=llm, vision_model=vision_model)

    def validate(self, filename: str, content_type: str, file_bytes: bytes) -> tuple[bool, str]:
        """
        Returns (ok, error_message).
        Validates size, extension, and MIME from both header and magic bytes.
        """
        import os
        ext = os.path.splitext(filename)[1].lower()

        if len(file_bytes) > MAX_FILE_SIZE_BYTES:
            return False, f"File too large. Maximum size is 50 MB."

        if ext not in _ALLOWED_EXTENSIONS:
            return False, (
                f"File type '{ext}' is not supported. "
                "Allowed: JPG, PNG, WEBP, PDF, DOC, DOCX"
            )

        # Cross-check extension, declared MIME, and magic bytes for spoofing.
        detected_mime = detect_mime_from_bytes(file_bytes)
        expected_type = _EXTENSION_FILE_TYPES.get(ext)

        if detected_mime is None:
            return False, (
                f"Unrecognized or unsupported file signature for '{ext}'. "
                "Only valid images (JPG/PNG/WEBP), PDF, and Word documents are allowed."
            )

        detected_type = _ALLOWED.get(detected_mime)
        if detected_type is None or detected_type != expected_type:
            return False, (
                f"File contents do not match the declared extension '{ext}'."
            )

        declared_mime = (content_type or "").split(";", 1)[0].strip().lower()
        if declared_mime and declared_mime not in ("application/octet-stream", ""):
            declared_type = _ALLOWED.get(declared_mime)
            if declared_type is None or declared_type != detected_type:
                return False, (
                    f"Declared content type '{declared_mime}' does not match file contents."
                )

        return True, ""

    async def route(self, file_id: str, filename: str, content_type: str, file_bytes: bytes) -> FileContext:
        """
        Detect type and delegate to the correct processor.
        """
        # Prefer magic bytes detection over declared MIME
        detected_mime = detect_mime_from_bytes(file_bytes)
        effective_mime = detected_mime or content_type

        file_type = _ALLOWED.get(effective_mime)

        if file_type is None:
            return FileContext(
                file_id=file_id, filename=filename,
                file_type=FileType.IMAGE,  # placeholder
                status=FileStatus.FAILED,
                error="Unrecognized file type"
            )

        if file_type == FileType.IMAGE:
            logger.info("file_processing_started", file_id=file_id, file_type="image", filename=filename)
            return await self.image_processor.process(file_id, filename, file_bytes)
        elif file_type == FileType.PDF:
            logger.info("file_processing_started", file_id=file_id, file_type="pdf", filename=filename)
            return await self.pdf_processor.process(file_id, filename, file_bytes)
        elif file_type == FileType.DOCUMENT:
            logger.info("file_processing_started", file_id=file_id, file_type="document", filename=filename)
            return await self.doc_processor.process(file_id, filename, file_bytes)
        else:
            return FileContext(
                file_id=file_id, filename=filename, file_type=file_type,
                status=FileStatus.FAILED, error="No processor for this file type"
            )
