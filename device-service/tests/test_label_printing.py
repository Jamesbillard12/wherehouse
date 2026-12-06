import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from device_service import label_printing
from device_service.discovery import ConnectionType, DiscoveredDevice

PAYLOAD = "wherehouse://identify/v1/idn_" + "a" * 24
OPERATION_ID = "ab" * 32
READY_QUEUE = """printer wherehouse-labels is idle. enabled since now
wherehouse-labels accepting requests since now
device for wherehouse-labels: ipp://printer.local/ipp/print
"""


@pytest.mark.parametrize("probe_result", [(1, ""), TimeoutError()])
def test_queue_probes_network_printer_before_accepting_jobs(monkeypatch, probe_result):
    run = AsyncMock(side_effect=[(0, READY_QUEUE), probe_result])
    monkeypatch.setattr(label_printing, "command", run)

    assert asyncio.run(label_printing.queue_readiness()) == "offline"
    assert run.await_args.args[:4] == ("ipptool", "-q", "-T", "3")
    assert run.await_args.args[4] == "ipp://printer.local/ipp/print"


@pytest.mark.parametrize("readiness", ["offline", "not_configured"])
def test_discovery_when_the_queue_cannot_print(monkeypatch, tmp_path, readiness):
    monkeypatch.setattr(label_printing, "queue_readiness", AsyncMock(return_value=readiness))
    renderer = Mock()
    monkeypatch.setattr(label_printing, "render_label", renderer)
    devices = [
        DiscoveredDevice(
            "network", "Brother QL-820NWB", ConnectionType.Network, "Brother", "QL-820NWB"
        ),
        DiscoveredDevice("usb", "Brother QL-800", ConnectionType.Usb, "Brother", "QL-800"),
    ]
    scan = AsyncMock(return_value=devices)
    monkeypatch.setattr(label_printing.CupsDiscoveryProvider, "discover", scan)

    result = asyncio.run(label_printing.print_label(OPERATION_ID, PAYLOAD, tmp_path / "jobs.db"))
    assert result["status"] == readiness
    assert result["discoveryAvailable"]
    assert [device["id"] for device in result["devices"]] == ["network"]
    scan.assert_awaited_once()
    renderer.assert_not_called()


def test_retries_never_submit_twice(monkeypatch, tmp_path):
    monkeypatch.setattr(label_printing, "queue_readiness", AsyncMock(return_value="ready"))
    renderer = Mock()
    monkeypatch.setattr(label_printing, "render_label", renderer)
    entered = asyncio.Event()
    finish = asyncio.Event()

    async def submit(*_args, **_kwargs):
        entered.set()
        await finish.wait()
        return 0, "request id is wherehouse-labels-208 (1 file)"

    run = AsyncMock(side_effect=submit)
    monkeypatch.setattr(label_printing, "command", run)
    ledger = tmp_path / "jobs.db"

    async def run_prints():
        first = asyncio.create_task(label_printing.print_label(OPERATION_ID, PAYLOAD, ledger))
        await asyncio.wait_for(entered.wait(), 1)
        try:
            second = await label_printing.print_label(OPERATION_ID, PAYLOAD, ledger)
            assert second["status"] == "uncertain"
        finally:
            finish.set()
        assert (await first)["status"] == "queued"
        return await label_printing.print_label(OPERATION_ID, PAYLOAD, ledger)

    assert asyncio.run(run_prints()) == {"status": "queued", "jobId": "wherehouse-labels-208"}
    assert asyncio.run(label_printing.print_label(OPERATION_ID, PAYLOAD[:-1] + "b", ledger)) == {
        "status": "conflict"
    }
    run.assert_awaited_once()
    assert run.await_args.args[:7] == (
        "lp",
        "-h",
        "/run/cups/cups.sock",
        "-d",
        "wherehouse-labels",
        "-n",
        "1",
    )
    assert renderer.call_args.args[0] == PAYLOAD


def test_uncertain_cups_outcome_is_never_replayed(monkeypatch, tmp_path):
    monkeypatch.setattr(label_printing, "queue_readiness", AsyncMock(return_value="ready"))
    monkeypatch.setattr(label_printing, "render_label", Mock())
    run = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(label_printing, "command", run)
    ledger = tmp_path / "jobs.db"

    for _ in range(2):
        assert asyncio.run(label_printing.print_label(OPERATION_ID, PAYLOAD, ledger)) == {
            "status": "uncertain"
        }
    run.assert_awaited_once()


def test_rejects_arbitrary_print_payload(tmp_path):
    ledger = tmp_path / "jobs.db"
    assert asyncio.run(label_printing.print_label(OPERATION_ID, "https://example.com", ledger)) == {
        "status": "invalid"
    }
    assert not ledger.exists()


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("socket://printer.local:9100", True),
        ("ipp://printer.local/ipp/print", False),
        ("socket://other-printer.local:9100", False),
        ("socket://printer.local:631", False),
    ],
)
def test_raw_queue_requires_same_printer_and_raw_network_protocol(monkeypatch, uri, expected):
    run = AsyncMock(return_value=(0, f"{READY_QUEUE}device for wherehouse-labels-raster: {uri}\n"))
    monkeypatch.setattr(label_printing, "command", run)
    assert asyncio.run(label_printing.raster_queue_ready()) is expected


def test_multi_label_pdf_requests_cut_after_each_page(monkeypatch, tmp_path):
    monkeypatch.setattr(label_printing, "queue_readiness", AsyncMock(return_value="ready"))
    render = Mock()
    monkeypatch.setattr(label_printing, "render_labels", render)
    run = AsyncMock(return_value=(0, "request id is wherehouse-labels-209 (1 file)"))
    monkeypatch.setattr(label_printing, "command", run)
    payloads = (PAYLOAD, PAYLOAD[:-1] + "b")
    result = asyncio.run(label_printing.print_labels(OPERATION_ID, payloads, tmp_path / "jobs.db"))
    assert result == {"status": "queued", "jobId": "wherehouse-labels-209"}
    assert render.call_args.args[0] == payloads
    assert run.await_args.args[-4:-1] == ("finishings=60", "-o", "CutMedia=EndOfPage")
    assert run.await_args.args[-1].endswith(".pdf")
    assert "raw" not in run.await_args.args


def test_raster_batch_submits_only_to_the_explicit_raw_queue(monkeypatch, tmp_path):
    monkeypatch.setenv("WHEREHOUSE_LABEL_RASTER_STOCK", "62x30-roll")
    monkeypatch.setenv("WHEREHOUSE_LABEL_CUT_EVERY", "2")
    monkeypatch.setenv("WHEREHOUSE_LABEL_CUT_AT_END", "0")
    monkeypatch.setattr(label_printing, "queue_readiness", AsyncMock(return_value="ready"))
    monkeypatch.setattr(label_printing, "raster_queue_ready", AsyncMock(side_effect=[False, True]))
    render = Mock()
    monkeypatch.setattr(label_printing, "render_raster_labels", render)
    run = AsyncMock(return_value=(0, "request id is wherehouse-labels-raster-210 (1 file)"))
    monkeypatch.setattr(label_printing, "command", run)
    payloads = (PAYLOAD, PAYLOAD[:-1] + "b")
    ledger = tmp_path / "jobs.db"

    assert asyncio.run(label_printing.print_labels(OPERATION_ID, payloads, ledger)) == {
        "status": "unavailable"
    }
    run.assert_not_called()
    render.assert_not_called()
    assert asyncio.run(label_printing.print_labels(OPERATION_ID, payloads, ledger)) == {
        "status": "queued",
        "jobId": "wherehouse-labels-raster-210",
    }
    assert run.await_args.args[3:5] == ("-d", "wherehouse-labels-raster")
    assert run.await_args.args[-3:-1] == ("-o", "raw")
    assert run.await_args.args[-1].endswith(".raster")
    assert render.call_args.args[3].raster_commands() == bytes.fromhex("1b694d40 1b694102 1b694b00")
