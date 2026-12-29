"""Vercel entrypoint. Never expose the unauthenticated local SQLite service."""
import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
app = FastAPI(title='Personalized Manning',docs_url=None,redoc_url=None,openapi_url=None)
if os.getenv('MANNING_MODE')=='supabase' and os.getenv('SUPABASE_URL') and os.getenv('SUPABASE_PUBLISHABLE_KEY'):
    from backend.main import create_app
    app.mount('/',create_app(background=False))
else:
    @app.get('/api/health')
    def health():return {'status':'configuration_required','mode':'setup','database':'not connected','version':'0.4.1'}
    @app.api_route('/api/{path:path}',methods=['GET','POST','PUT','PATCH','DELETE'])
    def setup(path:str):return JSONResponse({'detail':'Connect and configure Supabase before using the hosted application'},status_code=503)
    if (Path(__file__).parent/'public').is_dir():
        app.mount('/',StaticFiles(directory=Path(__file__).parent/'public',html=True),name='web')
