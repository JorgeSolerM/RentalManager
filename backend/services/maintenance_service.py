"""Maintenance-only changes. Costs and expense links never post accounting entries."""
import json,re
from datetime import date
from decimal import Decimal,InvalidOperation
from sqlalchemy import select
from backend.core.business_time import business_today
from backend.models.maintenance import MaintenanceIssue as Issue,MaintenanceEvent as Event,MaintenanceProviderProfile as Profile
from backend.models import Property,Room,Person,Booking,BookingParty
from backend.models.provider import Provider
from backend.models.owner_settlement import Expense
from backend.services.document_rules import require

STATES={'pending':'Pendiente','in_progress':'En curso','resolved':'Resuelta'}
PRIORITIES={'low':'Baja','normal':'Normal','high':'Alta','urgent':'Urgente'}
CATEGORIES={'general':'General','plumbing':'Fontanería','electricity':'Electricidad','appliances':'Electrodomésticos','building':'Obra y conservación','locks':'Cerrajería','climate':'Climatización','other':'Otra'}
FIELDS=('title','description','property_id','room_id','area','tenant_id','reported_on','category','priority','state','provider_id','estimated_cost','final_cost','expense_id','resolved_on','observations')


def clean(value,limit,required=False):
 value=str(value or '').strip();require(len(value)<=limit and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]',value),'Texto no válido o demasiado largo.')
 require(not required or value,'Complete los campos obligatorios.');return value or None


def identifier(value):
 if value in ('',None):return None
 require(re.fullmatch(r'[1-9][0-9]*',str(value)),'Referencia no válida.');return int(value)


def day(value):
 if not value:return None
 parsed=date.fromisoformat(str(value));require(parsed.isoformat()==str(value),'Fecha no válida.');return parsed


def cost(value):
 if value in ('',None):return None
 try:
  number=Decimal(str(value));require(number.is_finite() and 0<=number<=Decimal('999999999.99') and number==number.quantize(Decimal('.01')),'Coste no válido.');return number
 except InvalidOperation:raise ValueError('Coste no válido.') from None


def snapshot(item):return {key:str(getattr(item,key)) if getattr(item,key) is not None else None for key in FIELDS}


def event(db,item,kind,details):
 db.add(Event(issue_id=item.id,kind=kind,details=json.dumps(details,ensure_ascii=False,sort_keys=True,default=str)));db.flush()


def save(db,values,issue_id=None,expected=None):
 item=db.get(Issue,issue_id) if issue_id else None
 require(not issue_id or item is not None,'Incidencia inexistente.')
 if item:require(str(item.version)==str(expected),'La incidencia ha cambiado; recargue antes de guardar.')
 before=snapshot(item) if item else {}
 data={**before,**values}
 title=clean(data.get('title'),180,True);prop=identifier(data.get('property_id'));require(prop and db.get(Property,prop),'Seleccione un inmueble existente.')
 room_id=identifier(data.get('room_id'));room=db.get(Room,room_id) if room_id else None
 require(not room_id or (room and room.property_id==prop),'Habitación ajena al inmueble.')
 tenant_id=identifier(data.get('tenant_id'))
 if tenant_id:
  require(db.get(Person,tenant_id),'Inquilino inexistente.')
  linked=select(BookingParty.id).join(Booking,Booking.id==BookingParty.booking_id).join(Room,Room.id==Booking.room_id).where(BookingParty.person_id==tenant_id,BookingParty.role.in_(['tenant','occupant']),Room.property_id==prop)
  if room_id:linked=linked.where(Room.id==room_id)
  require(db.scalar(linked.limit(1)),'Inquilino no vinculado a ese inmueble o habitación.')
 provider_id=identifier(data.get('provider_id'));require(not provider_id or db.get(Provider,provider_id),'Proveedor inexistente.')
 expense_id=identifier(data.get('expense_id'))
 if expense_id:
  expense=db.get(Expense,expense_id);require(expense and expense.property_id==prop and (expense.lifecycle=='posted' or (item and item.expense_id==expense_id)),'El gasto vinculado debe existir, estar vigente y pertenecer al inmueble.')
 state=data.get('state') or 'pending';priority=data.get('priority') or 'normal';category=data.get('category') or 'general'
 require(state in STATES and priority in PRIORITIES and category in CATEGORIES,'Estado, prioridad o categoría no válida.')
 reported=day(data.get('reported_on')) or business_today();require(reported<=business_today(),'La comunicación no puede ser futura.')
 resolved=day(data.get('resolved_on')) if data.get('resolved_on') else None
 if state=='resolved':
  resolved=resolved or business_today();require(reported<=resolved<=business_today(),'Revise la fecha de resolución.')
 else:resolved=None
 normalized=dict(title=title,description=clean(data.get('description'),6000),property_id=prop,room_id=room_id,area=clean(data.get('area'),160),tenant_id=tenant_id,reported_on=reported,category=category,priority=priority,state=state,provider_id=provider_id,estimated_cost=cost(data.get('estimated_cost')),final_cost=cost(data.get('final_cost')),expense_id=expense_id,resolved_on=resolved,observations=clean(data.get('observations'),6000))
 if item is None:item=Issue(version=1);db.add(item)
 for key,value in normalized.items():setattr(item,key,value)
 after=snapshot(item);changes={k:{'antes':before.get(k),'después':after[k]} for k in FIELDS if before.get(k)!=after[k]}
 if issue_id and changes:item.version+=1
 db.flush()
 if changes:event(db,item,'created' if not issue_id else 'updated',changes)
 return item


def set_state(db,issue_id,state,expected,resolved_on=None):
 require(state in STATES,'Estado no válido.')
 return save(db,{'state':state,'resolved_on':resolved_on},issue_id,expected)


def add_note(db,issue_id,content):
 item=db.get(Issue,issue_id);require(item,'Incidencia inexistente.')
 event(db,item,'note',{'observación':clean(content,6000,True)});return item


def providers(db):return list(db.scalars(select(Provider).order_by(Provider.legal_name)))


def save_provider(db,values,provider_id=None):
 item=db.get(Provider,provider_id) if provider_id else Provider(active=True)
 require(item is not None,'Proveedor inexistente.')
 for name,limit in [('legal_name',180),('phone',40),('email',254),('notes',4000)]:
  value=clean(values.get(name),limit,name=='legal_name')
  if name=='email' and value:require(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',value),'Correo no válido.')
  setattr(item,name,value)
 db.add(item);db.flush()
 profile=db.get(Profile,item.id) or Profile(provider_id=item.id)
 profile.specialty=clean(values.get('specialty'),180);db.add(profile);db.flush();return item
