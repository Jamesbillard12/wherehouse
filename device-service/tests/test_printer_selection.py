import asyncio
from unittest.mock import AsyncMock

import pytest

from device_service import printer_selection as selection
from device_service.printer_preferences import selected_queue


def test_configured_usb_queue_can_be_selected_without_administering_cups(monkeypatch, tmp_path):
    usb = selection.PrinterOption(
        "queue:labels-usb", "USB labels", "usb://Brother/QL-800", "labels-usb"
    )
    monkeypatch.setattr(selection, "configured_printers", AsyncMock(return_value=[usb]))
    run = AsyncMock()
    monkeypatch.setattr(selection, "command", run)
    preference = tmp_path / "printer"

    assert asyncio.run(selection.select_printer(usb.id, preference)) == {"selectedId": usb.id}
    assert selected_queue(preference) == "labels-usb"
    assert preference.stat().st_mode & 0o777 == 0o644
    run.assert_not_called()


def test_network_selection_resolves_opaque_id_and_configures_driverless_queue(
    monkeypatch, tmp_path
):
    uri = "ipp://label-printer.local:631/ipp/print"
    printer = selection.PrinterOption("ipp:" + "a" * 64, "Label Printer", uri)
    monkeypatch.setattr(selection, "configured_printers", AsyncMock(return_value=[]))
    monkeypatch.setattr(selection, "network_printers", AsyncMock(return_value=[printer]))
    monkeypatch.setattr(
        selection,
        "ipp_attributes",
        lambda _: {
            "media-col-ready": {
                "media-type": "roll",
                "media-size": {
                    "x-dimension": 6200,
                    "y-dimension": {"lower": 1600, "upper": 100000},
                },
            },
        },
    )
    run = AsyncMock(side_effect=[(1, ""), (0, "ready"), (0, "")])
    monkeypatch.setattr(selection, "command", run)
    preference = tmp_path / "printer"
    queue = "wherehouse-labels-" + "a" * 16

    assert asyncio.run(selection.select_printer(printer.id, preference)) == {
        "selectedId": f"queue:{queue}"
    }
    assert selected_queue(preference) == queue
    arguments = run.await_args.args
    assert arguments[0] == "lpadmin"
    assert arguments[arguments.index("-v") + 1] == uri
    assert "everywhere" in arguments
    assert "printer-is-shared=false" in arguments
    assert "media-default=Custom.62x30mm" in arguments


def test_forged_id_never_reaches_printer_admin(monkeypatch, tmp_path):
    monkeypatch.setattr(selection, "configured_printers", AsyncMock(return_value=[]))
    monkeypatch.setattr(selection, "network_printers", AsyncMock(return_value=[]))
    run = AsyncMock()
    monkeypatch.setattr(selection, "command", run)
    preference = tmp_path / "printer"
    with pytest.raises(ValueError, match="available list"):
        asyncio.run(selection.select_printer("ipp://127.0.0.1/ipp/print", preference))
    with pytest.raises(ValueError, match="unavailable"):
        asyncio.run(selection.select_printer("ipp:" + "a" * 64, preference))
    assert not preference.exists()
    run.assert_not_called()


def test_network_listing_does_not_expose_uris_or_duplicate_configured_devices(monkeypatch):
    uri = "ipp://printer.local/ipp/print"
    configured = selection.PrinterOption(
        "queue:wherehouse-labels", "Label Printer", uri, "wherehouse-labels"
    )
    discovered = selection.PrinterOption("ipp:" + "a" * 64, "Label Printer", uri)
    monkeypatch.setattr(selection, "configured_printers", AsyncMock(return_value=[configured]))
    monkeypatch.setattr(selection, "network_printers", AsyncMock(return_value=[discovered]))
    monkeypatch.setattr(selection, "selected_queue", lambda: "wherehouse-labels")

    assert asyncio.run(selection.list_printers()) == {
        "selectedId": configured.id,
        "printers": [
            {
                "id": configured.id,
                "name": configured.name,
                "connectionType": "Network",
                "configured": True,
            }
        ],
        "discoveryAvailable": True,
    }
