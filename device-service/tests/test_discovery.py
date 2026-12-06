import asyncio
import logging

from fastapi.testclient import TestClient

from device_service.discovery import ConnectionType, DiscoveredDevice, FakeDiscoveryProvider
from device_service.main import create_app


def test_injected_provider_preserves_null_fields_and_sorts_by_name():
    class Provider:
        async def discover(self):
            return [
                DiscoveredDevice("z", "Zebra", ConnectionType.Usb, None, "Z1"),
                DiscoveredDevice("a", "Alpha", ConnectionType.Usb, "Example", None),
            ]

    with TestClient(create_app(Provider())) as client:
        devices = client.get("/devices?connectionType=Usb").json()
    assert [device["id"] for device in devices] == ["a", "z"]
    assert devices[0]["model"] is None
    assert devices[1]["manufacturer"] is None


def test_client_disconnect_cancels_discovery(caplog):
    async def simulate_disconnect():
        started = asyncio.Event()
        sent = []

        class Provider(FakeDiscoveryProvider):
            async def discover(self):
                started.set()
                return await super().discover()

        async def receive():
            await started.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        await asyncio.wait_for(
            create_app(Provider())(
                {
                    "type": "http",
                    "method": "GET",
                    "path": "/devices",
                    "query_string": b"",
                    "headers": [],
                },
                receive,
                send,
            ),
            timeout=2,
        )
        assert sent[0]["status"] == 499

    with caplog.at_level(logging.INFO, logger="uvicorn.error.wherehouse.discovery"):
        asyncio.run(simulate_disconnect())
    assert caplog.messages == [
        "Starting fake device discovery",
        "Fake device discovery was cancelled",
    ]
