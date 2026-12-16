/**
 * ExamAcademy page (V1.0 Workflow I — Exam Academy, ABRSM-style 150-point
 * entry sheet). Scope: NEW file only. App.tsx routing is mounted by the main
 * agent; this module exports the page component for that integration and
 * does NOT touch App.tsx / main.py / regression scripts / the Ensemble page.
 *
 * EN: Deterministic score-entry workbook, NOT an examiner simulator:
 *   - structure comes read-only from ../lib/examStructure (piece A/B/C 30 +
 *     scales 21 + sight-reading 21 + aural 18 = 150; band thresholds
 *     100/120/130), so nothing is re-hardcoded here;
 *   - per-section number inputs (0..max clamp via performanceLogic), live
 *     total (real-time arithmetic sum), a displayed hard assertion that the
 *     total never exceeds the 150 cap, and a band gate
 *     (<100 / <120 / <130) from EXAM_BAND_THRESHOLDS;
 *   - when all 6 sections are assessed, band labeling reuses
 *     evaluateAbrsmScore() from ../lib/examScoring (the single scoring
 *     authority); for partial entries the band is marked INDICATIVE;
 *   - attempts persist to localStorage (last 20) under data-testid
 *     "exam-history";
 *   - every render carries the honest label: internal training assessment
 *     only — NOT an official ABRSM result (repo rule: no fabricated scores).
 *
 * ZH: ExamAcademy 考级录入页(V1.0 工作流 I)。范围: 仅新增本文件, App.tsx
 *     路由由主代理统一挂载; 不修改 App.tsx/main.py/回归脚本/Ensemble 页。
 *     V1.0 Q(Phase 2 视觉重构): 仪器面板语域换装 — vs-panel/vs-panel-head、
 *     分项行改发丝线行(vs-hairline-row)、总分改 mono 大数字(vs-readout 语法)、
 *     小计/历史改规格行; 录入/钳制/断言/持久化逻辑与全部 data-testid 零改动。
 *     确定性录入汇总工作表, 不是考官模拟器:
 *     - 结构只读复用 ../lib/examStructure(曲目 A/B/C 各 30 + 音阶 21 + 视奏
 *       21 + 听觉 18 = 150; 等级门槛 100/120/130), 本页零重复硬编码;
 *     - 分项 number 输入(0..满分钳制, 用 performanceLogic), 总分实时算术
 *       求和, 并显示"总分不超过 150 上限"的断言结果; 等级分档(<100/<120/
 *       <130)用 EXAM_BAND_THRESHOLDS;
 *     - 6 项全部录入时等级文案复用 ../lib/examScoring 的 evaluateAbrsmScore
 *       (分值唯一权威); 未录满时分档明确标注"仅供参考";
 *     - 练习记录存 localStorage(最近 20 条), data-testid="exam-history";
 *     - 页面全程标注: 内部训练评估, 非 ABRSM 官方成绩(仓库规则: 禁伪造分数)。
 */
import { useMemo, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { AcademyFeedbackLoop } from '../components/academy/AcademyFeedbackLoop'
import { PracticePlanPanel } from '../components/academy/PracticePlanPanel'
import { useI18n } from '../i18n'
import {
  EXAM_BAND_THRESHOLDS,
  EXAM_MAX_TOTAL,
  EXAM_SECTIONS,
  PIECES_TOTAL,
  PIECE_SECTIONS,
  SUPPORTING_TOTAL,
  SUPPORTING_SECTIONS,
} from '../lib/examStructure'
import { evaluateAbrsmScore, type AbrsmComponentKey } from '../lib/examScoring'
import {
  assertTotalWithinCap,
  bandForTotal,
  clampSectionScore,
  trimHistory,
  type ExamBandKey,
} from '../lib/performanceLogic'

const HISTORY_KEY = 'violinsense_exam_academy_v1'
const HISTORY_LIMIT = 20

interface ExamAcademyHistoryEntry {
  id: string
  timestamp: string
  scores: Record<AbrsmComponentKey, number | null>
  total: number
  assessedCount: number
  isComplete: boolean
  /** Indicative band from bandForTotal (thresholds injected from examStructure). */
  band: ExamBandKey
}

function emptyInputs(): Record<AbrsmComponentKey, string> {
  return Object.fromEntries(EXAM_SECTIONS.map((s) => [s.key, ''])) as Record<AbrsmComponentKey, string>
}

function loadHistory(): ExamAcademyHistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(HISTORY_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as ExamAcademyHistoryEntry[]
    if (!Array.isArray(parsed)) return []
    return trimHistory(parsed)
  } catch {
    // localStorage unavailable (private mode / corrupt JSON) — start empty.
    // localStorage 不可用(隐私模式/损坏 JSON) — 从空开始。
    return []
  }
}

function persistHistory(entries: ExamAcademyHistoryEntry[]): void {
  try {
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify(entries))
  } catch {
    // Write failure is non-fatal; the session still shows its own result.
    // 写入失败不致命; 本次会话结果仍在页面上展示。
  }
}

export function ExamAcademy() {
  const { lang } = useI18n()

  // Unassessed sections stay '' (null) — the total never fabricates marks.
  const [inputs, setInputs] = useState<Record<AbrsmComponentKey, string>>(emptyInputs)
  const [history, setHistory] = useState<ExamAcademyHistoryEntry[]>(() => loadHistory())
  const [saveMsg, setSaveMsg] = useState('')

  // Clamped numeric view of the raw inputs (0..max per section, integers).
  const scores = useMemo(() => {
    const out = {} as Record<AbrsmComponentKey, number | null>
    EXAM_SECTIONS.forEach((s) => {
      out[s.key] = clampSectionScore(inputs[s.key], s.max)
    })
    return out
  }, [inputs])

  // Single scoring authority for the complete-exam verdict (examScoring.ts).
  const evaluation = useMemo(() => evaluateAbrsmScore(scores), [scores])

  const capOk = assertTotalWithinCap(evaluation.scoredPoints, EXAM_MAX_TOTAL)

  // Band gate for the running total — thresholds injected from examStructure.
  const indicativeBand: ExamBandKey | null =
    evaluation.completedCount > 0 ? bandForTotal(evaluation.scoredPoints, EXAM_BAND_THRESHOLDS) : null

  const piecesEntered = useMemo(
    () => PIECE_SECTIONS.reduce((acc, s) => acc + (scores[s.key] ?? 0), 0),
    [scores],
  )
  const supportingEntered = useMemo(
    () => SUPPORTING_SECTIONS.reduce((acc, s) => acc + (scores[s.key] ?? 0), 0),
    [scores],
  )

  function bandLabel(band: ExamBandKey): string {
    const zh: Record<ExamBandKey, string> = {
      below_pass: `未达合格 (<${EXAM_BAND_THRESHOLDS.pass})`,
      pass: `合格 Pass (≥${EXAM_BAND_THRESHOLDS.pass})`,
      merit: `良好 Merit (≥${EXAM_BAND_THRESHOLDS.merit})`,
      distinction: `优秀 Distinction (≥${EXAM_BAND_THRESHOLDS.distinction})`,
    }
    const en: Record<ExamBandKey, string> = {
      below_pass: `Below Pass (<${EXAM_BAND_THRESHOLDS.pass})`,
      pass: `Pass (≥${EXAM_BAND_THRESHOLDS.pass})`,
      merit: `Merit (≥${EXAM_BAND_THRESHOLDS.merit})`,
      distinction: `Distinction (≥${EXAM_BAND_THRESHOLDS.distinction})`,
    }
    return (lang === 'zh' ? zh : en)[band]
  }

  function updateSection(key: AbrsmComponentKey, max: number, raw: string) {
    // Canonicalize immediately: out-of-range / garbage input clamps or clears
    // so the displayed value always equals the value used in the total.
    const clamped = clampSectionScore(raw, max)
    setInputs((prev) => ({ ...prev, [key]: clamped === null ? '' : String(clamped) }))
  }

  function resetSheet() {
    setInputs(emptyInputs())
    setSaveMsg('')
  }

  function saveAttempt() {
    if (evaluation.completedCount === 0) return
    const entry: ExamAcademyHistoryEntry = {
      id: `exam_${Date.now().toString(36)}`,
      timestamp: new Date().toISOString(),
      scores: { ...scores },
      total: evaluation.scoredPoints,
      assessedCount: evaluation.completedCount,
      isComplete: evaluation.isComplete,
      band: indicativeBand ?? 'below_pass',
    }
    const next = trimHistory([...history, entry], HISTORY_LIMIT)
    setHistory(next)
    persistHistory(next)
    setSaveMsg(
      lang === 'zh'
        ? `已保存本次录入：${evaluation.scoredPoints} / ${EXAM_MAX_TOTAL}（已评 ${evaluation.completedCount}/6 项）`
        : `Saved attempt: ${evaluation.scoredPoints} / ${EXAM_MAX_TOTAL} (${evaluation.completedCount}/6 sections assessed)`,
    )
    window.setTimeout(() => setSaveMsg(''), 3000)
  }

  function clearHistory() {
    setHistory([])
    persistHistory([])
    setSaveMsg('')
  }

  const bandDisplay = evaluation.isComplete
    ? lang === 'zh' ? evaluation.bandLabelZh : evaluation.bandLabelEn
    : indicativeBand !== null
      ? `${bandLabel(indicativeBand)}${lang === 'zh' ? '（未评完，仅供参考）' : ' (indicative — not fully assessed)'}`
      : lang === 'zh' ? '待录入' : 'No entries yet'

  return (
    <div className="space-y-4">
      {/* 页头: 眉标 + 17px 级标题 + 发丝线下缘 (工作站语域) */}
      {/* Page head: eyebrow + capped title + hairline bottom edge */}
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-outline-variant/40 pb-3">
        <div>
          <div className="vs-eyebrow">
            {lang === 'zh' ? '考级学院 · ABRSM 150 分制' : 'EXAM ACADEMY · 150-POINT SHEET'}
          </div>
          <h1 className="mt-1 text-lg font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? '考级学院' : 'Exam Academy'}
          </h1>
          <p className="mt-1 max-w-3xl text-xs leading-relaxed text-on-surface-variant">
            {lang === 'zh'
              ? 'ABRSM 风格 150 分制确定性录入工作表：分项录入 → 总分实时计算 → 等级分档 → 记录留存。结构常量复用 examStructure，分值权威为 examScoring。'
              : 'ABRSM-style deterministic 150-point entry sheet: per-section entry → live total → band gate → persisted records. Structure from examStructure; scoring authority is examScoring.'}
          </p>
        </div>
        <CapabilityTag status="implemented" />
      </header>

      {/* Honest-scope banner (repo rule: never present as an official grade) */}
      <div className="border-l-2 border-l-champagne bg-champagne-soft/40 p-3.5">
        <p className="text-sm text-on-surface" data-testid="exam-scope-notice">
          <Icon name="verified_user" className="mr-1 inline align-[-2px] text-[16px] text-champagne" />
          {lang === 'zh'
            ? '内部训练评估，非 ABRSM 官方成绩。本页为教师/学生自评录入工具，不含考官环节，分数不具备任何官方效力。'
            : 'Internal training assessment only — NOT an official ABRSM result. This is a self/teacher entry tool with no examiner session; scores carry no official standing.'}
        </p>
        <p className="mt-1.5 text-xs leading-relaxed text-on-surface-variant">
          {lang === 'zh'
            ? `结构：曲目 A/B/C 各 ${PIECE_SECTIONS[0].max} 分 + 音阶与琶音 ${EXAM_SECTIONS[3].max} + 视奏 ${EXAM_SECTIONS[4].max} + 听觉 ${EXAM_SECTIONS[5].max} = ${EXAM_MAX_TOTAL}。等级门槛：合格 ≥${EXAM_BAND_THRESHOLDS.pass} · 良好 ≥${EXAM_BAND_THRESHOLDS.merit} · 优秀 ≥${EXAM_BAND_THRESHOLDS.distinction}（总分 ${EXAM_MAX_TOTAL}）。`
            : `Structure: Pieces A/B/C ${PIECE_SECTIONS[0].max} each + Scales ${EXAM_SECTIONS[3].max} + Sight-Reading ${EXAM_SECTIONS[4].max} + Aural ${EXAM_SECTIONS[5].max} = ${EXAM_MAX_TOTAL}. Bands: Pass ≥${EXAM_BAND_THRESHOLDS.pass} · Merit ≥${EXAM_BAND_THRESHOLDS.merit} · Distinction ≥${EXAM_BAND_THRESHOLDS.distinction} (of ${EXAM_MAX_TOTAL}).`}
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        {/* Per-section entry */}
        <section className="vs-panel">
          <div className="vs-panel-head">
            <span>{lang === 'zh' ? '分项录入 · Section Entry' : 'Section Entry'}</span>
            <span className="tabular-metrics text-[11px] text-silver-meta">0–max · int</span>
          </div>
          <div className="px-4 py-1">
            {EXAM_SECTIONS.map((s) => (
              <div
                key={s.key}
                className="vs-hairline-row flex-wrap gap-3"
              >
                <div className="min-w-0">
                  <div className="text-[13px] font-medium text-on-surface">
                    {lang === 'zh' ? s.labelZh : s.labelEn}
                    {s.group === 'pieces' ? '' : ''}
                  </div>
                  <div className="vs-readout-unit mt-0.5">
                    {s.group === 'pieces'
                      ? lang === 'zh' ? '曲目组' : 'Pieces group'
                      : lang === 'zh' ? '辅助测试组' : 'Supporting tests'}
                  </div>
                </div>
                <label className="flex shrink-0 items-center gap-2 text-xs text-silver-meta">
                  <span className="tabular-metrics text-[11px]">0–{s.max}</span>
                  <input
                    type="number"
                    data-testid={`exam-${s.key.replace(/_/g, '-')}`}
                    min={0}
                    max={s.max}
                    step={1}
                    value={inputs[s.key]}
                    onChange={(e) => updateSection(s.key, s.max, e.target.value)}
                    placeholder={lang === 'zh' ? '未评' : 'n/a'}
                    className="studio-input tabular-metrics w-20 px-2 py-1.5 text-right text-sm text-on-surface"
                  />
                </label>
              </div>
            ))}
          </div>
          <div className="flex gap-2 border-t border-outline-variant/40 px-4 py-3">
            <button
              type="button"
              data-testid="exam-reset"
              onClick={resetSheet}
              className="btn-secondary px-3 py-1.5 text-xs"
            >
              <Icon name="restart_alt" className="text-[15px]" />
              <span>{lang === 'zh' ? '清空重录' : 'Reset sheet'}</span>
            </button>
          </div>
        </section>

        {/* Live total + band + cap assertion */}
        <section className="vs-panel h-fit">
          <div className="vs-panel-head">
            <span>{lang === 'zh' ? '总分与等级 · Total & Band' : 'Total & Band'}</span>
            <span className="tabular-metrics text-[11px] text-silver-meta">
              {lang === 'zh' ? '已评' : 'assessed'} {evaluation.completedCount}/6
            </span>
          </div>
          <div className="px-4 py-4">
            {/* 一屏唯一的大数字: mono tabular (§3.3 hero-num / §3.2 等宽硬规则) */}
            {/* The page's single hero number: mono tabular */}
            <div className="vs-well p-4 text-center">
              <div className="vs-readout-label">
                {lang === 'zh' ? '总分 · Total' : 'Total'}
              </div>
              <div data-testid="exam-total" className="tabular-metrics mt-1 text-4xl font-medium text-on-surface">
                {evaluation.scoredPoints}
                <span className="ml-1 text-lg text-silver-meta">/ {EXAM_MAX_TOTAL}</span>
              </div>
              <div data-testid="exam-band" className="mt-2 text-sm font-medium text-champagne">
                {bandDisplay}
              </div>
              <div
                data-testid="exam-cap-check"
                className={`mt-3 rounded border px-2 py-1 text-[11px] ${
                  capOk
                    ? 'border-emerald-400/40 bg-emerald-400/10 text-emerald-400'
                    : 'border-error-red/50 bg-error-red/15 text-error'
                }`}
              >
                {capOk
                  ? lang === 'zh'
                    ? `150 分上限断言：通过（${evaluation.scoredPoints} ≤ ${EXAM_MAX_TOTAL}）`
                    : `Cap assertion: PASS (${evaluation.scoredPoints} ≤ ${EXAM_MAX_TOTAL})`
                  : lang === 'zh'
                    ? `150 分上限断言：失败（超出 ${EXAM_MAX_TOTAL}，录入异常）`
                    : `Cap assertion: FAIL (exceeds ${EXAM_MAX_TOTAL} — invalid entry)`}
              </div>
            </div>
            <div className="mt-3">
              <div className="vs-hairline-row text-xs">
                <span className="text-on-surface-variant">{lang === 'zh' ? '曲目组小计' : 'Pieces subtotal'}</span>
                <span className="tabular-metrics text-on-surface">
                  {piecesEntered} / {PIECES_TOTAL}
                </span>
              </div>
              <div className="vs-hairline-row text-xs">
                <span className="text-on-surface-variant">{lang === 'zh' ? '辅助测试小计' : 'Supporting subtotal'}</span>
                <span className="tabular-metrics text-on-surface">
                  {supportingEntered} / {SUPPORTING_TOTAL}
                </span>
              </div>
            </div>
            <button
              type="button"
              data-testid="exam-save"
              onClick={saveAttempt}
              disabled={evaluation.completedCount === 0}
              className="btn-primary mt-4 w-full px-4 py-2 text-sm disabled:opacity-50"
            >
              <Icon name="save" className="text-[16px]" />
              <span>{lang === 'zh' ? '保存本次录入' : 'Save attempt'}</span>
            </button>
            {saveMsg && (
              <p className="mt-2 text-xs text-emerald-400" data-testid="exam-save-msg">
                {saveMsg}
              </p>
            )}
          </div>
        </section>
      </div>

      {/* Persisted attempts (testid lives on the always-present container) */}
      <section className="vs-panel" data-testid="exam-history">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? '练习记录 · Records' : 'Records'}</span>
          <span className="flex items-center gap-3">
            <span className="tabular-metrics text-[11px] text-silver-meta">last {HISTORY_LIMIT} · localStorage</span>
            <button
              type="button"
              data-testid="exam-clear-history"
              onClick={clearHistory}
              disabled={history.length === 0}
              className="btn-secondary px-2.5 py-1 text-xs disabled:opacity-50"
            >
              {lang === 'zh' ? '清空记录' : 'Clear records'}
            </button>
          </span>
        </div>
        <div className="px-4 py-3">
          {history.length === 0 ? (
            <p className="text-xs text-silver-meta" data-testid="exam-history-empty">
              {lang === 'zh' ? '暂无练习记录（不做任何预置假记录）。' : 'No records yet (nothing is pre-seeded).'}
            </p>
          ) : (
            <ul data-testid="exam-history-list" className="py-1">
              {[...history].reverse().map((h) => (
                <li
                  key={h.id}
                  className="vs-hairline-row flex-wrap gap-x-4 gap-y-1 text-xs"
                >
                  <span className="tabular-metrics text-[11px] text-silver-meta">{new Date(h.timestamp).toLocaleString()}</span>
                  <span className="tabular-metrics font-medium text-on-surface">
                    {h.total} / {EXAM_MAX_TOTAL}
                  </span>
                  <span className="text-champagne">
                    {h.isComplete ? bandLabel(h.band) : `${bandLabel(h.band)}${lang === 'zh' ? '（未评完）' : ' (partial)'} ${h.assessedCount}/6`}
                  </span>
                  <span className="tabular-metrics text-[11px] text-silver-meta">
                    {lang === 'zh' ? '已评' : 'assessed'} {h.assessedCount}/6
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      {/* Academy 考级练习闭环(V1.0 R5 Agent AA): 把上方录入的自评分项(经
          evaluateAbrsmScore 同一来源钳制)提交为练习报告, 并按 ABRSM 备考目标
          生成练习计划。150 分域数学零改动; 自评≠官方评分的诚实标注保留。 */}
      {/* Academy exam loop (V1.0 R5 Agent AA): submits the self-assessed
          components entered above (clamped by the same source) as a practice
          report and generates an ABRSM-prep practice plan. The 150-point
          math is untouched; the honest self-assessment (NOT official)
          labeling is preserved. */}
      <section className="vs-panel" data-testid="exam-academy">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? 'Academy 练习闭环 · Feedback Loop' : 'Academy Feedback Loop'}</span>
          <span className="text-[11px] text-silver-meta">
            {lang === 'zh' ? '规则引擎 · 平台自评' : 'rules engine · platform self-assessment'}
          </span>
        </div>
        <div className="space-y-4 px-4 py-3">
          <AcademyFeedbackLoop
            lang={lang}
            measurements={[]}
            exam={scores}
            note="exam_academy"
            testIdPrefix="exam-academy-loop"
          />
          <PracticePlanPanel
            lang={lang}
            measurements={[]}
            defaultGoalKind="abrsm_exam"
            lockGoalKind
            testIdPrefix="exam-academy-plan"
          />
        </div>
      </section>
    </div>
  )
}
