"""Idempotent migration script to re-encrypt all Memory rows with the active primary key.

Run after configuring a dedicated MEMORY_ENCRYPTION_KEY in .env:
    python -m scripts.reencrypt_memories
"""

import asyncio
from sqlalchemy import select
from backend.db.session import AsyncSessionLocal
from backend.db.models.memory import Memory
from backend.lystra.memory.encryption import MemoryEncryption, _is_fernet_token


async def reencrypt_all() -> dict:
    enc = MemoryEncryption(strict=True)
    if not enc.enabled or enc.fernet is None:
        raise RuntimeError("MEMORY_ENCRYPTION_KEY / SECRET_KEY encryption is not initialized.")

    already_primary = 0
    reencrypted = 0
    failed = 0

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(Memory))).scalars().all()
        for row in rows:
            raw = row.content or ""
            if not raw:
                continue
            # Check whether row already decrypts cleanly with primary Fernet key
            if _is_fernet_token(raw):
                try:
                    enc.fernet.decrypt(raw.encode("utf-8"))
                    already_primary += 1
                    continue
                except Exception:
                    pass
            try:
                plain = enc.decrypt(raw, allow_legacy_plaintext=True)
                row.content = enc.fernet.encrypt(plain.encode("utf-8")).decode("ascii")
                reencrypted += 1
            except Exception as e:
                failed += 1
                print(f"FAILED id={row.id}: {e}")
        await db.commit()

    return {
        "total": len(rows),
        "already_primary": already_primary,
        "reencrypted": reencrypted,
        "failed": failed,
    }


if __name__ == "__main__":
    summary = asyncio.run(reencrypt_all())
    print(f"REENCRYPT_SUMMARY={summary}")
    if summary["failed"] > 0:
        raise SystemExit(1)
