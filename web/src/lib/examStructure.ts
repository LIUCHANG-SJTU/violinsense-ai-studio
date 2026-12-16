/**
 * ABRSM exam structure constants (V0.6 C1 — Performance Intelligence base).
 *
 * EN: examScoring.ts stays the single source of truth for the scoring
 *     arithmetic; this module derives the exam STRUCTURE (sections, groups,
 *     totals, band thresholds) read-only from it, so UI code can lay out the
 *     150-point exam without re-hardcoding any component maximum.
 *     Backend mirror: engines/accompaniment/exam_scoring.py (ABRSM_COMPONENT_MAX);
 *     the mirror is enforced by backend/tests/test_exam_structure.py.
 * ZH: 考级结构常量(C1 基础)。分值唯一权威仍是 examScoring.ts, 本模块只读
 *     复用并派生考试结构(分项/分组/总分/等级门槛), UI 层不再重复硬编码任何
 *     分项满分。后端对照: engines/accompaniment/exam_scoring.py, 由
 *     backend/tests/test_exam_structure.py 锁定同步。
 *     结构: 曲目 A/B/C 各 30 + 音阶琶音 21 + 视奏 21 + 听力 18 = 150。
 */

import {
  ABRSM_COMPONENTS,
  ABRSM_MAX_TOTAL,
  type AbrsmComponentDef,
} from './examScoring'

export type ExamSectionGroup = 'pieces' | 'supporting'

export interface ExamSectionDef extends AbrsmComponentDef {
  group: ExamSectionGroup
  /** Zero-based position inside the whole exam (0..5). 全考级内的序号。 */
  index: number
  /** Zero-based position inside its group (0..2). 组内序号。 */
  indexInGroup: number
}

/** Ordered exam sections: 3 pieces first, then the supporting tests. */
export const EXAM_SECTIONS: ExamSectionDef[] = ABRSM_COMPONENTS.map((def, i) => ({
  ...def,
  group: (i < 3 ? 'pieces' : 'supporting') as ExamSectionGroup,
  index: i,
  indexInGroup: i < 3 ? i : i - 3,
}))

export const PIECE_SECTIONS: ExamSectionDef[] = EXAM_SECTIONS.filter(
  (s) => s.group === 'pieces',
)
export const SUPPORTING_SECTIONS: ExamSectionDef[] = EXAM_SECTIONS.filter(
  (s) => s.group === 'supporting',
)

/** Max points of ONE exam piece (30) — derived, never re-hardcoded. */
export const PIECE_MAX_POINTS = PIECE_SECTIONS[0].max

/** Pieces subtotal (3 × 30 = 90) and supporting-tests subtotal (21+21+18 = 60). */
export const PIECES_TOTAL = PIECE_SECTIONS.reduce((acc, s) => acc + s.max, 0)
export const SUPPORTING_TOTAL = SUPPORTING_SECTIONS.reduce((acc, s) => acc + s.max, 0)

/** 150 = 90 + 60, identical to ABRSM_MAX_TOTAL / exam_scoring.py. */
export const EXAM_MAX_TOTAL = ABRSM_MAX_TOTAL

/**
 * Band thresholds, mirroring evaluateAbrsmScore() in examScoring.ts and
 * evaluate_abrsm_practice() in engines/accompaniment/exam_scoring.py:
 * pass >= 100, merit >= 120, distinction >= 130 (of 150).
 */
export const EXAM_BAND_THRESHOLDS = {
  pass: 100,
  merit: 120,
  distinction: 130,
} as const
