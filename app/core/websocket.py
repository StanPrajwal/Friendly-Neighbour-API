import uuid
from typing import Dict, List
from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        # match_id -> list of active WebSockets
        self.active_connections: Dict[uuid.UUID, List[WebSocket]] = {}

    async def connect(self, match_id: uuid.UUID, websocket: WebSocket):
        await websocket.accept()
        if match_id not in self.active_connections:
            self.active_connections[match_id] = []
        self.active_connections[match_id].append(websocket)

    def disconnect(self, match_id: uuid.UUID, websocket: WebSocket):
        if match_id in self.active_connections:
            if websocket in self.active_connections[match_id]:
                self.active_connections[match_id].remove(websocket)
            if not self.active_connections[match_id]:
                del self.active_connections[match_id]

    async def broadcast_score(self, match_id: uuid.UUID, message: dict):
        if match_id in self.active_connections:
            # Copy list to prevent mutation during iteration
            for connection in list(self.active_connections[match_id]):
                try:
                    await connection.send_json(message)
                except Exception:
                    self.disconnect(match_id, connection)


class CricketConnectionManager(ConnectionManager):
    pass


class FootballConnectionManager(ConnectionManager):
    pass


cricket_ws_manager = CricketConnectionManager()
football_ws_manager = FootballConnectionManager()
