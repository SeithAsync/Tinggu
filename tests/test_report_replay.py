import contextlib
import io
import json
import pathlib
import re
import tempfile
import unittest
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
        "chordAnalysis": {
            "spans": [{"start": 0, "end": 300, "chord": "C"}],
            "sourceStats": {"both": .1, "root-agree": 0},
        },
    }


LYRICS = [(80, "散"), (135, "滑走"), (145, "落地")]


class ReportReplayTests(unittest.TestCase):
    def setUp(self):
        self.data = sample_data()
        self.lyrics = list(LYRICS)

    def test_screenplay_merges_encounter_and_never_spoils_delay(self):
        rows = ears.screenplay_lines(self.data, None, self.lyrics)
        delay = next(row for row in rows if "延宕起" in row)
        self.assertIn("2:15 「滑走」", delay)
        self.assertIn("V→VI", delay)
        self.assertIn("张力曲线最高", delay)
        self.assertNotIn("10", delay)
        self.assertNotIn("后解决", delay)
        self.assertNotIn("10.0s", delay)
        resolved = next(row for row in rows if "悬起" in row)
        self.assertIn("2:15 悬起", resolved)

    def test_loop_rows_have_lyric_anchor_and_iteration(self):
        rows = ears.screenplay_lines(self.data, None, self.lyrics)
        self.assertTrue(any("「散」第1遍" in row for row in rows))
        self.assertTrue(any("第7遍" in row for row in rows))

    def test_instrumental_uses_time_anchor_and_caps_at_24(self):
        data = dict(self.data)
        data["harmonyMotion"] = {"states": [
            {"start": second * 5, "end": second * 5 + 1, "state": "解决"}
            for second in range(30)
        ]}
        rows = ears.screenplay_lines(data, None, [])
        self.assertLessEqual(len(rows), 24)
        self.assertTrue(all(row[0].isdigit() for row in rows))
        self.assertRegex(rows[-1], r"另 \d+ 拍入账$")

    def test_report_falls_back_to_legacy_on_screenplay_error(self):
        stderr = io.StringIO()
        with mock.patch.object(ears, "print_screenplay", side_effect=ValueError("public")), \
                mock.patch.object(ears, "print_legacy_report") as legacy, \
                contextlib.redirect_stderr(stderr):
            ears.print_report(self.data, None, self.lyrics)
        legacy.assert_called_once_with(self.data, None, self.lyrics)
        self.assertEqual(stderr.getvalue(), "正片：渲染失败（ValueError），回落旧版报告\n")

    def test_report_real_legacy_fallback_does_not_raise(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ears, "print_screenplay", side_effect=ValueError("public")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            ears.print_report(self.data, pathlib.Path(tmp), self.lyrics)

    def test_screenplay_adds_at_most_two_lookback_rows(self):
        data = dict(self.data)
        data["_screenplayRows"] = [
            {"t": 10, "gapS": .2, "previousGapS": None, "accompStems": 1},
            {"t": 40, "gapS": .2, "previousGapS": .2, "accompStems": 3},
            {"t": 80, "gapS": .2, "previousGapS": .2, "accompStems": 4},
            {"t": 120, "gapS": .2, "previousGapS": .2, "accompStems": 5},
        ]
        events = ears._screenplay_events(data)
        looks = [event for event in events if event["kind"] == "lookback"]
        self.assertEqual(len(looks), 2)
        self.assertEqual(looks[0]["text"], "——此刻 3 件在场，开场时 1 件")

    def test_vocal_entries_and_exits_are_both_events(self):
        texts = [event["text"] for event in ears._screenplay_events(self.data)]
        self.assertIn("人声进", texts)
        self.assertIn("人声退", texts)

    def test_color_reference_reports_m7_and_plain_minor(self):
        data = {"chordAnalysis": {"key": "D minor", "keyConfidence": 0.8, "spans": [
            {"chord": "Bm7"}, {"chord": "Dm"},
        ]}}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            ears.print_color_reference(data)
        self.assertIn("m7：", output.getvalue())
        self.assertIn("小三：", output.getvalue())

    def test_deep_refresh_plan_invalidates_v1_lines_and_upstream_derivatives(self):
        data = {"deepVersion": 1, "notesVersion": ears.NOTES_VERSION,
                "chordsVersion": ears.CHORDS_VERSION, "motionVersion": 1,
                "tension": {}, "lineVersion": 1, "voiceTexture": {"textureVersion": 3},
                "expectation": {"expectVersion": 3}, "timbreJourney": {"timbreVersion": 1}}
        with tempfile.TemporaryDirectory() as tmp:
            line_file = pathlib.Path(tmp) / "lines.json"
            line_file.write_text("{}")
            plan = ears._deep_refresh_plan(data, False, line_file)
        self.assertTrue(plan["lines"])
        self.assertTrue(plan["expectation"])

    @staticmethod
    def _chord_data(confidence):
        return {"chordAnalysis": {
            "key": "C major", "keyConfidence": confidence,
            "spans": [{"start": 0, "end": 100, "chord": "C"},
                      {"start": 100, "end": 200, "chord": "G"},
                      {"start": 200, "end": 300, "chord": "F"}],
            "loop": {"chords": ["C", "G"], "name": None, "coverage": 0.5, "count": 4},
            "sourceStats": {"both": 0.5, "root-agree": 0, "notes": 0.2, "chroma": 0.3},
        }}

    def test_chords_layer_blanks_below_confidence_gate(self):
        """调性/进行/主循环并进 0.2 闸。0.1 → 正文一字不印（节头也不印），只进末尾脚注。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ears.print_chords(self._chord_data(0.1))
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(ears.chords_gated(self._chord_data(0.1)["chordAnalysis"]))
        self.assertFalse(ears.chords_gated(self._chord_data(0.2)["chordAnalysis"]))
        # 夹具没有 harmonyMotion：和声运动这层也空着，一并点名
        self.assertEqual(ears.unprinted_items(self._chord_data(0.1)), ["和弦层", "和声运动"])

    def test_expectation_ledger_hidden_below_confidence_gate(self):
        """置信不到闸时期待细账整节不印——没量过就不能写「等待配对: 无」。"""
        for confidence, shown in ((0.1, False), (0.9, True)):
            data = self._chord_data(confidence)
            data["expectation"] = {"waits": [], "deceptive": []}
            out = io.StringIO()
            with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
                ears.print_appendix(data, pathlib.Path(tmp))
            self.assertEqual("期待细账" in out.getvalue(), shown)

    def test_chords_layer_prints_above_gate_but_never_main_loop(self):
        """0.3 → 调性/进行照印；主循环行任何置信都不印。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ears.print_chords(self._chord_data(0.3))
        text = out.getvalue()
        self.assertIn("调性: C 大调 (置信 0.30)", text)
        self.assertIn("进行:", text)
        self.assertNotIn("主循环", text)

    def test_breath_gap_window_keeps_only_real_pauses(self):
        """<0.6s 连唱不上正片；≥4s 不标气口；0.6–4s 的真停顿照报；叠进下句不受影响。
        窗口 0.6 ≤ gap < 4.0，含边界。"""
        data = dict(self.data)
        data["_screenplayRows"] = [
            {"t": 10, "gapS": 1.6, "previousGapS": 0.1, "accompStems": 1},
            {"t": 40, "gapS": 0.0, "previousGapS": 1.6, "accompStems": 1},
            {"t": 80, "gapS": 21.0, "previousGapS": 0.0, "accompStems": 1},
            {"t": 120, "gapS": -0.5, "previousGapS": None, "accompStems": 1},
            # 边界：0.59 不报、0.6 报、3.99 报、4.0 不报（差值都够 1.5s）
            {"t": 160, "gapS": 0.59, "previousGapS": 2.5, "accompStems": 1},
            {"t": 200, "gapS": 0.6, "previousGapS": 2.5, "accompStems": 1},
            {"t": 240, "gapS": 3.99, "previousGapS": 0.2, "accompStems": 1},
            {"t": 280, "gapS": 4.0, "previousGapS": 0.2, "accompStems": 1},
            # 十进制差正好 1.5（2.26−0.76），浮点差 <1.5 也得算够
            {"t": 320, "gapS": 0.76, "previousGapS": 2.26, "accompStems": 1},
        ]
        events = ears._screenplay_events(data)
        breaths = {event["t"]: event["text"] for event in events if event["text"].startswith("气口")}
        self.assertEqual(breaths, {10.0: "气口 1.6s", 200.0: "气口 0.6s",
                                   240.0: "气口 4.0s", 320.0: "气口 0.8s"})
        self.assertIn("叠进下句", [event["text"] for event in events])

    def test_breath_reference_skips_interlude(self):
        """≥4s 的间奏不当下一句气口的参照——间奏后第一句停 1.0s（前句 21.0s）
        不冒假气口；参照回到间奏前最近一个普通停顿。"""
        rows = [
            {"t": 30, "gapS": 1.6, "accompStems": 1},
            {"t": 60, "gapS": 21.0, "accompStems": 1},
            {"t": 90, "gapS": 1.0, "accompStems": 1},   # 参照 1.6，差 0.6 → 不报
            {"t": 150, "gapS": 2.8, "accompStems": 1},  # 参照 1.0，差 1.8 → 报
        ]
        data = dict(self.data, lineVersion=1)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ears, "read_cache", return_value={"rows": rows}):
            lines = ears.screenplay_lines(data, pathlib.Path(tmp), [])
        joined = "\n".join(lines)
        self.assertNotIn("气口 1.0s", joined)
        self.assertNotIn("气口 21.0s", joined)
        self.assertIn("气口 2.8s", joined)

    @staticmethod
    def _replay_curve():
        # 早段全局高峰 0.60（t=10）；t=60 局部峰 0.50（前谷 0.20 后谷 0.30）；
        # t=120/124 平顶相邻双峰 0.45；其余平缓
        curve = [[float(t), 0.2] for t in range(0, 200, 2)]

        def set_v(t, v):
            curve[t // 2][1] = v
        set_v(10, 0.60)
        for t, v in ((54, 0.25), (56, 0.22), (58, 0.35), (60, 0.50), (62, 0.42), (64, 0.31), (66, 0.28)):
            set_v(t, v)
        for t, v in ((114, 0.22), (116, 0.30), (118, 0.40), (120, 0.45), (122, 0.44), (124, 0.45), (126, 0.33), (128, 0.25)):
            set_v(t, v)
        return curve

    def test_tension_replay_points_selection_and_rename(self):
        """全局最大值改名「张力曲线最高」并带值；回听点最多 2 处、隔 ≥20s、
        全局峰邻近区让位；峰必须是 ±8s 窗内严格最高，平顶取最早一点。"""
        data = dict(self.data)
        data["tension"] = {"curve": self._replay_curve(), "peak": 10.0,
                           "release": None, "arcs": []}
        texts = [event["text"] for event in ears._screenplay_events(data)]
        self.assertIn("张力曲线最高 0.60", texts)
        self.assertNotIn("张力顶点", texts)
        replays = [text for text in texts if text.startswith("回听")]
        self.assertEqual(replays, ["回听 0:52-1:08 ｜ 张力 0.20→0.50→0.20",
                                   "回听 1:52-2:08 ｜ 张力 0.20→0.45→0.25"])

    @staticmethod
    def _window_max(curve, t):
        return max(v for x, v in curve
                   if t - ears.TENSION_REPLAY_WINDOW_S <= x <= t + ears.TENSION_REPLAY_WINDOW_S)

    def test_tension_replay_double_peak_picks_window_max(self):
        """双峰形 0.52·0.53·0.38…0.32·0.52·0.18——回听点是窗里最高的 0.53 那一点，
        不是后半截的 0.52。"""
        curve = [[float(t), 0.25] for t in range(0, 240, 2)]
        values = {20: 0.60, 148: 0.52, 150: 0.53, 152: 0.38, 154: 0.35,
                  156: 0.32, 158: 0.52, 160: 0.18}
        for t, v in values.items():
            curve[t // 2][1] = v
        spots = ears.tension_replay_points(curve, 20.0)
        self.assertEqual([spot["t"] for spot in spots], [150.0])
        spot = spots[0]
        self.assertEqual((spot["before"], spot["peak"], spot["after"]), (0.25, 0.53, 0.32))
        self.assertEqual(spot["peak"], self._window_max(curve, spot["t"]))

    def test_tension_replay_side_slope_not_picked(self):
        """全局峰让位区旁的侧坡（118s=0.50 被让掉、120s=0.35）不能被当成局部峰。"""
        curve = [[float(t), 0.2] for t in range(0, 200, 2)]
        for t, v in ((100, 0.8), (118, 0.5), (120, 0.35)):
            curve[t // 2][1] = v
        spots = ears.tension_replay_points(curve, 100.0)
        self.assertNotIn(120.0, [spot["t"] for spot in spots])
        self.assertEqual(spots, [])

    def test_tension_replay_min_swing_boundary(self):
        """底 0.20、峰 0.30 的摆幅就是 0.10，浮点 0.0999… 也得算够。"""
        curve = [[float(t), 0.2] for t in range(0, 120, 2)]
        curve[5][1] = 0.60   # t=10 全局峰
        curve[30][1] = 0.30  # t=60
        spots = ears.tension_replay_points(curve, 10.0)
        self.assertEqual([(spot["t"], spot["peak"]) for spot in spots], [(60.0, 0.30)])

    def test_tension_replay_points_flat_curve_stays_silent(self):
        data = dict(self.data)
        data["tension"] = {"curve": [[float(t), 0.2] for t in range(0, 60, 2)],
                           "peak": 10.0, "release": None, "arcs": []}
        events = ears._screenplay_events(data)
        self.assertFalse(any(event["text"].startswith("回听") for event in events))

    def test_tension_replay_points_missing_curve_no_crash(self):
        data = dict(self.data)
        data["tension"] = {"peak": None, "release": None, "arcs": []}
        events = ears._screenplay_events(data)
        self.assertFalse(any(event["text"].startswith("回听") for event in events))

    def test_tension_replay_numbers_match_ledger(self):
        """账本绳：回听点印出的三个数必须对回 tension.curve 原值——
        峰值=曲线该点值，前/后谷=对应 8s 窗内最小值。"""
        data = dict(self.data)
        curve = self._replay_curve()
        data["tension"] = {"curve": curve, "peak": 10.0, "release": None, "arcs": []}
        events = ears._screenplay_events(data)
        values = {t: v for t, v in curve}
        spots = ears.tension_replay_points(curve, 10.0)
        self.assertEqual(len(spots), 2)
        expected_windows = {60.0: ("0:52", "1:08"), 120.0: ("1:52", "2:08")}
        for spot, event in zip(spots, [e for e in events if e["text"].startswith("回听")]):
            self.assertEqual(spot["t"], event["t"])
            # 印出的回听窗 = [t−8, t+8] 与曲线首末点的交集（按夹具手算，不复用实现公式）
            window = re.search(r"回听 (\d+:\d\d)-(\d+:\d\d)", event["text"]).groups()
            self.assertEqual(window, expected_windows[spot["t"]])
            before, peak, after = (float(x) for x in
                                   re.search(r"张力 ([\d.]+)→([\d.]+)→([\d.]+)", event["text"]).groups())
            self.assertEqual(peak, values[spot["t"]])
            self.assertEqual(peak, self._window_max(curve, spot["t"]))
            self.assertEqual(before, min(v for t, v in curve
                                         if spot["t"] - ears.TENSION_REPLAY_WINDOW_S <= t < spot["t"]))
            self.assertEqual(after, min(v for t, v in curve
                                        if spot["t"] < t <= spot["t"] + ears.TENSION_REPLAY_WINDOW_S))

    def test_screenplay_translation_matches_ledger(self):
        """正片↔账本一致性：翻译可以美，但每句美话背后拴一根到数字的绳。
        极值挂的字必须等于 voiceTexture 锚点行的字，循环遍数/文本必须等于期待账里主循环的账面值。"""
        data = dict(self.data)
        data["voiceTexture"] = dict(self.data["voiceTexture"],
                                    brightestLine={"t": 40, "text": "亮句", "value": 3000},
                                    roughestLine={"t": 200, "text": "毛句", "value": 2.0},
                                    steadiestLine={"t": 250, "text": "平句", "value": .3})
        joined = "\n".join(ears.screenplay_lines(data, None, self.lyrics))
        # 9.25：最气下正片（airRatio 跟的是亮度）；其余三个极值照上，字对账本
        self.assertNotIn("最气", joined)
        for key, label in (("roughestLine", "最毛"),
                           ("brightestLine", "最亮"), ("steadiestLine", "音高最平")):
            line = data["voiceTexture"][key]
            self.assertIn(f"{label}「{line['text']}」", joined,
                          f"{label} 在正片里挂的字与账本锚点行不一致")
        loops = (self.data.get("expectation") or {}).get("loops") or []
        qualified = [item for item in loops if item.get("dressDelta", 0) >= 2
                     or item.get("loudDelta", 0) >= 3.0 or item.get("tensionClimb", 0) >= 0.15]
        if qualified:
            main = max(qualified, key=lambda item: item.get("n", 0))
            self.assertIn(f"「{main['text'][:12]}」第1遍", joined)


class ThinReportTests(unittest.TestCase):
    """9.25「报告只印能信的」：没量准的层正文不印、不道歉，只在最末一行点名。"""

    GOOD_ANCHORS = {"anchorVersion": 1, "anchors": [
        {"name": "实歌", "artist": "甲", "ends": {"airRatio": "low", "centroidHz": "low"},
         "values": {"airRatio": 0.05, "centroidHz": 1800, "hnrDb": 7.0}},
        {"name": "气歌", "artist": "乙", "ends": {"airRatio": "high", "hnrDb": "low"},
         "values": {"airRatio": 0.25, "centroidHz": 1900, "hnrDb": 6.0}},
        {"name": "亮歌", "artist": "丙", "ends": {"centroidHz": "high", "hnrDb": "high"},
         "values": {"airRatio": 0.12, "centroidHz": 3200, "hnrDb": 15.0}},
    ]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = pathlib.Path(self.tmp.name)
        self.old_flag = ears.INSTRUMENTAL
        ears.INSTRUMENTAL = False

    def tearDown(self):
        ears.INSTRUMENTAL = self.old_flag
        self.tmp.cleanup()

    def _anchors(self, payload):
        path = self.cache / "anchors.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def _song(self, confidence=0.8, notes=False, contradict_air=False, motion_mode="functional"):
        data = {
            "name": "试歌", "artist": "试唱", "duration": 60,
            "stemTimeline": {"vocals": [[5, 50]], "piano": [[0, 60]],
                             "guitar": [], "drums": [], "bass": [], "other": []},
            "voiceTexture": {"airRatio": 0.15, "centroidHz": 2400, "hnrDb": 11.0,
                             "airiestLine": {"t": 20, "text": "气句", "value": .3}},
            "voiceProfile": {"softWindow": {"start": 10, "breathNoiseRatio": .035, "airRatio": .208},
                             "burstWindow": {"start": 30, "breathNoiseRatio": .093, "airRatio": .137},
                             "loudnessRatio": 3.0, "tailReverb": 1.21},
            "chordAnalysis": {"key": "C major", "keyConfidence": confidence,
                              "spans": [{"start": 0, "end": 60, "chord": "Cmaj7"}],
                              "sourceStats": {"both": .5, "root-agree": 0}},
            "harmonyMotion": {"mode": motion_mode, "functionalShare": .9, "states": [
                {"start": 0, "end": 30, "state": "平稳"}, {"start": 30, "end": 32, "state": "解决"},
            ] if motion_mode == "functional" else []},
        }
        if notes:
            data["notesVersion"] = ears.NOTES_VERSION
            data["noteSummary"] = {"vocals": {"noteCount": 3, "beforeFilter": 6, "pitchLow": 60,
                                              "pitchHigh": 64, "topNotes": ["C4"]}}
            data["notes"] = {"vocals": [{"pitch": 60, "start": 1, "end": 2},
                                        {"pitch": 64, "start": 30, "end": 31}]}
        anchors = json.loads(json.dumps(self.GOOD_ANCHORS))
        if contradict_air:  # 气端锚值反倒比实端低：气声轴自检不过
            anchors["anchors"][1]["values"]["airRatio"] = 0.01
        return data, anchors

    def _report(self, data, anchors, lyrics=((10, "轻句"), (30, "爆句"))):
        out = io.StringIO()
        with mock.patch.object(ears, "VOICE_ANCHORS", self._anchors(anchors)), \
                contextlib.redirect_stdout(out):
            ears.print_report(data, self.cache, list(lyrics))
        return out.getvalue().splitlines()

    def test_footnote_lists_exactly_what_was_omitted(self):
        data, anchors = self._song(confidence=0.1, notes=True, contradict_air=True,
                                   motion_mode="nonfunctional")
        lines = self._report(data, anchors)
        self.assertEqual(lines[-1], "未印（这次没量准）：气声 · 和弦层 · 和声运动 · 旋律音符")
        self.assertEqual(sum(line.startswith("未印") for line in lines), 1)
        text = "\n".join(lines)
        for gone in ("整层留白", "暂不判断", "气声 15%", "地基 · 和弦"):
            self.assertNotIn(gone, text)

    def test_footnote_only_names_what_applied(self):
        data, anchors = self._song(confidence=0.8, notes=True)
        self.assertEqual(self._report(data, anchors)[-1], "未印（这次没量准）：旋律音符")

    def test_footnote_absent_when_nothing_omitted(self):
        data, anchors = self._song(confidence=0.8, notes=False)
        lines = self._report(data, anchors)
        self.assertFalse(any(line.startswith("未印") for line in lines), lines[-3:])
        self.assertIn("声线坐标（锚点 v1）：", lines)
        self.assertTrue(any(line.startswith("气声 15%") for line in lines))

    def test_footnote_comes_after_color_reference(self):
        data, anchors = self._song(confidence=0.8, notes=True)
        lines = self._report(data, anchors)
        self.assertLess(lines.index("—— 附 · 色彩对照（通识，非本歌判断）——"), len(lines) - 1)
        self.assertTrue(lines[-1].startswith("未印"))

    def test_notes_block_absent(self):
        data, anchors = self._song(notes=True)
        text = "\n".join(self._report(data, anchors))
        for gone in ("附 · 旋律线", "音符（滤掉", "轮廓(15s)", "密度 ", "最长静默"):
            self.assertNotIn(gone, text)

    def test_texture_median_absent_from_body(self):
        data, anchors = self._song()
        text = "\n".join(self._report(data, anchors))
        self.assertNotIn("质感中位", text)
        self.assertNotIn("哑度", text)

    def test_screenplay_has_no_airiest_event(self):
        data, _ = self._song()
        rows = ears.screenplay_lines(data, self.cache, [(20, "气句")])
        self.assertFalse(any("最气" in row for row in rows), rows)
        events = ears._screenplay_events(data)
        self.assertFalse(any(event["text"].startswith("最气") for event in events))

    def test_vocal_soft_burst_keeps_breath_drops_air(self):
        data, anchors = self._song()
        lines = self._report(data, anchors)
        self.assertIn("—— 嗓子 · 轻唱与爆发 ——", lines)
        self.assertIn("轻唱窗(起点 0:10)：气息噪声 3.5% ♪「轻句」", lines)
        self.assertIn("爆发窗(起点 0:30)：气息噪声 9.3% ♪「爆句」", lines)
        self.assertIn("响度倍数 3.0 | 尾音混响 1.21s", lines)
        self.assertNotIn("空气感", "\n".join(lines))

    def test_gated_chords_drop_color_reference(self):
        """0.2 闸关掉和弦层：色彩对照的词条全出自调性/和弦，一条不剩，整节连节头不印。"""
        data, anchors = self._song(confidence=0.1)
        text = "\n".join(self._report(data, anchors))
        for gone in ("色彩对照", "大调：", "maj7："):
            self.assertNotIn(gone, text)
        data, anchors = self._song(confidence=0.8)
        text = "\n".join(self._report(data, anchors))
        self.assertIn("—— 附 · 色彩对照（通识，非本歌判断）——", text)
        self.assertIn("大调：白天的底色", text)

    def test_blank_motion_layer_prints_nothing_in_body(self):
        """非功能语法/没算出来/读不动：和声运动节正文一字不写、节头不留，只进脚注（排在和弦层后）。"""
        data, anchors = self._song(motion_mode="nonfunctional")
        data["expectation"] = {"blank": True}
        lines = self._report(data, anchors)
        text = "\n".join(lines)
        self.assertNotIn("—— 地基 · 和声运动 ——", text)
        self.assertNotIn("和声运动：", text)
        self.assertNotIn("非功能语法", text)
        self.assertEqual(lines[-1], "未印（这次没量准）：和声运动")

    def test_motion_blank_branches(self):
        readable = {"spans": [{"start": 0, "end": 10, "chord": "C"}], "sourceStats": {"both": .5}}
        unreadable = {"spans": [{"start": 0, "end": 10, "chord": "?"}], "sourceStats": {}}
        functional = {"mode": "functional", "states": [{"start": 0, "end": 1, "state": "解决"}]}
        cases = [
            ({"chordAnalysis": unreadable, "harmonyMotion": functional}, True),
            ({"chordAnalysis": readable}, True),
            ({"chordAnalysis": readable, "harmonyMotion": {"mode": "nonfunctional"}}, True),
            ({"chordAnalysis": readable, "harmonyMotion": {"mode": "functional", "states": []}}, True),
            ({"chordAnalysis": readable, "harmonyMotion": {"mode": "loop", "loopNote": {}}}, False),
            ({"chordAnalysis": readable, "harmonyMotion": functional}, False),
        ]
        for data, want in cases:
            with self.subTest(data=data):
                self.assertEqual(ears.motion_blank(data), want)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    ears.print_motion_and_tension(dict(data, tension={"arcs": []}))
                self.assertEqual("—— 地基 · 和声运动 ——" in out.getvalue(), not want)
                self.assertNotIn("和声运动：", out.getvalue())

    def test_unreadable_chords_skip_expectation_section(self):
        data, anchors = self._song()
        data["chordAnalysis"]["spans"] = [{"start": 0, "end": 60, "chord": "?"}]
        text = "\n".join(self._report(data, anchors))
        self.assertNotIn("期待细账", text)
        self.assertNotIn("\n略\n", text + "\n")

    def test_screenplay_has_no_note_motion(self):
        """正片不再给音色旅程/注意力峰配音符走向——那是脚注里写明没印的旋律音符层。"""
        data, _ = self._song(notes=True)
        data["notes"] = {
            # 六个音稳稳往上走：旧代码会配出「X→Y 跳进上行」（前三/后三均值差 ≥2）
            "vocals": [{"pitch": 60 + 2 * i, "start": 9 + i, "end": 9.5 + i} for i in range(6)],
            "guitar": [{"pitch": 50 + 2 * i, "start": 19 + i, "end": 19.5 + i} for i in range(6)],
        }
        data["timbreJourney"] = {"tracks": {"guitar": {"events": [
            {"start": 19, "end": 25, "feature": "centroidHz", "dir": "+", "magnitude": 2}]}}}
        data["salience"] = {"peaks": [{"t": 11, "evidence": ["人声进"]}]}
        joined = "\n".join(ears.screenplay_lines(data, self.cache, []))
        self.assertIn("吉他亮度+", joined)
        for gone in ("跳进", "逐级", "上行", "下行"):
            self.assertNotIn(gone, joined)

    def test_instrumental_voice_layers_simply_absent(self):
        """器乐曲：声线/按句两层不适用——不写「器乐曲，…」，不留节头，也不进脚注。"""
        data, anchors = self._song()
        data.pop("voiceTexture")
        data["instruments"] = {}
        text = "\n".join(self._report(data, anchors, lyrics=()))
        for gone in ("器乐曲", "开场 · 这是谁的声音", "人声 · 按句", "未印"):
            self.assertNotIn(gone, text)

    def test_instrumental_has_no_soft_burst_section(self):
        data, anchors = self._song()
        data.pop("voiceTexture")
        data["instruments"] = {}
        text = "\n".join(self._report(data, anchors, lyrics=()))
        self.assertNotIn("轻唱与爆发", text)
        self.assertNotIn("轻唱窗", text)
        self.assertNotIn("空气感", text)

    def test_line_table_drops_air_column(self):
        rows = [{"t": 15, "text": "熄灭蜡烛", "rmsDb": -1.9, "airRatio": .2, "pitchStabSt": 3.11,
                 "accompStems": 2, "motion": "平稳", "gapS": 0.5}]
        out = io.StringIO()
        with mock.patch.object(ears, "read_cache", return_value={"rows": rows}), \
                contextlib.redirect_stdout(out):
            ears.print_voice_lines({"lineVersion": 1}, self.cache, [(15, "熄灭蜡烛")])
        self.assertEqual(out.getvalue().splitlines()[1],
                         "0:15 「熄灭蜡烛」  声-1.9dB 起伏±3.11st | 中 | 平稳")


if __name__ == "__main__":
    unittest.main()
