"""Derived alerts only. This module never creates financial or workflow records."""
import calendar
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from backend.core.business_time import business_today
from backend.core.external_booking_policy import is_external_manual_block
from backend.models.booking import Booking
from backend.models.document import DocumentRecord
from backend.models.document_archive import DocumentAttachment
from backend.services.financial_service import FinancialService
from backend.services.booking_economic_service import BookingEconomicService

TYPES = {
 'system': ('Estado del sistema', [0], 'Problemas actuales; no aplica antelación'),
 'maintenance': ('Incidencia de mantenimiento', [0, 7, 30], 'Escalado desde comunicación; no es un vencimiento'),
 'arrival': ('Próxima entrada', [7, 1], 'Antelación en días'),
 'departure': ('Próxima salida', [30, 15, 7], 'Antelación en días'),
 'unpaid_rent': ('Mensualidad impagada', [0, 7, 30], 'Escalado tras vencimiento registrado; nunca anticipa un impago'),
 'deposit_collection': ('Fianza pendiente de cobro', [7, 1], 'Antelación al vencimiento del cargo existente'),
 'deposit_return': ('Fianza pendiente de devolución', [0, 7, 30], 'Escalado desde salida o autorización; no es plazo legal'),
 'documentation': ('Documentación pendiente', [7, 1], 'Antelación a entrada; documentos ya iniciados sin firmado vinculado'),
 'rent_review': ('Posible actualización anual de renta', [30, 7], 'Antelación al primer aniversario de condiciones vigentes; orientativo'),
}
PRIORITIES = ('Alta', 'Media', 'Informativa')

@dataclass(frozen=True)
class Alert:
 id: str
 type: str
 title: str
 date: date | None
 date_label: str
 priority: int
 detail: str
 property_id: int | None
 property_name: str
 booking_id: int | None
 tenant_id: int | None
 related: str
 url: str


def upcoming_priority(days, thresholds):
 ordered=sorted(set(thresholds))
 if days<=ordered[0]:return 0
 if len(ordered)>1 and days<=ordered[1]:return 1
 return 2


def elapsed_priority(days, thresholds):
 ordered=sorted(set(thresholds), reverse=True)
 if days>=ordered[0]:return 0
 if len(ordered)>1 and days>=ordered[1]:return 1
 return 2


def calculate(db, settings, today=None):
 """Fresh SELECT-only projection; no cache or stored alert lifecycle."""
 today=today or business_today()
 alerts=[];warnings=[]
 with db.no_autoflush:
  bookings=list(db.scalars(select(Booking).options(selectinload(Booking.parties),selectinload(Booking.charges),selectinload(Booking.financial_terms))))
  by_id={b.id:b for b in bookings};finance=FinancialService();economy=BookingEconomicService()
  def add(kind,identity,booking,when,label,priority,detail,url=None,tenant=None):
   if not settings[kind]['enabled']:return
   if booking:
    property_id=booking.room.property_id;property_name=booking.room.property.name
    tenants=[p.person_id for p in booking.parties if p.role=='tenant'];tenant=tenant or (tenants[0] if len(tenants)==1 else None)
    related=f'Reserva #{booking.id} · {booking.operational_person_name}'
   else:property_id=None;property_name='Sin inmueble vinculado';related=f'Inquilino #{tenant}'
   alerts.append(Alert(f'{kind}:{identity}',kind,TYPES[kind][0],when,label,priority,detail,property_id,property_name,booking.id if booking else None,tenant,related,url or f'/rooms/{booking.room_id}?alert_booking={booking.id}'))
  for b in bookings:
   # Existing schema removes cancellable reservations; no status is inferred from notes.
   # External administrative blocks are not tenant occupation events.
   if is_external_manual_block(b):continue
   arrival=b.effective_arrival_date;departure=b.effective_departure_date
   for kind,when in [('arrival',arrival),('departure',departure)]:
    cfg=settings[kind];days=(when-today).days
    if cfg['enabled'] and 0<=days<=max(cfg['days']):
     add(kind,b.id,b,when,'Fecha prevista',upcoming_priority(days,cfg['days']),f'{b.room.code} · '+('Hoy' if days==0 else 'En 1 día' if days==1 else f'En {days} días'))
   for charge in b.charges:
    if charge.lifecycle!='posted' or charge.direction!='debit' or charge.type not in ('rent','security_deposit'):continue
    kind='unpaid_rent' if charge.type=='rent' else 'deposit_collection';cfg=settings[kind]
    if not cfg['enabled']:continue
    days=(charge.due_date-today).days
    if (kind=='unpaid_rent' and days>=0) or (kind=='deposit_collection' and days>max(cfg['days'])):continue
    balance=finance.charge_balance(db,charge.id,today)
    if balance.outstanding_amount<=0:continue
    priority=elapsed_priority(-days,cfg['days']) if kind=='unpaid_rent' else upcoming_priority(days,cfg['days'])
    add(kind,charge.id,b,charge.due_date,'Vencimiento registrado',priority,f'{balance.outstanding_amount:.2f} {charge.currency} pendientes · cargo #{charge.id}',f'/bookings/{b.id}/finance')
   cfg=settings['deposit_return']
   if cfg['enabled'] and any(c.type=='security_deposit' and c.lifecycle=='posted' for c in b.charges):
    try:
     state=economy.deposits(db,b.id);summary=state['summary']
     amount=summary['pending_return'] if departure<=today else summary['authorized']
     if amount>0:
      authorizations=[o.effective_date for o in state['history'] if o.kind=='authorize_refund']
      when=departure if departure<=today else min(authorizations,default=None)
      priority=elapsed_priority(max(0,(today-when).days),cfg['days']) if when else 2
      currency=next(c.currency for c in b.charges if c.type=='security_deposit' and c.lifecycle=='posted')
      add('deposit_return',b.id,b,when,'Referencia, no vencimiento legal',priority,f'{amount:.2f} {currency} '+('de saldo registrado no retenido; revisar devolución' if departure<=today else 'de devolución autorizada pendiente'),f'/bookings/{b.id}/finance')
    except ValueError:
     warnings.append(f'Fianza de reserva #{b.id}: saldo incoherente; no se ha calculado el aviso.')
   cfg=settings['rent_review']
   if cfg['enabled'] and arrival<=today<departure:
    terms=[t for t in b.financial_terms if t.status=='confirmed' and t.effective_from<=today and (t.effective_until is None or t.effective_until>today)]
    if len(terms)==1:
     t=terms[0];year=t.effective_from.year+1;when=date(year,t.effective_from.month,min(t.effective_from.day,calendar.monthrange(year,t.effective_from.month)[1]))
     if when<departure and (when-today).days<=max(cfg['days']):
      add('rent_review',b.id,b,when,'Aniversario orientativo',upcoming_priority((when-today).days,cfg['days']),f'Condiciones #{t.id} desde {t.effective_from:%d/%m/%Y}. Revisar si procede; sin índice, importe ni obligación inferidos.',f'/bookings/{b.id}/finance')
  if settings['documentation']['enabled']:
   _documents(db,by_id,today,settings['documentation'],add)
  if settings['maintenance']['enabled']:
   from backend.models.maintenance import MaintenanceIssue
   for issue in db.scalars(select(MaintenanceIssue).where(MaintenanceIssue.state.in_(['pending','in_progress'])).options(selectinload(MaintenanceIssue.property))):
    priority=min({'urgent':0,'high':0,'normal':1,'low':2}[issue.priority],elapsed_priority(max(0,(today-issue.reported_on).days),settings['maintenance']['days']))
    alerts.append(Alert(f'maintenance:{issue.id}','maintenance',TYPES['maintenance'][0],issue.reported_on,'Fecha de comunicación',priority,('Pendiente' if issue.state=='pending' else 'En curso')+' · '+issue.title,issue.property_id,issue.property.name,None,issue.tenant_id,f'Incidencia #{issue.id}',f'/maintenance/issues/{issue.id}'))
  if settings['system']['enabled']:
   from backend.services.system_status import alerts as system_alerts
   for item in system_alerts(db):
    alerts.append(Alert('system:'+item['code'],'system',item['title'],None,'Problema actual',item['priority'],item['detail'],None,'Sistema',None,None,'Estado operativo','/system-status'))
 return alerts,warnings


def _documents(db,bookings,today,cfg,add):
 records=list(db.scalars(select(DocumentRecord)));files=list(db.scalars(select(DocumentAttachment)))
 snapshots={r.id:json.loads(r.snapshot) for r in records};record_map={r.id:r for r in records};file_map={f.id:f for f in files}
 def root(identifier,mapping,parent):
  seen=set()
  while identifier in mapping and identifier not in seen:
   seen.add(identifier);previous=parent(mapping[identifier])
   if not previous or previous not in mapping:return identifier
   identifier=previous
  return identifier
 def record_root(id):return root(id,record_map,lambda r:snapshots[r.id].get('parent_record_id'))
 signed_records={record_root(f.record_id) for f in files if f.state=='signed' and f.record_id}
 signed_files={root(f.id,file_map,lambda x:x.parent_id) for f in files if f.state=='signed'}
 pending={}
 def put(booking_id,tenant_id,identity):
  b=bookings.get(booking_id)
  if booking_id and not b:return
  if b and (is_external_manual_block(b) or (b.effective_arrival_date-today).days>max(cfg['days'])):return
  if not b and not tenant_id:return
  key=('b',booking_id) if b else ('t',tenant_id)
  pending.setdefault(key,set()).add(identity)
 for r in records:
  snap=snapshots[r.id];rid=record_root(r.id)
  # Structure-only D6 documents explicitly forbid signing; do not imply otherwise.
  if snap.get('structure_only') or (snap.get('synthetic') and not snap.get('d3_draft') and not snap.get('d4_draft')):continue
  if rid not in signed_records:put(r.booking_id,snap.get('context',{}).get('tenant_id'),'record:'+rid)
 for f in files:
  if f.record_id or json.loads(f.details).get('conversion'):continue
  fid=root(f.id,file_map,lambda x:x.parent_id)
  if f.state=='draft' and fid not in signed_files:put(f.booking_id,f.tenant_id,'file:'+fid)
 for (scope,id),items in pending.items():
  b=bookings.get(id) if scope=='b' else None;when=b.effective_arrival_date if b else None
  priority=upcoming_priority((when-today).days,cfg['days']) if when else 2
  add('documentation',f'{scope}:{id}',b,when,'Entrada de referencia; sin plazo documental',priority,f"{len(items)} {'documento iniciado' if len(items)==1 else 'documentos iniciados'} sin firmado vinculado. Revisión pendiente; no firmar borradores.",f'/document-archive?'+('booking_id=' if b else 'tenant_id=')+str(id),None if b else id)


def ordered(alerts,sort='priority'):
 key=lambda a:(a.priority,a.date or date.max,a.id) if sort=='priority' else (a.date or date.max,a.priority,a.id)
 return sorted(alerts,key=key)
