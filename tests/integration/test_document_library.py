import io
import json
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET
import pytest
from sqlalchemy import select, text, inspect
from sqlalchemy.exc import IntegrityError
from fastapi.testclient import TestClient
from backend.database.document_schema_v1 import install_guards
from backend.models.document import DocumentVersion, DocumentDefault, DocumentRecord, DocumentUse
from backend.services import document_service as s
from backend.services.document_rules import value_for, config, validate_payload
from backend.services.document_docx import validate_docx, WARNING
from tests.document_examples import seed_library


@pytest.fixture
def library(db_session):
    install_guards(db_session.connection()); db_session.commit()
    return seed_library(db_session)


def test_complete_composition_and_immutable_emission(db_session, library):
    r = s.preview(db_session, library.id, {'selection': {'limpieza': False}})
    db_session.commit(); raw = s.download(db_session, r)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        root = ET.fromstring(z.read('word/document.xml')); txt = ''.join(root.itertext())
        assert WARNING in txt and '600.00' in txt and '300.00' in txt
        assert '3. Espacios' in txt and '4. Espacios' not in txt
        assert 'Anexo 1. Inventario' in txt and 'apartado 1' in txt
        assert '{{' not in txt and '[[CLAUSES]]' not in txt
        assert len(root.findall('.//{*}tbl')) == 2
        assert all(t.find('{*}tblGrid') is not None for t in root.findall('.//{*}tbl'))
        assert ET.fromstring(z.read('[Content_Types].xml')).tag.endswith('}Types')
        assert 'Laboratorio' in z.read('word/header1.xml').decode()
        assert 'PAGE' in z.read('word/footer1.xml').decode()
    s.issue(db_session, r); db_session.commit()
    assert s.issue(db_session, r).id == r.id
    assert s.download(db_session, r) == raw
    for sql in ["UPDATE document_records SET snapshot='{}'", 'DELETE FROM document_records', 'DELETE FROM document_versions', "UPDATE document_versions SET payload='{}'", 'DELETE FROM document_uses']:
        with pytest.raises(IntegrityError):
            db_session.execute(text(sql)); db_session.flush()
        db_session.rollback()


@pytest.mark.parametrize('bad', [{'selection': {'objeto': False}}, {'selection': {'firmas': 'inventada'}}, {'selection': {'fuera': False}}, {'values': {'tenant.name': None}}, {'values': {'terms.rent': 'NaN'}}, {'values': {'conditions.utilities': 'limited'}}, {'values': {'booking.start': '2027-01-02', 'booking.end': '2027-01-01'}}])
def test_invalid_compositions_are_rejected(db_session, library, bad):
    with pytest.raises(ValueError):
        s.preview(db_session, library.id, bad)
    assert not list(db_session.scalars(select(DocumentRecord)))


@pytest.mark.parametrize('name,value', [('terms.rent', '-1'), ('terms.rent', '0.001'), ('terms.rent', 'Infinity'), ('payment.day', '32'), ('payment.day', True), ('signed.date', '2026-02-30'), ('signed.date', '20261208'), ('tenant.name', '{{bad}}'), ('tenant.name', 'x'*181), ('payment.initial', 'inventada'), ('conditions.pets', 'yes'), ('unknown', 'x')])
def test_typed_rejections(name, value):
    with pytest.raises(ValueError): value_for(name, value)


@pytest.mark.parametrize('name,value,expected', [('terms.rent', '600', '600.00'), ('payment.day', '5', 5), ('conditions.pets', 'false', False), ('conditions.pets', True, True), ('signed.date', '2027-01-01', '2027-01-01'), ('tenant.name', 'A & B <C>', 'A & B <C>')])
def test_typed_values(name, value, expected):
    assert value_for(name, value) == expected


def test_versions_draft_retirement_and_translation(db_session, library):
    prior = db_session.scalar(select(DocumentVersion).where(DocumentVersion.key=='limpieza'))
    new = s.save_version(db_session, kind='clause', name='limpieza', variant='example', language='es', title='Nueva', category='demo', payload={'blocks':[{'type':'paragraph','text':'Texto sintético nuevo'}]})
    assert new.version == 2 and new.status == 'draft'
    r = s.preview(db_session, library.id, {}); assert any(c['id']==prior.id for c in json.loads(r.snapshot)['clauses'])
    s.transition(db_session, new, 'approve'); db_session.commit()
    assert any(c['id']==new.id for c in json.loads(s.preview(db_session, library.id, {}).snapshot)['clauses'])
    translated = s.save_version(db_session, kind='clause', name='limpieza', variant='example', language='en', title='Synthetic only', category='demo', source_id=new.id, payload={'blocks':[{'type':'paragraph','text':'Synthetic example'}]})
    assert translated.source_id == new.id
    with pytest.raises(ValueError):
        s.save_version(db_session, kind='clause', name='other', variant='example', language='en', title='Bad source', category='demo', source_id=new.id, payload={'blocks':[{'type':'paragraph','text':'x'}]})
    s.transition(db_session, prior, 'retire')
    with pytest.raises(ValueError): s.issue(db_session, r)
    with pytest.raises(ValueError): s.transition(db_session, prior, 'activate')


@pytest.mark.parametrize('rules', [{'requires':['ausente']}, {'excludes':['objeto']}, {'requires':['limpieza']}, {'blocks':[{'type':'paragraph','text':'{{ref:ausente}}'}]}])
def test_dependencies_exclusions_cycles_references(db_session, library, rules):
    payload={'blocks':[{'type':'paragraph','text':'Sintético'}],**rules}
    row=s.save_version(db_session,kind='clause',name='limpieza',variant='example',language='es',title='Regla',category='demo',payload=payload)
    s.transition(db_session,row,'approve');db_session.commit()
    with pytest.raises(ValueError):s.preview(db_session,library.id,{})


def test_defaults_preserve_false_zero_and_scope(db_session, library):
    from backend.models.property import Property
    from backend.models.room import Room
    prop=Property(name='Finca ficticia',address='Dirección ficticia',city='Prueba',owner='Demo',active=True);db_session.add(prop);db_session.flush()
    room=Room(property_id=prop.id,code='DEMO',base_price=0,active=True);db_session.add(room);db_session.flush()
    for scope,target,value in [('general',0,10),('property',prop.id,20),('room',room.id,30)]:
        base=json.loads(db_session.scalar(select(DocumentDefault).where(DocumentDefault.scope=='general')).payload)['values'] if scope=='general' else {}
        s.save_defaults(db_session,library.key,scope,target,{'values':{**base,'conditions.notice_days':value}})
    _,values,origins=s.resolve(db_session,library,{'values':{'conditions.notice_days':0,'conditions.pets':False}},context={'property_id':prop.id,'room_id':room.id})
    assert values['conditions.notice_days']==0 and values['conditions.pets'] is False
    assert origins['values.conditions.notice_days']=='selección final'
    _,values,_=s.resolve(db_session,library,{},context={'property_id':prop.id,'room_id':room.id});assert values['conditions.notice_days']==30
    with pytest.raises(IntegrityError):db_session.execute(text('DELETE FROM document_defaults'))
    db_session.rollback()


def altered(master, filename, content):
    out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(master)) as z,zipfile.ZipFile(out,'w') as w:
        for n in z.namelist():
            if n!=filename:w.writestr(n,z.read(n))
        w.writestr(filename,content)
    return out.getvalue()


@pytest.mark.parametrize('filename,content', [('word/vbaProject.bin',b'bad'),('../escape.xml',b'<x/>'),('word/embeddings/object.xml',b'<x/>'),('word/activeX/active.xml',b'<x/>'),('word/evil.xml',b'<!DOCTYPE x [<!ENTITY x "bad">]><x/>'),('word/_rels/evil.rels',b'<Relationships><Relationship TargetMode="External" Target="http://example.test"/></Relationships>'),('word/evil.xml',b'<x xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:instrText>DDEAUTO danger</w:instrText></x>')])
def test_docx_upload_rejects_active_content(db_session, filename, content):
    raw=s.master_bytes(db_session,{})
    with pytest.raises(ValueError):validate_docx(altered(raw,filename,content))


def test_hash_and_traversal(db_session, library):
    r=s.preview(db_session,library.id,{});db_session.commit()
    with pytest.raises(ValueError):s.private_file(db_session,'../secret.docx')
    p=s.private_file(db_session,r.id+'.docx');p.write_bytes(b'changed')
    with pytest.raises(ValueError):s.download(db_session,r)


def test_generation_has_no_economic_writes(db_session, library):
    tables=[t for t in inspect(db_session.bind).get_table_names() if not t.startswith('document_')]
    before={t:db_session.execute(text('SELECT * FROM "'+t+'"')).fetchall() for t in tables}
    r=s.preview(db_session,library.id,{});s.issue(db_session,r);db_session.commit()
    after={t:db_session.execute(text('SELECT * FROM "'+t+'"')).fetchall() for t in tables}
    assert before==after


def test_http_full_forms(client,db_session,library):
    assert client.get('/documents').status_code==200
    result=client.post('/documents/versions/new',data={'kind':'clause','key':'extra','variant':'standard','language':'es','category':'demo','title':'Extra sintético','body':'Ejemplo {{tenant.name}}'})
    assert result.status_code==200 and 'borrador' in result.text
    version_id=int(str(result.url).rsplit('/',1)[1])
    assert client.post(f'/documents/versions/{version_id}/state',data={'action':'approve'}).status_code==200
    result=client.post(f'/documents/compose/{library.id}',data={'reviewed':'on','exclude.limpieza':'on'})
    assert result.status_code==200 and 'Vista previa del ejemplo' in result.text
    record_id=str(result.url).rsplit('/',1)[1]
    assert client.get(str(result.url)+'/download').content.startswith(b'PK')
    assert client.post(str(result.url)+'/issue',data={'confirmed':'on'}).status_code==200
    assert db_session.get(DocumentRecord,record_id).status=='issued'
    assert 'no-store' in result.headers['cache-control']
    bad=client.post(f'/documents/compose/{library.id}',data={'reviewed':'on','exclude.objeto':'on'})
    assert 'Cláusula obligatoria' in bad.text


def test_csrf_and_no_middleware_denial(db_session,library):
    from backend.app_factory import create_app
    from backend.database.session import get_db
    from fastapi import FastAPI
    from backend.api.routers.documents import router
    app=create_app();app.dependency_overrides[get_db]=lambda:db_session
    with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',123)) as client:
        assert client.get('/documents').status_code==200
        assert client.post(f'/documents/compose/{library.id}',data={'reviewed':'on'}).status_code==403
        assert client.get('/documents',headers={'host':'evil.test'}).status_code==403
    app=FastAPI();app.include_router(router);app.dependency_overrides[get_db]=lambda:db_session
    with TestClient(app) as client:assert client.get('/documents').status_code==403


def test_remote_jwt_valid_does_not_authorize_documents(db_session, library):
    from fastapi import FastAPI
    from backend.api.routers.documents import router
    from backend.database.session import get_db
    from backend.core.admin_access import AccessConfig
    from backend.core.admin_security import AdminSecurityMiddleware
    from tests.integration.test_admin_remote_security import verifier, signed
    from cryptography.hazmat.primitives.asymmetric import rsa
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    conf=AccessConfig(True,'admin.example.test','https://test-team.cloudflareaccess.com','aud-test',('owner@example.test',))
    app=FastAPI();app.include_router(router);app.dependency_overrides[get_db]=lambda:db_session
    app.add_middleware(AdminSecurityMiddleware,config=conf,verifier=verifier(conf,key))
    with TestClient(app,base_url='https://admin.example.test',client=('127.0.0.1',123)) as client:
        headers={'X-Forwarded-Proto':'https','Cf-Access-Jwt-Assertion':signed(key)}
        for method,path in [('GET','/documents'),('POST','/documents/versions/new'),('POST',f'/documents/compose/{library.id}'),('GET','/documents/records/unknown/download')]:
            assert client.request(method,path,headers=headers).status_code==403
        assert client.get('/documents',headers={'X-Forwarded-Proto':'https'}).status_code==401
        assert client.get('/documents',headers={**headers,'Cf-Access-Jwt-Assertion':'invalid'}).status_code==401
    assert not list(db_session.scalars(select(DocumentRecord)))


def test_rollback_removes_uncommitted_artifact(db_session, library):
    row=s.preview(db_session,library.id,{})
    path=s.private_file(db_session,row.id+'.docx');assert path.exists()
    db_session.rollback()
    assert not path.exists()
    assert db_session.get(DocumentRecord,row.id) is None


def test_simultaneous_confirmation_is_idempotent(db_session, library):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy.orm import Session
    row=s.preview(db_session,library.id,{});db_session.commit();record_id=row.id
    barrier=Barrier(2)
    def confirm():
        with Session(db_session.bind) as db:
            item=db.get(DocumentRecord,record_id);barrier.wait(timeout=10)
            result=s.issue(db,item);db.commit();return result.id
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:confirm(),range(2)))
    assert results==[record_id,record_id]
    db_session.expire_all();assert db_session.get(DocumentRecord,record_id).status=='issued'
    assert len(list(db_session.scalars(select(DocumentRecord))))==1


def test_no_language_fallback_and_no_real_family(db_session, library):
    payload=json.loads(library.payload)
    translated=s.save_version(db_session,kind='family',name=library.key,variant='standard',language='en',title='Synthetic',category='demo',payload=payload,source_id=library.id)
    s.transition(db_session,translated,'approve');db_session.commit()
    with pytest.raises(ValueError):s.preview(db_session,translated.id,{})
    with pytest.raises(ValueError):validate_payload('family',{**payload,'synthetic':False})


def test_source_reads_agreed_terms_not_booked_money(db_session, library):
    from backend.models.property import Property
    from backend.models.room import Room
    from backend.models.booking import Booking
    from backend.models.person import Person
    from backend.models.booking_party import BookingParty
    from backend.models.booking_financial_terms import BookingFinancialTerms
    from datetime import datetime
    prop=Property(name='Sintético',address='Dirección ficticia',city='Prueba',owner='Demo',active=True);db_session.add(prop);db_session.flush()
    room=Room(property_id=prop.id,code='DEMO',base_price=999,active=True);db_session.add(room);db_session.flush()
    booking=Booking(room_id=room.id,check_in=date(2027,1,1),check_out=date(2027,5,1),price=1200,origin='flatio');db_session.add(booking)
    person=Person(full_name='Inquilino Sintético',document_type='other',document_number='DEMO-NO-REAL');db_session.add(person);db_session.flush()
    db_session.add(BookingParty(booking_id=booking.id,person_id=person.id,role='tenant'))
    terms=BookingFinancialTerms(booking_id=booking.id,version=1,effective_from=booking.check_in,monthly_rent=600,deposit_agreed=300,currency='EUR',usual_due_day=5,status='confirmed',confirmed_at=datetime.now());db_session.add(terms);db_session.commit()
    values,ctx=s.source_values(db_session,booking.id,person.id,terms_id=terms.id)
    assert values['terms.rent']=='600.00' and values['terms.deposit']=='300.00'
    assert values['booking.origin']=='flatio' and 'payment.monthly' not in values
    values,_=s.source_values(db_session,booking.id)
    assert 'terms.rent' not in values and 'tenant.name' not in values
    with pytest.raises(ValueError):s.source_values(db_session,booking.id,9999)


def test_direct_sql_cannot_add_versions_to_issued_composition(db_session, library):
    row=s.preview(db_session,library.id,{'selection':{'limpieza':False}});s.issue(db_session,row);db_session.commit()
    unused=db_session.scalar(select(DocumentVersion).where(DocumentVersion.key=='limpieza'))
    with pytest.raises(IntegrityError):
        db_session.add(DocumentUse(record_id=row.id,version_id=unused.id));db_session.flush()
    db_session.rollback()


def test_family_pins_master_and_rejects_broken_internal_relationship(db_session, library):
    spec=json.loads(library.payload)
    assert len(spec['master_hash'])==64
    raw=s.master_bytes(db_session,spec)
    assert s.private_file(db_session,'master-'+spec['master_hash']+'.docx').read_bytes()==raw
    for target in ('../../outside.xml','http://example.test/evil','missing.xml','%2e%2e/outside.xml'):
        invalid=altered(raw,'word/_rels/evil.rels',f'<Relationships><Relationship Target="{target}"/></Relationships>'.encode())
        with pytest.raises(ValueError):validate_docx(invalid)


def test_invalid_form_and_xml_content_fail_cleanly(client,db_session,library):
    assert client.get('/documents/versions/new?kind=unknown').status_code==400
    bad=client.post(f'/documents/compose/{library.id}',data={'reviewed':'on','booking_id':'not-an-id'})
    assert bad.status_code==200 and 'Vista previa del ejemplo' not in bad.text
    assert not list(db_session.scalars(select(DocumentRecord)))
    for value in ('\x00','\ud800','\uffff'):
        with pytest.raises(ValueError):
            validate_payload('clause',{'blocks':[{'type':'paragraph','text':value}]})
    with pytest.raises(ValueError):validate_payload('clause',{'blocks':[{'type':'table','rows':[42]}]})


def test_utf16_cannot_bypass_entity_rejection(db_session):
    raw=s.master_bytes(db_session,{})
    xml='<!DOCTYPE x [<!ENTITY x "unexpected">]><x>&x;</x>'.encode('utf-16')
    with pytest.raises(ValueError):validate_docx(altered(raw,'word/extra.xml',xml))
