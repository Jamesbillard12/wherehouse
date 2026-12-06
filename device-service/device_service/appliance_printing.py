"""Serve one QR label request on the appliance's restricted print socket."""

import asyncio
import json
import socket
import sqlite3
from contextlib import suppress
from pathlib import Path

from .label_printing import print_label

LEDGER = Path("/var/lib/wherehouse-label-print/submissions.sqlite3")


async def serve(connection: socket.socket) -> None:
    reader, writer = await asyncio.open_unix_connection(sock=connection, limit=1024)
    try:
        try:
            async with asyncio.timeout(2):
                request = await reader.readline()
            body = json.loads(request)
            if (
                not request.endswith(b"\n")
                or not isinstance(body, dict)
                or set(body) != {"version", "operationId", "payload"}
                or body["version"] != 1
                or not isinstance(body["operationId"], str)
                or not isinstance(body["payload"], str)
            ):
                raise ValueError("Invalid print request")
        except (TimeoutError, ValueError):
            result = {"status": "invalid"}
        else:
            # Once submitted, a browser disconnect must not interrupt the job or its record.
            try:
                result = await print_label(body["operationId"], body["payload"], LEDGER)
            except (OSError, TimeoutError, ImportError, sqlite3.Error, ValueError):
                result = {"status": "unavailable"}

        writer.write(json.dumps(result).encode() + b"\n")
        await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()
        with suppress(ConnectionError):
            await writer.wait_closed()


if __name__ == "__main__":
    with socket.socket(fileno=0) as connection:
        asyncio.run(serve(connection))
