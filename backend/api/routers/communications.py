"""Private communication preparation. Browser channels never imply delivery."""
import json
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select,text
from sqlalchemy.exc import IntegrityError
from backend.database.session import get_db
from backend.models import Property
from backend.models.communication import CommunicationTemplate as Template,PreparedCommunication as Message,CommunicationReceipt as Receipt
from backend.services import communication_service as s
from backend.services.communication_catalog import CATEGORIES
from backend.api.routers.maintenance import authenticated,local

router=APIRouter(prefix='/communications',dependencies=[Depends(authenticated)])
templates=Jinja2Templates(directory='backend/templates')
HEADERS={'Cache-Control':'private, no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff'}

def page(request,mode,**context):
 return templates.TemplateResponse(request=request,name='pages/communications.html',context={'mode':mode,'error':None,'categories':CATEGORIES,'variables':s.VARIABLES,**context},headers=HEADERS)

def message(db,id):
 row=db.get(Message,id)
 if not row:raise HTTPException(404,'Mensaje inexistente.')
 if s.digest(row)!=row.sha256:raise HTTPException(409,'Integridad del mensaje incorrecta.')
 return row

@router.get('')
def listing(request:Request,tenant_id:str='',booking_id:str='',property_id:str='',issue_id:str='',db=Depends(get_db)):
 try:filters={k:s.identifier(v) for k,v in dict(tenant_id=tenant_id,booking_id=booking_id,property_id=property_id,issue_id=issue_id).items()}
 except ValueError as exc:raise HTTPException(400,str(exc))
 query=select(Message).order_by(Message.created_at.desc(),Message.id.desc())
 for k,v in filters.items():
  if v:query=query.where(getattr(Message,k)==v)
 rows=list(db.scalars(query));parents=set(db.scalars(select(Message.parent_id).where(Message.parent_id.is_not(None))));rows=[r for r in rows if r.id not in parents]
 return page(request,'list',rows=rows,snapshots={r.id:json.loads(r.snapshot) for r in rows},receipts={r.message_id:r for r in db.scalars(select(Receipt))},filters=filters,properties=list(db.scalars(select(Property).order_by(Property.name))))

@router.get('/compose')
def compose(request:Request,tenant_id:str='',booking_id:str='',property_id:str='',issue_id:str='',alert_id:str='',db=Depends(get_db)):
 local(request)
 try:
  sc=s.scope(db,dict(tenant_id=tenant_id,booking_id=booking_id,property_id=property_id,issue_id=issue_id,alert_id=alert_id));options=s.recipients(db,sc)
 except ValueError as exc:raise HTTPException(400,str(exc))
 return page(request,'compose',scope=sc,recipients=options,library=[t for t in s.latest_templates(db) if t.enabled],properties=list(db.scalars(select(Property).order_by(Property.name))))

@router.post('/prepare')
async def prepare(request:Request,db=Depends(get_db)):
 local(request);form=await request.form(max_fields=100)
 try:
  db.execute(text('BEGIN IMMEDIATE'));sc=s.scope(db,form);rows=s.prepare(db,sc,form.getlist('recipient'),form.get('template_id'),form);db.commit()
 except (ValueError,IntegrityError) as exc:db.rollback();raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else 'No se guardó la preparación.')
 return RedirectResponse('/communications/batches/'+rows[0].batch_id,303)

@router.get('/batches/{id}')
def batch(request:Request,id:str,db=Depends(get_db)):
 rows=list(db.scalars(select(Message).where(Message.batch_id==id).order_by(Message.created_at,Message.id)))
 if not rows:raise HTTPException(404)
 parents={r.parent_id for r in rows};rows=[r for r in rows if r.id not in parents]
 return page(request,'batch',rows=rows,snapshots={r.id:json.loads(r.snapshot) for r in rows})

@router.get('/messages/{id}')
def detail(request:Request,id:str,db=Depends(get_db)):
 row=message(db,id);snap=json.loads(row.snapshot);links=s.channel_links(row)
 parent=db.get(Message,row.parent_id) if row.parent_id else None;child=db.scalar(select(Message).where(Message.parent_id==row.id));receipt=db.scalar(select(Receipt).where(Receipt.message_id==row.id))
 return page(request,'detail',item=row,snapshot=snap,links=links,missing=s.missing(row.subject,row.body),parent=parent,child=child,receipt=receipt)

@router.post('/messages/{id}/revise')
async def revise(request:Request,id:str,db=Depends(get_db)):
 local(request);form=await request.form()
 try:
  db.execute(text('BEGIN IMMEDIATE'));row=s.revise(db,message(db,id),form.get('subject'),form.get('body'));db.commit()
 except (ValueError,IntegrityError) as exc:db.rollback();raise HTTPException(409,str(exc) if isinstance(exc,ValueError) else 'No se guardó la versión.')
 return RedirectResponse('/communications/messages/'+row.id,303)

@router.get('/templates')
def library(request:Request,db=Depends(get_db)):return page(request,'templates',library=s.latest_templates(db))

@router.get('/templates/new')
def new_template(request:Request):
 local(request);return page(request,'template_form',item=None,values={'language':'es','category':'custom','enabled':True})

@router.post('/templates/new')
async def create_template(request:Request,db=Depends(get_db)):return await template_save(request,db)

@router.get('/templates/{id}')
def template_detail(request:Request,id:int,db=Depends(get_db)):
 row=db.get(Template,id)
 if not row:raise HTTPException(404)
 return page(request,'template_detail',item=row,versions=list(db.scalars(select(Template).where(Template.key==row.key,Template.language==row.language).order_by(Template.version.desc()))))

@router.get('/templates/{id}/edit')
def edit_template(request:Request,id:int,db=Depends(get_db)):
 local(request);row=db.get(Template,id)
 if not row:raise HTTPException(404)
 return page(request,'template_form',item=row,values={k:getattr(row,k) for k in ('key','language','title','category','subject','body','enabled')})

async def template_save(request,db,id=None):
 local(request);values=dict(await request.form())
 try:
  db.execute(text('BEGIN IMMEDIATE'));row=s.save_template(db,values,id);db.commit()
 except (ValueError,IntegrityError) as exc:
  db.rollback();return page(request,'template_form',item=db.get(Template,id) if id else None,values=values,error=str(exc) if isinstance(exc,ValueError) else 'No se pudo guardar la plantilla.')
 return RedirectResponse('/communications/templates/'+str(row.id),303)

@router.post('/templates/{id}/edit')
async def update_template(request:Request,id:int,db=Depends(get_db)):return await template_save(request,db,id)
