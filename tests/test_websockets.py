import uuid
import pytest
from unittest.mock import AsyncMock
from app.core.websocket import ConnectionManager, cricket_ws_manager, football_ws_manager


@pytest.mark.asyncio
async def test_websocket_connection_manager_lifecycle():
    """
    Tests ConnectionManager lifecycle:
    - Multiple client connections for a single match
    - Real-time broadcast to all connected clients
    - Clean disconnection and active connection cleanup
    - Fault tolerance: automatically disconnecting dead sockets on broadcast error
    """
    manager = ConnectionManager()
    match_id = uuid.uuid4()

    # Create mock WebSockets
    ws1 = AsyncMock()
    ws2 = AsyncMock()
    ws3 = AsyncMock()

    # 1. Connect client 1 & 2 to match
    await manager.connect(match_id, ws1)
    await manager.connect(match_id, ws2)

    assert ws1.accept.called
    assert ws2.accept.called
    assert len(manager.active_connections[match_id]) == 2

    # 2. Broadcast score update
    payload = {"match_id": str(match_id), "event": "WICKET", "runs": 142}
    await manager.broadcast_score(match_id, payload)

    ws1.send_json.assert_called_with(payload)
    ws2.send_json.assert_called_with(payload)

    # 3. Disconnect client 1
    manager.disconnect(match_id, ws1)
    assert len(manager.active_connections[match_id]) == 1
    assert manager.active_connections[match_id][0] == ws2

    # 4. Fault tolerance: ws3 raises error during send_json
    ws3.send_json.side_effect = ConnectionResetError("Client disconnected")
    await manager.connect(match_id, ws3)
    assert len(manager.active_connections[match_id]) == 2

    # Broadcasting should automatically remove the dead connection ws3
    await manager.broadcast_score(match_id, {"event": "BALL"})
    assert ws3 not in manager.active_connections[match_id]

    # 5. Disconnect remaining client -> match entry removed from active connections
    manager.disconnect(match_id, ws2)
    assert match_id not in manager.active_connections


@pytest.mark.asyncio
async def test_cricket_and_football_global_managers():
    """Verifies that cricket and football global singleton managers are properly instantiated."""
    c_match = uuid.uuid4()
    f_match = uuid.uuid4()

    c_ws = AsyncMock()
    f_ws = AsyncMock()

    await cricket_ws_manager.connect(c_match, c_ws)
    await football_ws_manager.connect(f_match, f_ws)

    assert c_ws in cricket_ws_manager.active_connections[c_match]
    assert f_ws in football_ws_manager.active_connections[f_match]

    cricket_ws_manager.disconnect(c_match, c_ws)
    football_ws_manager.disconnect(f_match, f_ws)

    assert c_match not in cricket_ws_manager.active_connections
    assert f_match not in football_ws_manager.active_connections
