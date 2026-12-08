import json
from pathlib import Path
import pytest
from sqlalchemy.orm import Session
from sqlalchemy import select
from backend.services import document_service as library,room_contract_service as rooms,complementary_documents as supplements
from backend.models.document import DocumentVersion
from tests.integration.test_document_archive import booking

def test_bound_connection_private_storage(db_session):
 with Session(bind=db_session.connection()) as session:
  assert library.private_root(session).parent==Path(db_session.bind.url.database).parent

def test_retired_room_family_cannot_generate(db_session,booking):
 library.transition(db_session,rooms.family(db_session),'retire')
 with pytest.raises(ValueError):rooms.compose(db_session,booking.id,{'selection':{'c01':'v1'}})

def test_inactive_latest_review_does_not_fall_back(db_session,booking):
 old=db_session.scalar(select(DocumentVersion).where(DocumentVersion.key=='c02'))
 new=library.save_version(db_session,kind='clause',name=old.key,variant=old.variant,language=old.language,title=old.title,category=old.category,payload=json.loads(old.payload))
 library.transition(db_session,new,'deactivate')
 with pytest.raises(ValueError):supplements.compose(db_session,booking.id,'key_handover',{})

def test_attachment_filter_keeps_link_targets(client,db_session,booking):
 row=supplements.compose(db_session,booking.id,'key_handover',{});db_session.commit()
 response=client.get('/document-archive?booking_id='+str(booking.id)+'&section=attachments')
 assert response.status_code==200
 assert '<option value="'+row.id+'">' in response.text
 assert 'Candidato D6 aislado' not in response.text

def test_retired_payment_clause_keeps_form_usable(client,db_session,booking):
 row=db_session.scalar(select(DocumentVersion).where(DocumentVersion.key=='c08'))
 library.transition(db_session,row,'retire');db_session.commit()
 response=client.get('/room-contracts/booking/'+str(booking.id))
 assert response.status_code==200
 response=client.post('/room-contracts/booking/'+str(booking.id),data={'reviewed':'on','monthly_clause':'c08'})
 assert response.status_code in (200,400) and 'Vista previa del borrador' not in response.text
