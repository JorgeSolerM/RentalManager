"""Offline LibreOffice conversion, private per-job profile, no shell execution."""
import io
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from pypdf import PdfReader
from backend.services.document_docx import validate_docx
from backend.services.document_rules import require

LIMIT = 10_000_000
_slot = BoundedSemaphore(1)

def validate_pdf(raw):
    require(0 < len(raw) <= LIMIT and raw.startswith(b'%PDF-'), 'PDF no válido o demasiado grande.')
    try:
        reader = PdfReader(io.BytesIO(raw), strict=True)
        require(not reader.is_encrypted and 0 < len(reader.pages) <= 200, 'PDF cifrado o excesivo.')
        # Reject executable actions, embedded files and external launch targets.
        seen = set()
        def walk(obj, depth=0):
            require(depth < 100 and len(seen) < 50000, 'PDF demasiado complejo.')
            if hasattr(obj, 'get_object'): obj = obj.get_object()
            if id(obj) in seen: return
            seen.add(id(obj))
            if isinstance(obj, dict):
                require(not any(k in obj for k in ('/JavaScript','/JS','/AA','/EmbeddedFiles','/EF','/XFA','/RichMediaContent')), 'Contenido activo no admitido.')
                require(str(obj.get('/S','')) not in ('/Launch','/JavaScript','/SubmitForm','/ImportData','/GoToR'), 'Acción PDF no admitida.')
                for value in obj.values(): walk(value, depth+1)
            elif isinstance(obj, (list, tuple)):
                for value in obj: walk(value, depth+1)
        walk(reader.trailer)
    except ValueError: raise
    except Exception: raise ValueError('PDF dañado o no admitido.') from None

def convert(raw, private_directory):
    validate_docx(raw, template=False)
    executable = Path(os.environ.get('RM_DOCUMENT_SOFFICE', 'C:/Program Files/LibreOffice/program/soffice.com'))
    require(executable.is_absolute() and executable.is_file(), 'LibreOffice no disponible; el Word permanece conservado.')
    require(_slot.acquire(timeout=5), 'Conversor ocupado; vuelva a intentarlo.')
    try:
        with TemporaryDirectory(prefix='pdf-job-', dir=private_directory) as job:
            work = Path(job); source = work/'source.docx'; source.write_bytes(raw)
            profile = (work/'profile').as_uri()
            try:
                completed = subprocess.Popen([str(executable), '-env:UserInstallation='+profile, '--headless', '--nologo', '--nodefault', '--nofirststartwizard', '--convert-to', 'pdf:writer_pdf_Export', '--outdir', str(work), str(source)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                try:
                    completed.communicate(timeout=90)
                except subprocess.TimeoutExpired:
                    # Stop only the process tree created for this conversion job.
                    if os.name == 'nt':
                        subprocess.run(['taskkill','/PID',str(completed.pid),'/T','/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    else: completed.kill()
                    completed.communicate(timeout=10)
                    raise
            except (subprocess.TimeoutExpired, OSError):
                raise ValueError('No se pudo convertir el documento; el Word permanece conservado.') from None
            output = work/'source.pdf'
            require(completed.returncode == 0 and output.is_file(), 'Conversión PDF fallida; el Word permanece conservado.')
            result = output.read_bytes(); validate_pdf(result); return result
    finally: _slot.release()

