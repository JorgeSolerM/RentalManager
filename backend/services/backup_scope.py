"""Exact recovery scope, database file references, and strict path boundaries."""
import json,re,hashlib,os
from pathlib import Path,PurePosixPath
from uuid import UUID

SKIP={'.git','.venv','venv','node_modules','__pycache__','.pytest_cache','tmp','cache','caches'}
def relative(value):
 if not isinstance(value,str) or not value or '\\' in value or ':' in value:raise ValueError('unsafe_relative_path')
 p=PurePosixPath(value)
 if p.is_absolute() or any(v in ('.','..','') for v in value.split('/')):raise ValueError('unsafe_relative_path')
 return value

def contained(root,name):
 root=Path(root).resolve();name=relative(name);p=root/name
 for part in [p,*p.parents]:
  if part==root:break
  if part.is_symlink() or part.is_junction():raise ValueError('symlink_or_junction_rejected')
 if not p.resolve().is_relative_to(root):raise ValueError('path_outside_root')
 return p

def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  while chunk:=f.read(1024*1024):h.update(chunk)
 return h.hexdigest()

def file_refs(db,database_relative,media_root='data/media',settlements='data/finance/settlements'):
 """Use only immutable identities and hashes from the database snapshot."""
 names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")};refs={};private=str(PurePosixPath(database_relative).parent/'documents-private')
 def add(name,digest=None):
  relative(name)
  if digest is not None and not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('invalid_reference_digest')
  if name in refs and refs[name] and digest and refs[name]!=digest:raise ValueError('conflicting_file_reference')
  refs[name]=digest or refs.get(name)
 def uuid(value):
  if str(UUID(value))!=value:raise ValueError('invalid_file_identity')
  return value
 if 'document_records' in names:
  for id,digest in db.execute('SELECT id,sha256 FROM document_records'):add(private+'/'+uuid(id)+'.docx',digest)
 if 'document_versions' in names:
  for payload, in db.execute("SELECT payload FROM document_versions WHERE kind='family'"):
   digest=json.loads(payload).get('master_hash')
   if digest:add(private+'/master-'+digest+'.docx',digest)
 for table,folder in [('document_attachments',private),('maintenance_attachments',private+'/maintenance')]:
  if table in names:
   for id,fmt,digest in db.execute('SELECT id,format,sha256 FROM '+table):
    if fmt not in ('docx','pdf','jpg','png'):raise ValueError('invalid_reference_type')
    add(folder+'/'+uuid(id)+'.'+fmt,digest)
 if 'media_assets' in names:
  for key,digest,status in db.execute('SELECT storage_key,checksum_sha256,status FROM media_assets'):
   if status!='ready':continue
   if not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('invalid_media_identity')
   add(media_root+'/private/'+key+'/original.webp',digest)
   for width in (320,768,1600):add(media_root+'/public/'+key+'/'+str(width)+'.webp')
 if 'sepa_export_artifacts' in names:
  for name,digest in db.execute('SELECT filename,sha256 FROM sepa_export_artifacts'):
   if not re.fullmatch(r'bbva-[a-f0-9]{32}\.xml',name):raise ValueError('invalid_sepa_identity')
   add('data/finance/sepa/'+name,digest)
 return refs

def scope_files(profile,db):
 root=Path(profile['source_root']);refs=file_refs(db,profile['database'],profile.get('media_root','data/media'))
 # B07 is private metadata beside the database, outside the economic tables.
 from backend.services.payment_reference import log_path, read_log
 journal=log_path(PurePosixPath(profile['database'])).as_posix()
 path=contained(root,journal)
 if path.exists():
  def lookup(payment):
   return db.execute('SELECT booking_id, external_reference FROM payments WHERE id=?',(payment,)).fetchone()
  raw,_=read_log(path,lookup)
  refs[journal]=hashlib.sha256(raw).hexdigest()
 for name in profile['files']:
  path=contained(root,name)
  if not path.is_file():raise ValueError('configured_file_missing')
  refs.setdefault(name,None)
 for folder in profile['trees']:
  top=contained(root,folder)
  if not top.is_dir():raise ValueError('configured_tree_missing')
  for current,dirs,files in os.walk(top,followlinks=False):
   for d in dirs:
    p=Path(current)/d
    if p.is_symlink() or p.is_junction():raise ValueError('symlink_or_junction_rejected')
   dirs[:]=[d for d in dirs if d not in SKIP and not d.startswith('.')]
   for file in files:
    p=Path(current)/file
    if p.suffix.lower() in ('.pyc','.pyo','.tmp','.log','.bak','.db','.sqlite','.sqlite3') or file.endswith(('-wal','-shm','-journal')):continue
    name=p.relative_to(root).as_posix();contained(root,name);refs.setdefault(name,None)
 # Settlement PDFs have an existing manifest instead of a database file row.
 folder=contained(root,profile.get('settlements','data/finance/settlements'))
 if folder.exists():
  for manifest in folder.glob('*/v*.json'):
   name=manifest.relative_to(root).as_posix();contained(root,name);value=json.loads(manifest.read_text(encoding='utf-8'))
   file=value['filename']
   if not re.fullmatch(r'liquidacion-[0-9]+-v[0-9]+-[a-f0-9]{32}\.pdf',file):raise ValueError('invalid_settlement_manifest')
   refs[name]=None;refs[(manifest.parent/file).relative_to(root).as_posix()]=value['sha256']
 refs.pop(profile['database'],None)
 for n in refs:contained(root,n)
 return refs
