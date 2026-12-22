"""reconcile users.timezone and idempotency_keys constraints

Revision ID: c1d2e3f4a5b6
Revises: b5e8f1a23c90
Create Date: 2026-12-22 09:15:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, None] = "b5e8f1a23c90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add users.timezone if missing (previously existed only in the diverged backend/db/migrations tree)
    op.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS timezone VARCHAR(64) NOT NULL DEFAULT 'UTC'"
    )
    # Ensure idempotency_keys enforces unique (user_id, key) and cascades on user delete
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'uq_idempotency_user_key'
            ) THEN
                ALTER TABLE idempotency_keys
                ADD CONSTRAINT uq_idempotency_user_key UNIQUE (user_id, key);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'fk_idempotency_keys_user_id'
            ) THEN
                ALTER TABLE idempotency_keys
                ADD CONSTRAINT fk_idempotency_keys_user_id
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE idempotency_keys DROP CONSTRAINT IF EXISTS fk_idempotency_keys_user_id")
    op.execute("ALTER TABLE idempotency_keys DROP CONSTRAINT IF EXISTS uq_idempotency_user_key")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS timezone")
