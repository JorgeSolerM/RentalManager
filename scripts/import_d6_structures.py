"""Register structure-only families. No imported legal text or automatic approval."""
from sqlalchemy import select
from backend.models.document import DocumentVersion
from backend.services import document_service as library
from backend.services.document_catalog import D6,family_key

def import_structures(db, references=None):
 for category,(title,section,headings) in D6.items():
  clause='d6_structure_'+category
  if not db.scalar(select(DocumentVersion).where(DocumentVersion.key==clause,DocumentVersion.kind=='clause')):
   blocks=[{'type':'paragraph','text':'CONTENIDO JURÍDICO PENDIENTE. Estructura de trabajo; no es un documento listo para firmar ni enviar.'}]
   blocks += [{'type':'paragraph','text':str(i)+'. '+heading+' — pendiente de contenido confirmado.'} for i,heading in enumerate(headings,1)]
   library.save_version(db,kind='clause',name=clause,variant='structure',language='es',title='Estructura pendiente de modelo confirmado',category='d6_review',payload={'blocks':blocks,'provenance':{'structure_only':True,'legal_approval':False,'sources':(references or {}).get(category,[]),'note':'Referencias orientativas; no acreditan un modelo aplicable ni aprobación jurídica.'}})
  if not db.scalar(select(DocumentVersion).where(DocumentVersion.key==family_key(category),DocumentVersion.kind=='family')):
   library.save_version(db,kind='family',name=family_key(category),variant='standard',language='es',title=title,category='d6_review',payload={'synthetic':True,'slots':[{'key':clause,'required':True,'order':0,'default':'structure'}]})
 db.flush()
