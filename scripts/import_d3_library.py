"""Import reviewed, anonymized matrix material into an explicitly isolated D3 DB.

Original text remains in the private matrix, never in source control. The import
stores source IDs, paragraph ranges and digests, not original filesystem paths.
All imported material remains draft and cannot be approved or issued in D3.
"""
import hashlib
import json
import re
from pathlib import Path
from sqlalchemy import select
from backend.models.document import DocumentVersion
from backend.services import document_service as library
from backend.services.room_contract_service import FAMILY


def imported_rows(matrix):
    groups = matrix['clausulas']
    assert len(groups) == 27 and sum(len(r['variantes']) for r in groups) == 29
    result = []
    for index, group in enumerate(groups, 1):
        for variant_index, variant in enumerate(group['variantes'], 1):
            original = variant['texto_original']
            text = original
            # Variable conversion only; legal wording is neither approved nor rewritten.
            text = re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '{{landlord.email}}', text)
            text = re.sub(r'^[A-ZÁÉÍÓÚÜÑ]+(?: [A-ZÁÉÍÓÚÜÑ]+){1,5}[ \t]+_{3,}', '{{landlord.name}} ____________________', text, flags=re.M)
            text = re.sub(r'día ___ de ___ de 20\d\d', 'día {{booking.start}}', text)
            text = text.replace('del __ de ___ de _____', 'del {{booking.start}}').replace('el día __ de ___ de _____', 'el día {{booking.end}}')
            text = text.replace('habitación Nº X', 'habitación {{room.code}}')
            text = re.sub(r'X+(?: X+)? EUROS \(000,00-?€\)', '{{terms.rent}} EUROS' if index == 8 else '{{terms.deposit}} EUROS', text)
            text = text.replace('del 1 al 5', 'del 1 al {{payment.day}}')
            text = text.replace('expositivo I', 'apartado {{ref:datos}}')
            text = text.replace('en 10 folios de papel común', 'en [número de folios pendiente de revisión] folios de papel común')
            text = re.sub(r'^Página \d+ de \d+\s*$', '', text, flags=re.M)
            # Structural headings are replaced by the composer's consecutive numbering.
            lines=[]
            for line in text.splitlines():
                line=re.sub(r'^Cláusula \d+[ªº]?:\s*', '', line.strip())
                line=re.sub(r'^[A-ZÁÉÍÓÚÜÑ]+\.-\s*', '', line)
                if line: lines.append(line)
            blocks=[{'type':'paragraph','text':line} for line in lines]
            sources=[{'document':p['documento'],'sha256':p['sha256_documento'],'paragraphs':p['parrafos_1_based']} for p in variant['procedencia']]
            provenance={'source_text_sha256':variant['sha256'],'sources':sources,
                        'classification':group['clasificacion_principal'],
                        'review':group['decision_actualizada'], 'legal_approval':False,
                        'transformations':'Identificadores eliminados; huecos tipados; encabezados renumerados. Revisar referencias, anexos y folios antes de aprobar.'}
            payload={'blocks':blocks,'provenance':provenance}
            if index in (8,9): payload['excludes']=['c09' if index==8 else 'c08']
            result.append(dict(kind='clause',name=f'c{index:02}',variant=f'v{variant_index}',language='es',title=group['clausula'],category='d3_review',payload=payload))
    serialized=json.dumps(result,ensure_ascii=False)
    assert not re.search(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b[A-Z]{2}\d{20,}\b|\b\d{8}[A-Z]\b|C:\\Users', serialized)
    return result


def import_matrix(db, path):
    rows=imported_rows(json.loads(Path(path).read_text(encoding='utf-8')))
    for definition in rows:
        existing=db.scalar(select(DocumentVersion).where(DocumentVersion.key==definition['name'],DocumentVersion.variant==definition['variant']).order_by(DocumentVersion.version.desc()))
        if existing:
            assert existing.category=='d3_review', 'Unexpected existing library key'
            continue
        library.save_version(db,**definition)
    family=db.scalar(select(DocumentVersion).where(DocumentVersion.key==FAMILY))
    if not family:
        family=library.save_version(db,kind='family',name=FAMILY,variant='standard',language='es',title='Habitación D3 — revisión sin validez contractual',category='d3_review',payload={'synthetic':True,'slots':[{'key':f'c{i:02}','required':False,'order':i,'default':False} for i in range(1,28)]})
    db.flush()
    return family
