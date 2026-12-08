"""On-demand system projection; reuses existing bounded operational probes."""
import os,json,shutil,time,sqlite3
from pathlib import Path
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from backend.services import integral_backup as backup
_CACHE={};TTL=300

def config_path(db):return Path(os.environ.get('RM_BACKUP_CONFIG') or str(Path(db.get_bind().engine.url.database).resolve().parent/'system-backup.json'))
def read_json(path,default=None):
 try:
  if path.is_symlink() or path.stat().st_size>100000:return default
  return json.loads(path.read_text(encoding='utf-8-sig'))
 except (OSError,ValueError):return default

def checks(profile,allow_probe=False,probe=None,force=False):
 key=profile['manager_id'];cached=_CACHE.get(key)
 if allow_probe and (force or cached is None or time.monotonic()-cached[0]>TTL):
  if probe is None:
   import httpx
   from backend.cli.operational_status import probe_services
   with httpx.Client(timeout=1,follow_redirects=False,trust_env=False) as client:result=probe_services(client)
  else:result=probe()
  _CACHE[key]=(time.monotonic(),result);cached=_CACHE[key]
 return cached[1] if cached and time.monotonic()-cached[0]<=TTL else None

def snapshot(db,allow_probe=False,probe=None,force=False):
 path=config_path(db)
 if not path.exists():return {'configured':False,'problems':[],'error':None}
 try:profile=backup.load(path)
 except (OSError,ValueError,KeyError):return {'configured':False,'problems':[],'error':'Configuración de respaldo no válida; requiere revisión local.'}
 state=Path(profile['state_dir']);rows=backup.catalog(profile);last=rows[0] if rows else None;run=read_json(state/'run-state.json',{});verification=read_json(state/'last-verification.json',{});health=checks(profile,allow_probe,probe,force);disk=Path(profile['destination'])
 while not disk.exists():disk=disk.parent
 free=shutil.disk_usage(disk).free;local=datetime.now(ZoneInfo('Europe/Madrid'));hour,minute=map(int,profile['daily_time'].split(':'));planned=local.replace(hour=hour,minute=minute,second=0,microsecond=0)
 if planned<=local:planned+=timedelta(days=1)
 problems=[]
 def add(code,title,detail,priority=0):problems.append(dict(code=code,title=title,detail=detail,priority=priority))
 if run.get('running') and run.get('started_at') and (datetime.now(timezone.utc)-datetime.fromisoformat(run['started_at'])).total_seconds()>7200:add('backup_stalled','Copia sin finalización registrada','La última ejecución lleva más de dos horas sin resultado; revisar antes de reintentar.')
 if not Path(profile['destination']).is_dir():add('local_missing','Destino local no disponible','La carpeta local no existe o no está conectada; las copias anteriores no se eliminan.')
 if profile.get('secondary_enabled') and not Path(profile['secondary_destination']).is_dir():add('secondary_missing','Destino secundario no disponible','Se conservará la copia local; conecte o revise la carpeta secundaria.')
 if profile.get('secondary_enabled') and read_json(state/'secondary-state.json',{}).get('ok') is False:add('secondary_failed','Destino secundario fallido','La copia local se conserva. Revise disponibilidad, permisos y espacio del destino secundario.')
 if run.get('ok') is False:add('backup_failed','Copia de seguridad fallida','La última ejecución falló. La copia anterior se conserva.')
 if verification.get('ok') is False:add('backup_verify','Verificación de copia fallida','Revisar el paquete y la clave; no se ha restaurado ni eliminado contenido.')
 if free<profile.get('low_space_bytes',2*1024**3):add('disk_low','Poco espacio para copias',f'{free/1024**3:.1f} GiB disponibles en el destino.')
 if not (state/'key.dpapi').is_file():add('backup_key','Clave de copia no configurada','Inicializar la clave local y custodiar la recuperación fuera de este equipo.')
 result=health.get('checks',{}) if health else {}
 def failed(names):return any(k in result and (result[k].get('error') or result[k].get('http_status')!=200) for k in names)
 if failed(['admin_live','admin_ready']):add('admin_health','Administración requiere atención','La instrumentación local informa indisponibilidad o dependencia no preparada.')
 if failed(['public_live','public_ready','public_local','public_https']):add('public_health','Web pública requiere atención','La última consulta operativa no confirmó todas sus comprobaciones.')
 soffice=Path(os.environ.get('RM_DOCUMENT_SOFFICE','C:/Program Files/LibreOffice/program/soffice.com'))
 if not soffice.is_file():add('pdf_dependency','Conversor PDF no disponible','No se localiza el ejecutable configurado de LibreOffice.',1)
 return dict(configured=True,secondary_last=secondary_success(profile,state),dropbox_suggestion=__import__('backend.services.backup_destinations',fromlist=['suggestion']).suggestion() if allow_probe else None,profile=profile,rows=rows,last=last,run=run,verification=verification,checks=result,checked_at=health.get('utc') if health else None,free=free,total_size=sum(r['size'] for r in rows),planned=planned.isoformat(),schedule_enabled=False,problems=problems,dependencies={'SQLite':sqlite3.sqlite_version,'Cifrado':'AES-256-GCM disponible','LibreOffice':'Disponible' if soffice.is_file() else 'No localizado'},error=None,recent=recent_errors(profile))

def alerts(db):return snapshot(db)['problems']


def recent_errors(profile):
 from backend.core.operational_logging import safe_fields
 directory=profile.get('diagnostics_dir') or os.environ.get('RM_DIAGNOSTICS_LOG_DIR');result=[]
 if not directory:return result
 for service in ('admin','public','ical'):
  path=Path(directory)/(service+'.jsonl')
  try:
   if path.is_symlink():continue
   with path.open('rb') as f:
    f.seek(max(0,path.stat().st_size-65536));lines=f.read(65536).splitlines()
   for line in lines:
    try:r=json.loads(line)
    except (ValueError,UnicodeError):continue
    if r.get('event') in ('request_failed','runtime_error') or r.get('event')=='dependency_check' and r.get('ready') is False:
     fields=safe_fields(r);result.append({'service':service,'event':r['event'],'utc':str(r.get('utc',''))[:40],**{k:v for k,v in fields.items() if k in ('status','failure','exception_type')}})
  except OSError:continue
 return sorted(result,key=lambda r:r['utc'],reverse=True)[:10]


def secondary_success(profile,state):
 value=read_json(state/'secondary-last-success.json')
 return value if value and value.get('destination')==profile.get('secondary_destination') else None
