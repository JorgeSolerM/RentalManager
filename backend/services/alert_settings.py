"""Only alert preferences are persisted. No duplicate events, statuses or amounts."""
import json,os,tempfile
from pathlib import Path
from backend.services.alert_service import TYPES


def defaults():return {k:{'enabled':True,'days':list(v[1])} for k,v in TYPES.items()}


def validate(value):
 if not isinstance(value,dict) or set(value)!=set(TYPES):raise ValueError('Configuración de alertas no válida.')
 for row in value.values():
  if not isinstance(row,dict) or set(row)!={'enabled','days'} or type(row['enabled']) is not bool:raise ValueError('Tipo de configuración no válido.')
  days=row['days']
  if not isinstance(days,list) or not 1<=len(days)<=8 or any(type(n) is not int or not 0<=n<=365 for n in days) or len(set(days))!=len(days):raise ValueError('Indique entre 1 y 8 días distintos, de 0 a 365.')
 return {k:{'enabled':r['enabled'],'days':sorted(r['days'],reverse=True)} for k,r in value.items()}


def path(db):
 name=db.get_bind().engine.url.database
 if not name or name==':memory:':raise ValueError('Se requiere una base en archivo para la configuración.')
 parent=Path(name).resolve().parent;p=parent/'alert-settings.json'
 if p.is_symlink() or p.resolve().parent!=parent:raise ValueError('Ruta de configuración no válida.')
 return p


def load(db):
 p=path(db)
 if not p.exists():return defaults()
 if p.stat().st_size>10000:raise ValueError('Configuración de alertas dañada.')
 try:
  value=json.loads(p.read_text(encoding='utf-8'))
  if isinstance(value,dict) and set(value) in (set(TYPES)-{'system'},set(TYPES)-{'maintenance','system'}):value={**defaults(),**value}
  return validate(value)
 except (ValueError,TypeError):raise ValueError('Configuración de alertas dañada; no se aplican valores supuestos.') from None


def save(db,value):
 content=json.dumps(validate(value),ensure_ascii=False,indent=2);p=path(db)
 descriptor,name=tempfile.mkstemp(prefix='alerts-',suffix='.tmp',dir=p.parent)
 try:
  with os.fdopen(descriptor,'w',encoding='utf-8') as stream:stream.write(content)
  os.replace(name,p)
 finally:
  if os.path.exists(name):os.unlink(name)
