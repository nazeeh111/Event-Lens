"""Exercise short clip and still example rules on encoded input, including decoys."""

from dataclasses import replace

from PIL import Image

from bench.rule_eval import clip_query, scores, select
from eventlens import media
from eventlens.live import replay
from eventlens.project import Project
from eventlens.rules import Rule
from eventlens.service import describe_image, example


def encode(path, colors):
    filters = ",".join(f"drawbox=c={c}:t=fill:enable='gte(t,{i})'" for i, c in enumerate(colors))
    media.encode(["-f", "lavfi", "-i", f"color=s=320x180:r=20:d={len(colors)}", "-vf", filters], path)
    return path


def test_clip_and_still_across_renamed_sequences(tmp_path):
    db = Project(tmp_path / "review")
    colors = ["red", "blue", "white", "green"]
    ref = encode(tmp_path / "clip.mp4", colors)
    good = encode(tmp_path / "original.mp4", ["black"] * 3 + colors + ["black"] * 3)
    decoy = encode(tmp_path / "decoy.mp4", ["black"] * 3 + colors[::-1] + ["black"] * 3)
    ids = [db.index(p, chunk_ms=1510) for p in (good, decoy)]
    probe = clip_query(db, good, 10000, {k: i for i, k in enumerate(ids)}, tmp_path / "excerpt.mp4")
    assert probe["observations"] == [[0, 3000, 6000]]
    definition = example(ref, 4000, 0, 4000)
    assert len(definition.steps) == 4
    db.save_rule(definition)
    rule = Rule.parse(db.rules()[0])
    on_disk = db.search(rule)
    assert on_disk["count"] == 1 and on_disk["matches"][0]["source"] == ids[0]
    assert on_disk["matches"][0]["id"] == replay(good, rule, source=ids[0])["events"][0]["id"]
    assert replay(decoy, rule, source=ids[1])["alerts"] == 0
    frame = describe_image(media.thumbnail(good, 4100))
    extra = tmp_path / "positive.png"
    Image.new("RGB", (24, 24), "green").save(extra)
    green = describe_image(extra.read_bytes())
    first = Rule.parse({"steps": [{"lane": "frame", "positive": [frame]}]})
    broad = replace(first, steps=(replace(first.steps[0], positive=(frame, green)),))
    veto = replace(broad, steps=(replace(broad.steps[0], negative=(green,)),))
    assert [db.search(r)["count"] for r in (first, broad, veto)] == [2, 4, 2]
    assert db.search(replace(rule, exclude=first.steps))["count"] == 0


def test_fresh_actions_require_disjoint_labels_and_support_at_both_points():
    lines = [
        "OLD11 1 3##left",
        "OLD11 5 6##right",
        "NEW11 8 10##right",
        "NEW11 1 4##left",
        "BAD11 0 5##overlapping",
        "BAD11 3 4##shorter",
        "XX111 1 3##same",
        "XX111 8 9##same.",
    ]
    assert select(lines, {"OLD11"}, count=1) == [
        ("NEW11", (3, 1000, 4000, "left"), (2, 8000, 10000, "right"))
    ]
    data = scores(
        [
            dict(
                cues=[[1000, 4000], [8000, 10000]],
                action=dict(saved=[[1000, 7900]], replay=[[1200, 8200]], same_ids=False),
                clip=dict(excerpt=[20, 130], observations=[[0, 1, 21], [1, 4, 5], [1, 8, 9]]),
            )
        ]
    )
    assert data["saved"]["tp"] == 1 and data["saved"]["supported_fraction"] == 0.0
    assert data["replay"]["supported_fraction"] == 1.0
    assert data["clip"]["precision"] == 0.5 and not data["clip"]["inside_excerpt"]
