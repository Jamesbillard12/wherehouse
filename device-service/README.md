# WhereHouse discovery service

This is a standalone FastAPI service. It simulates discovery of a USB Brother QL-800
and a network Brother QL-820NWB. The discovery provider handles the simulation and
can be substituted in tests. The web and mobile clients use the main backend for
account pairing and paired devices.

From this directory, run the Python service with:

```sh
uv run --locked uvicorn device_service.main:app --port 5185
```

Or run `docker compose up --build --wait`. Both expose HTTP on loopback port 5185.
Use Uvicorn's certificate and key options if you need local TLS, for example at the
former development HTTPS port 7167. The container runs as an unprivileged user and
does not mount hardware or host resources.

- `GET /health` returns `{"status":"healthy","service":"WhereHouse.DeviceService"}`.
- `GET /devices` returns fake devices ordered by name. Each entry contains
  `id`, `name`, `connectionType`, `manufacturer`, and `model`.
- `GET /devices?connectionType=Usb` and `?connectionType=Network` filter discovery.

Run `uv run --locked pytest` for the Python suite. To run the same HTTP contract
against either server or the container, set `WHEREHOUSE_DEVICE_TEST_URL` to its
base URL and run `uv run --locked pytest tests/test_contract.py`.

See the [migration audit and acceptance plan](../docs/development/python-device-migration.md).
