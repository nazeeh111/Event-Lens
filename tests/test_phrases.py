import pytest

from eventlens.rules import Fact, Matcher, Rule, Timeline


@pytest.mark.parametrize(
    ("text", "lo", "hi"),
    [
        ("flash within two seconds after a tone", 1, 2000),
        ("a flash one second after a tone", 1000, 1000),
        ("tone followed within five seconds by a flash", 1, 5000),
        ("tone then flash between 500 ms and 2 seconds", 500, 2000),
        ("a tone between one and five seconds before a flash", 1000, 5000),
        ("tone then flash between 0.75 and 1.25 secs", 750, 1250),
    ],
)
def test_typed_range(text, lo, hi):
    rule = Rule.parse(text)
    assert [s.text for s in rule.steps] == ["tone", "flash"]
    assert (rule.min_ms, rule.within_ms) == (lo, hi)


def test_conflicting_timing_rejected_and_quoted_text_preserved():
    assert Rule.parse('"two seconds before a flash"').steps[0].text == "two seconds before a flash"
    with pytest.raises(ValueError):
        Rule.parse("tone then flash within two seconds within 5 seconds")
    with pytest.raises(ValueError):
        Rule.parse("flash between 3500 ms and 2 seconds after tone")


def test_quoted_connectors_are_exact_speech_or_text():
    rule = Rule.parse('"one then two" then text:"before or after" within 7 seconds without "do not"')
    assert [(s.lane, s.text) for s in rule.steps] == [
        ("speech", "one then two"),
        ("text", "before or after"),
    ]
    assert [s.text for s in rule.exclude] == ["do not"]
    assert Rule.parse("flash within 2500 ms after tone").within_ms == 2500
    assert Rule.parse('"tone then flash"').steps[0].lane == "speech"
    with pytest.raises(ValueError):
        Rule.parse('"open speech')
    assert Rule.parse("tone").steps[0].match(Fact("sound", "Dial tone", 0, 4000, 4000)) is None


def test_no_alert_for_repeated_audio_windows():
    m = Matcher(Rule.parse("sound:dog"))
    assert len(m.feed([Fact("sound", "Dog", 0, 4000, 4000)], 4000)) == 1
    assert not m.feed([Fact("sound", "Dog", 4000, 8000, 8000)], 8000)
    assert len(m.feed([Fact("sound", "Dog", 12000, 16000, 16000)], 16000)) == 1


def test_uncertain_final_step_requires_complete_exclusion_window():
    rule = Rule.parse('"hello" without flash')
    speech = Fact("speech", "hello", 0, 4000, 4000)
    for excluded in (True, False):
        timeline = Timeline(Matcher(rule))
        assert not timeline.advance([speech], 4000, 1500)
        rest = [Fact("visual", "flash", 3000, 3000, 3000)] if excluded else []
        matches = timeline.advance(rest, 4050, 4000)
        assert len(matches) == int(not excluded)
        if matches:
            assert matches[0].decision == 4050
    timeline = Timeline(Matcher(rule))
    assert not timeline.advance([speech], 4000, 1500)
    assert not timeline.advance([Fact("gap", "video", 2000, 4000, 4000)], 4000, 4000)
