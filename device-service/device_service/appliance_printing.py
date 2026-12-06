"""Serve label preview and print requests on the appliance's restricted socket."""

import asyncio
import json
import socket
import sqlite3
from contextlib import suppress
from pathlib import Path

from .label_layout import Label
from .label_printing import MAX_LABELS, preview_label, print_labels

LEDGER = Path("/var/lib/wherehouse-label-print/submissions.sqlite3")


def read_request(request: bytes) -> tuple[str | None, tuple[Label, ...]]:
    body = json.loads(request)
    if not request.endswith(b"\n") or not isinstance(body, dict) or body.get("version") != 1:
        raise ValueError("Invalid print request")

    fields = set(body)
    compact = body.get("format") == "compact"
    if compact:
        fields.remove("format")
    label_fields = {"payload", "name", "code"}
    if (
        fields - label_fields in ({"version", "operationId"}, {"version", "operation"})
        and label_fields.issubset(fields)
        and all(isinstance(body[field], str) for field in label_fields)
    ):
        label = Label(body["payload"], body["name"], body["code"], compact)
        if body.get("operation") == "preview":
            return None, (label,)
        if isinstance(body.get("operationId"), str):
            return body["operationId"], (label,)

    if compact:
        raise ValueError("Compact format requires a single label request")
    operation_id = body.get("operationId")
    if isinstance(operation_id, str):
        if fields == {"version", "operationId", "payload"} and isinstance(body["payload"], str):
            return operation_id, (Label(body["payload"]),)
        if fields == {"version", "operationId", "payloads"}:
            payloads = body["payloads"]
            if (
                isinstance(payloads, list)
                and 1 <= len(payloads) <= MAX_LABELS
                and all(isinstance(value, str) for value in payloads)
            ):
                return operation_id, tuple(Label(payload) for payload in payloads)
    raise ValueError("Invalid print request payload")


async def serve(connection: socket.socket) -> None:
    reader, writer = await asyncio.open_unix_connection(sock=connection, limit=8192)
    try:
        try:
            async with asyncio.timeout(2):
                request = await reader.readline()
            operation_id, labels = read_request(request)
        except (TimeoutError, ValueError):
            result = {"status": "invalid"}
        else:
            # Once submitted, a browser disconnect must not interrupt the job or its record.
            try:
                if operation_id is None:
                    result = await preview_label(labels[0])
                else:
                    result = await print_labels(operation_id, labels, LEDGER)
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
