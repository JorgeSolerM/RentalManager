"""Review-only complementary families using the existing declarative engine."""

import hashlib,json

from uuid import uuid4

from sqlalchemy import select

from backend.models.document import DocumentVersion,DocumentRecord,DocumentUse

from backend.services import document_service as library, room_contract_service

from backend.services.document_docx import render

from backend.services.document_rules import require, canonical

from backend.services.document_archive import CATEGORIES



FAMILIES = {

 'extension': [('d4_duration',True),('d4_substitution',True)],

 'amendment': [('d4_property',False),('d4_cadastral',False),('d4_duration',False),('d4_substitution',False),('c08',False),('c09',False),('c10',False),('c13',False),('c14',False),('c15',False)],

 'termination': [('d4_termination',True),('d4_return',False),('d4_condition',False)],

 'key_handover': [('c02',True)],

 'key_return': [('d4_return',True),('d4_condition',False)],

 'inventory': [('c22',True),('c01',False)],

 'annex': [('c22',False),('d4_property',False),('d4_cadastral',False)],

}



def family(db,category):

    require(category in FAMILIES,'Familia no válida.')

    row=db.scalar(select(DocumentVersion).where(DocumentVersion.key=='d4_'+category,DocumentVersion.kind=='family').order_by(DocumentVersion.version.desc()))

    require(row and row.active and row.status=='draft','Familia pendiente de importar o retirada.')

    return row



def groups(db,category):

    keys={x[0] for x in FAMILIES[category]};result={};seen=set()

    for row in library.versions(db,'clause'):

        identity=(row.key,row.variant,row.language)

        if identity in seen:continue

        seen.add(identity)

        if row.key in keys and row.active and row.status!='retired' and row.language=='es':result.setdefault(row.key,[]).append(row)

    return result



def compose(db,booking_id,category,final,parties=None,parent_record_id=None):

    _,_,ctx,_=room_contract_service.context(db,booking_id,parties)

    source,ctx=library.source_values(db,booking_id,**{k:ctx.get(k) for k in ('tenant_id','landlord_id','terms_id')})

    require(ctx.get('tenant_id'),'Seleccione el inquilino vinculado.')

    fam=family(db,category)

    clauses,values,provenance=library.resolve(db,fam,final,source,ctx,review=True)

    require(clauses,'Seleccione al menos un texto localizado.')

    if category=='extension':

        require(values.get('document.new_end') and values['document.new_end']>source['booking.end'],'La ampliación requiere fecha posterior al fin vigente.')

    if parent_record_id:

        parent=db.get(DocumentRecord,parent_record_id)

        require(parent and parent.booking_id==booking_id and json.loads(parent.snapshot).get('context',{}).get('tenant_id')==ctx['tenant_id'],'Versión anterior ajena a la reserva o inquilino.')

    data=[['Reserva',str(booking_id)],['Inquilino revisado',values.get('tenant.name','')],['Contrato original',values.get('document.original_date','Pendiente de confirmar')],['Fecha revisada',values.get('signed.date','Pendiente de confirmar')]]

    header={'key':'datos','title':CATEGORIES[category], 'annex':False,'payload':{'blocks':[{'type':'paragraph','text':'BORRADOR PENDIENTE DE APROBACIÓN. NO FIRMAR. Generar este documento no modifica la reserva ni registra operaciones económicas.'},{'type':'table','rows':data}]}}

    if category in ('inventory','annex') and values.get('document.inventory'):

        clauses.append({'key':'inventario_datos','title':'Relación de bienes revisada','annex':True,'payload':{'blocks':[{'type':'paragraph','text':values['document.inventory']}]}})

    clauses.append({'key':'firmas_revision','title':'Firmas pendientes de revisión','annex':False,'payload':{'blocks':[{'type':'signatures','text':'Arrendador: ____________________    Arrendatario: ____________________'}]}})

    raw,resolved=render(library.master_bytes(db,json.loads(fam.payload)),[header,*clauses],values)

    row=DocumentRecord(id=str(uuid4()),family_id=fam.id,booking_id=booking_id,snapshot=canonical({'d4_draft':True,'category':category,'context':ctx,'values':values,'selection':final.get('selection',{}),'provenance':provenance,'resolved':resolved,'parent_record_id':parent_record_id,'clauses':clauses}),sha256=hashlib.sha256(raw).hexdigest())

    path=library.private_file(db,row.id+'.docx')

    with path.open('xb') as f:f.write(raw)

    db.info.setdefault('document_pending_files',[]).append(path)

    db.add(row);db.flush()

    for version_id in {fam.id,*(c['id'] for c in clauses if 'id' in c)}:db.add(DocumentUse(record_id=row.id,version_id=version_id))

    db.flush();return row

