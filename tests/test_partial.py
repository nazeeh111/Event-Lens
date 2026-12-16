from eventlens import media
from eventlens.live import preview
from eventlens.project import Project, missing_channels
from eventlens.rules import Rule, pack_vector
from eventlens.service import Service


def test_search_existing_words_despite_missing_optional_models(tmp_path, monkeypatch):
    db = Project(tmp_path / "desk")
    path = tmp_path / "test.mp4"
    path.write_bytes(b"sample")
    monkeypatch.setattr(media, "probe", lambda path: dict(duration=4000, fps=20, audio=True))
    sid = db._prepare(path, "signal+speech")["id"]
    with db.connect() as conn:
        conn.execute("UPDATE sources SET complete=1,checkpoint=4000 WHERE id=?", (sid,))
        conn.execute(
            "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)",
            (sid, "speech", "green room", 0, 4000, 4000, 1, ""),
        )
    for q in [
        "green room",
        {"steps": [{"lane": "any", "text": "green room", "positive": [pack_vector([1, 0])]}]},
    ]:
        result = db.search(Rule.parse(q))
        assert result["count"] == 1 and not result["complete"]
        assert "scene" in result["sources"][0]["partial"]
        assert "unknown" in result["answer"]
    assert db.search(Rule.parse('"green room"'))["complete"]
    assert not preview(Rule.parse("green room"))["ready"]


def test_missing_query_encoder_cannot_veto_an_untyped_description():
    r = Rule.parse("flash without a green room")
    row = dict(audio=True, profile="signal+object+scene+sound+speech+text")
    assert "description encoder" in missing_channels(r, row)


def test_one_text_model_per_service_without_caching_inputs(tmp_path, monkeypatch):
    service = Service(tmp_path)
    service.models = ["scene"]
    started = []
    seen = []

    class Encoder:
        def __init__(self, channels):
            started.append(channels)

        def compile(self, rule):
            seen.append(rule.name)
            return rule

    monkeypatch.setattr("eventlens.service.models.Models", Encoder)
    for text in ("a green room", "the old house"):
        service.control("search", {"rule": text})
    assert seen == ["a green room", "the old house"]
    assert started == [["scene"]]
