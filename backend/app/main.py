import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.routers import (
    admin,
    bills,
    contracts,
    cross_references,
    executive_orders,
    guidance,
    health,
    interviews,
    judicial,
    jurisdictions,
    media,
    military,
    organizations,
    regulatory,
    search,
    stats,
    testimony,
    worker_health,
)
from app.websocket import ConnectionManager
from app.workers.scheduler import launch_scheduler, shutdown_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    manager = ConnectionManager()
    app.state.ws_manager = manager
    relay_task = asyncio.create_task(manager.relay_from_redis())
    await launch_scheduler()
    try:
        yield
    finally:
        shutdown_scheduler()
        relay_task.cancel()
        try:
            await relay_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Gov Dashboard API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin.router)
app.include_router(bills.router)
app.include_router(executive_orders.router)
app.include_router(regulatory.router)
app.include_router(guidance.router)
app.include_router(judicial.router)
app.include_router(media.router)
app.include_router(interviews.router)
app.include_router(jurisdictions.router)
app.include_router(organizations.router)
app.include_router(military.router)
app.include_router(contracts.router)
app.include_router(testimony.router)
app.include_router(stats.router)
app.include_router(search.router)
app.include_router(cross_references.router)
app.include_router(worker_health.router)
app.include_router(health.router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"status": "ok", "app": "Gov Dashboard"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    manager: ConnectionManager = app.state.ws_manager
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
