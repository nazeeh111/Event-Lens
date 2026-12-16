import pytest

from eventlens import media
from eventlens.rules import pack_vector
from eventlens.service import Service


def test_extracted_citations_have_replayable_support(tmp_path, monkeypatch):
    app = Service(tmp_path / "data")
    app.models = []
    path = tmp_path / "run.mp4"
    path.write_bytes(b"fixture")
    monkeypatch.setattr(media, "probe", lambda path: dict(duration=12000, audio=True, fps=20))
    project = app.project
    sid = project._prepare(path, "signal+speech+text+scene")["id"]
    with project.connect() as db:
        db.execute("UPDATE sources SET checkpoint=12000,complete=1 WHERE id=?", (sid,))
        for lane, text, start, end in (
            ("visual", "flash", 2300, 2300),
            ("sound", "tone", 1300, 1350),
            ("speech", "The room is ready", 0, 4000),
            ("text", "EXIT", 3200, 3200),
            ("text", "Far away", 8100, 8100),
        ):
            db.execute(
                "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)", (sid, lane, text, start, end, end, 1, "")
            )
        for i, vec in enumerate(([0.1, 0.9], [1, 0], [1, 0], [0.1, 0.9])):
            db.execute(
                "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)",
                (sid, "scene", "frame", 1000 * i, 1000 * i, 1000 * i, 1, pack_vector(vec)),
            )

    def ask(q):
        return app.control("ask", dict(rule="tone then flash", question=q))

    why = ask("Why did it match?")
    assert [c["text"] for c in why["citations"]] == ["tone", "flash"]
    assert ask("How many?")["count"] == 1
    assert ask("What was said?")["citations"][0]["text"] == "The room is ready"
    words = ask("What was on screen?")
    assert [c["text"] for c in words["citations"]] == ["EXIT"]
    assert ask("Which words were on screen?")["citations"] == words["citations"]
    assert ask("What sounds were heard?")["citations"][0]["text"] == "tone"
    assert words["citations"][0]["play_to"] == 5000
    assert not ask("What objects were visible?")["complete"]
    with pytest.raises(ValueError):
        ask("Invent a story")
    items = app.control(
        "candidates",
        dict(rule={"steps": [dict(lane="scene", text="red", positive=[pack_vector([1, 0])])]}),
    )
    assert [(r["start"], r["end"]) for r in items] == [(1000, 3000)]
    path.write_bytes(b"replaced")
    assert not ask("When was the first?")["citations"]


def test_visual_suggestions_rank_an_entire_collection_and_preserve_source_peaks(tmp_path, monkeypatch):
    import math

    app = Service(tmp_path / "index")
    app.models = []
    monkeypatch.setattr(media, "probe", lambda p: dict(duration=8000, audio=False, fps=20))
    ids = []
    for label, high in [("first", 0.4), ("second", 0.8)]:
        file = tmp_path / (label + ".mp4")
        file.write_bytes(label.encode())
        sid = app.project._prepare(file, "signal+scene")["id"]
        ids.append(sid)
        with app.project.connect() as conn:
            conn.execute("UPDATE sources SET complete=1,checkpoint=8000 WHERE id=?", (sid,))
            for i in range(8):
                t = i * 1000
                x = high if i in (1, 3, 6) else 0.05
                vec = pack_vector([x, math.sqrt(1 - x * x)])
                conn.execute(
                    "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)", (sid, "scene", "frame", t, t, t, 1, vec)
                )
    payload = dict(
        rule=dict(
            steps=[dict(lane="scene", text="one cue", positive=[pack_vector([1, 0])], threshold=1)]
        )
    )
    assert app.control("search", payload)["count"] == 0
    moments = app.control("candidates", payload)
    assert [r["source"] for r in moments] == ids[::-1]
    assert [r["rank"] for r in moments] == [1, 2]
    assert all(
        r["end"] - r["start"] == 3000 and r["start"] <= r["evidence"][0]["start"] < r["end"]
        for r in moments
    )
    peaks = app.control("candidates", dict(payload, mode="peaks"))
    assert [p["source"] for p in peaks] == [ids[1]] * 3 + [ids[0]] * 3
    assert [p["source_rank"] for p in peaks] == [1, 2, 3] * 2
    with pytest.raises(ValueError):
        app.control("candidates", dict(payload, mode="unknown"))
    assert len(app.control("candidates", dict(payload, source=ids[0]))) == 1
    (tmp_path / "second.mp4").write_bytes(b"changed")
    assert len(app.control("candidates", payload)) == 1
    app.shutdown()
