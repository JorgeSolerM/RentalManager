"""Private immutable uploads. Images are decoded and stripped of metadata."""
import io,re,hashlib,warnings
from uuid import UUID,uuid4
from pathlib import Path
from PIL import Image,ImageOps
from backend.models.maintenance import MaintenanceAttachment,MaintenanceIssue
from backend.services import document_service as documents,document_pdf
from backend.services.document_docx import validate_docx
from backend.services.document_rules import require
from backend.services.maintenance_service import event
LIMIT=10_000_000
MIMES={'jpg':'image/jpeg','png':'image/png','pdf':'application/pdf','docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}


def file_path(db,id,extension,create=False):
 require(str(UUID(id))==id and extension in MIMES,'Referencia no válida.')
 database=db.get_bind().engine.url.database;require(database and database!=':memory:','Almacén privado no válido.')
 base=Path(database).resolve().parent/'documents-private'
 require(not base.is_symlink() and base.resolve().parent==Path(database).resolve().parent,'Almacén privado no válido.')
 if create:base=documents.private_root(db)
 root=base/'maintenance'
 require(not root.is_symlink() and root.resolve().parent==base.resolve(),'Almacén privado no válido.')
 if create:root.mkdir(exist_ok=True)
 p=root/(id+'.'+extension);require(not p.is_symlink() and p.resolve().parent==root.resolve(),'Ruta privada no válida.');return p


def validate(raw,filename):
 require(0<len(raw)<=LIMIT,'Archivo vacío o superior a 10 MB.')
 require(isinstance(filename,str) and re.fullmatch(r'[^/\\:\x00-\x1f]{1,190}\.(jpg|jpeg|png|webp|pdf|docx)',filename,re.I),'Nombre o tipo no admitido.')
 extension=filename.rsplit('.',1)[1].lower()
 if extension=='pdf':document_pdf.validate_pdf(raw)
 elif extension=='docx':validate_docx(raw,template=False)
 else:
  try:
   with warnings.catch_warnings():
    warnings.simplefilter('error',Image.DecompressionBombWarning)
    with Image.open(io.BytesIO(raw)) as im:
     require(im.format=={'jpg':'JPEG','jpeg':'JPEG','png':'PNG','webp':'WEBP'}[extension] and im.width*im.height<=20_000_000 and getattr(im,'n_frames',1)==1,'Imagen no admitida.');im.verify()
    with Image.open(io.BytesIO(raw)) as im:
     im=ImageOps.exif_transpose(im);out=io.BytesIO();extension='jpg' if extension in ('jpg','jpeg') else 'png'
     im.convert('RGB' if extension=='jpg' else 'RGBA').save(out,format='JPEG' if extension=='jpg' else 'PNG');raw=out.getvalue()
   require(len(raw)<=LIMIT,'Imagen normalizada demasiado grande.')
  except (OSError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):raise ValueError('Imagen dañada o excesiva.') from None
 return raw,extension


def upload(db,issue_id,raw,filename):
 issue=db.get(MaintenanceIssue,issue_id);require(issue,'Incidencia inexistente.')
 raw,extension=validate(raw,filename);identifier=str(uuid4());p=file_path(db,identifier,extension,create=True)
 with p.open('xb') as f:f.write(raw)
 db.info.setdefault('document_pending_files',[]).append(p)
 row=MaintenanceAttachment(id=identifier,issue_id=issue_id,filename=filename,format=extension,sha256=hashlib.sha256(raw).hexdigest(),size=len(raw));db.add(row);db.flush()
 event(db,issue,'attachment',{'archivo':filename,'referencia':identifier});return row


def download(db,row):
 require(row is not None,'Archivo inexistente.');raw=file_path(db,row.id,row.format).read_bytes();require(hashlib.sha256(raw).hexdigest()==row.sha256,'Integridad del adjunto incorrecta.');return raw
