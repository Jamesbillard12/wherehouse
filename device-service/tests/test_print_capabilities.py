import plistlib

import pytest

from device_service.brother_cutting import CutSettings
from device_service.label_layout import POINTS_PER_MM
from device_service.print_capabilities import ipp_attributes, printer_capabilities

BROTHER_PPD = """*DefaultPageSize: Custom.62x30mm
*HWMargins: "8.59 8.59 8.59 8.59"
*CutMedia None: ""
*CutMedia EndOfPage: ""
*CutMedia EndOfJob: ""
"""
ROLL = {
    "media-size": {"x-dimension": 6200, "y-dimension": {"lower": 1270, "upper": 100000}},
    "media-left-margin": 154,
    "media-right-margin": 154,
    "media-bottom-margin": 303,
    "media-top-margin": 303,
}


def test_custom_queue_length_and_loaded_roll_margins_are_used_together():
    advertised = {
        "printer-make-and-model": "Brother QL-820NWB",
        "media-col-ready": ROLL,
        "finishings-supported": [3, 11, 60, 63],
    }
    response = plistlib.dumps({"Tests": [{"ResponseAttributes": [{}, advertised]}]}).decode()
    capabilities = printer_capabilities(BROTHER_PPD, ipp_attributes(response))
    assert capabilities.brother_raster
    assert capabilities.media.height / POINTS_PER_MM == pytest.approx(30)
    assert capabilities.media.printable_width / POINTS_PER_MM == pytest.approx(58.92)
    assert capabilities.cut_options(CutSettings()) == (
        "-o",
        "finishings=60",
        "-o",
        "CutMedia=EndOfPage",
    )
    assert capabilities.cut_options(CutSettings(0, True)) == (
        "-o",
        "finishings=63",
        "-o",
        "CutMedia=EndOfJob",
    )
    assert capabilities.cut_options(CutSettings(0, False)) == (
        "-o",
        "finishings=3",
        "-o",
        "CutMedia=None",
    )
    with pytest.raises(ValueError, match="raster"):
        capabilities.cut_options(CutSettings(2))


def test_generic_ipp_finishing_and_non_cutting_printers():
    die_cut = {**ROLL, "media-size": {"x-dimension": 2900, "y-dimension": 9000}}
    attributes = {"printer-make-and-model": "Example Thermal Printer", "media-col-default": die_cut}
    printer = printer_capabilities("", {**attributes, "finishings-supported": [3, 63]})
    assert not printer.brother_raster
    assert printer.media.width / POINTS_PER_MM == pytest.approx(29)
    assert printer.media.height / POINTS_PER_MM == pytest.approx(90)
    assert printer.cut_options(CutSettings()) == ("-o", "finishings=63")
    assert printer.cut_options(CutSettings(0, False)) == ("-o", "finishings=3")

    printer = printer_capabilities("", {**attributes, "finishings-supported": [3, 4]})
    assert printer.cut_options(CutSettings()) == ()


def test_ppd_only_usb_media_uses_driver_margins():
    ppd = """*DefaultPageSize: Stock
*PaperDimension Stock/Stock: "82.20 255.11"
*ImageableArea Stock/Stock: "6 9 76.20 246.11"
"""
    printer = printer_capabilities(ppd, {})
    assert printer.media.printable_width == pytest.approx(70.20)
    assert printer.media.printable_height == pytest.approx(237.11)
    assert printer.cut_options(CutSettings()) == ()
