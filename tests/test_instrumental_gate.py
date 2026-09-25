import contextlib
import io
import unittest

import numpy as np

import analyze_song
import ears
from gate import is_instrumental


def chord_data(coverage, dual):
    split = coverage * 10
    return {"key": "C major", "keyConfidence": .8,
            "spans": [{"start": 0, "end": split, "chord": "C"},
                      {"start": split, "end": 10, "chord": "?"}],
            "sourceStats": {"both": dual, "root-agree": 0}}


class InstrumentalGateTests(unittest.TestCase):
    def test_truth_table(self):
        self.assertFalse(is_instrumental({"instruments": {}}, [(0, "词")]))
        self.assertFalse(is_instrumental({"instruments": {"歌唱": [[0, 2]]}}, []))
        self.assertTrue(is_instrumental({"instruments": {}}, []))
        self.assertTrue(is_instrumental(None, []))

    def test_ambient_groups_peak_spans_and_floor(self):
        frames = np.zeros((20, 2))
        frames[2:11, 0] = .3
        frames[:, 1] = .09
        result, missing = analyze_song.group_sound_events(
            frames, ["Pour", "Wind"], {"水声": ["Pour"], "风声": ["Wind"]},
            fps=2, duration=10, on=.15, off=.10, report_threshold=.10)
        self.assertEqual(missing, [])
        self.assertEqual(result["水声"]["peak"], .3)
        self.assertEqual(result["水声"]["spans"], [[1.0, 5.5]])
        self.assertNotIn("风声", result)

    def test_chords_readable_four_corners(self):
        self.assertTrue(ears.chords_readable(chord_data(.33, .02)))
        self.assertFalse(ears.chords_readable(chord_data(.32, .02)))
        self.assertFalse(ears.chords_readable(chord_data(.33, .019)))
        self.assertFalse(ears.chords_readable(chord_data(.32, .019)))

    def test_print_chords_stops_after_gate(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            ears.print_chords({"chordAnalysis": chord_data(.3, .01)})
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("和弦读不动（可读覆盖 30%，双路印证 1%），略", lines)
        self.assertNotIn("进行:", output.getvalue())

    def test_vocal_names_change_only_below_gate(self):
        event = {"t": 0, "label": "人声进"}
        self.assertIn("人声进", ears.event_text(event, [], False))
        self.assertIn("主奏线", ears.event_text(event, [], True, [False]))
        old_flag = ears.INSTRUMENTAL
        try:
            ears.INSTRUMENTAL = False
            self.assertEqual(ears.stem_cn("vocals"), "人声")
            ears.INSTRUMENTAL = True
            self.assertEqual(ears.stem_cn("vocals"), "主奏线")
            self.assertEqual(ears._annotate_main_line("主奏线进 主奏线退"),
                             "主奏线（像人声的旋律，不是人声）进 主奏线退")
        finally:
            ears.INSTRUMENTAL = old_flag

    def test_shallow_report_names_main_line_and_lists_ambient(self):
        data = {"name": "器乐", "duration": 30, "bpm": 90, "key": "C",
                "instruments": {"钢琴": [[0, 30]]},
                "ambient": {"水声": {"peak": .31, "spans": [[2.0, 9.5]]}},
                "arrangement": {"events": [{"t": 1, "label": "人声进"}],
                                "vocalSegments": [[1, 20]]}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ears.print_shallow_report(data, __import__("pathlib").Path("/nonexistent"))
        text = out.getvalue()
        self.assertIn("0:01 主奏线（像人声的旋律，不是人声）进", text)
        self.assertIn("主奏线：0:01-0:20", text)
        self.assertIn("—— 环境声（候选：模型弱项，只当提示）——", text)
        self.assertIn("像有水声 · 最高3成 · 0:02–0:10", text)

    def test_shallow_report_with_lyrics_is_not_instrumental(self):
        data = {"name": "有词", "duration": 30, "bpm": 90, "key": "C", "instruments": {},
                "lyric": {"lines": [[1.0, "第一句"]]},
                "arrangement": {"events": [{"t": 1, "label": "人声进"}],
                                "vocalSegments": [[1, 20]]}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ears.print_shallow_report(data, __import__("pathlib").Path("/nonexistent"))
        text = out.getvalue()
        self.assertNotIn("主奏线", text)
        self.assertNotIn("环境声", text)
        self.assertIn("人声：0:01-0:20", text)


if __name__ == "__main__":
    unittest.main()
