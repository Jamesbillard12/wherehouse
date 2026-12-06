import asyncio
import json
import socket
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from device_service.appliance import serve
from device_service.cups import CupsDiscoveryProvider, parse_devices
from device_service.discovery import ConnectionType
from device_service.main import create_app

USB = """Device: uri = usb://Brother/QL-800?serial=USB123
        class = direct
        info = Brother QL-800
        make-and-model = Brother QL-800
        device-id = MFG:Brother;MDL:QL-800;
        location =
"""
NETWORK = """Device: uri = dnssd://Brother%20QL-820NWB._ipp._tcp.local./?uuid=339c5a00-28ba-41a3-81c3-fd39843e8465
        class = network
        info = Brother QL-820NWB
        make-and-model = Unknown
        device-id =
        location =
"""
BACKENDS = """Device: uri = socket
        class = network
Device: uri = file:///tmp/labels
        class = file
"""


def test_cups_discovery_preserves_wire_fields_and_filters(monkeypatch):
    process = Mock(
        returncode=0, communicate=AsyncMock(return_value=((USB + NETWORK).encode(), b""))
    )
    run = AsyncMock(return_value=process)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", run)

    with TestClient(create_app(CupsDiscoveryProvider())) as client:
        all_devices = client.get("/devices").json()
        assert client.get("/devices?ConnectionType=0").json() == [all_devices[0]]
        assert client.get("/devices?connectionType=Network").json() == [all_devices[1]]
    assert all_devices == [
        {
            "id": all_devices[0]["id"],
            "name": "Brother QL-800",
            "model": "QL-800",
            "manufacturer": "Brother",
            "connectionType": "Usb",
        },
        {
            "id": all_devices[1]["id"],
            "name": "Brother QL-820NWB",
            "model": "QL-820NWB",
            "manufacturer": "Brother",
            "connectionType": "Network",
        },
    ]
    args = run.await_args.args
    assert args[0] == "lpinfo"
    assert args[-2:] == ("-l", "-v")
    assert run.await_args.kwargs["env"]["LC_ALL"] == "C"


def test_ids_stay_stable_and_duplicate_announcements_collapse():
    original = {d.connection_type: d.id for d in parse_devices(USB + NETWORK)}
    assert len(original) == 2
    renamed = USB.replace("info = Brother QL-800", "info = Utility room")
    network_alias = NETWORK.replace("._ipp.", "._ipps.").replace("Brother%20", "Labels%20")
    devices = parse_devices(network_alias + renamed + USB + NETWORK + BACKENDS)
    assert len(devices) == 2
    assert {d.connection_type: d.id for d in devices} == original
    assert devices == parse_devices(USB + network_alias + NETWORK + renamed)
    assert len(parse_devices(USB + USB.replace("USB123", "USB456"))) == 2
    assert len(parse_devices(NETWORK + NETWORK.replace("339c5a00", "339c5a01"))) == 2


def test_dnssd_without_uuid_uses_the_service_instance():
    announcement = NETWORK.replace("?uuid=339c5a00-28ba-41a3-81c3-fd39843e8465", "")
    secure = announcement.replace("._ipp.", "._ipps.").replace("Brother", "brother")
    assert len(parse_devices(announcement + secure)) == 1
    assert parse_devices(announcement)[0].id == parse_devices(secure)[0].id


@pytest.mark.parametrize(("exit_code", "status", "output"), [(0, 200, BACKENDS), (1, 503, USB)])
def test_empty_and_unavailable_are_distinct(monkeypatch, exit_code, status, output):
    process = Mock(returncode=exit_code, communicate=AsyncMock(return_value=(output.encode(), b"")))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=process))
    with TestClient(create_app(CupsDiscoveryProvider())) as client:
        response = client.get("/devices")
        assert response.status_code == status
        assert response.content == (b"[]" if status == 200 else b"")
        assert client.get("/health").status_code == 200


def test_missing_cups_client_returns_503(monkeypatch):
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(side_effect=FileNotFoundError))
    with TestClient(create_app(CupsDiscoveryProvider())) as client:
        assert client.get("/devices").status_code == 503


def blocked_process(monkeypatch, started=None):
    process = Mock(returncode=None)

    async def communicate():
        if process.returncode is None:
            if started:
                started.set()
            await asyncio.Future()
        return b"", None

    process.communicate = AsyncMock(side_effect=communicate)
    process.kill = Mock(side_effect=lambda: setattr(process, "returncode", -9))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=process))
    return process


def test_timeout_kills_and_reaps_lpinfo(monkeypatch):
    process = blocked_process(monkeypatch)
    with TestClient(create_app(CupsDiscoveryProvider(timeout=0.01))) as client:
        assert client.get("/devices").status_code == 504
    process.kill.assert_called_once()
    assert process.communicate.await_count == 2


def test_socket_disconnect_kills_and_reaps_lpinfo(monkeypatch):
    async def run():
        started = asyncio.Event()
        process = blocked_process(monkeypatch, started)
        server, client = socket.socketpair()
        helper = asyncio.create_task(serve(server))
        await started.wait()
        client.close()
        await helper
        process.kill.assert_called_once()
        assert process.communicate.await_count == 2

    asyncio.run(asyncio.wait_for(run(), 2))


def test_appliance_socket_returns_only_public_fields(monkeypatch):
    process = Mock(returncode=0, communicate=AsyncMock(return_value=(USB.encode(), b"")))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=process))

    async def run():
        server, client = socket.socketpair()
        reader, writer = await asyncio.open_unix_connection(sock=client)
        try:
            helper = asyncio.create_task(serve(server))
            response = await reader.readline()
            await helper
            payload = json.loads(response)
            assert payload["status"] == "ok"
            assert payload["devices"][0]["connectionType"] == ConnectionType.Usb.name
            assert b"usb://" not in response and b"USB123" not in response
        finally:
            writer.close()
            await writer.wait_closed()

    asyncio.run(asyncio.wait_for(run(), 2))
