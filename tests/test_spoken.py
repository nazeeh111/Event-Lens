from bench.spoken import edit_distance, middle, scores, select


def test_exact_words_are_scored_once_per_source():
    assert select(["1-5-0000", "1-8-0001", "2-8-0001"], per_speaker=1)[-1] == "2-8-0001"
    assert middle("a b c d e".split()) == ["b", "c", "d"]
    assert middle(["hi"]) == ["hi"]
    assert edit_distance("one two three".split(), "one five three four".split()) == 2
    rows = [
        dict(id="1-5-0000", words=5, edits=2, single=[], joined=[0, 1], reference=[0], same_ids=True),
        dict(id="2-8-0001", words=5, edits=1, single=[1], joined=[1], reference=[1], same_ids=True),
    ]
    outcome = scores(rows)
    assert outcome["single"]["recall"] == 0.5
    assert outcome["joined"]["recall"] == 1
    assert outcome["joined"]["precision"] == 0.666667
    assert outcome["token_error_rate"] == 0.3
