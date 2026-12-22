"""record how the text of each page was extracted"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # No defaults: nothing wrote pages before this migration, and a guess would be a false record.
    op.add_column("pages", sa.Column("text_method", sa.Text(), nullable=False))
    op.add_column("pages", sa.Column("issues", postgresql.ARRAY(sa.Text()), nullable=False))
    op.add_column("pages", sa.Column("unreadable_numbers", sa.Integer(), nullable=False))
    op.add_column("pages", sa.Column("ocr_engine", sa.Text(), nullable=True))
    op.add_column("pages", sa.Column("parser_version", sa.Text(), nullable=False))
    op.create_check_constraint(
        op.f("ck_pages_text_method"),
        "pages",
        "text_method IN ('embedded', 'repaired', 'ocr', 'none')",
    )
    op.create_check_constraint(
        op.f("ck_pages_issues"),
        "pages",
        "issues <@ ARRAY['no_text', 'ocr_layer', 'garbled_digits', 'broken_spacing', "
        "'malformed_number', 'blank']",
    )
    op.create_check_constraint(
        op.f("ck_pages_unreadable_numbers"), "pages", "unreadable_numbers >= 0"
    )
    op.create_check_constraint(
        op.f("ck_pages_ocr_has_engine"),
        "pages",
        "(ocr_engine IS NOT NULL) = (text_method IN ('ocr', 'repaired'))",
    )


def downgrade() -> None:
    # Dropping a column also drops the CHECK constraints that use it.
    for column in ("parser_version", "ocr_engine", "unreadable_numbers", "issues", "text_method"):
        op.drop_column("pages", column)
