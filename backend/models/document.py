"""Document-only records. No relationship has a financial cascade."""
from datetime import datetime
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.base import Base


class DocumentVersion(Base):
    __tablename__ = 'document_versions'
    __table_args__ = (
        UniqueConstraint('kind', 'key', 'variant', 'language', 'version'),
        CheckConstraint("kind IN ('clause','family')"),
        CheckConstraint("status IN ('draft','approved','retired')"),
        CheckConstraint('version > 0'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))
    key: Mapped[str] = mapped_column(String(60))
    variant: Mapped[str] = mapped_column(String(60), default='standard')
    language: Mapped[str] = mapped_column(String(8), default='es')
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(180))
    category: Mapped[str] = mapped_column(String(60))
    payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default='draft')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey('document_versions.id', ondelete='RESTRICT'))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())


class DocumentDefault(Base):
    __tablename__ = 'document_defaults'
    __table_args__ = (CheckConstraint("scope IN ('general','property','room')"),
                      CheckConstraint("(scope='general' AND target=0) OR (scope!='general' AND target>0)"))
    id: Mapped[int] = mapped_column(primary_key=True)
    family: Mapped[str] = mapped_column(String(60))
    scope: Mapped[str] = mapped_column(String(12))
    target: Mapped[int] = mapped_column(Integer)
    payload: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())


class DocumentRecord(Base):
    __tablename__ = 'document_records'
    __table_args__ = (CheckConstraint("status IN ('preview','issued')"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('document_versions.id', ondelete='RESTRICT'))
    booking_id: Mapped[int | None] = mapped_column(ForeignKey('bookings.id', ondelete='RESTRICT'))
    status: Mapped[str] = mapped_column(String(12), default='preview')
    snapshot: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())
    issued_at: Mapped[datetime | None] = mapped_column(DateTime)


class DocumentUse(Base):
    __tablename__ = 'document_uses'
    record_id: Mapped[str] = mapped_column(ForeignKey('document_records.id', ondelete='RESTRICT'), primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey('document_versions.id', ondelete='RESTRICT'), primary_key=True)
