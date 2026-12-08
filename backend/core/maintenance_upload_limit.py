"""Bound private maintenance upload streams, including chunked requests."""
import re
from backend.core.document_upload_limit import DocumentUploadLimit
class MaintenanceUploadLimit(DocumentUploadLimit):
 async def __call__(self,scope,receive,send):
  if scope['type']=='http' and re.fullmatch(r'/maintenance/issues/[0-9]+/attachments',scope.get('path','')):
   original=self.app
   # Reuse the bounded reader without changing the route seen by the application.
   async def app(_,receive,send):return await original(scope,receive,send)
   await DocumentUploadLimit(app)({**scope,'path':'/document-archive/upload'},receive,send)
  else:await self.app(scope,receive,send)
