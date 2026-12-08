"""Append-only private attachments; signature status is an explicit declaration."""
from datetime import datetime
from sqlalchemy import CheckConstraint, ForeignKey, String, Text, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.base import Base

class DocumentAttachment(Base):
    __tablename__ = 'document_attachments'
    __table_args__ = (CheckConstraint("state IN ('draft','issued','signed')"),
                     CheckConstraint("format IN ('docx','pdf')"),
                     CheckConstraint('booking_id IS NOT NULL OR tenant_id IS NOT NULL'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    booking_id: Mapped[int | None] = mapped_column(ForeignKey('bookings.id', ondelete='RESTRICT'), index=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey('persons.id', ondelete='RESTRICT'), index=True)
    record_id: Mapped[str | None] = mapped_column(ForeignKey('document_records.id', ondelete='RESTRICT'), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey('document_attachments.id', ondelete='RESTRICT'))
    title: Mapped[str] = mapped_column(String(180))
    category: Mapped[str] = mapped_column(String(60))
    state: Mapped[str] = mapped_column(String(12))
    format: Mapped[str] = mapped_column(String(8))
    sha256: Mapped[str] = mapped_column(String(64))
    details: Mapped[str] = mapped_column(Text, default='{}')
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())
    signed_on: Mapped[str | None] = mapped_column(String(10))

def install_archive_guards(connection):
    for action in ('UPDATE', 'DELETE'):
        connection.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS document_attachments_no_{action.lower()} BEFORE {action} ON document_attachments BEGIN SELECT RAISE(ABORT,'document archive immutable'); END")
