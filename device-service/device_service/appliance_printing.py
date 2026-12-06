"""Serve one QR label request on the appliance's restricted print socket."""

import asyncio
import json
import socket
import sqlite3
from contextlib import suppress
from pathlib import Path

from .label_printing import MAX_LABELS, print_labels

LEDGER = Path("/var/lib/wherehouse-label-print/submissions.sqlite3")


def read_request(request: bytes) -> tuple[str, tuple[str, ...]]:
    body = json.loads(request)
    if not request.endswith(b"\n") or not isinstance(body, dict):
        raise ValueError("Invalid print request")
    if body.get("version") != 1 or not isinstance(body.get("operationId"), str):
        raise ValueError("Invalid print request header")
    fields = set(body)
    if fields == {"version", "operationId", "payload"} and isinstance(body["payload"], str):
        return body["operationId"], (body["payload"],)
    if fields == {"version", "operationId", "payloads"}:
        payloads = body["payloads"]
        if (
            isinstance(payloads, list)
            and 1 <= len(payloads) <= MAX_LABELS
            and all(isinstance(value, str) for value in payloads)
        ):
            return body["operationId"], tuple(payloads)
    raise ValueError("Invalid print request payload")


async def serve(connection: socket.socket) -> None:
    reader, writer = await asyncio.open_unix_connection(sock=connection, limit=4096)
    try:
        try:
            async with asyncio.timeout(2):
                request = await reader.readline()
            operation_id, payloads = read_request(request)
        except (TimeoutError, ValueError):
            result = {"status": "invalid"}
        else:
            # Once submitted, a browser disconnect must not interrupt the job or its record.
            try:
                result = await print_labels(operation_id, payloads, LEDGER)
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
