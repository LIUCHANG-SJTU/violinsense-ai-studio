"""Exam structure mirror test: Python scoring constants vs web/src/lib/*.ts.

EN: AGENTS.md rule 5 — the ABRSM total must equal 30×3 + 21 + 21 + 18 = 150
    and exam_scoring.py / examScoring.ts must stay synchronized. These tests
    fail loudly if either side drifts (a shifted or fabricated mark breaks the
    product contract).
ZH: 考级结构镜像测试(AGENTS.md 规则 5): ABRSM 总分必须等于 30×3 + 21 + 21 +
    18 = 150, 且 exam_scoring.py 与 examScoring.ts 严格同步。任一侧漂移都会
    在此大声失败(分值漂移或造假会破坏产品契约)。
"""
from __future__ import annotations

import re
from pathlib import Path

from engines.accompaniment.exam_scoring import (
    ABRSM_COMPONENT_MAX,
    ABRSM_TOTAL_MAX,
    evaluate_abrsm_practice,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FULL_MARKS = {
    "piece_a": 30,
    "piece_b": 30,
    "piece_c": 30,
    "scales_arpeggios": 21,
    "sight_reading": 21,
    "aural": 18,
}


def test_python_component_max_and_total():
    """30×3 + 21 + 21 + 18 = 150, exactly the AGENTS.md rule-5 structure."""
    assert ABRSM_COMPONENT_MAX == FULL_MARKS
    assert ABRSM_TOTAL_MAX == 150
    assert ABRSM_TOTAL_MAX == sum(FULL_MARKS.values())


def test_ts_exam_scoring_mirrors_python():
    """web/src/lib/examScoring.ts declares the same keys and maxima."""
    ts = (REPO_ROOT / "web" / "src" / "lib" / "examScoring.ts").read_text(encoding="utf-8")
    pairs = re.findall(r"key:\s*'([a-z_]+)'\s*,\s*max:\s*(\d+)", ts)
    got = {key: int(maximum) for key, maximum in pairs}
    assert got == FULL_MARKS


def test_ts_exam_structure_reuses_scoring_no_rehardcode():
    """examStructure.ts must derive from examScoring.ts, not re-hardcode marks."""
    ts = (REPO_ROOT / "web" / "src" / "lib" / "examStructure.ts").read_text(encoding="utf-8")
    # 只读复用: 从 examScoring 导入, 不重复定义分项满分
    assert "from './examScoring'" in ts
    for banned in ("max: 30", "max: 21", "max: 18", "max: 90", "max: 150"):
        assert banned not in ts, f"examStructure.ts re-hardcodes {banned!r}"
    # band thresholds stay aligned with the Python banding (100/120/130 of 150)
    assert re.search(r"pass:\s*100\b", ts)
    assert re.search(r"merit:\s*120\b", ts)
    assert re.search(r"distinction:\s*130\b", ts)


def test_band_thresholds_match_ts_constants():
    """Behavioral mirror of the TS EXAM_BAND_THRESHOLDS constants.

    Each case is an explicit full-mark sheet lowered to land exactly on the
    band boundary (100/120/130 and the edges just below them).
    ZH: 每个用例都是显式分项表, 精确落在等级边界(100/120/130 及其下缘)。
    """

    def sheet(piece_a: int, scales: int = 21, aural: int = 18) -> dict[str, int]:
        return {**FULL_MARKS, "piece_a": piece_a, "scales_arpeggios": scales, "aural": aural}

    cases = [
        (sheet(9, scales=0, aural=9), "developing"),    # 9+30+30+0+21+9  =  99
        (sheet(10, scales=0, aural=9), "pass"),         # 10+30+30+0+21+9 = 100
        (sheet(9, aural=8), "pass"),                    # 9+30+30+21+21+8 = 119
        (sheet(0), "merit"),                            # 0+30+30+21+21+18 = 120
        (sheet(9), "merit"),                            # 9+30+30+21+21+18 = 129
        (sheet(10), "distinction"),                     # 10+30+30+21+21+18 = 130
    ]
    seen_totals = []
    for components, expected_band in cases:
        result = evaluate_abrsm_practice(components)
        assert result.is_complete
        seen_totals.append(result.scored_points)
        assert result.band == expected_band, (
            f"total={result.scored_points} expected band {expected_band}"
        )
    assert seen_totals == [99, 100, 119, 120, 129, 130]
