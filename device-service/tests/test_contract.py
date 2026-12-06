"""HTTP contract shared by the legacy and Python device services."""

import os

import httpx
import pytest

DEVICES = [
    {
        "id": "network-brother-1",
        "name": "Attic Printer",
        "connectionType": "Network",
        "manufacturer": "Brother",
        "model": "QL-820NWB",
    },
    {
        "id": "usb-brother-1",
        "name": "Garage Printer",
        "connectionType": "Usb",
        "manufacturer": "Brother",
        "model": "QL-800",
    },
]


@pytest.fixture
def client():
    if url := os.environ.get("WHEREHOUSE_DEVICE_TEST_URL"):
        with httpx.Client(base_url=url) as client:
            yield client
    else:
        from fastapi.testclient import TestClient

        from device_service.main import app

        with TestClient(app) as client:
            yield client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "service": "WhereHouse.DeviceService"}


@pytest.mark.parametrize(
    ("query", "indices"),
    [
        ("", [0, 1]),
        ("?connectionType=Usb", [1]),
        ("?connectionType=Network", [0]),
        ("?ConnectionType=Usb", [1]),
        ("?connectionType=0", [1]),
        ("?connectionType=1", [0]),
        ("?connectionType=2", []),
        ("?connectionType=Usb,Network", [0]),
        ("?connectionType=Usb&connectionType=Network", [0]),
    ],
)
def test_devices(client, query, indices):
    response = client.get(f"/devices{query}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json; charset=utf-8"
    assert response.json() == [DEVICES[i] for i in indices]


@pytest.mark.parametrize("value", ["bluetooth", "NETWORK", "usb", "", "2147483648"])
def test_invalid_filter_is_bad_request(client, value):
    response = client.get("/devices", params={"connectionType": value})
    assert response.status_code == 400


def test_endpoint_matching(client):
    response = client.get("/HEALTH/")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_missing_route(client):
    response = client.get("/missing")
    assert (response.status_code, response.content) == (404, b"")


def test_unsupported_method(client):
    response = client.post("/devices")
    assert (response.status_code, response.content) == (405, b"")
    assert response.headers["allow"] == "GET"
