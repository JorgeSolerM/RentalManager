"""Maintenance records and private attachment history, without financial cascades."""
from datetime import date,datetime
from decimal import Decimal
from sqlalchemy import String,Text,Date,DateTime,Numeric,ForeignKey,CheckConstraint,func
from sqlalchemy.orm import Mapped,mapped_column,relationship
from backend.database.base import Base

class MaintenanceIssue(Base):
 __tablename__='maintenance_issues'
 __table_args__=(CheckConstraint("state IN ('pending','in_progress','resolved')"),CheckConstraint("priority IN ('low','normal','high','urgent')"),CheckConstraint('version>0'),CheckConstraint('estimated_cost IS NULL OR estimated_cost>=0'),CheckConstraint('final_cost IS NULL OR final_cost>=0'),CheckConstraint("(state='resolved' AND resolved_on IS NOT NULL) OR (state!='resolved' AND resolved_on IS NULL)"))
 id:Mapped[int]=mapped_column(primary_key=True)
 title:Mapped[str]=mapped_column(String(180))
 description:Mapped[str|None]=mapped_column(Text)
 property_id:Mapped[int]=mapped_column(ForeignKey('properties.id',ondelete='RESTRICT'),index=True)
 room_id:Mapped[int|None]=mapped_column(ForeignKey('rooms.id',ondelete='RESTRICT'),index=True)
 area:Mapped[str|None]=mapped_column(String(160))
 tenant_id:Mapped[int|None]=mapped_column(ForeignKey('persons.id',ondelete='RESTRICT'))
 reported_on:Mapped[date]=mapped_column(Date)
 category:Mapped[str]=mapped_column(String(30),default='general')
 priority:Mapped[str]=mapped_column(String(12),default='normal')
 state:Mapped[str]=mapped_column(String(12),default='pending',index=True)
 provider_id:Mapped[int|None]=mapped_column(ForeignKey('providers.id',ondelete='RESTRICT'),index=True)
 estimated_cost:Mapped[Decimal|None]=mapped_column(Numeric(12,2))
 final_cost:Mapped[Decimal|None]=mapped_column(Numeric(12,2))
 expense_id:Mapped[int|None]=mapped_column(ForeignKey('expenses.id',ondelete='RESTRICT'))
 resolved_on:Mapped[date|None]=mapped_column(Date)
 observations:Mapped[str|None]=mapped_column(Text)
 version:Mapped[int]=mapped_column(default=1)
 created_at:Mapped[datetime]=mapped_column(DateTime,server_default=func.current_timestamp())
 property:Mapped['Property']=relationship()
 room:Mapped['Room|None']=relationship()
 tenant:Mapped['Person|None']=relationship()
 provider:Mapped['Provider|None']=relationship()
 expense:Mapped['Expense|None']=relationship()

class MaintenanceEvent(Base):
 __tablename__='maintenance_events'
 id:Mapped[int]=mapped_column(primary_key=True)
 issue_id:Mapped[int]=mapped_column(ForeignKey('maintenance_issues.id',ondelete='RESTRICT'),index=True)
 kind:Mapped[str]=mapped_column(String(20))
 details:Mapped[str]=mapped_column(Text)
 actor:Mapped[str]=mapped_column(String(120),default='Administración local')
 created_at:Mapped[datetime]=mapped_column(DateTime,server_default=func.current_timestamp())

class MaintenanceAttachment(Base):
 __tablename__='maintenance_attachments'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 issue_id:Mapped[int]=mapped_column(ForeignKey('maintenance_issues.id',ondelete='RESTRICT'),index=True)
 filename:Mapped[str]=mapped_column(String(200))
 format:Mapped[str]=mapped_column(String(8))
 sha256:Mapped[str]=mapped_column(String(64))
 size:Mapped[int]=mapped_column()
 created_at:Mapped[datetime]=mapped_column(DateTime,server_default=func.current_timestamp())

class MaintenanceProviderProfile(Base):
 __tablename__='maintenance_provider_profiles'
 provider_id:Mapped[int]=mapped_column(ForeignKey('providers.id',ondelete='RESTRICT'),primary_key=True)
 specialty:Mapped[str|None]=mapped_column(String(180))

TABLES=[MaintenanceIssue.__table__,MaintenanceEvent.__table__,MaintenanceAttachment.__table__,MaintenanceProviderProfile.__table__]
def install_guards(connection):
 for name in ('maintenance_events','maintenance_attachments'):
  for action in ('UPDATE','DELETE'):
   connection.exec_driver_sql(f"CREATE TRIGGER {name}_no_{action.lower()} BEFORE {action} ON {name} BEGIN SELECT RAISE(ABORT,'maintenance history immutable'); END")
 connection.exec_driver_sql("CREATE TRIGGER maintenance_issues_no_delete BEFORE DELETE ON maintenance_issues BEGIN SELECT RAISE(ABORT,'maintenance history protected'); END")
