import asyncio
import json
from dataclasses import asdict

from app.application.printing.labels import LabelContent, LabelPrintResult


class ApplianceLabelPrinter:
    def __init__(self, path: str):
        self.path = path

    async def request(self, body: dict) -> dict:
        async with asyncio.timeout(21):
            reader, writer = await asyncio.open_unix_connection(self.path, limit=256 * 1024)
            try:
                writer.write(json.dumps({"version": 1, **body}).encode() + b"\n")
                await writer.drain()
                response = await reader.readline()
            finally:
                writer.close()
        result = json.loads(response) if response.endswith(b"\n") else {}
        return result if isinstance(result, dict) else {}

    @staticmethod
    def label_fields(label: LabelContent) -> dict:
        fields = asdict(label)
        if label.format == "standard":
            del fields["format"]
        return fields

    async def preview(self, label: LabelContent) -> str | None:
        try:
            result = await self.request({"operation": "preview", **self.label_fields(label)})
        except (OSError, TimeoutError, ValueError):
            return None
        png = result.get("png")
        return png if result.get("status") == "ready" and isinstance(png, str) else None

    async def submit(self, operation_id: str, label: LabelContent) -> LabelPrintResult:
        try:
            result = await self.request({"operationId": operation_id, **self.label_fields(label)})
        except (FileNotFoundError, ConnectionRefusedError, PermissionError):
            return LabelPrintResult("unavailable")
        except (OSError, TimeoutError, ValueError):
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
            case "invalid":
                return LabelPrintResult("unavailable")
            case "conflict":
                return LabelPrintResult("conflict")
            case _:
                return LabelPrintResult("uncertain")
