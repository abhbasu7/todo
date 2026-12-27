from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api import admin as admin_api
from .api import projects as projects_api
from .api import sessions_api as sessions_api
from .api import settings as settings_api
from .api import subtasks as subtasks_api
from .api import tasks as tasks_api
from .auth import _schema as auth_schema
from .auth import github as github_auth
from .auth import google as google_auth
from .auth import routes as auth_routes
from .db import get_engine
from .limits import install_limits
from .security_headers import install_security_headers

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(
    title="TodoWiz",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

install_limits(app)
install_security_headers(app)


@app.on_event("startup")
def _wire_auth_engine():
    # Auth keeps minimal table definitions of its own; point
    # them at the one application engine so auth and the API
    # share a single database connection pool.
    auth_schema.set_engine(get_engine())


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    # Contract: error bodies are flat {"error": code, "detail": ...}.
    if isinstance(exc.detail, dict) and "error" in exc.detail:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": "http_error", "detail": str(exc.detail)},
    )


@app.get("/healthz")
def healthz():
    return JSONResponse({"status": "ok"})


app.include_router(auth_routes.router)
app.include_router(google_auth.router)
app.include_router(github_auth.router)
app.include_router(projects_api.router)
app.include_router(tasks_api.router)
app.include_router(subtasks_api.router)
app.include_router(settings_api.router)
app.include_router(sessions_api.router)
app.include_router(admin_api.router)


@app.get("/privacy")
def privacy():
    return FileResponse(STATIC_DIR / "privacy.html")


@app.get("/terms")
def terms():
    return FileResponse(STATIC_DIR / "terms.html")


if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
