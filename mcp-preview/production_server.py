"""2.0.0 composition: original authenticated member app + public picker.

The original member /mcp app is inherited unchanged from the frozen 1.3.5 image.
Only the existing public /catalog/mcp surface and dedicated picker routes expand.
"""
from contextlib import asynccontextmanager
import os
from starlette.applications import Starlette
from starlette.routing import Mount, Route
from app.mcp_server import app as member_app
import preview_server as picker

@asynccontextmanager
async def lifespan(app):
    async with member_app.router.lifespan_context(member_app):
        async with picker.app.router.lifespan_context(picker.app):
            yield

app=Starlette(lifespan=lifespan,routes=[
    *[route for route in picker.app.routes if isinstance(route,Route)],
    Mount('/catalog',app=picker.catalog_app),
    Mount('/',app=member_app),
])

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='0.0.0.0',port=int(os.environ.get('PORT','8001')),access_log=False)
