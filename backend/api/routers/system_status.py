"""Local manual backup/verification; no restore or scheduling activation endpoint."""
from pathlib import Path
from fastapi import APIRouter,Depends,Request,HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from backend.database.session import get_db
from backend.api.routers.maintenance import authenticated,local
from backend.services import integral_backup as backup,system_status as status

router=APIRouter(prefix='/system-status',dependencies=[Depends(authenticated)])
templates=Jinja2Templates(directory='backend/templates')
HEADERS={'Cache-Control':'private, no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff'}

@router.get('')
def overview(request:Request,db=Depends(get_db)):
 view=status.snapshot(db,allow_probe=not request.state.admin_remote,probe=getattr(request.app.state,'system_probe',None))
 return templates.TemplateResponse(request=request,name='pages/system_status.html',context={'view':view,'message':request.query_params.get('result','')},headers=HEADERS)

def configured(db):
 try:return backup.load(status.config_path(db))
 except (OSError,ValueError,KeyError):raise HTTPException(400,'Configurar el perfil y la clave mediante la herramienta local antes de crear copias.')

@router.post('/backup')
def manual(request:Request,db=Depends(get_db)):
 local(request);profile=configured(db)
 try:backup.run(profile,manual=True)
 except Exception:raise HTTPException(409,'No se completó la copia. Consulte el estado; no se han eliminado copias anteriores sin verificar una nueva.') from None
 return RedirectResponse('/system-status?result=backup_ok',303)

@router.post('/verify/{id}')
def verify(request:Request,id:str,db=Depends(get_db)):
 local(request)
 try:backup.verify(configured(db),id)
 except Exception:raise HTTPException(409,'No se pudo verificar la copia; no se ha restaurado contenido.') from None
 return RedirectResponse('/system-status?result=verify_ok',303)

@router.post('/probe')
def probe(request:Request,db=Depends(get_db)):
 local(request);status.snapshot(db,allow_probe=True,probe=getattr(request.app.state,'system_probe',None),force=True)
 return RedirectResponse('/system-status',303)

@router.post('/settings')
async def settings(request:Request,db=Depends(get_db)):
 local(request);profile=configured(db);form=await request.form()
 try:
  with backup.lock(Path(profile['state_dir'])/'operation.lock'):
   candidate={**profile,'secondary_destination':str(form.get('secondary_destination','')).strip(),'secondary_enabled':form.get('secondary_enabled')=='on','daily_time':str(form.get('daily_time','')),'destination':str(form.get('destination','')),'retention':{k:int(str(form.get(k,''))) for k in ('daily','weekly','monthly')}};backup.validate(candidate)
   dest=Path(candidate['destination'])
   if dest!=Path(profile['destination']):
    if dest.exists() and any(dest.iterdir()):raise ValueError('destination_not_empty')
    dest.mkdir(parents=True,exist_ok=True);backup.atomic(dest/'.rentalmanager-backups',{'manager_id':candidate['manager_id']})
   from backend.services.backup_destinations import check
   check(candidate['destination'],candidate.get('low_space_bytes',0))
   if candidate['secondary_enabled']:check(candidate['secondary_destination'],candidate.get('low_space_bytes',0))
   backup.atomic(status.config_path(db),candidate)
 except (ValueError,OSError):raise HTTPException(400,'Revise destino privado, horario y retención. Use un destino nuevo vacío; las copias anteriores no se trasladan ni eliminan.') from None
 return RedirectResponse('/system-status?result=settings_ok',303)


@router.get('/folders')
def folders(request:Request,path:str='',field:str='destination'):
 local(request)
 from backend.services.backup_destinations import directory
 if field not in ('destination','secondary_destination'):raise HTTPException(400,'Destino no válido')
 try:
  if path:
   folder=directory(path)
   items=sorted((p for p in folder.iterdir() if p.is_dir() and not p.is_symlink() and not p.is_junction()),key=lambda p:p.name.lower())[:250]
  else:
   folder=None;items=[Path(chr(i)+':/') for i in range(65,91) if Path(chr(i)+':/').is_dir()]
 except (ValueError,OSError):raise HTTPException(400,'Carpeta no accesible') from None
 return templates.TemplateResponse(request=request,name='pages/backup_folders.html',context={'folder':folder,'items':items,'field':field},headers=HEADERS)
