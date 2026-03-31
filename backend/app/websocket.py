import asyncio
import json
from typing import Any

import redis.asyncio as redis
from fastapi import WebSocket

from app.config import settings


class ConnectionManager:
    """WebSocket connections with Redis pub/sub for cross-process fan-out."""

    def __init__(
        self,
        redis_url: str | None = None,
        channel: str = "govdashboard:ws",
    ) -> None:
        self._redis_url = redis_url or settings.redis_url
        self._channel = channel
        self.active_connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.active_connections.discard(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Publish JSON to Redis; local clients receive via `relay_from_redis`."""
        payload = json.dumps(message)
        async with redis.from_url(self._redis_url) as client:
            await client.publish(self._channel, payload)

    async def relay_from_redis(self) -> None:
        """Subscribe to the broadcast channel and fan out to local WebSocket connections."""
        async with redis.from_url(self._redis_url) as client:
            pubsub = client.pubsub()
            await pubsub.subscribe(self._channel)
            try:
                async for raw in pubsub.listen():
                    if raw is None or raw.get("type") != "message":
                        continue
                    data = raw.get("data")
                    if isinstance(data, bytes):
                        text = data.decode("utf-8")
                    else:
                        text = str(data)
                    for connection in list(self.active_connections):
                        try:
                            await connection.send_text(text)
                        except Exception:
                            self.active_connections.discard(connection)
            except asyncio.CancelledError:
                await pubsub.unsubscribe(self._channel)
                raise
