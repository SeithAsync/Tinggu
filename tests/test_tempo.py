import contextlib
import io
import pathlib

import ears
from tempo import felt_bpm


def test_folds_into_felt_band():
    # 对账例：161→80、144→72、48→96，72 不动；区间左闭右开 [60, 120)
    assert felt_bpm(161) == 80
    assert felt_bpm(144) == 72
    assert felt_bpm(48) == 96
    assert felt_bpm(72) == 72
    assert felt_bpm(60) == 60
    assert felt_bpm(120) == 60
    assert felt_bpm(199) == 100


def test_passes_through_missing_or_bad():
    assert felt_bpm(None) is None
    assert felt_bpm(0) == 0
    assert felt_bpm("x") == "x"


def _bpm_line(bpm):
    data = {"name": "试歌", "duration": 200, "key": "C", "instruments": {}, "arrangement": {}}
    if bpm is not None:
        data["bpm"] = bpm
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ears.print_shallow_report(data, pathlib.Path("/nonexistent"))
    return next(line for line in out.getvalue().splitlines() if line.startswith("时长"))


def test_shallow_report_prints_folded_bpm_and_raw_note():
    assert _bpm_line(144) == "时长 200s | BPM 72（原测 144，快慢差一倍时两种都可能） | 主导音 C"
    assert _bpm_line(72) == "时长 200s | BPM 72 | 主导音 C"
    assert _bpm_line(None) == "时长 200s | BPM ? | 主导音 C"
