import pytest

from device_service.brother_cutting import CutSettings
from device_service.brother_raster import ROW_BYTES, encode_raster_job, raster_stock
from device_service.label_layout import Label


def test_default_cutting_commands_match_brother_reference():
    assert CutSettings().raster_commands() == bytes.fromhex("1b694d40 1b694101 1b694b08")
    assert CutSettings(every=3, at_end=False).raster_commands() == bytes.fromhex(
        "1b694d40 1b694103 1b694b00"
    )
    assert CutSettings(every=0, at_end=True).raster_commands() == bytes.fromhex("1b694d00 1b694b08")
    assert CutSettings(every=0, at_end=False).raster_commands() == bytes.fromhex(
        "1b694d00 1b694b00"
    )
    with pytest.raises(ValueError):
        CutSettings(every=256)


@pytest.mark.parametrize(
    ("name", "media", "margin"),
    [
        ("62x30-roll", "8e 0a 3e 00", "23 00"),
        ("29x90-die-cut", "8e 0b 1d 5a", "00 00"),
    ],
)
def test_single_label_has_correct_media_raster_rows_and_final_feed(name, media, margin):
    stock = raster_stock(name)
    page = bytes(stock.rows * ROW_BYTES)
    result = encode_raster_job([page], stock, CutSettings())
    expected = (
        bytes(400)
        + bytes.fromhex("1b40 1b696101 1b692101 1b697a " + media)
        + stock.rows.to_bytes(4, "little")
        + bytes.fromhex("0000 1b694d40 1b694101 1b694b08 1b6964 " + margin + " 4d00")
        + (bytes.fromhex("67005a") + bytes(ROW_BYTES)) * stock.rows
        + b"\x1a"
    )
    assert result == expected
    with pytest.raises(ValueError, match="stock"):
        encode_raster_job([page[:-1]], stock, CutSettings())


def test_multi_label_job_repeats_controls_and_feeds_only_after_last_page():
    stock = raster_stock("62x30-roll")
    page = bytes(stock.rows * ROW_BYTES)
    cutting = CutSettings(every=2, at_end=False)
    result = encode_raster_job([page, page, page], stock, cutting)
    media = bytes.fromhex("1b697a 8e0a3e00") + stock.rows.to_bytes(4, "little")
    assert result.count(cutting.raster_commands()) == 3
    assert result.count(media + b"\x00\x00") == 1
    assert result.count(media + b"\x01\x00") == 2
    assert result.count(b"\x0c") == 2
    assert result.count(b"\x1a") == 1
    assert result.endswith(b"\x1a")


def test_print_socket_accepts_the_old_single_payload_and_a_bounded_batch():
    from device_service.appliance_printing import read_request

    assert read_request(b'{"version":1,"operationId":"op","payload":"one"}\n') == (
        "op",
        (Label("one"),),
    )
    assert read_request(b'{"version":1,"operationId":"op","payloads":["one","two"]}\n') == (
        "op",
        (Label("one"), Label("two")),
    )
    with pytest.raises(ValueError):
        read_request(b'{"version":1,"operationId":"op","payloads":[]}\n')
    with pytest.raises(ValueError):
        read_request(b'{"version":1,"operationId":"op","payloads":["one",42]}\n')


def test_print_socket_accepts_authoritative_label_text_and_preview():
    from device_service.appliance_printing import read_request

    fields = b'"version":1,"payload":"one","name":"Shelf A","code":"BIN-001"'
    label = Label("one", "Shelf A", "BIN-001")
    assert read_request(b'{"operationId":"op",' + fields + b"}\n") == ("op", (label,))
    assert read_request(b'{"operation":"preview",' + fields + b"}\n") == (None, (label,))


def test_socket_accepts_compact_for_preview_and_print_only_on_structured_labels():
    from device_service.appliance_printing import read_request

    fields = b'"version":1,"payload":"one","name":"","code":"","format":"compact"'
    label = Label("one", compact=True)
    assert read_request(b'{"operationId":"op",' + fields + b"}\n") == ("op", (label,))
    assert read_request(b'{"operation":"preview",' + fields + b"}\n") == (None, (label,))
    with pytest.raises(ValueError):
        read_request(b'{"version":1,"operationId":"op","payloads":["one"],"format":"compact"}\n')
