"""Decode independently paced recordings and check evidence at the first divergence."""

import io

from PIL import Image

from eventlens import media
from eventlens.alignment import align, compare
from eventlens.analyze import descriptor
from eventlens.project import Project
from eventlens.rules import Fact


def record(path, first, second, color):
    vf = (
        f"drawbox=c={color}:t=fill:enable='gte(t,{first})',"
        f"drawbox=c=white:t=fill:enable='gte(t,{second})'"
    )
    media.encode(["-f", "lavfi", "-i", f"color=c=red:s=320x180:r=20:d={second + 4}", "-vf", vf], path)
    return path


def pixel(path, t):
    with Image.open(io.BytesIO(media.thumbnail(path, t))) as im:
        return im.getpixel((30, 30))


def test_speed_is_not_a_visual_change(tmp_path):
    db = Project(tmp_path / "desk")
    a = record(tmp_path / "reference.mp4", 3, 6, "blue")
    b = record(tmp_path / "slower.mp4", 5, 9, "blue")
    c = record(tmp_path / "altered.mp4", 5, 9, "yellow")
    first, second, changed = [db.index(path, chunk_ms=1880) for path in (a, b, c)]
    clean = compare(db, first, second)
    assert clean["path"] and clean["divergence"] is None
    variant = compare(db, first, changed)
    point = variant["divergence"]["first"]
    assert point["a"] == 3000 and point["b"] == 5000
    assert pixel(a, point["a"])[2] > 200 and pixel(c, point["b"])[2] < 50
    assert pixel(a, point["a"] - 100)[0] > 200 and pixel(c, point["b"] - 100)[0] > 200
    pairs = [(h["a"], h["b"]) for h in variant["path"]]
    assert all(x <= u and y <= v for (x, y), (u, v) in zip(pairs, pairs[1:]))
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)", (changed, "gap", "video", 0, 1000, 1000, 1, "")
        )
    assert not compare(db, first, changed)["path"]


def test_repeating_a_single_frame_is_not_a_supported_prefix():
    def frames(colors):
        return [
            Fact(
                "frame",
                "keyframe",
                i * 500,
                i * 500,
                i * 500,
                vector=descriptor(Image.new("RGB", (16, 12), color)),
            )
            for i, color in enumerate(colors)
        ]

    result = align(frames(["red"] + ["blue"] * 6), frames(["red"] * 5 + ["yellow"] * 6))
    assert result["divergence"] is None
    assert result["reason"] == "No shared prefix established"
