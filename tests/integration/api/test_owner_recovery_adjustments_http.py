import re
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from backend.models.owner_recovery_adjustment import OwnerRecoveryAdjustment as Adjustment
from tests.unit.test_owner_recovery_adjustments import sample,paid,setup,confirm,application_values,recover,balances
from tests.integration.api.test_payment_correction_http import live_http,fields
from tests.integration.api.test_owner_loss_compensations_security import secured_app,config,key,verifier,headers


def prepare(db,paid):
    s,p,bank=paid;i,loss,a=setup(db,s,p);app=confirm(db,i,application_values(s,a))
    r=recover(db,i,bank,amount='70')
    values=dict(recovery_id=str(r.id),owner_id=str(s.owner_id),loss_id=str(loss.id),amount='70',reason='Reparto explícito',evidence='Acuerdo sintético',agreement_reviewed='yes',**{f'reverse_{app.id}':'10'})
    return s,i,values


def test_native_http_preview_confirm_and_refresh(live_http,db_session,paid):
    s,i,v=prepare(db_session,paid);url=f'/transfer-incidents/{i.id}'
    page=live_http.get(url);assert page.status_code==200 and 'recovery-adjustment-form' in page.text
    page=live_http.post(url+'/recovery-adjustments/preview',data=v);assert page.status_code==200,page.text
    # Select the confirmation form, not the other independent forms in the incident.
    fragment=page.text.split('id="recovery-adjustment-confirm">')[1].split('</form>')[0]
    from tests.integration.api.test_payment_correction_http import FormInputs
    parser=FormInputs();parser.feed(fragment);payload=parser.hidden|{'confirmed':'yes'}
    for _ in range(2):assert live_http.post(url+'/recovery-adjustments/confirm',data=payload).status_code==303
    assert live_http.get(url).status_code==200
    assert db_session.scalar(select(func.count()).select_from(Adjustment))==1
    assert balances.summary(db_session,s)['compensated']==30


@pytest.mark.parametrize('field',['recovery_id','owner_id','loss_id','amount','reason','evidence'])
def test_missing_fields_return_navigable_error(live_http,db_session,paid,field):
    s,i,v=prepare(db_session,paid);v.pop(field)
    response=live_http.post(f'/transfer-incidents/{i.id}/recovery-adjustments/preview',data=v)
    assert response.status_code==409 and 'role="alert"' in response.text
    assert db_session.scalar(select(func.count()).select_from(Adjustment))==0


def test_csrf_and_remote_denials(secured_app,db_session,paid,key):
    s,i,v=prepare(db_session,paid);url=f'/transfer-incidents/{i.id}'
    with TestClient(secured_app,base_url='http://127.0.0.1',client=('127.0.0.1',111)) as client:
        assert client.get(url).status_code==200
        for action in ('preview','confirm'):
            for token in ('','invalid'):
                response=client.post(url+'/recovery-adjustments/'+action,data=v|{'_rm_csrf':token},headers={'Accept':'text/html'})
                assert response.status_code==403 and 'Volver al formulario' in response.text
    with TestClient(secured_app,base_url='https://admin.example.test',client=('127.0.0.1',111),headers=headers(key)) as client:
        page=client.get(f'/settlements/{s.id}');assert page.status_code==200 and 'Modo consulta' in page.text
        assert 'recovery-adjustments' not in page.text and client.get(url).status_code==403
        token=re.search('name="rm-admin-csrf" content="([^"]+)"',page.text)[1]
        for action in ('preview','confirm'):
            response=client.post(url+'/recovery-adjustments/'+action,data=v,headers={'X-RM-CSRF':token})
            assert response.status_code==403 and response.json()['code']=='read_only_denied'
    assert db_session.scalar(select(func.count()).select_from(Adjustment))==0


def test_explicit_unrecognized_destination_roundtrip(live_http,db_session,paid):
    from tests.unit.test_owner_loss_compensations import register,owner_loss
    s,p,bank=paid;i=register(db_session,s,p);owner_loss(db_session,s,i,amount='40')
    r=recover(db_session,i,bank,amount='20');url=f'/transfer-incidents/{i.id}/recovery-adjustments'
    v=dict(recovery_id=str(r.id),owner_id=str(s.owner_id),loss_id='unrecognized',amount='20',reason='Parte no reconocida',evidence='Reparto sintético')
    page=live_http.post(url+'/preview',data=v)
    assert page.status_code==200
    fragment=page.text.split('id="recovery-adjustment-confirm">')[1].split('</form>')[0]
    from tests.integration.api.test_payment_correction_http import FormInputs
    parser=FormInputs();parser.feed(fragment)
    assert parser.hidden['loss_id']=='unrecognized'
    assert live_http.post(url+'/confirm',data=parser.hidden|{'confirmed':'yes'}).status_code==303
    row=db_session.scalar(select(Adjustment));assert row.loss_id is None and row.amount==20
