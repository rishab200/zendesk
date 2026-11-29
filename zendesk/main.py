from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from api.db import router as db_router
from api.export import router as export_router
from api.metrics import router as metrics_router

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DASHBOARD_FILE = STATIC_DIR / "dashboard.html"

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(metrics_router)
app.include_router(export_router)
app.include_router(db_router)

@app.get("/")
def dashboard_page():
    return FileResponse(DASHBOARD_FILE)
