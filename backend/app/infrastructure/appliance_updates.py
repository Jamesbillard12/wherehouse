from __future__ import annotations

import json
import socket
from pathlib import Path


class ApplianceUpdateClient:
    """Narrow transport to the privileged host updater."""

    def __init__(self, socket_path: str):
        self.socket_path = Path(socket_path)

    def request(self, operation: str, payload: dict | None = None) -> dict:
        allowed = {"status", "check", "install", "storage.status", "storage.setup", "storage.prepare",
                   "storage.migrate", "nas.enable", "nas.disable", "nas.quota.set", "remote_admin.status",
                   "remote_admin.enable", "remote_admin.disable", "update_policy.status",
                   "update_policy.set", "backup.schedule", "backup.schedule.set",
                   "printer.options", "printer.select", "restore.status", "restore.start",
                   "postgresql.status", "postgresql.check", "postgresql.install"}
        if operation not in allowed:
            raise ValueError("Unsupported appliance update operation")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout({"check": 65, "printer.options": 20, "printer.select": 20}.get(operation, 5))
            client.connect(str(self.socket_path))
            wire_request = operation if payload is None else json.dumps({"operation": operation, **payload})
            client.sendall((wire_request + "\n").encode())
            payload = b""
            while not payload.endswith(b"\n"):
                chunk = client.recv(65536)
                if not chunk:
                    break
                payload += chunk
        response = json.loads(payload)
        if not response.get("ok"):
            raise RuntimeError(response.get("error", "Appliance update operation failed"))
        return response["status"]
