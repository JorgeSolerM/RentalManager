import json,sqlite3,os,zipfile,io
from pathlib import Path
from datetime import datetime,timezone,timedelta
import pytest
from sqlalchemy import text
from backend.services import integral_backup as b,system_status as status
from backend.core.backup_crypto import recover_key,load_key,encrypt_file
from tests.backup_examples import seed
PASSWORD='Synthetic recovery phrase 2026 only'

@pytest.fixture
def recovery(db_session,tmp_path):
 root=Path(db_session.bind.url.database).parent;items=seed(db_session,root);profile=b.new_profile(root,Path(db_session.bind.url.database).name,root/'copies',root/'private-state',root/'isolated-restores',files=['settings.json']);key=b.initialize(profile,PASSWORD,root/'recovery.rmkey');b.atomic(root/'system-backup.json',profile);db_session.rollback();return db_session,profile,key,items

def test_complete_backup_and_portable_isolated_restore(recovery):
 db,p,key,items=recovery;before=db.execute(text('SELECT count(*) FROM bookings')).scalar();row=b.run(p,key=key);assert row['pinned']
 artifact=Path(p['destination'])/(row['id']+'.rmbak');assert b'SYNTHETIC-NOT-A-REAL-SECRET' not in artifact.read_bytes()
 recovered=recover_key(Path(p['source_root'])/'recovery.rmkey',PASSWORD);assert recovered==key==load_key(p['state_dir'])
 result=b.restore(p,row['id'],'complete',recovered)
 with sqlite3.connect(Path(result['database']).as_uri()+'?mode=ro',uri=True) as restored:
  assert restored.execute('select count(*) from bookings').fetchone()[0]==before
  assert restored.execute('select parent_id from document_attachments where id=?',(items['signed'],)).fetchone()[0]==items['attachment']
  for name,digest in __import__('backend.services.backup_scope',fromlist=['file_refs']).file_refs(restored,p['database']).items():
   path=Path(result['target'])/name;assert path.is_file()
   if digest:assert b.sha(path)==digest
 assert json.loads((Path(result['target'])/'settings.json').read_text())['token']=='SYNTHETIC-NOT-A-REAL-SECRET'
 assert not list(Path(p['state_dir']).glob('.work-*')) and db.execute(text('SELECT count(*) FROM bookings')).scalar()==before
 assert b.verify(p,row['id'],key)['ok']
 with pytest.raises(ValueError):b.restore(p,row['id'],'complete',key)


def test_live_wal_reader_and_existing_files_untouched(recovery):
 db,p,key,items=recovery;db.rollback();path=Path(p['source_root'])/p['database'];old=Path(p['destination'])/'old-unmanaged.db';old.write_bytes(b'old preserved')
 with sqlite3.connect(path) as reader:
  reader.execute('PRAGMA journal_mode=WAL');reader.execute('BEGIN');reader.execute('SELECT * FROM bookings').fetchone();row=b.run(p,key=key);reader.rollback()
 assert row['files']>4 and old.read_bytes()==b'old preserved'


def test_bad_reference_preserves_all_previous_backups(recovery):
 db,p,key,items=recovery;old=b.run(p,manual=False,key=key);root=Path(p['source_root']);photo=root/'documents-private/maintenance'/ (items['maintenance_photo']+'.png');photo.write_bytes(b'bad')
 with pytest.raises(ValueError,match='source_changed_or_reference_mismatch'):b.run(p,manual=False,key=key)
 assert (Path(p['destination'])/(old['id']+'.rmbak')).is_file() and len(b.catalog(p))==1
 assert json.loads((Path(p['state_dir'])/'run-state.json').read_text())['ok'] is False


def test_tampering_and_wrong_key_rejected_before_restore(recovery):
 db,p,key,_=recovery;row=b.run(p,key=key)
 with pytest.raises(Exception):b.verify(p,row['id'],b'X'*32)
 path=Path(p['destination'])/(row['id']+'.rmbak');raw=bytearray(path.read_bytes());raw[25]^=1;path.write_bytes(raw)
 with pytest.raises(Exception):b.restore(p,row['id'],'tampered',key)
 assert not (Path(p['restore_root'])/'tampered').exists()


def test_retention_only_owned_verified_and_manual_protected(recovery):
 db,p,key,_=recovery;p['retention']={'daily':1,'weekly':1,'monthly':1};root=Path(p['destination']);(root/'legacy.zip').write_bytes(b'untouched')
 manual=b.run(p,key=key,clock=datetime(2026,1,1,tzinfo=timezone.utc));old=b.run(p,manual=False,key=key,clock=datetime(2026,2,1,tzinfo=timezone.utc));new=b.run(p,manual=False,key=key,clock=datetime(2026,3,1,tzinfo=timezone.utc))
 assert {r['id'] for r in b.catalog(p)}=={manual['id'],new['id']} and not (root/(old['id']+'.rmbak')).exists() and (root/'legacy.zip').read_bytes()==b'untouched'
 rows=[{'id':str(i),'created_at':(datetime(2026,12,8,tzinfo=timezone.utc)-timedelta(days=i)).isoformat(),'pinned':False} for i in range(240)]
 kept=b.retained(rows,{'daily':7,'weekly':4,'monthly':6});assert set(map(str,range(7)))<=kept and 7<=len(kept)<=17


def test_concurrent_run_refused(recovery):
 _,p,key,_=recovery
 with b.lock(Path(p['state_dir'])/'operation.lock'):
  with pytest.raises(ValueError,match='backup_already_running'):b.run(p,key=key)
 assert not b.catalog(p)


def test_unsafe_destinations_and_restore_paths(recovery):
 _,p,key,_=recovery
 for dest in [str(Path(p['source_root'])/'backend/static/copies'),p['state_dir'],p['source_root']]:
  with pytest.raises(ValueError):b.validate({**p,'destination':dest})
 row=b.run(p,key=key)
 for name in ['../production','C:/production','..','a/b']:
  with pytest.raises(ValueError):b.restore(p,row['id'],name,key)
 with pytest.raises(ValueError):b.validate({**p,'schedule_enabled':True})


def test_archive_traversal_and_extra_members_rejected(recovery):
 _,p,key,_=recovery;row=b.run(p,key=key);work=Path(p['state_dir'])/'malicious.zip'
 with zipfile.ZipFile(work,'w') as z:z.writestr('manifest.json',json.dumps({'version':1,'files':{'../escape':{'size':1,'sha256':'a'*64}},'database':'../escape'}));z.writestr('root/../escape','x')
 path=Path(p['destination'])/(row['id']+'.rmbak');path.unlink();encrypt_file(work,path,key)
 with pytest.raises(ValueError):b.restore(p,row['id'],'escaped',key)
 assert not (Path(p['restore_root'])/'escaped').exists()


def test_status_alerts_resolve_and_old_preferences_compatible(recovery,monkeypatch):
 from backend.services import alert_service,alert_settings
 db,p,key,_=recovery;exe=Path(p['source_root'])/'soffice.exe';exe.write_bytes(b'synthetic');monkeypatch.setenv('RM_DOCUMENT_SOFFICE',str(exe));file=Path(p['source_root'])/'system-backup.json'
 health=lambda:{'utc':'2026-12-08T00:00:00Z','checks':{'admin_live':{'http_status':200},'admin_ready':{'http_status':200},'public_live':{'http_status':200},'public_ready':{'http_status':503},'public_https':{'http_status':200}}}
 status.snapshot(db,True,health,True)
 cfg=alert_settings.defaults();rows=[a for a in alert_service.calculate(db,cfg)[0] if a.type=='system'];assert len(rows)==1 and rows[0].id=='system:public_health'
 good=lambda:{'utc':'2026-12-08T00:00:01Z','checks':{k:{'http_status':200} for k in health()['checks']}}
 status.snapshot(db,True,good,True);assert not [a for a in alert_service.calculate(db,cfg)[0] if a.type=='system']
 del cfg['system'];raw=json.dumps(cfg);alert_settings.path(db).write_text(raw);assert alert_settings.load(db)['system']['enabled'] and alert_settings.path(db).read_text()==raw


def test_disabled_schedule_export(recovery):
 from backend.cli.integral_backup import schedule_xml
 from xml.etree import ElementTree as ET
 _,p,_,_=recovery;raw=schedule_xml(p,Path(p['source_root'])/'system-backup.json',Path('C:/RentalManager/.venv/Scripts/python.exe'));tree=ET.fromstring(raw);ns={'t':'http://schemas.microsoft.com/windows/2004/02/mit/task'}
 assert [e.text for e in tree.findall('.//t:Enabled',ns)]==['false','false'] and '04:00' in raw and 'IgnoreNew' in raw


def test_local_routes_no_restore_csrf_and_no_public_surface(recovery,client):
 from backend.public.app_factory import create_public_app
 from fastapi.testclient import TestClient
 db,p,key,_=recovery;client.app.state.system_probe=lambda:{'utc':'synthetic','checks':{}}
 r=client.get('/system-status');assert r.status_code==200 and 'no-store' in r.headers['cache-control']
 assert client.post('/system-status/backup').status_code==200;row=b.catalog(p)[0]
 assert client.post('/system-status/verify/'+row['id']).status_code==200
 assert client.post('/system-status/restore').status_code==404
 assert client.post('/system-status/activate').status_code==404
 with TestClient(client.app,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as bare:
  bare.get('/system-status');assert bare.post('/system-status/backup').status_code==403
 assert not any(getattr(r,'path','').startswith('/system-status') for r in create_public_app().routes)


def test_remote_reads_never_probe_or_use_key(recovery,monkeypatch):
 from fastapi import FastAPI
 from fastapi.staticfiles import StaticFiles
 from fastapi.testclient import TestClient
 from cryptography.hazmat.primitives.asymmetric import rsa
 from backend.core.admin_access import AccessConfig
 from backend.core.admin_security import AdminSecurityMiddleware
 from backend.api.routers.system_status import router
 from backend.database.session import get_db
 from tests.integration.test_admin_remote_security import verifier,headers
 db,p,key,_=recovery;keypair=rsa.generate_private_key(public_exponent=65537,key_size=2048);cfg=AccessConfig(True,'admin.example.test','https://test-team.cloudflareaccess.com','aud-test',('owner@example.test',));app=FastAPI();app.mount('/static',StaticFiles(directory='backend/static'),name='static');app.include_router(router);app.dependency_overrides[get_db]=lambda:db;app.add_middleware(AdminSecurityMiddleware,config=cfg,verifier=verifier(cfg,keypair))
 def forbidden(*a,**k):raise AssertionError('Remote side effect')
 app.state.system_probe=forbidden;monkeypatch.setattr(b,'load_key',forbidden);db.execute(text('PRAGMA query_only=ON'))
 try:
  with TestClient(app,base_url='https://admin.example.test',client=('127.0.0.1',1),headers=headers(keypair)) as c:
   r=c.get('/system-status');assert r.status_code==200 and 'Crear copia manual' not in r.text and 'no-store' in r.headers['cache-control']
   for url in ['/system-status/backup','/system-status/probe','/system-status/settings','/system-status/restore']:assert c.post(url,data={}).status_code==403
 finally:db.execute(text('PRAGMA query_only=OFF'))


def test_restore_after_source_computer_loss(recovery):
 _,p,key,_=recovery;row=b.run(p,key=key)
 lost={**p,'source_root':str(Path(p['source_root'])/'lost-original-computer')}
 result=b.restore(lost,row['id'],'disaster-recovery',key)
 assert result['ok'] and Path(result['database']).is_file()
 assert b.verify(lost,row['id'],key)['ok']
