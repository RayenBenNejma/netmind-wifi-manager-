import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import collector, services
from .api import api, public, websocket_endpoint
from .config import APP_NAME, VERSION
from .db import init_db, session_scope

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("netmind")

FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"


async def _bootstrap() -> None:
    services.rt.gateway = collector.default_gateway()
    services.rt.host_ip, services.rt.subnet = collector.host_ip_and_subnet()
    services.rt.wifi = collector.wifi_status()
    services.rt.link.sample()
    with session_scope() as db:
        cfg = services.get_router_config(db)
        if not cfg.host or cfg.host == "192.168.1.1":
            cfg.host = services.rt.gateway or cfg.host
    log.info("Host %s, gateway %s, subnet %s", services.rt.host_ip, services.rt.gateway, services.rt.subnet)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    await _bootstrap()
    tasks = [
        asyncio.create_task(services.throughput_loop()),
        asyncio.create_task(services.latency_loop()),
        asyncio.create_task(services.wifi_loop()),
        asyncio.create_task(services.router_loop()),
        asyncio.create_task(services.discovery_loop()),
        asyncio.create_task(services.threshold_loop()),
        asyncio.create_task(services.prune_loop()),
    ]
    from .automation import automation_loop

    tasks.append(asyncio.create_task(automation_loop()))
    log.info("%s %s started", APP_NAME, VERSION)
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title=APP_NAME, version=VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(public)
app.include_router(api)


@app.get("/api/health")
def health():
    return {"ok": True, "app": APP_NAME, "version": VERSION}


@app.websocket("/api/ws/live")
async def ws_live(websocket: WebSocket):
    token = websocket.query_params.get("token", "")
    await websocket_endpoint(websocket, token)


if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")


def run() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8760, reload=False)


if __name__ == "__main__":
    run()
