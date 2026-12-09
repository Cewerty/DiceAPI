"""append-only trigger for rolls

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION diceapi_prevent_roll_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'rolls is append-only';
        END;
        $$ LANGUAGE plpgsql;
        """,
    )
    op.execute(
        """
        CREATE TRIGGER rolls_append_only
        BEFORE UPDATE OR DELETE ON rolls
        FOR EACH ROW EXECUTE FUNCTION diceapi_prevent_roll_mutation();
        """,
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS rolls_append_only ON rolls")
    op.execute("DROP FUNCTION IF EXISTS diceapi_prevent_roll_mutation()")
