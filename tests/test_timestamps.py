"""Keep the earliest source samples across short PTS overlaps, including chunk edges."""

import pytest

from eventlens import media


def audio(monkeypatch, sources):
    monkeypatch.setattr(media, "_raw", lambda *args: iter(sources))
    return list(media._audio("input", 0))


def test_real_fractional_packet_overlap(monkeypatch):
    # 1,267 samples cover 79.1875 ms. The next 372 samples start at 67 ms.
    first = bytes([1, 0]) * 1267
    later = bytes([2, 0]) * 372
    packets = audio(monkeypatch, [(0, first), (67, later)])
    assert [(p.start, p.ready) for p in packets] == [(0, 50), (50, 90)]
    assert b"".join(p.data for p in packets) == first + later[195 * 2 :]


def test_duplicate_and_overlaps_cannot_rewrite_history(monkeypatch):
    one = bytes([1, 0]) * 800
    two = bytes([2, 0]) * 800
    packets = audio(monkeypatch, [(0, one), (0, two), (40, two), (90, one), (300, two)])
    assert [(p.start, p.ready) for p in packets] == [(0, 50), (50, 100), (100, 140), (300, 350)]
    assert b"".join(p.data for p in packets) == one + two[320:] + one + two


def test_major_timestamp_reset_is_not_a_valid_stream(monkeypatch):
    with pytest.raises(ValueError, match="250 ms"):
        audio(monkeypatch, [(0, bytes(32000)), (0, bytes(1600))])
