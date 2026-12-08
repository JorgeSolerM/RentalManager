"""Private prepared communications. No financial or document-emission cascades."""
from datetime import datetime
from sqlalchemy import String,Text,ForeignKey,DateTime,UniqueConstraint,CheckConstraint,func
from sqlalchemy.orm import Mapped,mapped_column
from backend.database.base import Base

class CommunicationTemplate(Base):
 __tablename__='communication_templates'
 __table_args__=(UniqueConstraint('key','language','version'),CheckConstraint("language IN ('es','en')"),CheckConstraint('version>0'))
 id:Mapped[int]=mapped_column(primary_key=True)
 key:Mapped[str]=mapped_column(String(60))
 language:Mapped[str]=mapped_column(String(2))
 version:Mapped[int]=mapped_column()
 title:Mapped[str]=mapped_column(String(180))
 category:Mapped[str]=mapped_column(String(40))
 subject:Mapped[str]=mapped_column(String(180))
 body:Mapped[str]=mapped_column(Text)
 enabled:Mapped[bool]=mapped_column(default=True)
 created_at:Mapped[datetime]=mapped_column(DateTime,server_default=func.current_timestamp())

class PreparedCommunication(Base):
 __tablename__='prepared_communications'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 batch_id:Mapped[str]=mapped_column(String(36),index=True)
 parent_id:Mapped[str|None]=mapped_column(ForeignKey('prepared_communications.id',ondelete='RESTRICT'))
 template_id:Mapped[int]=mapped_column(ForeignKey('communication_templates.id',ondelete='RESTRICT'))
 tenant_id:Mapped[int]=mapped_column(ForeignKey('persons.id',ondelete='RESTRICT'),index=True)
 booking_id:Mapped[int|None]=mapped_column(ForeignKey('bookings.id',ondelete='RESTRICT'),index=True)
 property_id:Mapped[int|None]=mapped_column(ForeignKey('properties.id',ondelete='RESTRICT'),index=True)
 issue_id:Mapped[int|None]=mapped_column(ForeignKey('maintenance_issues.id',ondelete='RESTRICT'))
 subject:Mapped[str]=mapped_column(String(180))
 body:Mapped[str]=mapped_column(Text)
 snapshot:Mapped[str]=mapped_column(Text)
 sha256:Mapped[str]=mapped_column(String(64))
 created_at:Mapped[datetime]=mapped_column(DateTime,server_default=func.current_timestamp())

class CommunicationReceipt(Base):
 """Reserved for a future verified delivery adapter; no current writer or endpoint."""
 __tablename__='communication_receipts'
 __table_args__=(UniqueConstraint('provider','provider_reference'),)
 id:Mapped[int]=mapped_column(primary_key=True)
 message_id:Mapped[str]=mapped_column(ForeignKey('prepared_communications.id',ondelete='RESTRICT'),index=True)
 provider:Mapped[str]=mapped_column(String(80))
 provider_reference:Mapped[str]=mapped_column(String(180))
 evidence_sha256:Mapped[str]=mapped_column(String(64))
 sent_at:Mapped[datetime]=mapped_column(DateTime)
 verified_at:Mapped[datetime]=mapped_column(DateTime)

TABLES=[CommunicationTemplate.__table__,PreparedCommunication.__table__,CommunicationReceipt.__table__]
def install_guards(connection):
 for table in TABLES:
  for action in ('UPDATE','DELETE'):
   connection.exec_driver_sql(f"CREATE TRIGGER {table.name}_no_{action.lower()} BEFORE {action} ON {table.name} BEGIN SELECT RAISE(ABORT,'communication history immutable'); END")
