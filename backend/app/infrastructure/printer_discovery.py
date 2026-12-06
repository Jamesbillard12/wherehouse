import asyncio
import json


async def read_printer_discovery(path: str) -> dict:
    async with asyncio.timeout(15):
        reader, writer = await asyncio.open_unix_connection(path, limit=256 * 1024)
        try:
            response = await reader.readline()
            if not response.endswith(b"\n"):
                raise ValueError("Incomplete printer discovery response")
            payload = json.loads(response)
            if not isinstance(payload, dict):
                raise TypeError("Invalid printer discovery response")
            return payload
        finally:
            writer.close()
