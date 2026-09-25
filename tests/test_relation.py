import pytest

import ears
import relation


def test_deep_refresh_is_version_driven_and_forceable(monkeypatch):
    """Catches drift from recomputing v1 caches or ignoring --force."""
    calls = []
    monkeypatch.setattr(ears.relation, "analyze", lambda data: calls.append(data) or {
        "relationVersion": 1, "sync": [], "chains": []})
    data = {}
    assert ears.refresh_cross_layer(data) is True
    assert ears.refresh_cross_layer(data) is False
    assert ears.refresh_cross_layer(data, force=True) is True
    assert len(calls) == 2


def test_relation_report_grows_inside_harmony_section(capsys):
    """Catches adding a new report chapter or placing relations after tension."""
    data = {
        "chordAnalysis": {
            "spans": [{"start": 0, "end": 20, "chord": "C"}],
            "sourceStats": {"both": .1},
        },
        "crossLayer": {"relationVersion": 1, "sync": [{
            "t": 10, "harmony": "解决", "dynamic": "渐强",
            "relation": "CONTRAST", "score": 1.0,
        }], "chains": []},
    }
    ears.print_motion_and_tension(data)
    output = capsys.readouterr().out
    assert "0:10 解决 + 力度仍上升 ｜ 关系：对抗" in output
    assert output.index("关系：对抗") < output.index("—— 地基 · 张力轮廓 ——")
    assert "跨层关系" not in output


def test_relation_lines_hidden_when_chords_unreadable(capsys):
    """和弦读不动时跨层关系跟着和声运动一起不印。"""
    data = {
        "chordAnalysis": {"spans": [{"start": 0, "end": 20, "chord": "?"}], "sourceStats": {}},
        "crossLayer": {"relationVersion": 1, "sync": [{
            "t": 10, "harmony": "解决", "dynamic": "渐强",
            "relation": "CONTRAST", "score": 1.0,
        }], "chains": []},
    }
    ears.print_motion_and_tension(data)
    assert "关系：对抗" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("state", "dynamic", "deceptive", "want_harmony"),
    [
        ("解决", "渐强", False, "解决"),
        ("强解决", "渐强", False, "强解决"),
        (None, "渐强", True, "虚假解决"),
        ("张力上升", "渐弱", False, "张力上升"),
        ("延宕", "渐弱", False, "延宕"),
    ],
)
def test_contrast_rule_table_rows_are_preserved(state, dynamic, deceptive, want_harmony):
    """Catches dropping any CONTRAST branch or treating it as a penalty."""
    data = {
        "harmonyMotion": {"states": [] if state is None else [
            {"start": 10, "end": 12, "state": state},
        ]},
        "expectation": {"deceptive": [{"t": 10, "pair": "V→vi"}] if deceptive else []},
        "tension": {"arcs": [{"start": 8, "end": 14, "type": dynamic, "deltaPct": 40}]},
    }

    result = relation.analyze(data)

    assert len(result["sync"]) == 1
    assert result["sync"][0]["relation"] == "CONTRAST"
    assert result["sync"][0]["harmony"] == want_harmony
    assert result["sync"][0]["dynamic"] == dynamic
    assert result["sync"][0]["score"] == 1.0


def test_unrelated_combinations_do_not_land_in_json():
    """Catches accidentally persisting an UNRELATED relation."""
    result = relation.analyze({
        "harmonyMotion": {"states": [{"start": 10, "end": 12, "state": "平稳"}]},
        "tension": {"arcs": [{"start": 8, "end": 14, "type": "渐强", "deltaPct": 40}]},
    })
    assert result["sync"] == []


def test_chain_grammar_includes_deceptive_middle_event():
    """Catches chains that skip the deceptive event between wait endpoints."""
    result = relation.analyze({
        "expectation": {
            "waits": [{"start": 95, "waitS": 50, "resolved": "强解决"}],
            "deceptive": [{"t": 135, "pair": "V→vi"}],
        },
        "harmonyMotion": {"states": [
            {"start": 95, "end": 105, "state": "延宕"},
            {"start": 145, "end": 150, "state": "强解决"},
        ]},
    })

    assert result["chains"] == [{
        "times": [95.0, 135.0, 145.0],
        "events": ["延宕", "虚假解决", "强解决"],
        "spanS": 50.0,
        "far": True,
        "paired": True,
        "score": 1.0,
    }]


def test_short_paired_wait_does_not_hide_later_deceptive_chain():
    """Catches the real-song shape where a short wait precedes the required long candidate."""
    result = relation.analyze({
        "expectation": {
            "waits": [{"start": 95, "waitS": .83, "resolved": "解决"}],
            "deceptive": [{"t": 135, "pair": "V→vi"}],
        },
        "harmonyMotion": {"states": [
            {"start": 95, "end": 95.83, "state": "延宕"},
            {"start": 95.83, "end": 100, "state": "解决"},
            {"start": 145, "end": 150, "state": "强解决"},
        ]},
    })

    assert any(chain["times"] == [95.0, 135.0, 145.0]
               and chain["events"] == ["延宕", "虚假解决", "强解决"]
               for chain in result["chains"])


def test_unpaired_delay_uses_first_later_resolution():
    """Catches imposing a span limit or choosing a later resolution."""
    result = relation.analyze({
        "harmonyMotion": {"states": [
            {"start": 2, "end": 6, "state": "延宕"},
            {"start": 20, "end": 24, "state": "解决"},
            {"start": 30, "end": 34, "state": "强解决"},
        ]},
    })
    assert result["chains"][0]["times"] == [2.0, 20.0]
    assert result["chains"][0]["events"] == ["延宕", "解决"]
    assert result["chains"][0]["spanS"] == 18.0
    assert result["chains"][0]["far"] is True
    assert result["chains"][0]["paired"] is False


def test_report_caps_sort_by_score_and_counts_omitted_json_rows():
    """Catches wrong caps, input-order selection, or hidden omission counts."""
    cross_layer = {
        "relationVersion": 1,
        "sync": [
            {"t": t, "harmony": "解决", "dynamic": "渐强", "relation": "CONTRAST", "score": score}
            for t, score in [(10, .1), (20, .9), (30, .8), (40, .7)]
        ],
        "chains": [
            {"times": [t, t + 9], "events": ["延宕", "解决"], "spanS": 9.0,
             "far": True, "paired": False, "score": score}
            for t, score in [(50, .1), (60, .9), (70, .8)]
        ],
    }

    lines = relation.report_lines(cross_layer)

    assert len(lines) == 5
    assert lines[0].startswith("0:20 ")
    assert lines[2].endswith("另 1 条入 json")
    assert lines[3].startswith("1:00 → 1:09 ")
    assert lines[4].endswith("另 1 条入 json")


def test_no_event_song_leaves_cross_layer_and_report_blank():
    """Catches invented evidence for an instrumental or missing harmony data."""
    result = relation.analyze({"stemTimeline": {}, "arrangement": {"events": []}})
    assert result == {"relationVersion": 1, "sync": [], "chains": []}
    assert relation.report_lines(result) == []
