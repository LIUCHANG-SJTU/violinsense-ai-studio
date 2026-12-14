/**
 * Verifiable ABRSM Practical Grade 150-Point Arithmetic Scoring Model (V0.4).
 * Exact mirror of engines/accompaniment/exam_scoring.py:
 *   Piece A (30) + Piece B (30) + Piece C (30)
 * + Scales & Arpeggios (21) + Sight-Reading (21) + Aural (18) = 150 max.
 *
 * Total score ALWAYS equals the exact arithmetic sum of provided components.
 * Unassessed components remain null and never fabricate full marks.
 */

export type AbrsmComponentKey =
  | 'piece_a'
  | 'piece_b'
  | 'piece_c'
  | 'scales_arpeggios'
  | 'sight_reading'
  | 'aural'

export interface AbrsmComponentDef {
  key: AbrsmComponentKey
  max: number
  labelEn: string
  labelZh: string
}

export const ABRSM_COMPONENTS: AbrsmComponentDef[] = [
  { key: 'piece_a', max: 30, labelEn: 'Piece A (List A)', labelZh: '曲目 A（列表 A）' },
  { key: 'piece_b', max: 30, labelEn: 'Piece B (List B)', labelZh: '曲目 B（列表 B）' },
  { key: 'piece_c', max: 30, labelEn: 'Piece C (List C)', labelZh: '曲目 C（列表 C）' },
  { key: 'scales_arpeggios', max: 21, labelEn: 'Scales & Arpeggios', labelZh: '音阶与琶音' },
  { key: 'sight_reading', max: 21, labelEn: 'Sight-Reading', labelZh: '视奏测试' },
  { key: 'aural', max: 18, labelEn: 'Aural Tests', labelZh: '听觉测试' },
]

export const ABRSM_MAX_TOTAL = ABRSM_COMPONENTS.reduce((acc, c) => acc + c.max, 0) // 150

export type ExamBand = 'incomplete' | 'developing' | 'pass' | 'merit' | 'distinction'

export interface ExamEvaluation {
  completedCount: number
  totalComponents: number
  scoredPoints: number
  possiblePoints: number
  isComplete: boolean
  band: ExamBand
  bandLabelEn: string
  bandLabelZh: string
}

export function evaluateAbrsmScore(
  scores: Record<AbrsmComponentKey, number | null>,
): ExamEvaluation {
  let completedCount = 0
  let scoredPoints = 0
  let possiblePoints = 0

  for (const def of ABRSM_COMPONENTS) {
    const raw = scores[def.key]
    if (raw === null || raw === undefined || Number.isNaN(raw)) continue
    const clamped = Math.max(0, Math.min(def.max, Math.round(raw)))
    completedCount += 1
    scoredPoints += clamped
    possiblePoints += def.max
  }

  const isComplete = completedCount === ABRSM_COMPONENTS.length
  let band: ExamBand = 'incomplete'
  if (isComplete) {
    if (scoredPoints >= 130) band = 'distinction'
    else if (scoredPoints >= 120) band = 'merit'
    else if (scoredPoints >= 100) band = 'pass'
    else band = 'developing'
  }

  const labels: Record<ExamBand, { en: string; zh: string }> = {
    incomplete: {
      en: `Incomplete (${completedCount}/${ABRSM_COMPONENTS.length} sections assessed)`,
      zh: `待完成（已评 ${completedCount}/${ABRSM_COMPONENTS.length} 项）`,
    },
    developing: { en: 'Below Pass (<100/150)', zh: '未达合格线（<100/150）' },
    pass: { en: 'Pass (100–119/150)', zh: '合格 Pass（100–119/150）' },
    merit: { en: 'Merit (120–129/150)', zh: '良好 Merit（120–129/150）' },
    distinction: { en: 'Distinction (130–150/150)', zh: '优秀 Distinction（130–150/150）' },
  }

  return {
    completedCount,
    totalComponents: ABRSM_COMPONENTS.length,
    scoredPoints,
    possiblePoints,
    isComplete,
    band,
    bandLabelEn: labels[band].en,
    bandLabelZh: labels[band].zh,
  }
}

/** Suggest a scales/arpeggios score (0..21) strictly from measured cents error if real audio exists. */
export function suggestScalesScoreFromCents(meanAbsCents: number | null): number | null {
  if (meanAbsCents === null || !Number.isFinite(meanAbsCents)) return null
  const err = Math.abs(meanAbsCents)
  if (err <= 6) return 20
  if (err <= 10) return 18
  if (err <= 15) return 16
  if (err <= 22) return 13
  return 10
}
