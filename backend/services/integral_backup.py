"""Consistent encrypted recovery bundles. No scheduler and no production restore."""
import os,json,re,sqlite3,zipfile,hashlib,hmac,shutil,time,sys
from pathlib import Path
from uuid import uuid4,UUID
from contextlib import contextmanager,closing
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from backend.core.backup_crypto import private_directory,load_key,create_key,encrypt_file,decrypt_file
from backend.services.backup_scope import relative,contained,sha,scope_files,file_refs

ID=re.compile(r'rmbackup-[0-9]{8}T[0-9]{12}Z-[a-f0-9]{8}')
def now():return datetime.now(timezone.utc)
def atomic(path,value):
 path=Path(path);tmp=path.with_name(path.name+'.'+uuid4().hex+'.tmp')
 try:
  from backend.services.backup_destinations import exclusive_file
  with exclusive_file(tmp) as f:f.write(json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2).encode('utf-8'));f.flush();os.fsync(f.fileno())
  os.replace(tmp,path)
 finally:tmp.unlink(missing_ok=True)
def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()

def validate(profile,require_source=True):
 if profile.get('version')!=1 or str(UUID(profile['manager_id']))!=profile['manager_id']:raise ValueError('invalid_profile')
 root=Path(profile['source_root']);state=Path(profile['state_dir']);dest=Path(profile['destination']);restore=Path(profile['restore_root'])
 for p in (root,state,dest,restore):
  if not p.is_absolute() or any(q.is_symlink() or q.is_junction() for q in (p,*p.parents)):raise ValueError('unsafe_directory')
 public=[root/'backend/static',root/'data/media/public']
 for p in (state,dest,restore):
  if any(p.resolve().is_relative_to(q.resolve()) or q.resolve().is_relative_to(p.resolve()) for q in public):raise ValueError('public_or_overbroad_destination')
 if dest.resolve()==state.resolve() or dest.resolve().is_relative_to(state.resolve()) or state.resolve().is_relative_to(dest.resolve()):raise ValueError('destination_overlaps_private_state')
 if restore.resolve()==root.resolve() or root.resolve().is_relative_to(restore.resolve()) or restore.resolve().is_relative_to(dest.resolve()):raise ValueError('unsafe_restore_root')
 relative(profile['database']);db=contained(root,profile['database'])
 if require_source and not db.is_file():raise ValueError('database_missing')
 for n in profile['files']+profile['trees']:
  p=contained(root,n)
  if p.resolve().is_relative_to(state.resolve()) or p.resolve().is_relative_to(dest.resolve()) or state.resolve().is_relative_to(p.resolve()) or dest.resolve().is_relative_to(p.resolve()):raise ValueError('recursive_or_secret_scope')
 for k,upper in [('daily',365),('weekly',104),('monthly',60)]:
  if type(profile['retention'][k]) is not int or not 1<=profile['retention'][k]<=upper:raise ValueError('invalid_retention')
 if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',profile['daily_time']):raise ValueError('invalid_daily_time')
 if profile.get('schedule_enabled') is not False:raise ValueError('production_schedule_not_enabled_in_this_candidate')
 if not isinstance(profile.get('task_names',[]),list) or any(not re.fullmatch(r'[A-Za-z0-9 _áéíóúÁÉÍÓÚñÑ.-]{1,100}',n) for n in profile.get('task_names',[])):raise ValueError('invalid_task_name')
 from backend.services.backup_destinations import validate as validate_destinations
 validate_destinations(profile)
 return profile

def load(path,require_source=True):
 path=Path(path)
 if path.is_symlink() or path.stat().st_size>200000:raise ValueError('invalid_profile_file')
 return validate(json.loads(path.read_text(encoding='utf-8-sig')),require_source=require_source)

def new_profile(root,database,destination,state,restore,files=None,trees=None):
 return dict(version=1,manager_id=str(uuid4()),source_root=str(Path(root).resolve()),database=database,destination=str(Path(destination).resolve()),state_dir=str(Path(state).resolve()),restore_root=str(Path(restore).resolve()),files=files or [],trees=trees or [],daily_time='04:00',timezone='Europe/Madrid',schedule_enabled=False,retention={'daily':7,'weekly':4,'monthly':6},task_names=[],low_space_bytes=2*1024**3)

def initialize(profile,password,recovery_file):
 validate(profile);dest=Path(profile['destination']);state=private_directory(profile['state_dir'])
 recovery=Path(recovery_file).resolve()
 if recovery.is_relative_to(dest.resolve()) or recovery.is_relative_to(state.resolve()) or (profile.get('secondary_destination') and recovery.is_relative_to(Path(profile['secondary_destination']).resolve())):raise ValueError('recovery_must_be_separate')
 if dest.exists() and any(dest.iterdir()):
  managed(profile)
  if any(p.name!='.rentalmanager-backups' for p in dest.iterdir()):raise ValueError('destination_must_be_new_or_empty')
 dest.mkdir(parents=True,exist_ok=True)
 key=create_key(state,password,recovery_file);atomic(dest/'.rentalmanager-backups',{'manager_id':profile['manager_id']});return key

def managed(profile):
 marker=Path(profile['destination'])/'.rentalmanager-backups'
 if marker.is_symlink() or not marker.is_file() or json.loads(marker.read_text())!={'manager_id':profile['manager_id']}:raise ValueError('destination_not_initialized')

@contextmanager
def lock(path):
 path=Path(path)
 if path.is_symlink():raise ValueError('unsafe_lock')
 with path.open('a+b') as f:
  if f.tell()==0:f.write(b'0');f.flush()
  f.seek(0)
  try:
   if os.name=='nt':
    import msvcrt
    msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
   else:
    import fcntl
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except OSError:raise ValueError('backup_already_running') from None
  try:yield
  finally:
   f.seek(0)
   if os.name=='nt':msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
   else:fcntl.flock(f,fcntl.LOCK_UN)

def cleanup(work,state):
 work=Path(work);state=Path(state).resolve()
 if work.resolve().parent!=state or not work.name.startswith('.work-') or work.is_symlink() or work.is_junction():raise ValueError('unsafe_cleanup')
 if work.exists():shutil.rmtree(work)

def catalog(profile):
 dest=Path(profile['destination']);rows=[]
 if not dest.is_dir():return rows
 for path in dest.glob('rmbackup-*.json'):
  try:
   if path.is_symlink() or path.stat().st_size>4000:continue
   row=json.loads(path.read_text());id=row['id']
   if not ID.fullmatch(id) or path.name!=id+'.json' or row['manager_id']!=profile['manager_id'] or type(row['size']) is not int or row['size']<36:continue
   datetime.fromisoformat(row['created_at']);rows.append(row)
  except (ValueError,KeyError,OSError):continue
 return sorted(rows,key=lambda r:r['created_at'],reverse=True)

def retained(rows,policy):
 keep={r['id'] for r in rows if r.get('pinned')};zone=ZoneInfo('Europe/Madrid')
 for kind,count in policy.items():
  buckets=set()
  for r in sorted(rows,key=lambda r:r['created_at'],reverse=True):
   t=datetime.fromisoformat(r['created_at']).astimezone(zone);bucket=t.date() if kind=='daily' else t.isocalendar()[:2] if kind=='weekly' else (t.year,t.month)
   if bucket not in buckets and len(buckets)<count:buckets.add(bucket);keep.add(r['id'])
 return keep

def sign(row,key):return hmac.new(key,canonical({k:v for k,v in row.items() if k!='signature'}),hashlib.sha256).hexdigest()

def verify_zip(profile,path,work):
 with zipfile.ZipFile(path) as z:
  if len(z.namelist())!=len(set(z.namelist())) or 'manifest.json' not in z.namelist():raise ValueError('invalid_archive_manifest')
  if z.getinfo('manifest.json').file_size>20_000_000:raise ValueError('manifest_too_large')
  manifest=json.loads(z.read('manifest.json'));files=manifest['files']
  if manifest.get('version')!=1 or not isinstance(files,dict) or len(files)>100000:raise ValueError('invalid_archive_manifest')
  if set(z.namelist())!={'manifest.json',*('root/'+relative(n) for n in files)}:raise ValueError('unexpected_archive_members')
  for n,item in files.items():
   info=z.getinfo('root/'+n)
   if info.file_size!=item['size'] or info.file_size<0 or info.file_size>50*1024**3 or (info.external_attr>>16)&0o170000==0o120000:raise ValueError('invalid_archive_member')
   h=hashlib.sha256()
   with z.open(info) as f:
    while chunk:=f.read(1024*1024):h.update(chunk)
   if h.hexdigest()!=item['sha256']:raise ValueError('file_integrity_failed')
  dbname=relative(manifest['database'])
  if dbname not in files:raise ValueError('database_missing_from_archive')
  check=Path(work)/('verify-'+uuid4().hex+'.sqlite')
  with z.open('root/'+dbname) as src,check.open('xb') as dst:shutil.copyfileobj(src,dst)
  try:
   with closing(sqlite3.connect(check.as_uri()+'?mode=ro',uri=True)) as db:
    if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or db.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('database_integrity_failed')
    for name,digest in file_refs(db,dbname,manifest.get('media_root','data/media')).items():
     if name not in files or (digest and files[name]['sha256']!=digest):raise ValueError('database_file_incoherence')
  finally:check.unlink(missing_ok=True)
 return manifest

def _verify(profile,id,key,work):
 if not ID.fullmatch(id):raise ValueError('invalid_backup_id')
 path=Path(profile['destination'])/(id+'.rmbak')
 if path.is_symlink():raise ValueError('unsafe_archive')
 plain=Path(work)/('verified-'+uuid4().hex+'.zip');decrypt_file(path,plain,key)
 manifest=verify_zip(profile,plain,work)
 if manifest['id']!=id or manifest['manager_id']!=profile['manager_id']:raise ValueError('archive_identity_mismatch')
 return manifest,plain

def verify(profile,id,key=None):
 validate(profile,require_source=False);managed(profile);state=Path(profile['state_dir']);work=state/('.work-'+uuid4().hex)
 with lock(state/'operation.lock'):
  work.mkdir()
  try:
   manifest,_=_verify(profile,id,key or load_key(state),work);atomic(state/'last-verification.json',{'ok':True,'id':id,'at':now().isoformat()});return {'ok':True,'files':len(manifest['files']),'id':id}
  except Exception:
   atomic(state/'last-verification.json',{'ok':False,'id':id,'at':now().isoformat()});raise
  finally:cleanup(work,state)

def run(profile,manual=True,key=None,clock=None):
 validate(profile);managed(profile);state=Path(profile['state_dir']);root=Path(profile['source_root']);database=contained(root,profile['database']);key=key or load_key(state);created=clock or now();id='rmbackup-'+created.strftime('%Y%m%dT%H%M%S%fZ')+'-'+uuid4().hex[:8];work=state/('.work-'+uuid4().hex);dest=Path(profile['destination']);published=False
 with lock(state/'operation.lock'),lock(database.with_name(database.name+'.backup.lock')):
  work.mkdir();atomic(state/'run-state.json',{'running':True,'started_at':now().isoformat()})
  try:
   with closing(sqlite3.connect(database,timeout=2)) as guard:
    guard.execute('BEGIN IMMEDIATE') # Reserve writers only while capturing the DB/file set. Readers remain active.
    capture_started=time.monotonic()
    snapshot=work/'snapshot.sqlite'
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(snapshot)) as out:src.backup(out,pages=256)
    with closing(sqlite3.connect(snapshot.as_uri()+'?mode=ro',uri=True)) as db:refs=scope_files(profile,db)
    estimate=snapshot.stat().st_size+sum(contained(root,n).stat().st_size for n in refs)
    if shutil.disk_usage(state).free<estimate*3+256*1024**2 or shutil.disk_usage(dest).free<estimate+256*1024**2:raise ValueError('insufficient_disk_space')
    plain=work/'bundle.zip';files={};stamps={}
    with zipfile.ZipFile(plain,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
     for n,p,expected in [(profile['database'],snapshot,None)]+[(n,contained(root,n),digest) for n,digest in sorted(refs.items())]:
      before=p.stat();h=hashlib.sha256();size=0
      with p.open('rb') as src,z.open('root/'+n,'w',force_zip64=True) as dst:
       while chunk:=src.read(1024*1024):dst.write(chunk);h.update(chunk);size+=len(chunk)
      after=p.stat()
      if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns) or expected and h.hexdigest()!=expected:raise ValueError('source_changed_or_reference_mismatch')
      files[n]={'sha256':h.hexdigest(),'size':size};stamps[n]=(after.st_size,after.st_mtime_ns)
     # Task definitions are explicitly enumerated, encrypted, and never registered during restore.
     for task in profile.get('task_names',[]):
      import subprocess
      raw=subprocess.check_output(['schtasks','/Query','/TN',task,'/XML'],stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));n='recovery/tasks/'+hashlib.sha256(task.encode()).hexdigest()[:16]+'.xml';z.writestr('root/'+n,raw);files[n]={'sha256':hashlib.sha256(raw).hexdigest(),'size':len(raw)}
     for n,stamp in stamps.items():
      if n==profile['database']:continue
      stat=contained(root,n).stat()
      if (stat.st_size,stat.st_mtime_ns)!=stamp:raise ValueError('source_changed_during_capture')
     manifest={'version':1,'id':id,'manager_id':profile['manager_id'],'created_at':created.isoformat(),'database':profile['database'],'media_root':profile.get('media_root','data/media'),'files':files,'sqlite_version':sqlite3.sqlite_version,'python_version':sys.version.split()[0],'schedule_enabled':False};z.writestr('manifest.json',canonical(manifest))
    guard.rollback()
    write_lock_seconds=time.monotonic()-capture_started
   encrypted=dest/(id+'.rmbak');encrypt_file(plain,encrypted,key)
   # Publication and retention require full authenticated decryption, hashes, DB and references.
   checked,_=_verify(profile,id,key,work)
   row={'id':id,'manager_id':profile['manager_id'],'created_at':created.isoformat(),'size':encrypted.stat().st_size,'sha256':sha(encrypted),'files':len(files),'pinned':manual,'write_lock_seconds':round(write_lock_seconds,6)};row['signature']=sign(row,key);atomic(dest/(id+'.json'),row);published=True
   removed=[];warnings=[];rows=catalog(profile);keep=retained(rows,profile['retention'])
   for old in rows:
    if old['id'] in keep:continue
    oldfile=dest/(old['id']+'.rmbak');meta=dest/(old['id']+'.json')
    if oldfile.is_symlink() or meta.is_symlink() or not hmac.compare_digest(old.get('signature',''),sign(old,key)) or not oldfile.is_file() or sha(oldfile)!=old['sha256']:warnings.append('retention_preserved_unverified_copy');continue
    if oldfile.resolve().parent!=dest.resolve() or meta.resolve().parent!=dest.resolve():raise ValueError('unsafe_retention_path')
    oldfile.unlink();meta.unlink();removed.append(old['id'])
   if profile.get('secondary_enabled',False):
    from backend.services.backup_destinations import copy_verified
    try:secondary=copy_verified(profile,row)
    except (OSError,ValueError) as exc:
     secondary={'ok':False,'at':now().isoformat(),'error':type(exc).__name__};warnings.append('secondary_copy_failed')
    atomic(state/'secondary-state.json',secondary)
   atomic(state/'last-success.json',row);atomic(state/'run-state.json',{'running':False,'ok':True,'finished_at':now().isoformat(),'id':id,'removed':removed,'warnings':warnings});return row
  except Exception as exc:
   atomic(state/'run-state.json',{'running':False,'ok':False,'finished_at':now().isoformat(),'error':str(exc) if isinstance(exc,ValueError) and re.fullmatch('[a-z_]{1,80}',str(exc)) else type(exc).__name__})
   if not published:(dest/(id+'.rmbak')).unlink(missing_ok=True)
   raise
  finally:cleanup(work,state)

def restore(profile,id,name,key=None):
 validate(profile,require_source=False);managed(profile)
 if not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',name):raise ValueError('invalid_sandbox_name')
 state=Path(profile['state_dir']);root=Path(profile['restore_root']);target=root/name
 if target.exists() or target.is_symlink() or target.resolve().parent!=root.resolve():raise ValueError('restore_requires_new_sandbox')
 if target.resolve()==Path(profile['source_root']).resolve() or Path(profile['source_root']).resolve().is_relative_to(target.resolve()):raise ValueError('production_restore_forbidden')
 work=state/('.work-'+uuid4().hex)
 with lock(state/'operation.lock'):
  work.mkdir()
  try:
   manifest,plain=_verify(profile,id,key or load_key(state),work);private_directory(root);target.mkdir()
   with zipfile.ZipFile(plain) as z:
    for n,item in manifest['files'].items():
     p=contained(target,n);p.parent.mkdir(parents=True,exist_ok=True)
     with z.open('root/'+n) as src,p.open('xb') as dst:shutil.copyfileobj(src,dst)
     if sha(p)!=item['sha256']:raise ValueError('restored_file_integrity_failed')
   atomic(target/'ISOLATED_RESTORE.json',{'backup':id,'validated':True,'files':len(manifest['files']),'database':manifest['database'],'services_started':False,'tasks_registered':False,'note':'Isolated recovery only. Review all absolute paths and secrets before any manual launch.'});return {'target':str(target),'files':len(manifest['files']),'database':str(target/manifest['database']),'ok':True}
  finally:cleanup(work,state)
