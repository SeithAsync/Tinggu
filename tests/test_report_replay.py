import contextlib
import io
from unittest import mock

import ears


def sample_data():
    return {
        "name": "试歌", "artist": "试唱", "duration": 300,
        "stemTimeline": {
            "vocals": [[10, 20]], "piano": [[91, 110]],
            "guitar": [[0, 300]], "drums": [[190, 210]],
            "bass": [], "other": [],
        },
        "harmonyMotion": {"states": [
            {"start": 135, "end": 145, "state": "延宕"},
            {"start": 145, "end": 150, "state": "解决"},
        ]},
        "expectation": {"deceptive": [{"t": 135, "pair": "V→VI"}], "loops": [
            {"text": "散", "n": 7, "spanS": [80, 140], "tensionPeakT": 135,
             "tensionClimb": 0.21},
        ]},
        "tension": {"arcs": [{"start": 135, "end": 160, "type": "上升", "deltaPct": 55}],
                    "peak": 135, "release": None},
        "voiceTexture": {"airiestLine": {"t": 80, "text": "散", "value": .4}},
        "timbreJourney": {"tracks": {"guitar": {"events": [
            {"start": 275, "end": 285, "feature": "centroidHz", "dir": "+", "magnitude": 2},
        ]}}},
        "voiceProfile": None,
    }


LYRICS = [(80, "散"), (135, "滑走"), (145, "落地")]


def test_screenplay_merges_encounter_and_never_spoils_delay():
    rows = ears.screenplay_lines(sample_data(), None, LYRICS, notes={})
    delay = next(row for row in rows if "延宕起" in row)
    assert "2:15 「滑走」" in delay
    assert "V→VI" in delay
    assert "张力顶点" in delay
    assert "后解决" not in delay
    assert "10.0s" not in delay
    assert any("2:15 悬起" in row for row in rows)


def test_loop_rows_have_lyric_anchor_and_iteration():
    rows = ears.screenplay_lines(sample_data(), None, LYRICS, notes={})
    assert any("「散」第1遍" in row for row in rows)
    assert any("第7遍" in row for row in rows)


def test_instrumental_uses_time_anchor_and_caps_at_24():
    data = sample_data()
    data["harmonyMotion"] = {"states": [
        {"start": second * 5, "end": second * 5 + 1, "state": "解决"}
        for second in range(30)
    ]}
    rows = ears.screenplay_lines(data, None, [], notes={})
    assert len(rows) <= 24
    assert all(row[0].isdigit() for row in rows)
    assert __import__("re").search(r"另 \d+ 拍入账$", rows[-1])


def test_report_falls_back_to_legacy_on_screenplay_error():
    stderr = io.StringIO()
    with mock.patch.object(ears, "print_screenplay", side_effect=ValueError("public")), \
            mock.patch.object(ears, "print_legacy_report") as legacy, \
            contextlib.redirect_stderr(stderr):
        ears.print_report(sample_data(), None, LYRICS)
    legacy.assert_called_once_with(sample_data(), None, LYRICS)
    assert stderr.getvalue() == "正片：渲染失败（ValueError），回落旧版报告\n"


def test_report_real_legacy_fallback_does_not_raise(tmp_path):
    with mock.patch.object(ears, "print_screenplay", side_effect=ValueError("public")):
        ears.print_report(sample_data(), tmp_path, LYRICS)


def test_opening_keeps_median_and_pool_axes_within_four_lines(tmp_path):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        ears.print_opening(sample_data(), tmp_path)
    assert len(output.getvalue().splitlines()) <= 4
    assert "质感中位" in output.getvalue()
    assert "声线坐标（池" in output.getvalue()


def test_color_reference_reports_m7_and_plain_minor():
    data = {"chordAnalysis": {"key": "D minor", "spans": [
        {"chord": "Bm7"}, {"chord": "Dm"},
    ]}}
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        ears.print_color_reference(data)
    assert "m7：" in output.getvalue()
    assert "小三：" in output.getvalue()


def test_deep_refresh_plan_invalidates_v1_lines_and_upstream_derivatives(tmp_path):
    data = {"deepVersion": 1, "notesVersion": ears.NOTES_VERSION,
            "chordsVersion": ears.CHORDS_VERSION, "motionVersion": 1,
            "tension": {}, "lineVersion": 1, "voiceTexture": {"textureVersion": 3},
            "expectation": {"expectVersion": 3}, "timbreJourney": {"timbreVersion": 1}}
    (tmp_path / "lines.json").write_text("{}")
    plan = ears._deep_refresh_plan(data, False, tmp_path / "lines.json")
    assert plan["lines"] is True
    assert plan["expectation"] is True


def test_screenplay_adds_at_most_two_lookback_rows():
    data = sample_data()
    data["_screenplayRows"] = [
        {"t": 10, "gapS": .2, "previousGapS": None, "accompStems": 1},
        {"t": 40, "gapS": .2, "previousGapS": .2, "accompStems": 3},
        {"t": 80, "gapS": .2, "previousGapS": .2, "accompStems": 4},
        {"t": 120, "gapS": .2, "previousGapS": .2, "accompStems": 5},
    ]
    looks = [event for event in ears._screenplay_events(data, notes={})
             if event["kind"] == "lookback"]
    assert len(looks) == 2
    assert looks[0]["text"] == "——此刻 3 件在场，开场时 1 件"


def test_vocal_entries_and_exits_are_both_events():
    texts = [event["text"] for event in ears._screenplay_events(sample_data(), notes={})]
    assert "人声进" in texts
    assert "人声退" in texts


def test_screenplay_translation_matches_ledger():
    data = sample_data()
    joined = "\n".join(ears.screenplay_lines(data, None, LYRICS, notes={}))
    for key, label in (("airiestLine", "最气"), ("roughestLine", "最毛"),
                       ("brightestLine", "最亮"), ("steadiestLine", "最稳")):
        line = (data.get("voiceTexture") or {}).get(key)
        if line and line.get("text") and label in joined:
            assert f"{label}「{line['text']}」" in joined
    qualified = [loop for loop in data["expectation"]["loops"]
                 if loop.get("dressDelta", 0) >= 2 or loop.get("loudDelta", 0) >= 3.0
                 or loop.get("tensionClimb", 0) >= 0.15]
    main = max(qualified, key=lambda item: item.get("n", 0))
    assert f"「{main['text'][:12]}」第1遍" in joined
