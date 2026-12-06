import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from device_service import label_printing
from device_service.discovery import ConnectionType, DiscoveredDevice
from device_service.label_layout import Label, LabelMedia
from device_service.print_capabilities import PrinterCapabilities

PAYLOAD = "wherehouse://identify/v1/idn_" + "a" * 24
OPERATION_ID = "ab" * 32
LABEL = Label(PAYLOAD, "Shelf A", "BIN-000001")
CAPABILITIES = PrinterCapabilities(
    LabelMedia(175.75, 85.04), frozenset({3, 60, 63}), {60: "EndOfPage"}, True
)
READY_QUEUE = """printer wherehouse-labels is idle. enabled since now
wherehouse-labels accepting requests since now
device for wherehouse-labels: ipp://printer.local/ipp/print
"""


@pytest.mark.parametrize("probe_result", [(1, ""), TimeoutError()])
def test_queue_probes_network_printer_before_accepting_jobs(monkeypatch, probe_result):
    run = AsyncMock(side_effect=[(0, READY_QUEUE), probe_result])
    monkeypatch.setattr(label_printing, "command", run)

    assert asyncio.run(label_printing.queue_capabilities()) == ("offline", None)
    assert run.await_args.args[:4] == ("ipptool", "-X", "-T", "3")
    assert run.await_args.args[4] == "ipp://printer.local/ipp/print"


@pytest.mark.parametrize("readiness", ["offline", "not_configured"])
def test_discovery_when_the_queue_cannot_print(monkeypatch, tmp_path, readiness):
    monkeypatch.setattr(
        label_printing, "queue_capabilities", AsyncMock(return_value=(readiness, None))
    )
    renderer = Mock()
    monkeypatch.setattr(label_printing, "render_pdf", renderer)
    devices = [
        DiscoveredDevice(
            "network", "Brother QL-820NWB", ConnectionType.Network, "Brother", "QL-820NWB"
        ),
        DiscoveredDevice("usb", "Brother QL-800", ConnectionType.Usb, "Brother", "QL-800"),
    ]
    scan = AsyncMock(return_value=devices)
    monkeypatch.setattr(label_printing.CupsDiscoveryProvider, "discover", scan)

    result = asyncio.run(label_printing.print_labels(OPERATION_ID, (LABEL,), tmp_path / "jobs.db"))
    assert result["status"] == readiness
    assert result["discoveryAvailable"]
    assert [device["id"] for device in result["devices"]] == ["network"]
    scan.assert_awaited_once()
    renderer.assert_not_called()


def test_retries_never_submit_twice(monkeypatch, tmp_path):
    monkeypatch.setattr(
        label_printing, "queue_capabilities", AsyncMock(return_value=("ready", CAPABILITIES))
    )
    renderer = Mock()
    monkeypatch.setattr(label_printing, "render_pdf", renderer)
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
        first = asyncio.create_task(label_printing.print_labels(OPERATION_ID, (LABEL,), ledger))
        await asyncio.wait_for(entered.wait(), 1)
        try:
            second = await label_printing.print_labels(OPERATION_ID, (LABEL,), ledger)
            assert second["status"] == "uncertain"
        finally:
            finish.set()
        assert (await first)["status"] == "queued"
        return await label_printing.print_labels(OPERATION_ID, (LABEL,), ledger)

    assert asyncio.run(run_prints()) == {"status": "queued", "jobId": "wherehouse-labels-208"}
    assert asyncio.run(
        label_printing.print_labels(OPERATION_ID, (Label(PAYLOAD[:-1] + "b"),), ledger)
    ) == {"status": "conflict"}
    assert asyncio.run(
        label_printing.print_labels(OPERATION_ID, (Label(PAYLOAD, compact=True),), ledger)
    ) == {"status": "conflict"}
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
    assert renderer.call_args.args[0] == (LABEL,)


def test_uncertain_cups_outcome_is_never_replayed(monkeypatch, tmp_path):
    monkeypatch.setattr(
        label_printing, "queue_capabilities", AsyncMock(return_value=("ready", CAPABILITIES))
    )
    monkeypatch.setattr(label_printing, "render_pdf", Mock())
    run = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(label_printing, "command", run)
    ledger = tmp_path / "jobs.db"

    for _ in range(2):
        assert asyncio.run(label_printing.print_labels(OPERATION_ID, (LABEL,), ledger)) == {
            "status": "uncertain"
        }
    run.assert_awaited_once()


def test_rejects_arbitrary_print_payload(tmp_path):
    ledger = tmp_path / "jobs.db"
    assert asyncio.run(
        label_printing.print_labels(OPERATION_ID, (Label("https://example.com"),), ledger)
    ) == {"status": "invalid"}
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
    monkeypatch.setattr(
        label_printing, "queue_capabilities", AsyncMock(return_value=("ready", CAPABILITIES))
    )
    render = Mock()
    monkeypatch.setattr(label_printing, "render_pdf", render)
    run = AsyncMock(return_value=(0, "request id is wherehouse-labels-209 (1 file)"))
    monkeypatch.setattr(label_printing, "command", run)
    payloads = (LABEL, Label(PAYLOAD[:-1] + "b", "Shelf B", "BIN-000002"))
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
    monkeypatch.setattr(
        label_printing, "queue_capabilities", AsyncMock(return_value=("ready", CAPABILITIES))
    )
    monkeypatch.setattr(label_printing, "raster_queue_ready", AsyncMock(side_effect=[False, True]))
    render = Mock()
    monkeypatch.setattr(label_printing, "render_raster_labels", render)
    run = AsyncMock(return_value=(0, "request id is wherehouse-labels-raster-210 (1 file)"))
    monkeypatch.setattr(label_printing, "command", run)
    payloads = (LABEL, Label(PAYLOAD[:-1] + "b", "Shelf B", "BIN-000002"))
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


def test_preview_uses_printable_media_without_submitting_a_job(monkeypatch):
    monkeypatch.setattr(
        label_printing, "queue_capabilities", AsyncMock(return_value=("ready", CAPABILITIES))
    )
    png = Mock(return_value=b"image")
    monkeypatch.setattr(label_printing, "preview_png", png)
    command = AsyncMock()
    monkeypatch.setattr(label_printing, "command", command)

    assert asyncio.run(label_printing.preview_label(LABEL)) == {
        "status": "ready",
        "png": "aW1hZ2U=",
    }
    png.assert_called_once_with(LABEL, CAPABILITIES.media)
    command.assert_not_called()


def test_generic_model_cannot_receive_brother_raster(monkeypatch, tmp_path):
    monkeypatch.setenv("WHEREHOUSE_LABEL_RASTER_STOCK", "62x30-roll")
    monkeypatch.setattr(
        label_printing,
        "queue_capabilities",
        AsyncMock(return_value=("ready", PrinterCapabilities(CAPABILITIES.media))),
    )
    command = AsyncMock()
    monkeypatch.setattr(label_printing, "command", command)

    assert asyncio.run(label_printing.preview_label(LABEL)) == {"status": "unavailable"}
    assert asyncio.run(
        label_printing.print_labels(OPERATION_ID, (LABEL,), tmp_path / "jobs.db")
    ) == {"status": "unavailable"}
    command.assert_not_called()


def test_selected_printer_drives_preview_and_submission_without_legacy_raster(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("WHEREHOUSE_LABEL_RASTER_STOCK", "62x30-roll")
    monkeypatch.setattr(label_printing, "selected_queue", lambda: "another-printer")
    capabilities = AsyncMock(return_value=("ready", CAPABILITIES))
    monkeypatch.setattr(label_printing, "queue_capabilities", capabilities)
    monkeypatch.setattr(label_printing, "preview_png", Mock(return_value=b"preview"))
    monkeypatch.setattr(label_printing, "render_pdf", Mock())
    command = AsyncMock(return_value=(0, "request id is another-printer-5 (1 file)"))
    monkeypatch.setattr(label_printing, "command", command)

    assert asyncio.run(label_printing.preview_label(LABEL))["status"] == "ready"
    result = asyncio.run(label_printing.print_labels(OPERATION_ID, (LABEL,), tmp_path / "ledger"))
    assert result == {"status": "queued", "jobId": "another-printer-5"}
    assert [args.args for args in capabilities.await_args_list] == [("another-printer",)] * 2
    assert command.await_args.args[4] == "another-printer"
    assert "raw" not in command.await_args.args
