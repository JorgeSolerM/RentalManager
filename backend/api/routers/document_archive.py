"""Local authenticated documentary archive; remote access fails closed."""
import json
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import RedirectResponse,Response
from sqlalchemy import text
from backend.api.routers.documents import local_only,templates,integer
from backend.database.session import get_db
from backend.models.document_archive import DocumentAttachment
from backend.models.document import DocumentRecord
from backend.services import document_archive as service,complementary_documents as supplements,document_service as library,room_contract_service
from backend.services.document_rules import VARIABLES,require

router=APIRouter(prefix='/document-archive',dependencies=[Depends(local_only)])
HEADERS={'Cache-Control':'private, no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff'}

def location(booking_id,tenant_id):
    return '/document-archive?'+('booking_id='+str(booking_id) if booking_id else 'tenant_id='+str(tenant_id))

@router.get('')
def listing(request:Request,booking_id:int|None=None,tenant_id:int|None=None,db=Depends(get_db)):
    try:
        booking,person=service.context(db,booking_id,tenant_id)
        records,attachments=service.listing(db,booking_id,tenant_id)
    except ValueError as exc:raise HTTPException(404,str(exc))
    return templates.TemplateResponse(request=request,name='pages/document_archive.html',context={'booking':booking,'person':person,'booking_id':booking_id,'tenant_id':tenant_id,'records':records,'attachments':attachments,'categories':service.CATEGORIES,'states':service.STATES},headers=HEADERS)

@router.post('/upload')
async def upload(request:Request,db=Depends(get_db)):
    # Multipart parser limits counts; bounded read rejects excessive file payloads.
    try:
        async with request.form(max_files=1,max_fields=16,max_part_size=10000) as form:
            db.execute(text('BEGIN IMMEDIATE'))
            file=form.get('file');require(file and getattr(file,'filename',None),'Seleccione un archivo.')
            raw=await file.read(10_000_001)
            row=service.save(db,raw,filename=file.filename,title=str(form.get('title','')),category=str(form.get('category','')),state=str(form.get('state','draft')),booking_id=integer(form,'booking_id'),tenant_id=integer(form,'tenant_id'),record_id=form.get('record_id') or None,parent_id=form.get('parent_id') or None,signed_on=form.get('signed_on') or None,confirmed=form.get('confirmed')=='on')
            db.commit();return RedirectResponse(location(row.booking_id,row.tenant_id),303)
    except (ValueError,OSError) as exc:
        db.rollback();raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else 'No se pudo conservar el archivo.')

@router.get('/files/{identifier}')
def download(identifier:str,db=Depends(get_db)):
    row=db.get(DocumentAttachment,identifier)
    try:raw=service.download(db,row)
    except (ValueError,OSError):raise HTTPException(404,'Archivo no disponible.')
    return Response(raw,media_type='application/pdf' if row.format=='pdf' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',headers={**HEADERS,'Content-Disposition':f'attachment; filename="documento-{row.id}.{row.format}"'})

@router.post('/records/{record_id}/pdf')
def convert(record_id:str,db=Depends(get_db)):
    try:
        db.execute(text('BEGIN IMMEDIATE'));row=service.pdf(db,record_id);db.commit()
        return RedirectResponse(location(row.booking_id,row.tenant_id),303)
    except (ValueError,OSError) as exc:
        db.rollback();raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else 'No se pudo guardar el PDF.')

@router.get('/compose/{booking_id}/{category}')
def form(request:Request,booking_id:int,category:str,tenant_id:int|None=None,db=Depends(get_db)):
    try:
        family=supplements.family(db,category)
        booking,_,ctx,choices=room_contract_service.context(db,booking_id,{'tenant_id':tenant_id})
        values,_=library.source_values(db,booking_id,**{k:ctx.get(k) for k in ('tenant_id','landlord_id','terms_id')})
        # Display the same precedence used by resolve: scope, source, final.
        defaults={'values':{},'selection':{}}
        from sqlalchemy import select
        from backend.models.document import DocumentDefault
        for scope,target in [('general',0),('property',ctx['property_id']),('room',ctx['room_id'])]:
            profile=db.scalar(select(DocumentDefault).where(DocumentDefault.family==family.key,DocumentDefault.scope==scope,DocumentDefault.target==target).order_by(DocumentDefault.id.desc()))
            if profile:
                for kind,data in json.loads(profile.payload).items():defaults[kind].update(data)
        defaults['values'].update(values)
        for slot in json.loads(family.payload)['slots']:defaults['selection'].setdefault(slot['key'],slot['default'])
    except ValueError as exc:raise HTTPException(404,str(exc))
    return templates.TemplateResponse(request=request,name='pages/complementary_document.html',context={'booking':booking,'category':category,'title':service.CATEGORIES[category],'groups':supplements.groups(db,category),'defaults':defaults,'ctx':ctx,'choices':choices,'variables':VARIABLES},headers=HEADERS)

@router.post('/compose/{booking_id}/{category}')
async def generate(request:Request,booking_id:int,category:str,db=Depends(get_db)):
    form=await request.form()
    try:
        db.execute(text('BEGIN IMMEDIATE'))
        require(form.get('reviewed')=='on','Confirme la revisión del borrador.')
        final={'values':{name:form.get('value.'+name) or None for name in VARIABLES if 'value.'+name in form},'selection':{key:form.get('variant.'+key) if form.get('include.'+key)=='on' else False for key in supplements.groups(db,category)}}
        parties={k:integer(form,k) for k in ('tenant_id','landlord_id','terms_id')}
        if form.get('action')=='defaults':
            _,_,ctx,_=room_contract_service.context(db,booking_id,parties)
            scope=str(form.get('scope'));require(scope in ('general','property','room'),'Nivel no válido.')
            library.save_defaults(db,'d4_'+category,scope,{'general':0,'property':ctx['property_id'],'room':ctx['room_id']}[scope],{'selection':final['selection'],'values':{k:v for k,v in final['values'].items() if k.startswith('conditions.')}})
        else:supplements.compose(db,booking_id,category,final,parties,form.get('parent_record_id') or None)
        db.commit();return RedirectResponse(location(booking_id,None),303)
    except (ValueError,OSError) as exc:
        db.rollback();raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else 'No se pudo generar el borrador.')

@router.get('/records/{record_id}')
def preview(request:Request,record_id:str,db=Depends(get_db)):
    row=db.get(DocumentRecord,record_id)
    if not row:raise HTTPException(404)
    return templates.TemplateResponse(request=request,name='pages/room_contract_preview.html',context={'item':row,'snapshot':json.loads(row.snapshot)},headers=HEADERS)
