"""Prepare private per-recipient messages; all financial access is SELECT-only."""
import json,re,hashlib
from datetime import datetime,timezone
from decimal import Decimal
from uuid import uuid4
from urllib.parse import quote
from sqlalchemy import select,func
from backend.core.business_time import business_today
from backend.core.external_booking_policy import is_external_manual_block
from backend.models import Person,Booking,BookingParty,Property
from backend.models.maintenance import MaintenanceIssue
from backend.models.communication import CommunicationTemplate as Template,PreparedCommunication as Message
from backend.services.document_rules import TOKEN,INVALID_XML,canonical,key,require
from backend.services import document_service
from backend.services.maintenance_service import identifier
from backend.services.communication_catalog import CATEGORIES

VARIABLES={'tenant.name':'Nombre del destinatario','tenant.email':'Correo del destinatario','tenant.phone':'Teléfono del destinatario','property.name':'Inmueble','property.address':'Dirección','room.code':'Habitación','booking.start':'Inicio de reserva','booking.end':'Fin de reserva','booking.arrival':'Llegada prevista','booking.departure':'Salida prevista','financial.rent_due':'Saldo vencido consultado (cargo de alerta o mensualidades)','financial.currency':'Moneda registrada','financial.deposit_return':'Saldo de fianza pendiente de revisión','issue.title':'Título de incidencia','message.details':'Información revisada para este mensaje','message.instructions':'Instrucciones revisadas','today':'Fecha de consulta'}
SCOPE_KEYS=('tenant_id','booking_id','property_id','issue_id','alert_id')
ALERT_TEMPLATES={'arrival':'arrival','departure':'departure','unpaid_rent':'payment','deposit_collection':'payment','deposit_return':'deposit','maintenance':'maintenance'}

def clean(value,limit,required=False,single=False):
 value=str(value or '').strip();require(len(value)<=limit and not INVALID_XML.search(value),'Texto inválido o demasiado largo.')
 require(not single or '\n' not in value and '\r' not in value,'El asunto debe ocupar una sola línea.')
 require(not required or value,'Complete el texto requerido.');return value

def template_text(value,limit,single=False):
 value=clean(value,limit,True,single);names=TOKEN.findall(value)
 require(set(names)<=set(VARIABLES),'La plantilla contiene variables desconocidas.')
 rest=TOKEN.sub('',value);require('{{' not in rest and '}}' not in rest,'Sintaxis de variables no válida.')
 return value

def latest_templates(db):
 latest={}
 for row in db.scalars(select(Template).order_by(Template.version.desc(),Template.id.desc())):latest.setdefault((row.key,row.language),row)
 return sorted(latest.values(),key=lambda x:(x.title,x.language))

def save_template(db,values,template_id=None):
 old=db.get(Template,template_id) if template_id else None;require(not template_id or old,'Plantilla inexistente.')
 if old:
  require(str(old.id)==str(values.get('expected_id')),'Versión no válida.')
  current=next(t for t in latest_templates(db) if (t.key,t.language)==(old.key,old.language));require(current.id==old.id,'La plantilla ha cambiado; recargue antes de guardar.')
 name=old.key if old else key(values.get('key'));language=old.language if old else values.get('language');require(language in ('es','en'),'Idioma no válido.')
 category=values.get('category');require(category in CATEGORIES,'Categoría no válida.')
 if not old:require(not db.scalar(select(Template.id).where(Template.key==name,Template.language==language)),'Ya existe esta plantilla e idioma; edite su versión actual.')
 row=Template(key=name,language=language,version=(old.version+1 if old else 1),title=clean(values.get('title'),180,True,True),category=category,subject=template_text(values.get('subject'),180,True),body=template_text(values.get('body'),6000),enabled=values.get('enabled') in (True,'on','true'))
 db.add(row);db.flush();return row

def scope(db,values):
 result={k:identifier(values.get(k)) for k in SCOPE_KEYS if k!='alert_id'};result['alert_id']=clean(values.get('alert_id'),100);result['template_key']='general'
 if result['alert_id']:
  from backend.services import alert_service,alert_settings
  a=next((a for a in alert_service.calculate(db,alert_settings.load(db))[0] if a.id==result['alert_id']),None);require(a,'La alerta ya no está activa; vuelva a consultar su origen.')
  inferred={'booking_id':a.booking_id,'property_id':a.property_id,'tenant_id':a.tenant_id,'issue_id':int(a.id.split(':')[1]) if a.type=='maintenance' else None}
  for k,v in inferred.items():require(not result[k] or result[k]==v,'Contexto de alerta incompatible.');result[k]=v
  result['template_key']=ALERT_TEMPLATES.get(a.type,'general')
  if a.type in ('unpaid_rent','deposit_collection'):result['charge_id']=int(a.id.split(':')[1])
 if result['issue_id']:
  issue=db.get(MaintenanceIssue,result['issue_id']);require(issue,'Incidencia inexistente.')
  require(not result['property_id'] or result['property_id']==issue.property_id,'Incidencia de otro inmueble.')
  result['property_id']=issue.property_id;result['template_key']='maintenance'
  if issue.tenant_id:
   require(not result['tenant_id'] or result['tenant_id']==issue.tenant_id,'Destinatario incompatible con incidencia.');result['tenant_id']=issue.tenant_id
 if result['booking_id']:
  b=db.get(Booking,result['booking_id']);require(b and not is_external_manual_block(b),'Reserva no disponible para comunicaciones.')
  require(not result['property_id'] or result['property_id']==b.room.property_id,'Reserva de otro inmueble.');result['property_id']=b.room.property_id
 if result['property_id']:require(db.get(Property,result['property_id']),'Inmueble inexistente.')
 if result['tenant_id']:require(db.get(Person,result['tenant_id']),'Inquilino inexistente.')
 return result

def recipients(db,sc):
 query=select(BookingParty).join(Booking,Booking.id==BookingParty.booking_id).where(BookingParty.role.in_(['tenant','occupant']))
 if sc['tenant_id']:query=query.where(BookingParty.person_id==sc['tenant_id'])
 if sc['booking_id']:query=query.where(BookingParty.booking_id==sc['booking_id'])
 issue=db.get(MaintenanceIssue,sc['issue_id']) if sc['issue_id'] else None
 result={};seen=set()
 for party in db.scalars(query):
  b=party.booking;p=db.get(Person,party.person_id)
  if is_external_manual_block(b):continue
  if sc['property_id'] and b.room.property_id!=sc['property_id']:continue
  if issue and issue.room_id and b.room_id!=issue.room_id:continue
  if not sc['tenant_id'] and not sc['booking_id'] and b.effective_departure_date<business_today():continue
  token=f'{p.id}:{b.id}';result[token]={'token':token,'person':p,'booking':b,'label':f'{p.full_name} · {b.room.property.name} / {b.room.code} · {b.effective_arrival_date} – {b.effective_departure_date}'};seen.add(p.id)
 if not sc['property_id'] and not sc['booking_id'] and not sc['issue_id']:
  people=[db.get(Person,sc['tenant_id'])] if sc['tenant_id'] else list(db.scalars(select(Person).where(Person.active==True)))
  for p in people:
   if p.id not in seen:result[f'{p.id}:0']={'token':f'{p.id}:0','person':p,'booking':None,'label':p.full_name+' · Sin reserva seleccionada'}
 return sorted(result.values(),key=lambda r:r['label'])

def context(db,person,b,sc,manual):
 today=business_today();values={'tenant.name':person.full_name,'tenant.email':person.email,'tenant.phone':person.phone,'today':today.isoformat()};sources={k:f'Inquilino #{person.id}' for k in values if k!='today'};sources['today']='Fecha de consulta del sistema'
 if b:
  base,_=document_service.source_values(db,b.id)
  values.update({k:v for k,v in base.items() if k in VARIABLES});sources.update({k:f'Reserva #{b.id}, datos documentales existentes' for k in base if k in VARIABLES})
  values.update({'property.name':b.room.property.name,'booking.arrival':b.effective_arrival_date.isoformat(),'booking.departure':b.effective_departure_date.isoformat()});sources.update({k:f'Reserva #{b.id} / inmueble #{b.room.property_id}' for k in ('property.name','booking.arrival','booking.departure')})
  from backend.models.booking_charge import BookingCharge
  from backend.services.financial_service import FinancialService
  from backend.services.booking_economic_service import BookingEconomicService
  charges=list(db.scalars(select(BookingCharge).where(BookingCharge.booking_id==b.id,BookingCharge.lifecycle=='posted',BookingCharge.direction=='debit')))
  rent=[c for c in charges if c.id==sc.get('charge_id')] if sc.get('charge_id') else [c for c in charges if c.type=='rent' and c.due_date<today]
  currencies={c.currency for c in rent}
  if rent and len(currencies)==1:
   values['financial.rent_due']=format(sum((FinancialService().charge_balance(db,c.id,today).outstanding_amount for c in rent),Decimal('0')),'.2f');values['financial.currency']=next(iter(currencies));sources['financial.rent_due']='FinancialService.charge_balance · cargos '+','.join(str(c.id) for c in rent)+' · '+today.isoformat();sources['financial.currency']='Moneda de los cargos consultados'
  deposits=[c for c in charges if c.type=='security_deposit'];currencies={c.currency for c in deposits}
  if deposits and len(currencies)==1:
   currency=next(iter(currencies))
   if not values.get('financial.currency') or values['financial.currency']==currency:
    values['financial.deposit_return']=format(BookingEconomicService().deposits(db,b.id)['summary']['pending_return'],'.2f');values['financial.currency']=currency;sources['financial.deposit_return']=f'BookingEconomicService.deposits · reserva #{b.id} · {today} · saldo registrado, sin plazo ni autorización de devolución inferidos';sources.setdefault('financial.currency','Moneda de fianzas registradas')
 if sc['issue_id']:
  issue=db.get(MaintenanceIssue,sc['issue_id']);values['issue.title']=issue.title;sources['issue.title']=f'Incidencia #{issue.id}'
 for name in ('message.details','message.instructions'):
  values[name]=clean(manual.get(name),3000);sources[name]='Texto introducido para esta preparación'
 return {k:v for k,v in values.items() if v is not None and v!=''},sources

def render(template,values):
 return TOKEN.sub(lambda m:str(values.get(m[1],f'[[FALTA: {m[1]}]]')),template)

def missing(subject,body):return '[[' in subject+body or '{{' in subject+body or '}}' in subject+body

def digest(row):return hashlib.sha256(canonical({'subject':row.subject,'body':row.body,'snapshot':json.loads(row.snapshot)}).encode()).hexdigest()

def prepare(db,sc,selected,template_id,manual):
 require(1<=len(selected)<=50 and len(selected)==len(set(selected)),'Seleccione entre 1 y 50 destinatarios distintos.')
 template=db.get(Template,identifier(template_id));require(template and template.enabled and template.id in [t.id for t in latest_templates(db)],'Plantilla no disponible; recargue la selección.')
 options={r['token']:r for r in recipients(db,sc)};require(all(token in options for token in selected),'Destinatario ajeno al contexto.');require(len({options[t]['person'].id for t in selected})==len(selected),'Seleccione una sola reserva por destinatario para evitar duplicados.')
 batch=str(uuid4());rows=[]
 for token in selected:
  person=options[token]['person'];b=options[token]['booking'];values,sources=context(db,person,b,sc,manual)
  snap={'recipient':{'id':person.id,'name':person.full_name,'email':person.email,'phone':person.phone},'values':values,'sources':sources,'scope':sc,'template':{'key':template.key,'language':template.language,'version':template.version},'prepared_on':datetime.now(timezone.utc).isoformat(),'edited':False,'delivery':'unconfirmed'}
  row=Message(id=str(uuid4()),batch_id=batch,template_id=template.id,tenant_id=person.id,booking_id=b.id if b else None,property_id=b.room.property_id if b else sc['property_id'],issue_id=sc['issue_id'],subject=render(template.subject,values),body=render(template.body,values),snapshot=canonical(snap));row.subject=clean(row.subject,180,True,True);row.body=clean(row.body,12000,True);row.sha256=digest(row);db.add(row);rows.append(row)
 db.flush();return rows

def revise(db,original,subject,body):
 require(original and digest(original)==original.sha256,'Integridad del mensaje incorrecta.')
 require(not db.scalar(select(Message.id).where(Message.parent_id==original.id)),'Ya hay una versión posterior; ábrala antes de editar.')
 snap=json.loads(original.snapshot);snap['edited']=True;snap['edited_on']=datetime.now(timezone.utc).isoformat()
 row=Message(id=str(uuid4()),batch_id=original.batch_id,parent_id=original.id,template_id=original.template_id,tenant_id=original.tenant_id,booking_id=original.booking_id,property_id=original.property_id,issue_id=original.issue_id,subject=clean(subject,180,True,True),body=clean(body,12000,True),snapshot=canonical(snap));row.sha256=digest(row);db.add(row);db.flush();return row

def channel_links(row):
 require(digest(row)==row.sha256,'Integridad del mensaje incorrecta.')
 if missing(row.subject,row.body):return {}
 recipient=json.loads(row.snapshot)['recipient'];links={};email=recipient.get('email') or '';phone=recipient.get('phone') or ''
 if re.fullmatch(r'[A-Za-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}',email):
  url='mailto:'+quote(email,safe='@')+'?subject='+quote(row.subject,safe='')+'&body='+quote(row.body,safe='')
  if len(url)<=7000:links['email']=url
 phone=re.sub(r'[\s().-]','',phone)
 if re.fullmatch(r'\+[1-9][0-9]{7,14}',phone):
  url='https://wa.me/'+phone[1:]+'?text='+quote(row.body,safe='')
  if len(url)<=7000:links['whatsapp']=url
 return links
