/**
 * 三版本对照面板(R5 Agent X)。
 *
 * 版本语义(与编辑会话一致):
 *  - 原始(original): 引擎输出(转录/识谱加载时刻的快照) — 只读基线
 *  - 增强(baseline): 纠错后已提交态(修复/覆盖层提交之后的 baseline)
 *  - 用户编辑(present): 当前草稿(含未提交编辑)
 * diff 用逐字段比较给出 added/deleted/repitched/moved/voice 计数 — 不假装
 * 能做语义 diff。original 为 null(本地乐谱非管线产物)时如实显示"无引擎原始版"。
 *
 * EN: three-version panel — original (engine output snapshot), enhanced
 * (committed corrections baseline), user edit (current draft). Field-wise diff
 * counts; shows "no engine original" honestly when the score is a local one.
 */
import type { ScoreEventTS } from '../../lib/musicir'

export interface VersionDiff {
  added: number
  deleted: number
  repitched: number
  moved: number
  voice: number
}

export function diffEvents(before: ScoreEventTS[], after: ScoreEventTS[]): VersionDiff {
  const beforeById = new Map(before.map((e) => [e.event_id, e]))
  const afterById = new Map(after.map((e) => [e.event_id, e]))
  const diff: VersionDiff = { added: 0, deleted: 0, repitched: 0, moved: 0, voice: 0 }
  for (const [id, ev] of afterById) {
    const old = beforeById.get(id)
    if (!old) {
      diff.added += 1
      continue
    }
    if (old.midi !== ev.midi) diff.repitched += 1
    if (old.onset_beats !== ev.onset_beats || old.duration_beats !== ev.duration_beats) {
      diff.moved += 1
    }
    if (old.voice !== ev.voice) diff.voice += 1
  }
  for (const ev of before) {
    if (!afterById.has(ev.event_id)) diff.deleted += 1
  }
  return diff
}

export interface VersionComparePanelProps {
  original: ScoreEventTS[] | null
  baseline: ScoreEventTS[]
  current: ScoreEventTS[]
  zh: boolean
}

function DiffRow({ label, diff, testId, zh }: {
  label: string; diff: VersionDiff | null; testId: string; zh: boolean
}) {
  return (
    <div data-testid={testId} className="studio-inset rounded-lg px-3 py-2">
      <div className="flex items-center justify-between text-xs font-medium text-on-surface">
        <span>{label}</span>
        <span className="tabular-metrics text-silver-meta">
          {diff === null ? (zh ? '无事件' : 'no events') : `${diff.added + diff.repitched + diff.moved + diff.deleted + diff.voice} Δ`}
        </span>
      </div>
      {diff !== null && (
        <p className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
          +{diff.added} / −{diff.deleted} · ♪{diff.repitched} · ⇢{diff.moved} · v{diff.voice}
        </p>
      )}
    </div>
  )
}

export function VersionComparePanel({ original, baseline, current, zh }: VersionComparePanelProps) {
  const originalToBaseline = original ? diffEvents(original, baseline) : null
  const baselineToCurrent = diffEvents(baseline, current)
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      <DiffRow
        testId="ver-original"
        label={zh ? '原始(引擎输出)' : 'Original (engine output)'}
        diff={original ? diffEvents(original, original ?? []) : null}
        zh={zh}
      />
      <DiffRow
        testId="ver-baseline"
        label={zh ? '增强(纠错后)' : 'Enhanced (corrected)'}
        diff={originalToBaseline}
        zh={zh}
      />
      <DiffRow
        testId="ver-current"
        label={zh ? '用户编辑(草稿)' : 'User edits (draft)'}
        diff={baselineToCurrent}
        zh={zh}
      />
      {original === null && (
        <p className="col-span-full text-[11px] text-silver-meta">
          {zh
            ? '当前乐谱来自本地/内置, 无引擎原始版本可对照(转录/识谱载入后出现)。'
            : 'Local/builtin score — no engine-original snapshot to compare (appears after a transcription/OMR load).'}
        </p>
      )}
    </div>
  )
}
