import { useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { CommandPalette, type CommandItem } from '../components/shell/CommandPalette'
import { useI18n } from '../i18n'
import { midiToNoteName, studioSynth } from '../lib/audioEngine'
import {
  ABRSM_COMPONENTS,
  evaluateAbrsmScore,
  suggestScalesScoreFromCents,
  type AbrsmComponentKey,
} from '../lib/examScoring'
import { musicxmlToMusicIR } from '../lib/musicir'
import { useStudio } from '../lib/studioStore'

const GRADES = ['ABRSM Grade 1', 'ABRSM Grade 3', 'ABRSM Grade 5', 'ABRSM Grade 8']
const SCALES: Array<{ name: string; midis: number[] }> = [
  { name: 'A Major (1 Oct)', midis: [69, 71, 73, 74, 76, 78, 80, 81, 80, 78, 76, 74, 73, 71, 69] },
  { name: 'G Major Arpeggio', midis: [55, 59, 62, 67, 71, 74, 79, 74, 71, 67, 62, 59, 55] },
  { name: 'D Minor Melodic', midis: [62, 64, 65, 67, 69, 71, 73, 74, 72, 70, 69, 67, 65, 64, 62] },
  { name: 'E Minor Natural', midis: [64, 66, 67, 69, 71, 72, 74, 76, 74, 72, 71, 69, 67, 66, 64] },
]

const AURAL_INTERVALS = [
  { label: 'Minor 3rd (m3)', semitones: 3 },
  { label: 'Major 3rd (M3)', semitones: 4 },
  { label: 'Perfect 4th (P4)', semitones: 5 },
  { label: 'Perfect 5th (P5)', semitones: 7 },
  { label: 'Octave (P8)', semitones: 12 },
]

export function Exams() {
  const { lang } = useI18n()
  const navigate = useNavigate()
  const { latestEvidence, setActiveScore, examAttempts, addExamAttempt } = useStudio()

  const [grade, setGrade] = useState(GRADES[2])
  // Strictly empty (null) on initial load — NEVER fabricate 150/150!
  const [scores, setScores] = useState<Record<AbrsmComponentKey, number | null>>({
    piece_a: null,
    piece_b: null,
    piece_c: null,
    scales_arpeggios: null,
    sight_reading: null,
    aural: null,
  })

  // Interactive Drills State
  const [sightNotes, setSightNotes] = useState<number[]>([69, 71, 73, 74, 76, 74, 73, 69])
  const [auralTarget, setAuralTarget] = useState(AURAL_INTERVALS[3])
  const [auralFeedback, setAuralFeedback] = useState('')
  const [auralStats, setAuralStats] = useState({ correct: 0, total: 0 })

  // Rhythm Tap Drill
  const [rhythmMsErr, setRhythmMsErr] = useState<number | null>(null)
  const tapTimesRef = useRef<number[]>([])
  const [saveMsg, setSaveMsg] = useState('')

  const evaluation = useMemo(() => evaluateAbrsmScore(scores), [scores])
  const measuredScaleSuggestion = useMemo(
    () => (latestEvidence ? suggestScalesScoreFromCents(latestEvidence.mean_cents_error) : null),
    [latestEvidence],
  )

  function updateComponent(key: AbrsmComponentKey, rawVal: string, max: number) {
    if (rawVal.trim() === '') {
      setScores((prev) => ({ ...prev, [key]: null }))
      return
    }
    const n = Math.max(0, Math.min(max, Math.round(Number(rawVal) || 0)))
    setScores((prev) => ({ ...prev, [key]: n }))
  }

  function applyMeasuredScales() {
    if (measuredScaleSuggestion === null) return
    setScores((prev) => ({ ...prev, scales_arpeggios: measuredScaleSuggestion }))
  }

  function clearAllScores() {
    setScores({
      piece_a: null,
      piece_b: null,
      piece_c: null,
      scales_arpeggios: null,
      sight_reading: null,
      aural: null,
    })
  }

  async function saveVerifiedAttempt() {
    if (!evaluation.isComplete) return
    const gradeNum = parseInt(grade.replace(/\D+/g, ''), 10) || 5
    await addExamAttempt({
      id: `exam_${Date.now().toString(36)}`,
      syllabusId: 'abrsm_practical_150',
      instrument: 'violin',
      grade: gradeNum,
      createdAt: new Date().toISOString(),
      components: scores,
      scoredPoints: evaluation.scoredPoints,
      possiblePoints: evaluation.possiblePoints,
      band: evaluation.band,
    })
    setSaveMsg(
      lang === 'zh'
        ? `已保存本次自测记录：${evaluation.scoredPoints} / 150 (${evaluation.bandLabelZh})`
        : `Saved self-assessment attempt: ${evaluation.scoredPoints} / 150 (${evaluation.bandLabelEn})`,
    )
    window.setTimeout(() => setSaveMsg(''), 3000)
  }

  function generateSightReading() {
    const scale = [62, 64, 66, 67, 69, 71, 73, 74, 76]
    let idx = 4
    const seq: number[] = [scale[idx]]
    for (let i = 1; i < 8; i++) {
      const step = Math.floor(Math.random() * 5) - 2
      idx = Math.max(0, Math.min(scale.length - 1, idx + step))
      seq.push(scale[idx])
    }
    setSightNotes(seq)
  }

  function playAuralQuestion(nextQuestion = false) {
    const chosen = nextQuestion
      ? AURAL_INTERVALS[Math.floor(Math.random() * AURAL_INTERVALS.length)]
      : auralTarget
    setAuralTarget(chosen)
    setAuralFeedback('')
    const root = 64
    studioSynth.playNote(root, 0.75, 'piano', 0.72, 0)
    studioSynth.playNote(root + chosen.semitones, 0.9, 'piano', 0.72, 0.55)
  }

  function answerAural(semitones: number) {
    const ok = semitones === auralTarget.semitones
    const nextCorrect = auralStats.correct + (ok ? 1 : 0)
    const nextTotal = auralStats.total + 1
    setAuralStats({ correct: nextCorrect, total: nextTotal })
    setAuralFeedback(
      ok
        ? lang === 'zh'
          ? `回答正确！(${auralTarget.label})`
          : `Correct! (${auralTarget.label})`
        : lang === 'zh'
          ? `实际音程为 ${auralTarget.label}`
          : `Actual interval: ${auralTarget.label}`,
    )
    // Offer real measured aural score mapping (0..18) after >=3 questions
    if (nextTotal >= 3) {
      const est = Math.round((nextCorrect / nextTotal) * 18)
      setScores((prev) => ({ ...prev, aural: est }))
    }
  }

  function handleRhythmTap() {
    const now = performance.now()
    const arr = [...tapTimesRef.current, now].slice(-5)
    tapTimesRef.current = arr
    studioSynth.playClick(arr.length % 4 === 1)
    if (arr.length >= 4) {
      const intervals: number[] = []
      for (let i = 1; i < arr.length; i++) intervals.push(arr[i] - arr[i - 1])
      const targetMs = 600 // 100 BPM reference
      const meanAbsErr = intervals.reduce((acc, v) => acc + Math.abs(v - targetMs), 0) / intervals.length
      setRhythmMsErr(Math.round(meanAbsErr))
    }
  }

  async function importPrivateExamScore(file: File) {
    const xml = await file.text()
    const parsed = musicxmlToMusicIR(xml, `${grade} — ${file.name.replace(/\.(musicxml|xml)$/i, '')}`)
    setActiveScore(parsed)
    navigate('/scores')
  }

  // ---- Ctrl+K: 本页真实动作 ----
  const commands: CommandItem[] = [
    { id: 'new-phrase', label: lang === 'zh' ? '生成新视奏片段' : 'New sight-reading phrase', run: generateSightReading },
    { id: 'hear-phrase', label: lang === 'zh' ? '试听视奏片段' : 'Hear sight-reading phrase', run: () => sightNotes.forEach((m, i) => studioSynth.playNote(m, 0.45, 'violin', 0.65, i * 0.42)) },
    { id: 'new-interval', label: lang === 'zh' ? '播放新听力音程' : 'Play new aural interval', run: () => playAuralQuestion(true) },
    { id: 'replay-interval', label: lang === 'zh' ? '重听当前音程' : 'Replay current interval', run: () => playAuralQuestion(false) },
    { id: 'apply-scales', label: lang === 'zh' ? '填入实测音阶建议分' : 'Apply measured scales score', run: applyMeasuredScales },
    { id: 'clear-scores', label: lang === 'zh' ? '清空重填评分表' : 'Clear the scorecard', run: clearAllScores },
  ]

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="vs-eyebrow mb-1 block">
            {lang === 'zh' ? '工作站 · WORKSTATION' : 'WORKSTATION'}
          </span>
          <h1 className="text-[17px] font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? 'ABRSM 考级训练与严谨 150 分自测系统' : 'Exam Academy & Exact 150-Point Self-Check'}
          </h1>
          <p className="mt-1 text-xs text-on-surface-variant">
            {lang === 'zh'
              ? '严格遵循 30+30+30+21+21+18 = 150 精确加总，零虚假默认分数，明确区分平台练习自测与官方考级成绩'
              : 'Exact 30+30+30+21+21+18 = 150 arithmetic, zero fabricated defaults, clear boundary between platform self-check and official ABRSM grades'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={grade}
            onChange={(e) => setGrade(e.target.value)}
            className="studio-input rounded-lg px-3 py-2 text-xs font-medium"
          >
            {GRADES.map((g) => (
              <option key={g} value={g}>
                {g}
              </option>
            ))}
          </select>
          <label className="btn-secondary cursor-pointer text-xs">
            <Icon name="upload_file" className="text-[16px]" />
            <span>{lang === 'zh' ? '导入个人考级 MusicXML' : 'Import Private Exam XML'}</span>
            <input
              type="file"
              accept=".xml,.musicxml"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void importPrivateExamScore(f)
                e.currentTarget.value = ''
              }}
            />
          </label>
        </div>
      </header>

      {/* Honest Disclaimer Banner — 香槟金左缘细线(身份/边界, 非数据) */}
      <div className="vs-panel border-l-2 border-l-champagne px-4 py-3 text-xs text-on-surface-variant">
        <strong className="text-on-surface">
          {lang === 'zh' ? '评分合规声明：' : 'Scoring Integrity Notice: '}
        </strong>
        {lang === 'zh'
          ? '本模块采用与 ABRSM 公开大纲一致的 150 分结构（3 首乐曲各 30 + 音阶琶音 21 + 视奏 21 + 听力 18 = 150；100 Pass / 120 Merit / 130 Distinction），总分严格等于六个实填分项之和，未填齐全部 6 项时绝不输出总分或通过等级。本结果为平台练习自测，不构成官方考级评定。'
          : 'This rubric follows the public ABRSM 150-point structure (30+30+30+21+21+18 = 150; 100 Pass / 120 Merit / 130 Distinction). Total strictly equals the sum of all 6 entered components; incomplete forms never show a fabricated total. This is a practice self-check, NOT an official ABRSM grade.'}
      </div>

      {/* Exact 150-Point Scorecard */}
      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-12">
        <div className="vs-panel lg:col-span-7">
          <div className="vs-panel-head">
            <span>
              {grade} — {lang === 'zh' ? '6 项精确加总评分表' : '6-Component Exact Scorecard'}
            </span>
            <span className="tabular-metrics text-[10px] text-silver-meta">
              {lang === 'zh'
                ? `${evaluation.completedCount} / 6 项 · ${evaluation.scoredPoints} / ${evaluation.possiblePoints || 150}`
                : `${evaluation.completedCount} / 6 entered · ${evaluation.scoredPoints} / ${evaluation.possiblePoints || 150}`}
            </span>
          </div>
          <div className="p-5">
            {/* hero-num: 一屏唯一大数字 — 未填齐时诚实显示 “— / 150”(禁虚构总分) */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs text-silver-meta">
                {lang === 'zh'
                  ? `已填写 ${evaluation.completedCount} / 6 项 · 已填小计 ${evaluation.scoredPoints} / ${evaluation.possiblePoints || 150}`
                  : `${evaluation.completedCount} / 6 entered · Scored ${evaluation.scoredPoints} / ${evaluation.possiblePoints || 150}`}
              </p>
              <div className="text-right">
                <div className="tabular-metrics text-3xl font-semibold text-primary">
                  {evaluation.isComplete ? `${evaluation.scoredPoints} / 150` : '— / 150'}
                </div>
                <div className="text-xs font-semibold text-champagne-strong">
                  {lang === 'zh' ? evaluation.bandLabelZh : evaluation.bandLabelEn}
                </div>
              </div>
            </div>

            <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
              {ABRSM_COMPONENTS.map((comp) => {
                const val = scores[comp.key]
                return (
                  <div key={comp.key} className="vs-well p-3.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-on-surface">
                        {lang === 'zh' ? comp.labelZh : comp.labelEn}
                      </span>
                      <span className="tabular-metrics text-silver-meta">
                        {val !== null ? val : '—'} / {comp.max}
                      </span>
                    </div>
                    <div className="mt-2 flex items-center gap-2">
                      <input
                        type="number"
                        min={0}
                        max={comp.max}
                        aria-label={`${lang === 'zh' ? comp.labelZh : comp.labelEn} 分数`}
                        placeholder={`0–${comp.max}`}
                        value={val === null ? '' : val}
                        onChange={(e) => updateComponent(comp.key, e.target.value, comp.max)}
                        className="studio-input w-24 rounded-md px-2.5 py-1.5 text-xs tabular-metrics"
                      />
                      <input
                        type="range"
                        min={0}
                        max={comp.max}
                        aria-label={`${lang === 'zh' ? comp.labelZh : comp.labelEn} 滑块`}
                        value={val ?? 0}
                        onChange={(e) => updateComponent(comp.key, e.target.value, comp.max)}
                        className="flex-1 accent-primary-container"
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          </div>

          {/* Evidence-Grounded Scales Helper + Save */}
          <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-outline-variant/40 p-5 pt-4">
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={measuredScaleSuggestion === null}
                onClick={applyMeasuredScales}
                className="btn-secondary text-xs disabled:opacity-45"
              >
                <Icon name="graphic_eq" className="text-[16px]" />
                <span>
                  {measuredScaleSuggestion !== null
                    ? lang === 'zh'
                      ? `填入实测音阶建议分 (${measuredScaleSuggestion}/21)`
                      : `Apply Measured Scales (${measuredScaleSuggestion}/21)`
                    : lang === 'zh'
                      ? '请先在练琴室录音以测量音阶分'
                      : 'Record in Practice to Measure Scales'}
                </span>
              </button>
              <button type="button" onClick={clearAllScores} className="btn-secondary text-xs">
                {lang === 'zh' ? '清空重填' : 'Clear'}
              </button>
            </div>

            <button
              type="button"
              disabled={!evaluation.isComplete}
              onClick={() => void saveVerifiedAttempt()}
              className="btn-primary text-xs disabled:opacity-45"
            >
              <Icon name="save" className="text-[16px]" />
              <span>{lang === 'zh' ? '保存本次自测记录' : 'Save Self-Check'}</span>
            </button>
          </div>

          {saveMsg && (
            <div className="mx-5 mb-5 rounded-lg border border-primary-container/50 bg-primary-container/15 px-3 py-2 text-xs text-primary">
              {saveMsg}
            </div>
          )}
        </div>

        {/* Right Rail: Interactive Exam Drills */}
        <div className="space-y-2.5 lg:col-span-5">
          {/* 1. Scales & Arpeggios Audition */}
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh' ? '音阶与琶音示范' : 'Scales & Arpeggios Reference'}
              </span>
              <CapabilityTag status="tested" />
            </div>
            <div className="grid grid-cols-2 gap-2 p-4">
              {SCALES.map((sc) => (
                <button
                  key={sc.name}
                  type="button"
                  onClick={() => {
                    sc.midis.forEach((m, i) => studioSynth.playNote(m, 0.36, 'violin', 0.65, i * 0.28))
                  }}
                  className="vs-well px-3 py-2 text-left text-xs font-medium text-on-surface transition-colors hover:border-primary-container/60"
                >
                  <Icon name="play_arrow" className="mr-1 align-middle text-[14px] text-primary" />
                  {sc.name}
                </button>
              ))}
            </div>
          </div>

          {/* 2. Sight-Reading Generator */}
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh' ? '随机视奏片段训练' : 'Sight-Reading Phrase Drill'}
              </span>
              <div className="flex gap-1.5">
                <button type="button" onClick={generateSightReading} className="btn-secondary px-2 py-1 text-xs">
                  {lang === 'zh' ? '换一题' : 'New Phrase'}
                </button>
                <button
                  type="button"
                  onClick={() =>
                    sightNotes.forEach((m, i) => studioSynth.playNote(m, 0.45, 'violin', 0.65, i * 0.42))
                  }
                  className="btn-primary px-2 py-1 text-xs"
                >
                  {lang === 'zh' ? '试听' : 'Hear'}
                </button>
              </div>
            </div>
            <div className="vs-well m-4 flex flex-wrap gap-1.5 p-3">
              {sightNotes.map((m, i) => (
                <span
                  key={`${i}-${m}`}
                  className="rounded bg-graphite-surface px-2.5 py-1 font-data-mono text-xs font-semibold text-on-surface"
                >
                  {midiToNoteName(m)}
                </span>
              ))}
            </div>
          </div>

          {/* 3. Aural Interval Quiz & Rhythm Tap */}
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh' ? '听力音程辨别（满 3 题自动计入听力参考分）' : 'Aural Interval Quiz'}
              </span>
              <span className="tabular-metrics text-xs normal-case tracking-normal text-primary">
                {auralStats.correct}/{auralStats.total}
              </span>
            </div>
            <div className="space-y-4 p-5">
              <div>
              <div className="mt-2.5 flex flex-wrap gap-2">
                <button type="button" onClick={() => playAuralQuestion(true)} className="btn-amber py-1.5 text-xs">
                  <Icon name="hearing" className="text-[15px]" />
                  <span>{lang === 'zh' ? '播放新音程' : 'New Interval'}</span>
                </button>
                <button type="button" onClick={() => playAuralQuestion(false)} className="btn-secondary py-1.5 text-xs">
                  {lang === 'zh' ? '重听' : 'Replay'}
                </button>
              </div>
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {AURAL_INTERVALS.map((iv) => (
                  <button
                    key={iv.label}
                    type="button"
                    onClick={() => answerAural(iv.semitones)}
                    className="rounded-md border border-outline-variant/60 bg-graphite-surface px-2.5 py-1 text-[11px] font-medium text-on-surface hover:border-primary-container"
                  >
                    {iv.label}
                  </button>
                ))}
              </div>
              {auralFeedback && <p className="mt-2 text-xs font-medium text-primary">{auralFeedback}</p>}
              </div>

              <div className="border-t border-outline-variant/40 pt-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-on-surface">
                    {lang === 'zh' ? '节奏稳定性点击测试 (目标 100 BPM = 600ms)' : 'Rhythm Tap Drill (100 BPM = 600ms)'}
                  </span>
                  <button type="button" onClick={handleRhythmTap} className="btn-secondary px-2 py-1 text-xs">
                    {lang === 'zh' ? '点击打拍' : 'Tap Beat'}
                  </button>
                </div>
                <p className="tabular-metrics mt-1.5 text-xs text-silver-meta">
                  {rhythmMsErr !== null
                    ? lang === 'zh'
                      ? `最近 4 拍平均时值偏差：±${rhythmMsErr} ms`
                      : `Mean timing error over last 4 beats: ±${rhythmMsErr} ms`
                    : lang === 'zh'
                      ? '连续稳定点击 4 下即可测出毫秒级节奏偏差。'
                      : 'Tap steadily 4 times to measure millisecond timing accuracy.'}
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Persistent Exam Self-Check History */}
      <div className="vs-panel">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? '历史考级自测记录 (IndexedDB 持久化)' : 'Saved Self-Check History (IndexedDB)'}
          </span>
          <span className="tabular-metrics text-[10px] text-silver-meta">{examAttempts.length}</span>
        </div>
        <div className="p-5 text-xs">
        {examAttempts.length === 0 ? (
          <p className="text-silver-meta">
            {lang === 'zh'
              ? '暂无已保存的考级自测记录。填满全部 6 项并点击「保存本次自测记录」后将永久留存。'
              : 'No saved attempts yet. Complete all 6 components and click Save Self-Check.'}
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {examAttempts.map((att) => (
              <div key={att.id} className="vs-well p-3.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-on-surface">ABRSM Grade {att.grade}</span>
                  <span className="tabular-metrics font-semibold text-primary">
                    {att.scoredPoints} / {att.possiblePoints}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px] text-silver-meta">
                  <span className="text-champagne-strong">{att.band}</span>
                  <span className="tabular-metrics">{new Date(att.createdAt).toLocaleDateString()}</span>
                </div>
              </div>
            ))}
          </div>
        )}
        </div>
      </div>

      <CommandPalette commands={commands} kbdHint="Ctrl K" />
    </div>
  )
}
