"""Explicit private source inventory input; originals never enter the repository."""
import hashlib,json,re,zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from sqlalchemy import select
from backend.models.document import DocumentVersion
from backend.services import document_service as library
from backend.services.complementary_documents import FAMILIES,CATEGORIES

def import_sources(db,inventory):
    index={r['id']:r for r in json.loads(Path(inventory).read_text(encoding='utf-8'))['files']}
    ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    sources={}
    for identifier in ('DOC-0550','DOC-0075'):
        path=Path(index[identifier]['path']);raw=path.read_bytes()
        with zipfile.ZipFile(path) as z:tree=ET.fromstring(z.read('word/document.xml'))
        sources[identifier]=(hashlib.sha256(raw).hexdigest(),[''.join(t.text or '' for t in p.findall('.//w:t',ns)) for p in tree.findall('.//w:p',ns)])
    definitions=[('d4_duration','Duración propuesta','DOC-0550',14),('d4_substitution','Sustitución de duración','DOC-0550',15),('d4_property','Identificación del inmueble','DOC-0550',17),('d4_cadastral','Referencia catastral','DOC-0550',18),('d4_termination','Resolución a solicitud del inquilino','DOC-0075',19),('d4_return','Devolución de llaves y posesión','DOC-0075',21),('d4_condition','Estado de conservación declarado','DOC-0075',23)]
    for name,title,identifier,number in definitions:
        digest,paragraphs=sources[identifier];body=paragraphs[number-1]
        body=re.sub(r'^(SEGUNDO|TERCERO|CUARTO)\.-\s*','',body)
        if name=='d4_duration':
            body=re.sub(r'seis \(6\) meses','{{document.duration}}',body)
            dates=list(re.finditer(r'\d{1,2} de \w+ de \d{4}',body));assert len(dates)==2
            for match,token in reversed(list(zip(dates,('booking.start','document.new_end')))):body=body[:match.start()]+'{{'+token+'}}'+body[match.end():]
        if name=='d4_property':body=body.split(':',1)[0]+': {{property.address}}.'
        if name=='d4_cadastral':body=re.sub(r'\b[A-Z0-9]{20}\b','{{document.cadastral}}',body)
        if name=='d4_termination':body=body.replace('el día de hoy','{{document.effective_date}}')
        payload={'blocks':[{'type':'paragraph','text':body}],'provenance':{'sources':[{'document':identifier,'sha256':digest,'paragraphs':[number]}],'legal_approval':False,'transformations':'Fragmento histórico; identificadores y fechas sustituidos por variables. Revisar coherencia y referencias; no se presume aprobación.'}}
        if not db.scalar(select(DocumentVersion).where(DocumentVersion.key==name)):
            library.save_version(db,kind='clause',name=name,variant='v1',language='es',title=title,category='d4_review',payload=payload)
    for category,slots in FAMILIES.items():
        existing=db.scalar(select(DocumentVersion).where(DocumentVersion.key=='d4_'+category,DocumentVersion.kind=='family').order_by(DocumentVersion.version.desc()))
        if existing and [(x['key'],x['required']) for x in json.loads(existing.payload)['slots']]==slots:continue
        library.save_version(db,kind='family',name='d4_'+category,variant='standard',language='es',title=CATEGORIES[category],category='d4_review',payload={'synthetic':True,'slots':[{'key':name,'required':required,'order':i,'default':'v1' if required or (category=='amendment' and name=='d4_property') else False} for i,(name,required) in enumerate(slots)]})
    db.flush()
