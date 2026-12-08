"""Private maintenance UI; only explicit read routes are available remotely."""
import json
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import RedirectResponse,Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select,text,func
from sqlalchemy.exc import IntegrityError
from backend.database.session import get_db
from backend.models.maintenance import MaintenanceIssue as Issue,MaintenanceEvent as Event,MaintenanceAttachment as Attachment,MaintenanceProviderProfile as Profile
from backend.models import Property,Room,Person,Booking,BookingParty
from backend.models.owner_settlement import Expense
from backend.services import maintenance_service as s,maintenance_files as files
from backend.services.document_rules import require

HEADERS={'Cache-Control':'private, no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff'}

def authenticated(request:Request):
 if getattr(request.state,'admin_remote',None) not in (True,False) or not getattr(request.state,'admin_csrf',None):raise HTTPException(403,'Administración autenticada requerida.')

def local(request):
 if request.state.admin_remote:raise HTTPException(403,'Acceso remoto de solo lectura.')

router=APIRouter(prefix='/maintenance',dependencies=[Depends(authenticated)])
templates=Jinja2Templates(directory='backend/templates');templates.env.filters['maintenance_json']=json.loads


def get(db,id):
 item=db.get(Issue,id)
 if item is None:raise HTTPException(404,'Incidencia inexistente.')
 return item


def page(request,db,mode,**context):
 return templates.TemplateResponse(request=request,name='pages/maintenance.html',context={'field_labels':{'title':'Título','description':'Descripción','property_id':'Inmueble','room_id':'Habitación','area':'Zona','tenant_id':'Inquilino','reported_on':'Comunicación','category':'Categoría','priority':'Prioridad','state':'Estado','provider_id':'Profesional','estimated_cost':'Coste estimado','final_cost':'Coste definitivo','expense_id':'Gasto vinculado','resolved_on':'Resolución','observations':'Observaciones'},'mode':mode,'states':s.STATES,'priorities':s.PRIORITIES,'categories':s.CATEGORIES,'error':None,**context},headers=HEADERS)


def form_page(request,db,item=None,values=None,error=None):
 values=values if values is not None else (s.snapshot(item) if item else {})
 from backend.core.business_time import business_today
 values={**{'reported_on':business_today().isoformat(),'category':'general','state':'pending','priority':'normal'},**values}
 people=[]
 for person in db.scalars(select(Person).order_by(Person.full_name)):
  links=db.execute(select(Room.property_id,Room.id).join(Booking,Booking.room_id==Room.id).join(BookingParty,BookingParty.booking_id==Booking.id).where(BookingParty.person_id==person.id,BookingParty.role.in_(['tenant','occupant']))).all()
  if links:people.append({'id':person.id,'name':person.full_name,'properties':','.join(str(p) for p,r in links),'rooms':','.join(str(r) for p,r in links)})
 return page(request,db,'form',item=item,values=values,error=error,properties=list(db.scalars(select(Property).order_by(Property.name))),rooms=list(db.scalars(select(Room).order_by(Room.code))),people=people,providers=s.providers(db),expenses=list(db.scalars(select(Expense).order_by(Expense.expense_date.desc()))))

@router.get('')
def listing(request:Request,property_id:str='',room_id:str='',state:str='',priority:str='',category:str='',provider_id:str='',db=Depends(get_db)):
 try:
  property_id=s.identifier(property_id);room_id=s.identifier(room_id);provider_id=s.identifier(provider_id)
  require(not state or state in s.STATES,'Estado no válido.');require(not priority or priority in s.PRIORITIES,'Prioridad no válida.');require(not category or category in s.CATEGORIES,'Categoría no válida.')
 except ValueError as exc:raise HTTPException(400,str(exc))
 query=select(Issue)
 for name,value in [('property_id',property_id),('room_id',room_id),('state',state),('priority',priority),('category',category),('provider_id',provider_id)]:
  if value:query=query.where(getattr(Issue,name)==value)
 items=list(db.scalars(query.order_by(Issue.reported_on.desc(),Issue.id.desc())))
 summary=dict(db.execute(select(Issue.state,func.count()).group_by(Issue.state)).all())
 return page(request,db,'list',items=items,summary=summary,properties=list(db.scalars(select(Property).order_by(Property.name))),filters={'property_id':property_id,'room_id':room_id,'state':state,'priority':priority,'category':category,'provider_id':provider_id})

@router.get('/new')
def new(request:Request,property_id:str='',room_id:str='',db=Depends(get_db)):
 local(request)
 try:return form_page(request,db,values={'property_id':s.identifier(property_id),'room_id':s.identifier(room_id)})
 except ValueError as exc:raise HTTPException(400,str(exc))

@router.post('/new')
async def create(request:Request,db=Depends(get_db)):
 local(request);values=dict(await request.form())
 try:
  db.execute(text('BEGIN IMMEDIATE'));item=s.save(db,values);db.commit();return RedirectResponse(f'/maintenance/issues/{item.id}',303)
 except (ValueError,IntegrityError) as exc:
  db.rollback();return form_page(request,db,values=values,error=str(exc) if isinstance(exc,ValueError) else 'No se pudo guardar la incidencia.')

@router.get('/issues/{id}')
def detail(request:Request,id:int,db=Depends(get_db)):
 item=get(db,id)
 return page(request,db,'detail',item=item,events=list(db.scalars(select(Event).where(Event.issue_id==id).order_by(Event.id.desc()))),attachments=list(db.scalars(select(Attachment).where(Attachment.issue_id==id).order_by(Attachment.created_at.desc()))))

@router.get('/issues/{id}/edit')
def edit(request:Request,id:int,db=Depends(get_db)):
 local(request);return form_page(request,db,get(db,id))

@router.post('/issues/{id}/edit')
async def update(request:Request,id:int,db=Depends(get_db)):
 local(request);values=dict(await request.form())
 try:
  db.execute(text('BEGIN IMMEDIATE'));item=s.save(db,values,id,values.get('version'));db.commit();return RedirectResponse(f'/maintenance/issues/{id}',303)
 except (ValueError,IntegrityError) as exc:
  db.rollback();return form_page(request,db,get(db,id),values,error=str(exc) if isinstance(exc,ValueError) else 'No se pudo guardar el cambio.')

@router.post('/issues/{id}/state')
async def state(request:Request,id:int,db=Depends(get_db)):
 local(request);form=await request.form()
 try:
  db.execute(text('BEGIN IMMEDIATE'));s.set_state(db,id,str(form.get('state')),form.get('version'),form.get('resolved_on'));db.commit()
 except (ValueError,IntegrityError) as exc:db.rollback();raise HTTPException(409,str(exc) if isinstance(exc,ValueError) else 'Cambio no permitido.')
 return RedirectResponse(f'/maintenance/issues/{id}',303)

@router.post('/issues/{id}/notes')
async def note(request:Request,id:int,db=Depends(get_db)):
 local(request);form=await request.form()
 try:db.execute(text('BEGIN IMMEDIATE'));s.add_note(db,id,form.get('content'));db.commit()
 except (ValueError,IntegrityError) as exc:db.rollback();raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else 'No se guardó la actuación.')
 return RedirectResponse(f'/maintenance/issues/{id}',303)

@router.post('/issues/{id}/attachments')
async def attachment(request:Request,id:int,db=Depends(get_db)):
 local(request)
 try:
  async with request.form(max_files=1,max_fields=4,max_part_size=10000) as form:
   file=form.get('file');require(file and getattr(file,'filename',None),'Seleccione un archivo.');raw=await file.read(files.LIMIT+1)
   db.execute(text('BEGIN IMMEDIATE'));files.upload(db,id,raw,file.filename);db.commit()
 except (ValueError,OSError,IntegrityError) as exc:db.rollback();raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else 'No se conservó el adjunto.')
 return RedirectResponse(f'/maintenance/issues/{id}',303)

@router.get('/files/{id}')
def download(id:str,inline:bool=False,db=Depends(get_db)):
 row=db.get(Attachment,id)
 try:raw=files.download(db,row)
 except (ValueError,OSError):raise HTTPException(404,'Adjunto no disponible.')
 disposition='inline' if inline and row.format in ('jpg','png') else 'attachment'
 return Response(raw,media_type=files.MIMES[row.format],headers={**HEADERS,'Content-Disposition':f'{disposition}; filename="mantenimiento-{row.id}.{row.format}"'})

@router.get('/providers')
def providers(request:Request,db=Depends(get_db)):
 counts=dict(db.execute(select(Issue.provider_id,func.count()).group_by(Issue.provider_id)).all())
 return page(request,db,'providers',providers=s.providers(db),profiles={r.provider_id:r for r in db.scalars(select(Profile))},counts=counts)

@router.get('/providers/new')
def new_provider(request:Request,db=Depends(get_db)):
 local(request);return page(request,db,'provider_form',item=None,values={})

@router.get('/providers/{id}')
def provider_detail(request:Request,id:int,db=Depends(get_db)):
 from backend.models.provider import Provider
 item=db.get(Provider,id)
 if not item:raise HTTPException(404)
 return page(request,db,'provider_detail',item=item,profile=db.get(Profile,id),issues=list(db.scalars(select(Issue).where(Issue.provider_id==id).order_by(Issue.reported_on.desc()))))

@router.get('/providers/{id}/edit')
def provider_edit(request:Request,id:int,db=Depends(get_db)):
 local(request)
 from backend.models.provider import Provider
 item=db.get(Provider,id)
 if not item:raise HTTPException(404)
 profile=db.get(Profile,id);return page(request,db,'provider_form',item=item,values={**{k:getattr(item,k) for k in ('legal_name','phone','email','notes')},'specialty':profile.specialty if profile else ''})

async def provider_save(request,db,id=None):
 local(request);values=dict(await request.form())
 try:
  db.execute(text('BEGIN IMMEDIATE'));item=s.save_provider(db,values,id);db.commit();return RedirectResponse(f'/maintenance/providers/{item.id}',303)
 except (ValueError,IntegrityError) as exc:
  db.rollback()
  from backend.models.provider import Provider
  return page(request,db,'provider_form',item=db.get(Provider,id) if id else None,values=values,error=str(exc) if isinstance(exc,ValueError) else 'No se pudo guardar el proveedor.')

@router.post('/providers/new')
async def provider_create(request:Request,db=Depends(get_db)):return await provider_save(request,db)
@router.post('/providers/{id}/edit')
async def provider_update(request:Request,id:int,db=Depends(get_db)):return await provider_save(request,db,id)
