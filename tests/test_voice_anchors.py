"""声线锚点尺测试：合成数据，不读任何分析缓存。"""
import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import ears
import voice_anchor

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _anchor(name, artist, ends, values):
    return {"name": name, "artist": artist, "year": 2015,
            "ends": ends, "review": "https://example.com", "values": values}


def _payload(anchors):
    return {"anchorVersion": 1, "anchors": anchors}


TEXTURE = {"airRatio": 0.15, "centroidHz": 2400, "hnrDb": 11.0}

# 三轴都自洽的一套锚
GOOD = _payload([
    _anchor("实歌", "甲", {"airRatio": "low"},
            {"airRatio": 0.05, "centroidHz": 1800, "hnrDb": 7.0}),
    _anchor("气歌", "乙", {"airRatio": "high", "centroidHz": "low"},
            {"airRatio": 0.25, "centroidHz": 1900, "hnrDb": 10.0}),
    _anchor("亮歌", "丙", {"centroidHz": "high", "hnrDb": "high"},
            {"airRatio": 0.12, "centroidHz": 3200, "hnrDb": 15.0}),
    _anchor("毛歌", "丁", {"hnrDb": "low"},
            {"airRatio": 0.10, "centroidHz": 2200, "hnrDb": 6.0}),
])

# 气质词黑名单：「甜」单字就要拦（「甜美」自然也拦住）
QUALITY_WORDS = ["空灵", "慵懒", "沙哑", "温柔", "性感", "甜", "忧郁", "醇厚", "磁性"]


class VoiceAxesLinesTests(unittest.TestCase):
    def test_between_two_anchors_names_both_and_nearer(self):
        lines = voice_anchor.voice_axes_lines(
            {"airRatio": 0.07, "centroidHz": 2400, "hnrDb": 11.0}, GOOD, "song")
        air = next(row for row in lines if row.startswith("气声"))
        self.assertIn("甲《实歌》5%", air)   # 下沿 0.05；书名号后紧跟数字，不留空格
        self.assertIn("丁《毛歌》10%", air)  # 上沿 0.10（0.07 落在 0.05–0.10 这档）
        self.assertIn("靠前者", air)       # 0.07 距 0.05 比距 0.10 近

    def test_exactly_in_middle_says_centered(self):
        # 按印出来的精度判居中：2700.4Hz 印成 2700Hz，正好在丁 2200Hz 与丙 3200Hz 正中间；
        # 按原始浮点它会被判成「靠后者」
        lines = voice_anchor.voice_axes_lines(
            {"airRatio": 0.15, "centroidHz": 2700.4, "hnrDb": 11.0}, GOOD, "song")
        bright = next(row for row in lines if row.startswith("亮暗"))
        self.assertEqual(bright, "亮暗 2700Hz：介于 丁《毛歌》2200Hz 与 丙《亮歌》3200Hz 之间，居中")

    def test_beyond_both_ends(self):
        lines = voice_anchor.voice_axes_lines(
            {"airRatio": 0.40, "centroidHz": 2400, "hnrDb": 11.0}, GOOD, "song")
        air = next(row for row in lines if row.startswith("气声"))
        self.assertEqual(air, "气声 40%：比最气的锚点 乙《气歌》25% 还靠气")
        lines = voice_anchor.voice_axes_lines(
            {"airRatio": 0.02, "centroidHz": 2400, "hnrDb": 11.0}, GOOD, "song")
        air = next(row for row in lines if row.startswith("气声"))
        self.assertEqual(air, "气声 2%：比最实的锚点 甲《实歌》5% 还靠实")

    def test_equal_to_anchor_says_level(self):
        """本歌值压在锚点上 → 「与 X 持平」，不许出「介于 X 与 X」。"""
        lines = voice_anchor.voice_axes_lines(
            {"airRatio": 0.15, "centroidHz": 2200, "hnrDb": 10.0}, GOOD, "song")
        bright = next(row for row in lines if row.startswith("亮暗"))
        noise = next(row for row in lines if row.startswith("噪比"))
        self.assertEqual(bright, "亮暗 2200Hz：与 丁《毛歌》 持平")
        self.assertEqual(noise, "噪比 10.0dB：与 乙《气歌》 持平（跨年代慎读）")
        self.assertNotIn("介于", bright + noise)

    def test_display_equal_counts_as_level_not_beyond(self):
        """印出来一样的两个数不许分先后——1799.6Hz 印成 1800Hz，
        和最暗的锚点甲 1800Hz 持平，不说「比最暗的还靠暗」。"""
        lines = voice_anchor.voice_axes_lines(
            {"airRatio": 0.15, "centroidHz": 1799.6, "hnrDb": 11.0}, GOOD, "song")
        bright = next(row for row in lines if row.startswith("亮暗"))
        self.assertEqual(bright, "亮暗 1800Hz：与 甲《实歌》 持平")

    def test_contradictory_axis_omitted_but_overall_uses_qualified_axes(self):
        bad = _payload([
            _anchor("实歌", "甲", {"airRatio": "low"},
                    {"airRatio": 0.20, "centroidHz": 1800, "hnrDb": 7.0}),
            _anchor("气歌", "乙", {"airRatio": "high"},
                    {"airRatio": 0.05, "centroidHz": 1900, "hnrDb": 10.0}),  # high < low，矛盾
            _anchor("亮歌", "丙", {"centroidHz": "high"},
                    {"airRatio": 0.12, "centroidHz": 3200, "hnrDb": 15.0}),
            _anchor("暗歌", "丁", {"centroidHz": "low"},
                    {"airRatio": 0.10, "centroidHz": 2200, "hnrDb": 6.0}),
            _anchor("净歌", "戊", {"hnrDb": "high"},
                    {"airRatio": 0.10, "centroidHz": 2200, "hnrDb": 16.0}),
            _anchor("毛歌", "己", {"hnrDb": "low"},
                    {"airRatio": 0.10, "centroidHz": 2200, "hnrDb": 5.0}),
        ])
        lines, omitted = voice_anchor.voice_axes(TEXTURE, bad, "song")
        # 自检不过的轴一行不印（不留「暂不判断」），轴名交给脚注
        self.assertFalse(any(row.startswith("气声") for row in lines), lines)
        self.assertNotIn("暂不判断", "\n".join(lines))
        self.assertEqual(omitted, ["气声"])
        self.assertEqual(lines[0], "声线坐标（锚点 v1）：")
        self.assertEqual([row[:2] for row in lines[1:3]], ["亮暗", "噪比"])
        # 一根轴降级不连坐，嗓音最接近的锚点按通过的亮暗、噪比两轴照印
        overall = next(row for row in lines if row.startswith("嗓音最接近的锚点"))
        self.assertIn("只比嗓音的亮暗、噪比两项", overall)
        self.assertIn("差得最多的是", overall)
        # 夹具能分出两种算法：两轴算最近是乙，三轴（含矛盾的气声）算是丁
        self.assertIn("乙《气歌》", overall)

    def test_single_qualified_axis_suppresses_overall(self):
        # 亮暗合格；气声矛盾、噪比缺高锚 → 只剩一根轴，嗓音最接近的锚点不印
        payload = _payload([
            _anchor("实歌", "甲", {"airRatio": "low"},
                    {"airRatio": 0.20, "centroidHz": 1800, "hnrDb": 7.0}),
            _anchor("气歌", "乙", {"airRatio": "high"},
                    {"airRatio": 0.05, "centroidHz": 1900, "hnrDb": 10.0}),
            _anchor("亮歌", "丙", {"centroidHz": "high"},
                    {"airRatio": 0.12, "centroidHz": 3200, "hnrDb": 15.0}),
            _anchor("暗歌", "丁", {"centroidHz": "low"},
                    {"airRatio": 0.10, "centroidHz": 2200, "hnrDb": 6.0}),
        ])
        lines = voice_anchor.voice_axes_lines(TEXTURE, payload, "song")
        self.assertFalse(any(row.startswith("嗓音最接近的锚点") for row in lines))

    def test_missing_side_omitted(self):
        only_low = _payload([
            _anchor("实歌", "甲", {"airRatio": "low"},
                    {"airRatio": 0.05, "centroidHz": 1800, "hnrDb": 7.0}),
        ])
        lines, omitted = voice_anchor.voice_axes(TEXTURE, only_low, "song")
        # 三根轴都缺一头 → 一根不剩：表头也不印，三根全进脚注
        self.assertEqual(lines, [])
        self.assertEqual(omitted, ["气声", "亮暗", "噪比"])

    def test_own_song_excluded_from_scale(self):
        # 本歌是气端唯一高锚：排除自己后该头无锚，轴不印——不拿自己当刻度（开源版按歌名认）
        lines, omitted = voice_anchor.voice_axes(TEXTURE, GOOD, " 气歌 ")
        self.assertFalse(any(row.startswith("气声") for row in lines), lines)
        self.assertIn("气声", omitted)
        self.assertNotIn("乙《气歌》", "\n".join(lines))
        # 不传歌名时一条不排除
        lines, omitted = voice_anchor.voice_axes(TEXTURE, GOOD, None)
        self.assertEqual(omitted, [])

    def test_missing_anchors_file_prints_nothing(self):
        """锚点集未就绪 = 三根轴都缺锚：正文一行不印，三根全进脚注。"""
        self.assertEqual(voice_anchor.voice_axes(TEXTURE, None, "song"),
                         ([], ["气声", "亮暗", "噪比"]))
        self.assertEqual(voice_anchor.voice_axes_lines(TEXTURE, None, "song"), [])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(voice_anchor.load_anchors(ROOT / "不存在.json"))

    def test_song_missing_value_omits_that_axis(self):
        lines, omitted = voice_anchor.voice_axes(
            {"airRatio": None, "centroidHz": 2400, "hnrDb": 11.0}, GOOD, "song")
        self.assertEqual(omitted, ["气声"])
        self.assertFalse(any(row.startswith("气声") for row in lines), lines)
        self.assertNotIn("?", "\n".join(lines))
        self.assertTrue(any(row.startswith("嗓音最接近的锚点") for row in lines))

    def test_all_axes_pass_nothing_omitted(self):
        lines, omitted = voice_anchor.voice_axes(TEXTURE, GOOD, "song")
        self.assertEqual(omitted, [])
        self.assertEqual([row[:2] for row in lines[1:4]], ["气声", "亮暗", "噪比"])

    def test_opening_zero_axes_prints_no_coordinate_header(self):
        """一根轴都没过：开场连「声线坐标」表头和节头都不印，没印的轴交回给脚注。"""
        data = {"voiceTexture": dict(TEXTURE)}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "anchors.json"
            path.write_text(json.dumps(_payload([]), ensure_ascii=False), encoding="utf-8")
            out = io.StringIO()
            with mock.patch.object(ears, "VOICE_ANCHORS", path), contextlib.redirect_stdout(out):
                omitted = ears.print_opening(data)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(omitted, ["气声", "亮暗", "噪比"])

    def test_opening_has_no_texture_median_line(self):
        data = {"voiceTexture": dict(TEXTURE, jitterPct=1.2, pitchStabSt=3.0)}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "anchors.json"
            path.write_text(json.dumps(GOOD, ensure_ascii=False), encoding="utf-8")
            out = io.StringIO()
            with mock.patch.object(ears, "VOICE_ANCHORS", path), contextlib.redirect_stdout(out):
                ears.print_opening(data)
        self.assertNotIn("质感中位", out.getvalue())
        self.assertNotIn("哑度", out.getvalue())
        self.assertNotIn("池", out.getvalue())
        self.assertIn("声线坐标（锚点 v1）：", out.getvalue())

    def test_hnr_keeps_era_caution(self):
        lines = voice_anchor.voice_axes_lines(TEXTURE, GOOD, "song")
        self.assertIn("（跨年代慎读）", next(row for row in lines if row.startswith("噪比")))
        self.assertNotIn("（跨年代慎读）", next(row for row in lines if row.startswith("气声")))

    def test_overall_nearest_present_when_all_axes_qualified(self):
        lines = voice_anchor.voice_axes_lines(TEXTURE, GOOD, "song")
        overall = next(row for row in lines if row.startswith("嗓音最接近的锚点"))
        self.assertIn("差得最多的是", overall)

    def test_nearest_anchor_hidden_when_same_artist(self):
        """最接近的锚点正好是本歌歌手时不印：「X 最像 X」对读报告的一方没有信息量。"""
        overall = next(row for row in voice_anchor.voice_axes_lines(TEXTURE, GOOD, "song")
                       if row.startswith("嗓音最接近的锚点"))
        best = next(a for a in GOOD["anchors"] if f"《{a['name']}》" in overall)
        for artist in (best["artist"], f"某人, {best['artist']}", best["artist"].upper()):
            lines = voice_anchor.voice_axes_lines(TEXTURE, GOOD, "song", artist)
            self.assertFalse(any(row.startswith("嗓音最接近的锚点") for row in lines), artist)
        other = voice_anchor.voice_axes_lines(TEXTURE, GOOD, "song", "别的歌手")
        self.assertTrue(any(row.startswith("嗓音最接近的锚点") for row in other))

    def test_no_quality_words_anywhere(self):
        """黑名单只扫输出：正常、降级、超出两头、持平、留白、回听点文案都扫。"""
        textures = [TEXTURE,
                    {"airRatio": 0.40, "centroidHz": 1000, "hnrDb": 30.0},   # 超出高/低两头
                    {"airRatio": 0.01, "centroidHz": 9000, "hnrDb": 1.0},
                    {"airRatio": 0.05, "centroidHz": 2200, "hnrDb": 10.0},   # 持平
                    {"airRatio": None, "centroidHz": 2400, "hnrDb": 11.0}]   # 本歌缺值
        degraded = _payload([
            _anchor("实歌", "甲", {"airRatio": "low"},
                    {"airRatio": 0.20, "centroidHz": 1800, "hnrDb": 7.0}),
            _anchor("气歌", "乙", {"airRatio": "high"},
                    {"airRatio": 0.05, "centroidHz": 1900, "hnrDb": 10.0}),
        ])
        outputs = []
        for texture in textures:
            for payload in (GOOD, degraded, None):
                outputs.extend(voice_anchor.voice_axes_lines(texture, payload, "song"))
        # 回听点 + 张力曲线最高的正片文案
        curve = [[float(t), 0.2] for t in range(0, 200, 2)]
        for t, v in ((10, 0.6), (58, 0.35), (60, 0.5), (62, 0.3), (120, 0.45)):
            curve[t // 2][1] = v
        data = {"tension": {"curve": curve, "peak": 10.0, "release": None, "arcs": []},
                "chordAnalysis": {"spans": [{"start": 0, "end": 300, "chord": "C"}],
                                  "sourceStats": {"both": .1, "root-agree": 0}}}
        replay = [event["text"] for event in ears._screenplay_events(data)
                  if event["text"].startswith(("回听", "张力曲线最高"))]
        self.assertTrue(any(text.startswith("回听") for text in replay), replay)
        outputs.extend(replay)
        for row in outputs:
            for word in QUALITY_WORDS:
                self.assertNotIn(word, row)

    def test_opening_and_legacy_print_same_coordinate_lines(self):
        """两条路读同一份合成锚点文件，坐标行逐字一致，且真的画出了位置
        （锚点缺失时两边都留白也会一样，得防这个假绿）。"""
        data = {"voiceTexture": dict(TEXTURE)}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "anchors.json"
            path.write_text(json.dumps(GOOD, ensure_ascii=False), encoding="utf-8")
            out_open, out_legacy = io.StringIO(), io.StringIO()
            with mock.patch.object(ears, "VOICE_ANCHORS", path):
                with contextlib.redirect_stdout(out_open):
                    ears.print_opening(data)
                with contextlib.redirect_stdout(out_legacy):
                    ears.print_voice_axes(data)
        pick = lambda text: [row for row in text.splitlines()
                             if row.startswith(("声线坐标", "气声", "亮暗", "噪比", "嗓音最接近的锚点"))]
        opened = pick(out_open.getvalue())
        self.assertEqual(opened, pick(out_legacy.getvalue()))
        self.assertTrue(any("介于" in row or row.startswith("嗓音最接近的锚点") for row in opened), opened)

    def test_opening_survives_render_error(self):
        """坐标行渲染崩了只留白这一块，stderr 报一句，开场其余照出、不抛。"""
        data = {"voiceTexture": dict(TEXTURE)}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(voice_anchor, "voice_axes", side_effect=TypeError("x")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            omitted = ears.print_opening(data)
        self.assertEqual(out.getvalue().splitlines(),
                         ["—— 开场 · 这是谁的声音 ——", "声线坐标：渲染失败，留白"])
        self.assertEqual(omitted, [])
        self.assertEqual(err.getvalue(), "声线坐标：渲染失败（TypeError）\n")

    def test_load_anchors_skips_malformed_entries(self):
        """单条锚点写坏（values 里是字符串 / ends 是列表 / 不是对象）只跳过那一条并各报一句
        stderr，好的照用。"""
        good = GOOD["anchors"]
        broken = [
            _anchor("坏值", "庚", {"airRatio": "high"}, {"airRatio": "0.14"}),
            {**_anchor("坏端", "辛", {}, {"airRatio": 0.1}), "ends": []},
            "不是锚点",
            _anchor("空值", "壬", {"airRatio": "low"}, None),   # null 合法：未量
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "anchors.json"
            path.write_text(json.dumps(_payload(good + broken), ensure_ascii=False),
                            encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                payload = voice_anchor.load_anchors(path)
        self.assertEqual([a["name"] for a in payload["anchors"]],
                         ["实歌", "气歌", "亮歌", "毛歌", "空值"])
        self.assertEqual(len(err.getvalue().splitlines()), 3)
        lines = voice_anchor.voice_axes_lines(TEXTURE, payload, "song")
        self.assertTrue(any(row.startswith("嗓音最接近的锚点") for row in lines))


class PublishedAnchorsTests(unittest.TestCase):
    """随包发布的 voice_anchors.json：6 首锚点全量好、只带公开字段、能上尺。"""

    def test_published_anchor_file_loads_with_measured_values(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            payload = voice_anchor.load_anchors(ears.VOICE_ANCHORS)
        self.assertEqual(err.getvalue(), "")
        anchors = payload["anchors"]
        self.assertEqual(len(anchors), 6)
        allowed = {"name", "artist", "year", "ends", "review", "reviewScope", "values"}
        for anchor in anchors:
            self.assertLessEqual(set(anchor), allowed, anchor.get("name"))
            self.assertTrue(anchor["review"].startswith(("http://", "https://")))
            for key, *_ in voice_anchor.AXES:
                self.assertIsInstance(anchor["values"][key], (int, float))
        lines, omitted = voice_anchor.voice_axes(TEXTURE, payload, "song")
        axis_rows = [row for row in lines if row.startswith(("气声", "亮暗", "噪比"))]
        self.assertTrue(axis_rows)
        self.assertEqual(len(axis_rows) + len(omitted), len(voice_anchor.AXES))


if __name__ == "__main__":
    unittest.main()
