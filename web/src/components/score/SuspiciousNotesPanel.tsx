/**
 * 识谱纠错面板(R5 Agent X)— 可疑音符启发式列表。
 *
 * 规则(客户端启发式, 明确标注为规则而非模型置信度):
 *  1. 超音域: 超出目标乐器物理音域(violin G3..A6 / guitar E2..B5 / piano 全域)
 *  2. 时值异常: < 0.25 拍(识别碎屑)或 > 8 拍(识别粘连)
 *  3. 同刻同高: 完全相同 onset+pitch 的重叠音符(转录双触发)
 * 置信度诚实标注: 现有引擎(Basic Pitch / Transkun / Audiveris)均不输出逐音符
 * 置信度 — 列表头部如实声明"规则启发式", 绝不冒充模型置信度。
 *
 * EN: Suspicious-note audit list (client-side heuristics, explicitly labeled as
 * rules rather than model confidence): out-of-range pitches, abnormal
 * durations, duplicate same-onset-same-pitch notes. The header states
 * honestly that current engines emit no per-note confidence.
 */
import type { InstrumentKind, ScoreEventTS } from '../../lib/musicir'

export interface SuspiciousNote {
  eventId: string
  index: number
  reasonZh: string
  reasonEn: string
  rule: 'range' | 'duration' | 'duplicate'
}

const RANGE_BY_INSTRUMENT: Record<InstrumentKind, [number, number]> = {
  violin: [55, 81],
  guitar: [40, 83],
  piano: [21, 108],
}

export function detectSuspiciousNotes(
  events: ScoreEventTS[],
  instrument: InstrumentKind,
): SuspiciousNote[] {
  const [lo, hi] = RANGE_BY_INSTRUMENT[instrument]
  const seen = new Map<string, number>()   // onset|midi → 首个 index
  const out: SuspiciousNote[] = []
  events.forEach((ev, i) => {
    if (ev.kind !== 'note' || ev.midi === null) return
    if (ev.midi < lo || ev.midi > hi) {
      out.push({
        eventId: ev.event_id, index: i, rule: 'range',
        reasonZh: `音域外 (MIDI ${ev.midi}, ${ev.pitch_name ?? ''} 超出 ${instrument} 音域)`,
        reasonEn: `out of ${instrument} range (MIDI ${ev.midi}, ${ev.pitch_name ?? ''})`,
      })
    }
    if (ev.duration_beats < 0.25 || ev.duration_beats > 8) {
      out.push({
        eventId: ev.event_id, index: i, rule: 'duration',
        reasonZh: `时值异常 (${ev.duration_beats.toFixed(2)} 拍)`,
        reasonEn: `abnormal duration (${ev.duration_beats.toFixed(2)} beats)`,
      })
    }
    const key = `${ev.onset_beats}|${ev.midi}`
    const firstIdx = seen.get(key)
    if (firstIdx !== undefined) {
      out.push({
        eventId: ev.event_id, index: i, rule: 'duplicate',
        reasonZh: `与第 ${firstIdx + 1} 个音符同刻同高(疑似双触发)`,
        reasonEn: `duplicate of note #${firstIdx + 1} (same onset & pitch)`,
      })
    } else {
      seen.set(key, i)
    }
  })
  return out
}

export interface SuspiciousNotesPanelProps {
  suspicious: SuspiciousNote[]
  zh: boolean
  onSelect: (eventId: string) => void
}

export function SuspiciousNotesPanel({ suspicious, zh, onSelect }: SuspiciousNotesPanelProps) {
  if (suspicious.length === 0) {
    return (
      <div className="studio-inset rounded-lg p-3 text-xs text-emerald-400">
        {zh
          ? '纠错审计通过: 未发现超音域/时值异常/重复触发音符。'
          : 'Audit passed: no out-of-range, abnormal-duration, or duplicate notes.'}
      </div>
    )
  }
  return (
    <div className="studio-inset max-h-56 space-y-1.5 overflow-y-auto rounded-lg p-2">
      <p className="px-1 pb-1 text-[11px] text-silver-meta">
        {zh
          ? '审计方式: 客户端规则启发式(非模型置信度 — 当前引擎均不输出逐音符置信度)'
          : 'Audit method: client-side rule heuristics (NOT model confidence — current engines emit none)'}
      </p>
      {suspicious.map((s) => (
        <button
          key={s.eventId}
          type="button"
          data-testid={`sus-item-${s.index + 1}`}
          onClick={() => onSelect(s.eventId)}
          className="flex w-full items-center justify-between gap-2 rounded-md border
            border-amber-glow/30 bg-amber-glow/5 px-2.5 py-1.5 text-left text-xs
            text-amber-glow hover:bg-amber-glow/10"
        >
          <span>
            #{s.index + 1} · {zh ? s.reasonZh : s.reasonEn}
          </span>
          <span className="text-[11px] text-silver-meta">
            {zh ? '定位' : 'locate'} →
          </span>
        </button>
      ))}
    </div>
  )
}
