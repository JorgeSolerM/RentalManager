"""Read-only alerts; preference writes remain local and CSRF protected."""
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import JSONResponse,RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from backend.database.session import get_db
from backend.models.property import Property
from backend.services import alert_service as service,alert_settings


def access(request:Request):
 if getattr(request.state,'admin_remote',None) not in (True,False) or not getattr(request.state,'admin_csrf',None):raise HTTPException(403,'Administración autenticada requerida.')

router=APIRouter(prefix='/alerts',dependencies=[Depends(access)])
templates=Jinja2Templates(directory='backend/templates')
HEADERS={'Cache-Control':'private, no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff'}


def snapshot(db):
 try:
  config=alert_settings.load(db);items,warnings=service.calculate(db,config)
  return config,items,warnings
 except (ValueError,OSError) as exc:raise HTTPException(503,'No se han podido calcular las alertas. Revise la configuración y los datos.') from exc

@router.get('')
def listing(request:Request,property_id:str|None=None,kind:str='',sort:str='priority',view:str='',db=Depends(get_db)):
 try:property_id=int(property_id) if property_id else None
 except ValueError:raise HTTPException(400,'Inmueble no válido.')
 if (kind and kind not in service.TYPES) or sort not in ('priority','date') or view not in ('','rows') or (property_id is not None and property_id<=0):raise HTTPException(400,'Filtro no válido.')
 config,items,warnings=snapshot(db);total=len(items)
 filtered=[a for a in items if (not kind or a.type==kind) and (property_id is None or a.property_id==property_id)]
 return templates.TemplateResponse(request=request,name='pages/alerts.html' if not view else 'components/alert_rows.html',context={'alerts':service.ordered(filtered,sort),'total':total,'warnings':warnings,'types':service.TYPES,'priorities':service.PRIORITIES,'properties':list(db.scalars(select(Property).order_by(Property.name))),'property_id':property_id,'kind':kind,'sort':sort},headers=HEADERS)

@router.get('/count')
def count(db=Depends(get_db)):
 _,items,warnings=snapshot(db)
 return JSONResponse({'count':len(items),'incomplete':bool(warnings)},headers=HEADERS)

@router.get('/settings')
def settings(request:Request,db=Depends(get_db)):
 if request.state.admin_remote:raise HTTPException(403,'Configuración disponible en administración local.')
 try:config=alert_settings.load(db)
 except (ValueError,OSError):raise HTTPException(503,'Configuración dañada; requiere revisión local.')
 return templates.TemplateResponse(request=request,name='pages/alert_settings.html',context={'config':config,'types':service.TYPES,'error':None},headers=HEADERS)

@router.post('/settings')
async def save_settings(request:Request,db=Depends(get_db)):
 if request.state.admin_remote:raise HTTPException(403,'Acceso remoto de solo lectura.')
 form=await request.form();config={}
 try:
  for key in service.TYPES:
   raw=str(form.get(key+'.days',''))
   if len(raw)>100:raise ValueError('Demasiados valores.')
   config[key]={'enabled':form.get(key+'.enabled')=='on','days':[int(n.strip()) for n in raw.split(',')]}
  alert_settings.save(db,config)
 except (ValueError,OSError) as exc:
  raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else 'No se pudo guardar la configuración.')
 return RedirectResponse('/alerts/settings?saved=1',303)
