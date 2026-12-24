"""Serve the built React app and API together on one loopback-only Windows port."""

import logging
import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi.responses import FileResponse
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
logging.basicConfig(level=logging.INFO)

from .api.main import app  # noqa: E402


@app.get("/healthz")
@app.get("/api/healthz")
async def windows_health():
    return {"status": "ok", "application": "fintwit-web"}


class DashboardFiles(StaticFiles):
    async def get_response(self, path, scope):
        if path.startswith(("api/", "healthz")):
            raise HTTPException(404)
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or Path(path).suffix:
                raise
            return FileResponse(ROOT / "frontend" / "dist" / "index.html")


app.mount("/", DashboardFiles(directory=ROOT / "frontend" / "dist", html=True))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("FINTWIT_PORT", "8791")))
