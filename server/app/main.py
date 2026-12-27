from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI(
    title="TodoWiz",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.get("/healthz")
def healthz():
    return JSONResponse({"status": "ok"})


# Routers are mounted here by the coordinator as each
# workstream lands: app.auth.* (login, callbacks, /api/me),
# app.api.* (projects, tasks, subtasks, settings, sessions,
# admin). Static frontend is mounted last, after the API.
