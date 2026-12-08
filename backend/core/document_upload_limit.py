"""Bound the multipart stream before the parser writes temporary files."""
from starlette.responses import Response
class DocumentUploadLimit:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope.get('path')!='/document-archive/upload':
            return await self.app(scope,receive,send)
        limit=10_100_000;total=0;chunks=[]
        while True:
            message=await receive()
            if message['type']=='http.disconnect':return
            total+=len(message.get('body',b''))
            if total>limit:
                return await Response('Archivo demasiado grande.',413,headers={'Cache-Control':'private, no-store'})(scope,receive,send)
            chunks.append(message)
            if not message.get('more_body',False):break
        async def replay():
            if chunks:return chunks.pop(0)
            return await receive()
        await self.app(scope,replay,send)
