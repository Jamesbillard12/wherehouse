import asyncio
import json

from app.application.printing.labels import LabelPrintResult


class ApplianceLabelPrinter:
    def __init__(self, path: str):
        self.path = path

    async def submit(self, operation_id: str, payload: str) -> LabelPrintResult:
        try:
            async with asyncio.timeout(13):
                reader, writer = await asyncio.open_unix_connection(self.path, limit=32 * 1024)
                try:
                    request = {"version": 1, "operationId": operation_id, "payload": payload}
                    writer.write(json.dumps(request).encode() + b"\n")
                    await writer.drain()
                    response = await reader.readline()
                finally:
                    writer.close()
        except (FileNotFoundError, ConnectionRefusedError, PermissionError):
            return LabelPrintResult("unavailable")
        except (OSError, TimeoutError, ValueError):
            return LabelPrintResult("uncertain")

        try:
            result = json.loads(response) if response.endswith(b"\n") else {}
        except ValueError:
            return LabelPrintResult("uncertain")
        if not isinstance(result, dict):
            return LabelPrintResult("uncertain")
        match result.get("status"):
            case "queued" if isinstance(result.get("jobId"), str):
                return LabelPrintResult("queued", job_id=result["jobId"])
            case ("offline" | "not_configured" | "unavailable") as status:
                devices = result.get("devices", [])
                names = (
                    tuple(
                        device["name"]
                        for device in devices
                        if isinstance(device, dict) and isinstance(device.get("name"), str)
                    )
                    if isinstance(devices, list)
                    else ()
                )
                return LabelPrintResult(
                    status,
                    devices=names,
                    discovery_available=result.get("discoveryAvailable") is True,
                )
            case "conflict":
                return LabelPrintResult("conflict")
            case _:
                return LabelPrintResult("uncertain")
