import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from app.api.dependencies import Principal, get_current_principal
from app.api.v1.routes import system
from app.db.session import get_db_session
from app.models import WorkspaceRole

PATH = "/api/v1/system/printers/discovery"
PRINTER = {
    "id": "cups-printer-a",
    "name": "Brother QL-800",
    "connectionType": "Usb",
    "manufacturer": "Brother",
    "model": "QL-800",
}


@pytest.fixture
async def api():
    app = FastAPI()
    app.include_router(system.router, prefix="/api/v1")
    session = SimpleNamespace(scalar=AsyncMock())
    app.dependency_overrides[get_db_session] = lambda: session
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield app, session, client


async def test_printer_discovery_requires_auth_and_owner_access(api, monkeypatch):
    app, session, client = api
    read = AsyncMock()
    monkeypatch.setattr(system, "read_printer_discovery", read)
    assert (await client.get(PATH)).status_code == 401
    user = SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_current_principal] = lambda: Principal(user, "user_session")
    session.scalar.return_value = None
    assert (await client.get(PATH)).status_code == 403
    read.assert_not_awaited()


async def test_paired_device_requires_owner_membership_in_its_workspace(api, monkeypatch):
    app, session, client = api
    workspace_id = uuid4()
    user = SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        user, "device", device_workspace_id=workspace_id
    )
    session.scalar.return_value = SimpleNamespace(role=WorkspaceRole.BORROWER)
    read = AsyncMock(return_value={"status": "ok", "devices": [PRINTER]})
    monkeypatch.setattr(system, "read_printer_discovery", read)
    assert (await client.get(PATH)).status_code == 403
    read.assert_not_awaited()
    assert workspace_id in session.scalar.await_args.args[0].compile().params.values()
    session.scalar.return_value.role = WorkspaceRole.OWNER
    assert (await client.get(PATH)).json() == {"devices": [PRINTER]}


@pytest.mark.parametrize(
    ("payload", "status", "body"),
    [
        ({"status": "ok", "devices": [PRINTER]}, 200, {"devices": [PRINTER]}),
        ({"status": "ok", "devices": []}, 200, {"devices": []}),
        ({"status": "unavailable"}, 503, {"detail": "Printer discovery is unavailable"}),
        ({"status": "timeout"}, 504, {"detail": "Printer discovery timed out"}),
        ({"status": "ok", "devices": [{}]}, 503, {"detail": "Printer discovery is unavailable"}),
    ],
)
async def test_printer_discovery_socket_contract(api, monkeypatch, payload, status, body):
    app, session, client = api
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        SimpleNamespace(id=uuid4()), "user_session"
    )
    session.scalar.return_value = uuid4()
    socket_path = "/run/wherehouse/printers.sock"
    monkeypatch.setattr(
        system, "get_settings", lambda: SimpleNamespace(printer_discovery_socket=socket_path)
    )
    reader = asyncio.StreamReader()
    reader.feed_data(json.dumps(payload).encode() + b"\n")
    reader.feed_eof()
    writer = Mock()
    connect = AsyncMock(return_value=(reader, writer))
    monkeypatch.setattr(asyncio, "open_unix_connection", connect)

    response = await client.get(PATH)
    assert (response.status_code, response.json()) == (status, body)
    connect.assert_awaited_once_with(socket_path, limit=256 * 1024)
    writer.close.assert_called_once()
    connect.side_effect = FileNotFoundError
    assert (await client.get(PATH)).status_code == 503


async def test_printer_selection_is_owner_only_and_passes_an_id_to_the_host(api, monkeypatch):
    app, session, client = api
    path = "/api/v1/system/printers/selection"
    payload = {"printer_id": "queue:label-printer"}
    request = AsyncMock(return_value={"selectedId": payload["printer_id"]})
    monkeypatch.setattr(system, "appliance_request", request)

    assert (await client.put(path, json=payload)).status_code == 401
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        SimpleNamespace(id=uuid4()), "user_session"
    )
    session.scalar.return_value = None
    assert (await client.put(path, json=payload)).status_code == 403
    request.assert_not_awaited()

    session.scalar.return_value = uuid4()
    response = await client.put(path, json=payload)
    assert response.json() == {"selectedId": "queue:label-printer"}
    request.assert_awaited_once_with("printer.select", {"printerId": "queue:label-printer"})
