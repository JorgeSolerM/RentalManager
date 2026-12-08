"""Conservative OOXML composition. No macros, dynamic fields or template execution."""
import io
import re
import posixpath
import zipfile
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET
from backend.services.document_rules import TOKEN, require, text_tokens

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/package/2006/relationships'
ET.register_namespace('w', W)
NS = {'w': W}
WARNING = 'EJEMPLO SINTÉTICO — SIN VALIDEZ CONTRACTUAL'


def serialize(tree, original):
    # QName-valued attributes (mc:Ignorable etc.) need their original declarations,
    # even when ElementTree sees no element using those namespace prefixes.
    namespaces = dict(item for _, item in ET.iterparse(io.BytesIO(original), events=('start-ns',)))
    for prefix, uri in namespaces.items():
        if not re.fullmatch(r'ns\d+', prefix):
            ET.register_namespace(prefix, uri)
    raw = ET.tostring(tree, encoding='utf-8', xml_declaration=True)
    emitted = dict(item for _, item in ET.iterparse(io.BytesIO(raw), events=('start-ns',)))
    for prefix, uri in namespaces.items():
        if prefix and prefix not in emitted and prefix != 'xml':
            tree.set('xmlns:' + prefix, uri)
    return ET.tostring(tree, encoding='utf-8', xml_declaration=True)


def tag(name):
    return '{' + W + '}' + name


def validate_docx(raw, *, template=True):
    require(len(raw) <= 5_000_000, 'DOCX demasiado grande.')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = z.namelist()
            require(len(names) <= 200 and len(set(names)) == len(names), 'Paquete duplicado o excesivo.')
            require(sum(n.file_size for n in z.infolist()) <= 20_000_000, 'Paquete expandido demasiado grande.')
            require({'[Content_Types].xml', 'word/document.xml', '_rels/.rels'}.issubset(names), 'No es un DOCX.')
            parts = {}
            for entry in z.infolist():
                path = PurePosixPath(entry.filename)
                require(not path.is_absolute() and '..' not in path.parts and '\\' not in entry.filename and ':' not in entry.filename, 'Ruta interna no válida.')
                require(not entry.flag_bits & 1 and not entry.is_dir(), 'Paquete no admitido.')
                lower = entry.filename.lower()
                require(not any(s in lower for s in ('vbaproject', 'activex', 'embeddings', 'customxml', 'external', 'comments')), 'Contenido activo o privado no admitido.')
                require(lower.endswith(('.xml', '.rels', '.png', '.jpg', '.jpeg')), 'Parte no admitida.')
                data = z.read(entry)
                if lower.endswith(('.xml', '.rels')):
                    require(b'\x00' not in data, 'Codificación XML no admitida; utilice UTF-8.')
                    require(b'<!DOCTYPE' not in data.upper() and b'<!ENTITY' not in data.upper(), 'Entidades XML no admitidas.')
                    tree = ET.fromstring(data)
                    require(not any('macroenabled' in str(v).lower() for n in tree.iter() for v in n.attrib.values()), 'Macros no admitidas.')
                    require(not any(n.get('TargetMode', '').lower() == 'external' for n in tree.iter()), 'Relaciones externas no admitidas.')
                    if lower.endswith('.rels'):
                        base = '' if entry.filename == '_rels/.rels' else str(path.parent.parent)
                        for relation in tree:
                            target = relation.get('Target', '')
                            require(target and not any(c in target for c in ('\\', ':', '?', '#', '%')), 'Destino de relación no válido.')
                            resolved = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(base, target))
                            require(not resolved.startswith('../') and resolved in names, 'Relación fuera del paquete o ausente.')
                    require(not any(n.tag.rsplit('}', 1)[-1] in ('altChunk', 'object', 'ins', 'del', 'fldSimple') for n in tree.iter()), 'Contenido activo o revisiones no admitidas.')
                    for n in tree.findall('.//w:instrText', NS):
                        require((n.text or '').strip().upper() in ('PAGE', 'NUMPAGES'), 'Campo dinámico no autorizado.')
                parts[entry.filename] = data
            body = ET.fromstring(parts['word/document.xml']).find('w:body', NS)
            require(body is not None, 'Cuerpo DOCX ausente.')
            markers = [p for p in body.findall('w:p', NS) if ''.join(p.itertext()).strip() == '[[CLAUSES]]']
            require(not template or len(markers) == 1, 'Se requiere un marcador [[CLAUSES]] en un párrafo independiente.')
            return parts
    except (zipfile.BadZipFile, ET.ParseError, KeyError, RuntimeError):
        raise ValueError('Archivo DOCX no válido.') from None


def paragraph(text, style=None):
    p = ET.Element(tag('p'))
    props = ET.SubElement(p, tag('pPr'))
    if style:
        ET.SubElement(props, tag('pStyle'), {tag('val'): style})
        ET.SubElement(props, tag('keepNext'))
    ET.SubElement(props, tag('widowControl'))
    run = ET.SubElement(p, tag('r'))
    ET.SubElement(run, tag('t'), {'{http://www.w3.org/XML/1998/namespace}space': 'preserve'}).text = text
    return p


def replace_tokens(text, values, numbers):
    text_tokens(text)
    def replace(match):
        token = match[1]
        if token.startswith(('ref:', 'annex:')):
            prefix, name = token.split(':', 1)
            require(name in numbers and numbers[name][1] == (prefix == 'annex'), 'Referencia no incluida: ' + name)
            return numbers[name][0]
        require(token in values and values[token] is not None, 'Falta variable: ' + token)
        value = values[token]
        return ('Sí' if value else 'No') if type(value) is bool else str(value)
    return TOKEN.sub(replace, text)


def render(raw, clauses, values):
    parts = validate_docx(raw)
    numbers, normal, annex = {}, 0, 0
    for clause in clauses:
        if clause['annex']:
            annex += 1; number = 'Anexo ' + str(annex)
        else:
            normal += 1; number = str(normal)
        numbers[clause['key']] = (number, clause['annex'])
    tree = ET.fromstring(parts['word/document.xml']); body = tree.find('w:body', NS)
    marker = next(p for p in body.findall('w:p', NS) if ''.join(p.itertext()).strip() == '[[CLAUSES]]')
    at = list(body).index(marker); body.remove(marker)
    nodes = [paragraph(WARNING, 'Subtitle')]
    resolved = []
    for clause in clauses:
        blocks = clause['payload']['blocks']
        if blocks and blocks[0]['type'] == 'page_break':
            p = ET.Element(tag('p')); run = ET.SubElement(p, tag('r'))
            ET.SubElement(run, tag('br'), {tag('type'): 'page'}); nodes.append(p)
            blocks = blocks[1:]
        heading = numbers[clause['key']][0] + '. ' + clause['title']
        nodes.append(paragraph(heading, 'Heading1'))
        output = {'key': clause['key'], 'heading': heading, 'blocks': []}
        for block in blocks:
            if block['type'] == 'table':
                table = ET.Element(tag('tbl')); props = ET.SubElement(table, tag('tblPr'))
                ET.SubElement(props, tag('tblW'), {tag('w'): '0', tag('type'): 'auto'})
                borders = ET.SubElement(props, tag('tblBorders'))
                for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
                    ET.SubElement(borders, tag(edge), {tag('val'): 'single', tag('sz'): '4', tag('color'): 'D9D9D9'})
                grid = ET.SubElement(table, tag('tblGrid'))
                for _ in block['rows'][0]:
                    ET.SubElement(grid, tag('gridCol'), {tag('w'): str(9000 // len(block['rows'][0]))})
                rows = []
                for index, row in enumerate(block['rows']):
                    tr = ET.SubElement(table, tag('tr')); trpr = ET.SubElement(tr, tag('trPr'))
                    ET.SubElement(trpr, tag('cantSplit'))
                    if index == 0:
                        ET.SubElement(trpr, tag('tblHeader'))
                    cells = []
                    for cell in row:
                        text = replace_tokens(cell, values, numbers); cells.append(text)
                        tc = ET.SubElement(tr, tag('tc')); tcpr = ET.SubElement(tc, tag('tcPr'))
                        ET.SubElement(tcpr, tag('tcW'), {tag('w'): str(9000 // len(row)), tag('type'): 'dxa'})
                        if index == 0:
                            ET.SubElement(tcpr, tag('shd'), {tag('fill'): 'E8EEF0'})
                        tc.append(paragraph(text))
                    rows.append(cells)
                nodes.append(table); output['blocks'].append({'type': 'table', 'rows': rows})
            elif block['type'] == 'page_break':
                p = ET.Element(tag('p')); run = ET.SubElement(p, tag('r'))
                ET.SubElement(run, tag('br'), {tag('type'): 'page'}); nodes.append(p)
                output['blocks'].append(block)
            else:
                text = replace_tokens(block['text'], values, numbers)
                nodes.append(paragraph(text)); output['blocks'].append({'type': block['type'], 'text': text})
        resolved.append(output)
    for node in reversed(nodes):
        body.insert(at, node)
    parts['word/document.xml'] = serialize(tree, parts['word/document.xml'])
    # Replace only complete tokens in one run: split markers fail explicitly, not silently.
    for name in list(parts):
        if re.fullmatch(r'word/(document|header\d*|footer\d*)\.xml', name):
            tree = ET.fromstring(parts[name])
            for p in tree.findall('.//w:p', NS):
                texts = p.findall('.//w:t', NS)
                joined = ''.join(t.text or '' for t in texts)
                if '{{' in joined or '}}' in joined:
                    for t in texts:
                        t.text = replace_tokens(t.text or '', values, numbers)
                    require('{{' not in ''.join(t.text or '' for t in texts), 'Marcador fragmentado entre estilos.')
            parts[name] = serialize(tree, parts[name])
    # Strip author metadata from imported masters in generated copies only.
    if 'docProps/core.xml' in parts:
        core = ET.fromstring(parts['docProps/core.xml'])
        for node in list(core):
            if node.tag.rsplit('}', 1)[-1] in ('creator', 'lastModifiedBy', 'description', 'keywords'):
                core.remove(node)
        parts['docProps/core.xml'] = ET.tostring(core, encoding='utf-8', xml_declaration=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return out.getvalue(), resolved
