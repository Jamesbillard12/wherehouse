# WhereHouse discovery service

This standalone FastAPI service defaults to simulated discovery of a USB Brother QL-800
and a network Brother QL-820NWB. The same discovery interface supports CUPS and
test doubles. Web and mobile account pairing uses the main backend's paired-device API.

From this directory, run the Python service with:

```sh
uv run --locked uvicorn device_service.main:app --port 5185
```

Or run `docker compose up --build --wait`. Both expose HTTP on loopback port 5185.
Use Uvicorn's certificate and key options if you need local TLS, for example at the
former development HTTPS port 7167. The container runs as an unprivileged user.

To use local CUPS, install its client tools, ensure your user can run `lpinfo -l -v`
against the configured scheduler, then set `WHEREHOUSE_DISCOVERY_PROVIDER=cups` when
launching Uvicorn. The optional Compose service accepts the same setting and needs an
explicitly provisioned, accessible scheduler to discover devices. On a Pi appliance,
use the authenticated main API [printer discovery endpoint](../docs/deployment/raspberry-pi.md#printer-discovery).

- `GET /health` returns `{"status":"healthy","service":"WhereHouse.DeviceService"}`.
- `GET /devices` returns discovered devices ordered by name. Each entry contains
  `id`, `name`, `connectionType`, `manufacturer`, and `model`.
- `GET /devices?connectionType=Usb` and `?connectionType=Network` filter discovery.
- CUPS mode reports hardware returned by `lpinfo -l -v`. Configured queues are listed
  separately by CUPS's `lpstat -v` command. Empty scans return `[]`. An unavailable
  scheduler returns HTTP 503, and a scan that exceeds the deadline returns HTTP 504.
- CUPS IDs are opaque. A USB ID uses its device URI's model path and serial when present.
  Network IDs prefer an advertised UUID and otherwise use the DNS-SD instance or reported
  endpoint. Changing an endpoint without a UUID can change the ID. Two identical USB units
  with no serial and the same CUPS URI cannot be distinguished.

Run `uv run --locked pytest` for the Python suite. To run the same HTTP contract
against either server or the container, set `WHEREHOUSE_DEVICE_TEST_URL` to its
base URL and run `uv run --locked pytest tests/test_contract.py`.

See the [migration audit and acceptance plan](../docs/development/python-device-migration.md).
