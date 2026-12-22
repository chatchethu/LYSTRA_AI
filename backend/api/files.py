"""
File Upload & Analysis API — LYSTRA RAG Pipeline
Extracts text page-by-page (PyMuPDF, python-docx, UTF-8 text/CSV), chunks with
800/150 overlap, embeds via nomic-embed-text:latest into pgvector, and supports
grounded streaming analysis via qwen3:4b.
"""
from __future__ import annotations

import asyncio
import io
import os
import json
import uuid
import hashlib
import mimetypes
from pathlib import Path

import fitz  # PyMuPDF
import docx
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from backend.auth.dependencies import get_current_user, get_llm_gateway, get_db_session
from backend.db.models.user import User
from backend.db.models.file import File as DBFile, FileChunk
from backend.llm.gateway import LLMGateway
from backend.config import get_settings
from backend.multimodal.file_context import FileContext, FileType, FileStatus
from backend.api.rate_limit import MultiRateLimit, user_rate_limit, file_upload_limit

router = APIRouter(
    prefix="/api/v1/files",
    tags=["files"],
    dependencies=[Depends(MultiRateLimit(user_rate_limit, file_upload_limit))],
)

LOCAL_UPLOAD_ROOT = Path(get_settings().UPLOAD_DIR)
_READ_CHUNK_SIZE = 1024 * 1024  # 1 MB
ALLOWED_DOC_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".txt", ".md", ".csv", ".json",
    ".py", ".js", ".ts", ".yaml", ".yml", ".xml",
}
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
# Active/scriptable web formats are never served inline
_INLINE_SAFE_MIME = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_NEVER_INLINE_EXTENSIONS = {".html", ".htm", ".xml", ".js", ".mjs", ".cjs", ".svg", ".xhtml"}


def _max_file_size_bytes() -> int:
    return int(get_settings().MAX_FILE_SIZE_MB) * 1024 * 1024


def _safe_filename(raw_name: str | None) -> str:
    name = os.path.basename((raw_name or "upload").replace("\\", "/").replace("\x00", ""))
    name = name.replace('"', "").replace("\r", "").replace("\n", "").strip()
    return name or "upload"


class FileStatusResponse(BaseModel):
    file_id: str
    filename: str
    type: str
    status: str
    file_url: str | None = None
    page_count: int | None = None
    chunk_count: int = 0
    error: str | None = None


class FileAnalyzeRequest(BaseModel):
    file_id: str
    question: str


def extract_text_by_page(filename: str, file_bytes: bytes) -> list[tuple[int, str]]:
    """Extracts (page_number, text) pairs from PDF, DOCX, or plain-text/CSV files."""
    ext = os.path.splitext(filename or "")[1].lower().lstrip(".")
    pages: list[tuple[int, str]] = []

    if ext == "pdf":
        pdf_doc = fitz.open(stream=file_bytes, filetype="pdf")
        try:
            for idx, page in enumerate(pdf_doc, start=1):
                text = page.get_text("text").strip()
                if text:
                    pages.append((idx, text))
        finally:
            pdf_doc.close()
    elif ext == "docx":
        word_doc = docx.Document(io.BytesIO(file_bytes))
        full_text = "\n".join(p.text for p in word_doc.paragraphs if p.text.strip())
        if full_text:
            pages.append((1, full_text))
    elif ext in {"txt", "md", "csv", "json", "py", "js", "ts", "yaml", "yml", "xml", "doc"}:
        text = file_bytes.decode("utf-8", errors="ignore").strip()
        if text:
            pages.append((1, text))
    else:
        raise HTTPException(status_code=422, detail=f"Unsupported file format '.{ext}'.")

    return pages


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 150) -> list[str]:
    """Split long text into overlapping chunks for accurate semantic retrieval."""
    chunks: list[str] = []
    start = 0
    step = max(1, chunk_size - overlap)
    while start < len(text):
        piece = text[start : start + chunk_size].strip()
        if piece:
            chunks.append(piece)
        start += step
    return chunks


def _ui_file_type(filename: str, mime_type: str) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in ALLOWED_IMAGE_EXTENSIONS or (mime_type or "").startswith("image/"):
        return "image"
    if ext == ".pdf" or "pdf" in (mime_type or "").lower():
        return "pdf"
    return "document"


@router.post("/upload", response_model=FileStatusResponse)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    llm: LLMGateway = Depends(get_llm_gateway),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Parse uploaded PDF/DOCX/TXT/CSV/code/image locally, chunk page-by-page
    (800 chars, 150 overlap), embed with nomic-embed-text:latest, and store in pgvector.
    """
    filename = _safe_filename(file.filename)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_DOC_EXTENSIONS and ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(status_code=422, detail=f"File type '{ext}' is not supported.")

    max_bytes = _max_file_size_bytes()
    hasher = hashlib.sha256()
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await file.read(_READ_CHUNK_SIZE)
        if not chunk:
            break
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File too large (max {get_settings().MAX_FILE_SIZE_MB} MB).",
            )
        hasher.update(chunk)
        chunks.append(chunk)

    if size == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    file_bytes = b"".join(chunks)
    file_id = uuid.uuid4()
    sha256_hash = hasher.hexdigest()

    # Persist raw bytes locally (zero external S3 dependency)
    upload_root = LOCAL_UPLOAD_ROOT.resolve()
    user_dir = (upload_root / str(current_user.id)).resolve()
    if not user_dir.is_relative_to(upload_root):
        raise HTTPException(status_code=400, detail="Invalid upload path.")
    user_dir.mkdir(parents=True, exist_ok=True)
    local_path = (user_dir / f"{file_id}_{filename}").resolve()
    if not local_path.is_relative_to(user_dir):
        raise HTTPException(status_code=400, detail="Invalid filename.")
    await asyncio.to_thread(local_path.write_bytes, file_bytes)
    storage_url = f"local://{local_path.as_posix()}"

    try:
        pages: list[tuple[int, str]] = []
        if ext in ALLOWED_IMAGE_EXTENSIONS:
            pages = [(1, f"[IMAGE_URI: {local_path.as_posix()}]\nUploaded image file: {filename}")]
        else:
            pages = await asyncio.to_thread(extract_text_by_page, filename, file_bytes)
            if not pages:
                raise HTTPException(
                    status_code=400,
                    detail="No readable text found in file (scanned PDFs require OCR).",
                )

        # Version check
        stmt = (
            select(DBFile)
            .where(DBFile.user_id == current_user.id, DBFile.filename == filename)
            .order_by(DBFile.version.desc())
            .limit(1)
        )
        parent_file = (await db.execute(stmt)).scalar_one_or_none()
        version = (parent_file.version + 1) if parent_file else 1
        parent_id = parent_file.id if parent_file else None

        ui_type = _ui_file_type(filename, file.content_type or "")
        new_file = DBFile(
            id=file_id,
            user_id=current_user.id,
            filename=filename,
            mime_type=file.content_type or "",
            storage_key=storage_url,
            size=size,
            file_hash=sha256_hash,
            status=FileStatus.READY.value,
            version=version,
            parent_file_id=parent_id,
            metadata_={"page_count": len(pages)},
        )
        db.add(new_file)
        await db.flush()

        chunk_index = 0
        for page_num, page_text in pages:
            for chunk in chunk_text(page_text, chunk_size=800, overlap=150):
                emb = await llm.embed(chunk)
                db_chunk = FileChunk(
                    file_id=file_id,
                    content=chunk,
                    chunk_index=chunk_index,
                    embedding=emb,
                    metadata_={"page": page_num, "filename": filename},
                )
                db.add(db_chunk)
                chunk_index += 1

        await db.commit()
    except Exception:
        await db.rollback()
        local_path.unlink(missing_ok=True)
        raise

    base_url = str(request.base_url).rstrip("/")
    return FileStatusResponse(
        file_id=str(file_id),
        filename=filename,
        type=ui_type,
        status="ready",
        file_url=f"{base_url}/api/v1/files/view/{file_id}",
        page_count=len(pages),
        chunk_count=chunk_index,
    )


@router.get("/view/{file_id}")
async def view_uploaded_file(
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Serve the original uploaded document inline in the browser when clicking a file card."""
    try:
        file_uuid = uuid.UUID(file_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file ID")

    stmt = select(DBFile).where(DBFile.id == file_uuid, DBFile.user_id == current_user.id)
    db_file = (await db.execute(stmt)).scalar_one_or_none()
    if not db_file:
        raise HTTPException(status_code=404, detail="File not found")

    if not db_file.storage_key or not db_file.storage_key.startswith("local://"):
        raise HTTPException(status_code=404, detail="File storage unavailable")

    raw_path = Path(db_file.storage_key.replace("local://", "", 1)).resolve()
    upload_root = LOCAL_UPLOAD_ROOT.resolve()
    if not raw_path.is_relative_to(upload_root) or not raw_path.is_file():
        raise HTTPException(status_code=404, detail="File not found on disk")

    ext = os.path.splitext(db_file.filename or "")[1].lower()
    safe_name = _safe_filename(db_file.filename)
    if ext in _INLINE_SAFE_MIME and ext not in _NEVER_INLINE_EXTENSIONS:
        media_type = _INLINE_SAFE_MIME[ext]
        disposition = f'inline; filename="{safe_name}"'
    else:
        media_type = "application/octet-stream"
        disposition = f'attachment; filename="{safe_name}"'

    return FileResponse(
        path=raw_path,
        media_type=media_type,
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/analyze")
async def analyze_file(
    req: FileAnalyzeRequest,
    llm: LLMGateway = Depends(get_llm_gateway),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Retrieve matching chunks for a specific uploaded file and stream grounded analysis."""
    try:
        file_uuid = uuid.UUID(req.file_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file ID")

    db_file = (
        await db.execute(
            select(DBFile).where(
                DBFile.id == file_uuid,
                DBFile.user_id == current_user.id,
                DBFile.status == "ready",
            )
        )
    ).scalar_one_or_none()
    if not db_file:
        raise HTTPException(status_code=404, detail="Uploaded file not found or not ready.")

    summary_words = ("summarize", "summary", "overview", "what is this file", "explain this", "key points", "action items", "explain simply")
    q_lower = (req.question or "").lower()

    if any(w in q_lower for w in summary_words):
        chunk_stmt = (
            select(FileChunk)
            .where(FileChunk.file_id == file_uuid)
            .order_by(FileChunk.chunk_index.asc())
            .limit(5)
        )
    else:
        query_vec = await llm.embed(req.question)
        chunk_stmt = (
            select(FileChunk)
            .where(FileChunk.file_id == file_uuid, FileChunk.embedding.is_not(None))
            .order_by(FileChunk.embedding.cosine_distance(query_vec))
            .limit(4)
        )

    chunks = list((await db.execute(chunk_stmt)).scalars().all())
    if not chunks:
        raise HTTPException(status_code=404, detail="No indexed document chunks found.")

    context_blocks = [
        f"[Source: {db_file.filename}, Page {(c.metadata_ or {}).get('page', 1)}]\n{c.content}"
        for c in chunks
    ]
    joined_context = "\n\n---\n\n".join(context_blocks)

    system_prompt = (
        "You are a senior analyst AI. Answer the user's request using ONLY the provided document excerpts below.\n\n"
        f"<document_context>\n{joined_context}\n</document_context>\n\n"
        "Rules:\n"
        "- Structure your analysis clearly using Markdown bold headings and bullet points.\n"
        "- Cite page numbers naturally where helpful (e.g., \"(Page 2)\").\n"
        "- If the uploaded document does not contain the answer, state clearly: "
        "\"The uploaded document does not mention this information.\" Never guess or make up facts."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": req.question},
    ]

    chat_model = get_settings().OLLAMA_CHAT_MODEL

    async def stream_analysis():
        async for token in llm.stream(
            messages=messages,
            model=chat_model,
            temperature=0.3,
            top_p=0.9,
            repeat_penalty=1.15,
            num_ctx=4096,
            num_predict=450,
        ):
            yield token

    return StreamingResponse(stream_analysis(), media_type="text/plain")


@router.get("/{file_id}", response_model=FileStatusResponse)
async def get_file_status(
    request: Request,
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    try:
        file_uuid = uuid.UUID(file_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file ID")

    stmt = (
        select(DBFile)
        .where(DBFile.id == file_uuid, DBFile.user_id == current_user.id)
        .options(selectinload(DBFile.chunks))
    )
    db_file = (await db.execute(stmt)).scalar_one_or_none()
    if not db_file:
        raise HTTPException(status_code=404, detail="File not found")

    base_url = str(request.base_url).rstrip("/")
    return FileStatusResponse(
        file_id=str(db_file.id),
        filename=db_file.filename,
        type=_ui_file_type(db_file.filename, db_file.mime_type),
        status=db_file.status,
        file_url=f"{base_url}/api/v1/files/view/{db_file.id}",
        page_count=(db_file.metadata_ or {}).get("page_count"),
        chunk_count=len(db_file.chunks),
        error=db_file.error,
    )


@router.delete("/{file_id}")
async def delete_file(
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    try:
        file_uuid = uuid.UUID(file_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file ID")

    stmt = select(DBFile).where(DBFile.id == file_uuid, DBFile.user_id == current_user.id)
    db_file = (await db.execute(stmt)).scalar_one_or_none()
    if not db_file:
        raise HTTPException(status_code=404, detail="File not found")

    if db_file.storage_key and db_file.storage_key.startswith("local://"):
        upload_root = LOCAL_UPLOAD_ROOT.resolve()
        local_file = Path(db_file.storage_key.replace("local://", "", 1)).resolve()
        if local_file.is_relative_to(upload_root):
            local_file.unlink(missing_ok=True)

    await db.delete(db_file)
    await db.commit()

    return {"status": "deleted", "file_id": file_id}


async def get_file_context(file_id: str, db: AsyncSession, user_id: uuid.UUID) -> FileContext | None:
    """PHASE 31 - FILE CONTEXT AUTHORIZATION"""
    from backend.multimodal.file_context import FileChunk as ContextChunk

    try:
        file_uuid = uuid.UUID(file_id)
    except ValueError:
        return None

    stmt = (
        select(DBFile)
        .where(DBFile.id == file_uuid, DBFile.user_id == user_id)
        .options(selectinload(DBFile.chunks))
    )
    db_file = (await db.execute(stmt)).scalar_one_or_none()
    if not db_file:
        return None

    ui_type = _ui_file_type(db_file.filename, db_file.mime_type)
    file_type = FileType.IMAGE if ui_type == "image" else FileType.PDF if ui_type == "pdf" else FileType.DOCUMENT

    try:
        status_enum = FileStatus(db_file.status)
    except ValueError:
        status_enum = FileStatus.FAILED

    ctx_chunks = [
        ContextChunk(
            chunk_type=(c.metadata_ or {}).get("chunk_type", "text"),
            content=c.content,
            page=(c.metadata_ or {}).get("page"),
            section=(c.metadata_ or {}).get("section"),
        )
        for c in db_file.chunks
    ]

    return FileContext(
        file_id=str(db_file.id),
        filename=db_file.filename,
        file_type=file_type,
        status=status_enum,
        chunks=ctx_chunks,
        page_count=(db_file.metadata_ or {}).get("page_count"),
        error=db_file.error,
        disk_path=db_file.storage_key,
    )
