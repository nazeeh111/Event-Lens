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
