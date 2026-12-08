import json
import pytest
from sqlalchemy import select, text, inspect
from fastapi.testclient import TestClient
from backend.app_factory import create_app
from backend.database.session import get_db
from backend.database.document_schema_v1 import install_guards
from backend.models.document import DocumentVersion, DocumentRecord
from backend.services import room_contract_service as s, document_service as library
from tests.d3_examples import seed_booking,seed_test_library


@pytest.fixture
def booking(db_session):
    install_guards(db_session.connection());db_session.commit()
    seed_test_library(db_session)
    return seed_booking(db_session)


def test_autofill_uses_agreed_terms_and_all_groups(db_session,booking):
    _,data,ctx,_=s.context(db_session,booking.id)
    assert data['values']['terms.rent']=='600.00'
    assert data['values']['terms.deposit']=='300.00'
    assert data['values']['tenant.name']=='Inquilina Sintética D3'
    assert 'payment.monthly' not in data['values']
    assert len(s.groups(db_session))==27
    assert sum(map(len,s.groups(db_session).values()))==29


@pytest.mark.parametrize('selected',[True,False])
def test_preview_numbering_omission_no_economic_writes(db_session,booking,selected):
    names=[n for n in inspect(db_session.bind).get_table_names() if not n.startswith('document_')]
    before={n:db_session.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in names}
    r=s.compose(db_session,booking.id,{'selection':{'c01':'v1','c06':'v1' if selected else False},'values':{'conditions.registration':selected}});db_session.commit()
    snap=json.loads(r.snapshot)
    assert [c['heading'].split('.')[0] for c in snap['resolved']]==(['1','2','3'] if selected else ['1','2'])
    assert any(c['key']=='c06' for c in snap['resolved'])==selected
    with pytest.raises(ValueError,match='deshabilitada'):library.issue(db_session,r)
    assert before=={n:db_session.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in names}
    assert library.download(db_session,r)[:2]==b'PK'


@pytest.mark.parametrize('bad',[
 {'selection':{'c08':'v1','c09':'v1'}},
 {'selection':{'unknown':'v1'}},
 {'selection':{'c07':'missing'}},
 {'selection':{'c01':'v1'},'values':{'tenant.name':None}},
 {'selection':{'c06':'v1'},'values':{'conditions.registration':False}},
 {'selection':{'c01':'v1'},'values':{'payment.monthly':'flatio'}},
 {'selection':{'c01':'v1'},'values':{'payment.initial':'transfer'}},
 {'selection':{'c01':'v1'},'values':{'payment.monthly':'transfer'}},
 {'selection':{'c01':'v1'},'values':{'booking.end':'2026-01-01'}},
])
def test_invalid_configurations(db_session,booking,bad):
    with pytest.raises(ValueError):s.compose(db_session,booking.id,bad)
    assert db_session.scalar(select(DocumentRecord)) is None


def test_defaults_and_final_priority(db_session,booking):
    for scope,target,day in [('general',0,2),('property',booking.room.property_id,3),('room',booking.room_id,4)]:
        library.save_defaults(db_session,s.FAMILY,scope,target,{'values':{'conditions.notice_days':day}})
    assert s.context(db_session,booking.id)[1]['values']['conditions.notice_days']==4
    r=s.compose(db_session,booking.id,{'selection':{'c01':'v1'},'values':{'conditions.notice_days':0}})
    assert json.loads(r.snapshot)['values']['conditions.notice_days']==0


def test_versions_cannot_bypass_draft_lock(db_session,booking):
    row=library.save_version(db_session,kind='clause',name='c01',variant='v1',language='es',title='Cambio sintético',category='general',payload={'blocks':[{'type':'paragraph','text':'Nuevo texto de prueba'}]})
    assert row.category=='d3_review' and row.version==2
    assert json.loads(row.payload)['provenance']['sources'][0]['document']=='SYNTHETIC'
    with pytest.raises(ValueError):library.transition(db_session,row,'approve')
    library.transition(db_session,row,'deactivate')
    assert 'c01' not in s.groups(db_session) # no fallback to older active version


def test_http_forms_preview_download_and_edit(client,db_session,booking):
    response=client.get(f'/room-contracts/booking/{booking.id}')
    assert response.status_code==200 and '600.00' in response.text
    response=client.post(f'/room-contracts/booking/{booking.id}',data={'reviewed':'on','include.c01':'on','variant.c01':'v1','monthly_clause':'c08','value.payment.monthly':'transfer'})
    assert '/room-contracts/preview/' in str(response.url)
    record_id=str(response.url).rsplit('/',1)[1]
    assert '1. Ficha' in response.text
    assert client.get(f'/documents/records/{record_id}/download').content[:2]==b'PK'
    assert client.post(f'/documents/records/{record_id}/issue',data={'confirmed':'on'}).status_code==409
    result=client.post('/documents/versions/new',data={'kind':'clause','key':'c01','variant':'v1','language':'es','category':'general','title':'Versión revisada sintética','body':'Texto de prueba actualizado.'})
    assert result.status_code==200
    row=db_session.scalar(select(DocumentVersion).where(DocumentVersion.key=='c01').order_by(DocumentVersion.version.desc()))
    assert row.version==2 and row.category=='d3_review'


def test_csrf_and_remote_fail_closed(db_session,booking):
    app=create_app(initialize_database=False)
    app.dependency_overrides[get_db]=lambda:db_session
    with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',1234)) as c:
        c.get(f'/room-contracts/booking/{booking.id}')
        assert c.post(f'/room-contracts/booking/{booking.id}',data={'reviewed':'on'}).status_code==403
        assert c.get(f'/room-contracts/booking/{booking.id}',headers={'Host':'evil.invalid'}).status_code in (400,403)
        assert c.get(f'/room-contracts/booking/{booking.id}',headers={'Host':'admin.hsi-rents.com','cf-access-jwt-assertion':'invalid'}).status_code==403


def test_rollback_removes_uncommitted_docx(db_session,booking):
    r=s.compose(db_session,booking.id,{'selection':{'c01':'v1'}})
    path=library.private_file(db_session,r.id+'.docx');assert path.exists()
    db_session.rollback();assert not path.exists()
    assert db_session.scalar(select(DocumentRecord)) is None


def test_defaults_form_does_not_save_personal_facts(client,db_session,booking):
    from backend.models.document import DocumentDefault
    result=client.post(f'/room-contracts/booking/{booking.id}/defaults',data={'scope':'room','include.c06':'on','variant.c06':'v1','value.tenant.name':'Synthetic must not enter defaults','value.conditions.notice_days':'30'})
    assert result.status_code==200
    row=db_session.scalar(select(DocumentDefault).order_by(DocumentDefault.id.desc()))
    payload=json.loads(row.payload)
    assert 'tenant.name' not in payload['values']
    assert payload['values']['conditions.notice_days']==30
    assert payload['selection']['c06']=='v1'


def test_new_version_preserves_previous_document(db_session,booking):
    r=s.compose(db_session,booking.id,{'selection':{'c01':'v1'}});db_session.commit()
    old=library.download(db_session,r)
    library.save_version(db_session,kind='clause',name='c01',variant='v1',language='es',title='Nueva',category='general',payload={'blocks':[{'type':'paragraph','text':'Texto sintético diferente.'}]});db_session.commit()
    assert library.download(db_session,r)==old
    assert json.loads(r.snapshot)['clauses'][0]['version']==1


def test_d3_denied_with_valid_remote_jwt():
    from fastapi import FastAPI
    from cryptography.hazmat.primitives.asymmetric import rsa
    from backend.core.admin_access import AccessConfig
    from backend.core.admin_security import AdminSecurityMiddleware
    from backend.api.routers.room_contracts import router
    from tests.integration.test_admin_remote_security import verifier,headers
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    config=AccessConfig(True,'admin.example.test','https://test-team.cloudflareaccess.com','aud-test',('owner@example.test',))
    app=FastAPI();app.include_router(router)
    app.add_middleware(AdminSecurityMiddleware,config=config,verifier=verifier(config,key))
    with TestClient(app,base_url='https://admin.example.test',client=('127.0.0.1',1),headers=headers(key)) as client:
        assert client.get('/room-contracts/booking/1').status_code==403
        assert client.post('/room-contracts/booking/1').status_code==403


def test_import_removes_signature_identity_without_changing_role_labels():
    from scripts.import_d3_library import imported_rows
    matrix={'clausulas':[]}
    for i in range(1,28):
        variants=[{'texto_original':'PERSONA FICTICIA __________________\nLA PARTE ARRENDADORA LA PARTE ARRENDATARIA\n____________________________', 'sha256':'a'*64,'procedencia':[{'documento':'SYNTHETIC','sha256_documento':'b'*64,'parrafos_1_based':[1,3]}]} for _ in range(2 if i in (7,27) else 1)]
        matrix['clausulas'].append({'clausula':'Prueba','variantes':variants,'clasificacion_principal':'Borrador','decision_actualizada':'Revisión sintética'})
    rows=imported_rows(matrix)
    assert len(rows)==29
    blocks=rows[0]['payload']['blocks']
    assert sum('{{landlord.name}}' in b['text'] for b in blocks)==1
    assert any('LA PARTE ARRENDADORA LA PARTE ARRENDATARIA' in b['text'] for b in blocks)
