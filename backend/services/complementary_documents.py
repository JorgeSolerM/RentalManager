"""Review-only complementary families using the existing declarative engine."""

import hashlib,json

from uuid import uuid4

from sqlalchemy import select

from backend.models.document import DocumentVersion,DocumentRecord,DocumentUse

from backend.services import document_service as library, room_contract_service

from backend.services.document_docx import render

from backend.services.document_rules import require, canonical

from backend.services.document_archive import CATEGORIES
from backend.services.document_catalog import D6,MONEY,family_key,fields_for
from backend.services.document_rules import VARIABLES



FAMILIES = {

 'extension': [('d4_duration',True),('d4_substitution',True)],

 'amendment': [('d4_property',False),('d4_cadastral',False),('d4_duration',False),('d4_substitution',False),('c08',False),('c09',False),('c10',False),('c13',False),('c14',False),('c15',False)],

 'termination': [('d4_termination',True),('d4_return',False),('d4_condition',False)],

 'key_handover': [('c02',True)],

 'key_return': [('d4_return',True),('d4_condition',False)],

 'inventory': [('c22',True),('c01',False)],

 'annex': [('c22',False),('d4_property',False),('d4_cadastral',False)],

}



FAMILIES.update({k:[('d6_structure_'+k,True)] for k in D6})

def document_context(db,booking_id,parties=None):
    if booking_id:
        booking,_,ctx,choices=room_contract_service.context(db,booking_id,parties)
        source,ctx=library.source_values(db,booking_id,**{k:ctx.get(k) for k in ('tenant_id','landlord_id','terms_id')})
        return booking,source,ctx,choices
    from backend.models.person import Person
    person=db.get(Person,(parties or {}).get('tenant_id')) if (parties or {}).get('tenant_id') else None
    require(person is not None,'Seleccione una reserva o un inquilino existente.')
    require(not any((parties or {}).get(k) for k in ('landlord_id','terms_id')),'Las condiciones pactadas y el arrendador requieren reserva.')
    return None,{'tenant.name':person.full_name,'tenant.document':person.document_number,'tenant.address':person.address_line,'tenant.email':person.email},{'booking_id':None,'tenant_id':person.id,'property_id':None,'room_id':None,'terms_id':None,'landlord_id':None},{'tenant_id':[person.id],'landlord_id':[],'terms_id':[]}

def family(db,category):

    require(category in FAMILIES,'Familia no válida.')

    row=db.scalar(select(DocumentVersion).where(DocumentVersion.key==family_key(category),DocumentVersion.kind=='family').order_by(DocumentVersion.version.desc()))

    require(row and row.active and row.status=='draft','Familia pendiente de importar o retirada.')

    return row



def groups(db,category):
    require(category in FAMILIES,'Familia no válida.')

    keys={x[0] for x in FAMILIES[category]};result={};seen=set()

    for row in library.versions(db,'clause'):

        identity=(row.key,row.variant,row.language)

        if identity in seen:continue

        seen.add(identity)

        if row.key in keys and row.active and row.status!='retired' and row.language=='es':result.setdefault(row.key,[]).append(row)

    return result



def compose(db,booking_id,category,final,parties=None,parent_record_id=None,amount_sources=None):

    _,source,ctx,_=document_context(db,booking_id,parties)
    require(booking_id or category in D6, 'Esta familia requiere reserva.')

    require(ctx.get('tenant_id'),'Seleccione el inquilino vinculado.')

    fam=family(db,category)

    clauses,values,provenance=library.resolve(db,fam,final,source,ctx,review=True)

    require(clauses,'Seleccione al menos un texto localizado.')
    money_sources={}
    if category in D6:
        require(all(c['key']=='d6_structure_'+category and c['payload'].get('provenance',{}).get('structure_only') is True for c in clauses),'D6 solo admite estructuras pendientes; no sustituir por texto jurídico no confirmado.')
        for name in MONEY:
            if name not in fields_for(category):continue
            value=values.get(name)
            if value is None:continue
            original=source.get(name)
            if name in ('terms.rent','terms.deposit') and ctx.get('terms_id') and str(value)==str(original):
                money_sources[name]={'source':'Condiciones pactadas confirmadas','reference':'BookingFinancialTerms:'+str(ctx['terms_id']),'original':original,'reviewed':value}
            else:
                reference=(amount_sources or {}).get(name,'').strip()
                require(3<=len(reference)<=300,'Indique la procedencia del importe: '+VARIABLES[name][0])
                require(not any(ord(c)<32 for c in reference),'Referencia de importe no válida.')
                money_sources[name]={'source':'Referencia aportada y revisada','reference':reference,'original':original,'reviewed':value}
        if values.get('document.period_start') and values.get('document.period_end'):
            require(values['document.period_start']<=values['document.period_end'],'Periodo documental no válido.')


    if category=='extension':

        require(values.get('document.new_end') and values['document.new_end']>source['booking.end'],'La ampliación requiere fecha posterior al fin vigente.')

    if parent_record_id:

        parent=db.get(DocumentRecord,parent_record_id)

        require(parent and parent.booking_id==(booking_id or None) and json.loads(parent.snapshot).get('context',{}).get('tenant_id')==ctx['tenant_id'],'Versión anterior ajena a la reserva o inquilino.')

    pending = 'Pendiente de confirmar'
    signed_date = values.get('signed.date', pending)
    if category == 'extension' and signed_date is None:
        signed_date = pending

    data = [
        ['Reserva', str(booking_id) if booking_id else 'Sin reserva vinculada'],
        ['Inquilino revisado', values.get('tenant.name', '')],
        ['Contrato original', values.get('document.original_date', pending)],
        ['Fecha revisada', signed_date],
    ]

    header={'key':'datos','title':CATEGORIES[category], 'annex':False,'payload':{'blocks':[{'type':'paragraph','text':'BORRADOR PENDIENTE DE APROBACIÓN. NO FIRMAR. Generar este documento no modifica la reserva ni registra operaciones económicas.'},{'type':'table','rows':data}]}}

    if category in D6:
        header['payload']['blocks'][0]['text']='ESTRUCTURA PENDIENTE DE MODELO CONFIRMADO. No firmar ni enviar. No constituye un contrato ni un reconocimiento contable; generar no modifica reservas, rentas, cargos ni fianzas.'
        from backend.services.document_catalog import FIELDS
        rows=[['Dato revisado','Valor / procedencia']]
        for name in fields_for(category):
            value=values.get(name)
            if value is None:continue
            origin=money_sources.get(name)
            rows.append([VARIABLES[name][0],str(value)+(' · '+origin['reference'] if origin else '')])
        header['payload']['blocks'].append({'type':'table','rows':rows})
    if category in ('inventory','annex') and values.get('document.inventory'):

        clauses.append({'key':'inventario_datos','title':'Relación de bienes revisada','annex':True,'payload':{'blocks':[{'type':'paragraph','text':values['document.inventory']}]}})

    clauses.append({'key':'firmas_revision','title':'Firmas pendientes de revisión','annex':False,'payload':{'blocks':[{'type':'signatures','text':'Arrendador: ____________________    Arrendatario: ____________________'}]}})

    raw,resolved=render(library.master_bytes(db,json.loads(fam.payload)),[header,*clauses],values)

    row=DocumentRecord(id=str(uuid4()),family_id=fam.id,booking_id=booking_id or None,snapshot=canonical({'d4_draft':True,'d6_draft':category in D6,'structure_only':category in D6,'amount_sources':money_sources,'category':category,'context':ctx,'values':values,'selection':final.get('selection',{}),'provenance':provenance,'resolved':resolved,'parent_record_id':parent_record_id,'clauses':clauses}),sha256=hashlib.sha256(raw).hexdigest())

    path=library.private_file(db,row.id+'.docx')

    with path.open('xb') as f:f.write(raw)

    db.info.setdefault('document_pending_files',[]).append(path)

    db.add(row);db.flush()

    for version_id in {fam.id,*(c['id'] for c in clauses if 'id' in c)}:db.add(DocumentUse(record_id=row.id,version_id=version_id))

    db.flush();return row

