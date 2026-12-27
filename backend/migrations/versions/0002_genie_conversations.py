"""persistent user-scoped Genie conversations"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "genie_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_genie_conversations_user_id", "genie_conversations", ["user_id"], unique=False)
    op.create_index("ix_genie_conversations_user_updated", "genie_conversations", ["user_id", "updated_at"],
                    unique=False)
    op.create_table(
        "genie_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=12), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tool_name", sa.String(length=80), nullable=True),
        sa.Column("tool_call_id", sa.String(length=120), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["genie_conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "sequence", name="uq_genie_messages_sequence"),
    )
    op.create_index("ix_genie_messages_conversation_sequence", "genie_messages", ["conversation_id", "sequence"],
                    unique=False)


def downgrade() -> None:
    op.drop_index("ix_genie_messages_conversation_sequence", table_name="genie_messages")
    op.drop_table("genie_messages")
    op.drop_index("ix_genie_conversations_user_updated", table_name="genie_conversations")
    op.drop_index("ix_genie_conversations_user_id", table_name="genie_conversations")
    op.drop_table("genie_conversations")
