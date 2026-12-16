/**
 * Score Editor(V1.0-F 可视化琴谱工作站)纯函数编辑模型。
 *
 * 职责: ScoreStudio 音符编辑的唯一真源(authoritative editing model)。
 *  - 原语操作 addNote / deleteNote / setPitch / setDuration — 均为纯函数,
 *    addNote 按指定 onset 插入(不接续尾部 repack), 绝对 onset 语义与后端
 *    score_studio 覆盖层(backend/app/api/score_studio.py `_apply_ops`)一致。
 *  - 撤销/重做栈: immutable 快照(past/future 存整段事件数组深拷贝), 会话内
 *    封顶 HISTORY_CAP 防无界增长。
 *  - MusicIR notes ↔ 编辑态转换: eventsFromDoc / docWithEvents。
 *  - diffToNoteOps: 草稿 → 后端覆盖层 NoteOp 序列(草稿提交链路), 时值变更
 *    用 delete+add(同 event_id)表达 — 后端 NoteOp 只有 set_pitch/delete/add。
 *
 * Responsibilities: the single authoritative note-editing model for
 * ScoreStudio. Pure primitives (addNote inserts at a specified onset, matching
 * the backend overlay semantics), an undo/redo stack of immutable snapshots,
 * MusicIR <-> edit-state conversion, and draft->overlay diff ops (duration
 * changes are expressed as delete+add with the same event_id because the
 * backend NoteOp vocabulary is set_pitch/delete/add only).
 */
import { midiToNoteName } from './audioEngine'
import type { MusicIRDocTS, ScoreEventTS } from './musicir'

/**
 * 后端覆盖层 NoteOp(与 data/api.ts 的 ScoreStudioNoteOp 结构一致 — 结构化
 * 类型兼容, lib 层不直接依赖 data 层)。/ Structurally identical to the api
 * layer's ScoreStudioNoteOp so lib/ stays decoupled from data/.
 */
export interface ScoreOverlayNoteOp {
  op: 'set_pitch' | 'delete' | 'add'
  event_id?: string
  pitch?: number
  onset_beats?: number
  duration_beats?: number
}

/** 快照封顶: 超出后丢弃最旧历史(防长会话无界内存)。/ Snapshot cap for the undo stack. */
const HISTORY_CAP = 50

/** 单条编辑操作(与后端 NoteOp 词汇对齐, 增加 setDuration 在提交时降级为 delete+add)。 */
export type ScoreEditOp =
  | { type: 'addNote'; eventId: string; kind: 'note' | 'rest'; midi: number; onsetBeats: number; durationBeats: number }
  | { type: 'deleteNote'; eventId: string }
  | { type: 'setPitch'; eventId: string; midi: number }
  | { type: 'setDuration'; eventId: string; durationBeats: number }
  /**
   * 声部编辑(R5 Agent X): 仅存在于前端草稿/本地版本 — 后端 score_studio 覆盖层
   * NoteOp 词汇(set_pitch/delete/add)不含 voice, 服务器转录覆盖层提交时如实跳过
   * 并在 UI 明示(不假装已持久化)。
   * Voice editing (R5 Agent X): draft/local-version only — the backend overlay
   * NoteOp vocabulary (set_pitch/delete/add) has no voice op, so server-overlay
   * commits skip voice changes honestly (surfaced in the UI, never faked).
   */
  | { type: 'setVoice'; eventId: string; voice: number }

/** 编辑会话: past(撤销栈) / present(草稿) / future(重做栈) 全为 immutable 快照。 */
export interface EditSession {
  past: ScoreEventTS[][]
  present: ScoreEventTS[]
  future: ScoreEventTS[][]
  /** baseline: 会话种子(已提交)事件 — 用于识别"提交态未变, 保留草稿"。 */
  baseline: ScoreEventTS[]
  beatsPerMeasure: number
  lastSummary: string
}

/** 事件深拷贝(immutable 快照的基础)。/ Deep-copy events so snapshots stay immutable. */
export function cloneEvents(events: ScoreEventTS[]): ScoreEventTS[] {
  return events.map((e) => ({ ...e }))
}

/** 唯一事件 id(时间戳 + 递增计数器, 避免同毫秒碰撞)。/ Collision-safe event id. */
let eventIdSeq = 0
export function newEventId(): string {
  eventIdSeq += 1
  return `ed_${Date.now().toString(36)}_${eventIdSeq.toString(36)}`
}

/** 拍号 → 每小节拍数(与后端 beats_per_measure 公式一致)。/ Beats per measure, same formula as backend. */
export function beatsPerMeasureOf(doc: Pick<MusicIRDocTS, 'time_signature'>): number {
  return doc.time_signature.numerator * (4 / doc.time_signature.denominator)
}

/** onset → 小节号(1-based, floor(onset/bpm)+1 — 与后端 add 语义一致)。 */
function measureFor(onsetBeats: number, beatsPerMeasure: number): number {
  return Math.floor(onsetBeats / beatsPerMeasure) + 1
}

/** 按 (onset, event_id) 稳定排序(后端 add 后同样排序)。/ Stable onset ordering. */
function sortByOnset(events: ScoreEventTS[]): ScoreEventTS[] {
  return [...events].sort(
    (a, b) => a.onset_beats - b.onset_beats || a.event_id.localeCompare(b.event_id),
  )
}

// ---- 原语操作(纯函数, 返回新数组; 无效操作返回原数组引用) ----------------------

/**
 * 按指定 onset 插入音符/休止符(不 repack 其它事件; measure 由 onset 推导)。
 * Insert at the specified onset — no repack of other events.
 */
export function addNote(
  events: ScoreEventTS[],
  spec: { eventId?: string; kind?: 'note' | 'rest'; midi: number; onsetBeats: number; durationBeats: number },
  beatsPerMeasure: number,
): ScoreEventTS[] {
  const onset = Number(spec.onsetBeats)
  const duration = Number(spec.durationBeats)
  // 边界镜像后端约束: onset>=0, duration>0, midi 0..127 — 非法输入拒绝插入
  if (!Number.isFinite(onset) || onset < 0) return events
  if (!Number.isFinite(duration) || duration <= 0 || duration > 1e4) return events
  const kind = spec.kind ?? 'note'
  const midi = kind === 'note' && Number.isInteger(spec.midi) && spec.midi >= 0 && spec.midi <= 127 ? spec.midi : null
  if (kind === 'note' && midi === null) return events
  const eventId = spec.eventId ?? newEventId()
  if (events.some((e) => e.event_id === eventId)) return events
  const next: ScoreEventTS = {
    event_id: eventId,
    kind,
    measure: measureFor(onset, beatsPerMeasure),
    onset_beats: onset,
    duration_beats: duration,
    voice: 1,
    midi,
    pitch_name: midi !== null ? midiToNoteName(midi) : null,
  }
  return sortByOnset([...events.map((e) => ({ ...e })), next])
}

/** 删除事件(不存在则原样返回)。/ Delete by id; returns the input array untouched if absent. */
export function deleteNote(events: ScoreEventTS[], eventId: string): ScoreEventTS[] {
  if (!events.some((e) => e.event_id === eventId)) return events
  return events.filter((e) => e.event_id !== eventId)
}

/** 改音高(同步 pitch_name; 休止符/越界拒绝)。/ Set pitch (0..127) and refresh pitch_name. */
export function setPitch(events: ScoreEventTS[], eventId: string, midi: number): ScoreEventTS[] {
  if (!Number.isInteger(midi) || midi < 0 || midi > 127) return events
  const hit = events.find((e) => e.event_id === eventId)
  if (!hit || hit.kind !== 'note') return events
  if (hit.midi === midi) return events
  return events.map((e) =>
    e.event_id === eventId ? { ...e, midi, pitch_name: midiToNoteName(midi) } : e,
  )
}

/** 改时值(仅该事件; 绝对 onset 语义 — 不 repack 后续事件, 与后端一致)。 */
export function setDuration(events: ScoreEventTS[], eventId: string, durationBeats: number): ScoreEventTS[] {
  if (!Number.isFinite(durationBeats) || durationBeats <= 0 || durationBeats > 1e4) return events
  const hit = events.find((e) => e.event_id === eventId)
  if (!hit || hit.duration_beats === durationBeats) return events
  return events.map((e) => (e.event_id === eventId ? { ...e, duration_beats: durationBeats } : e))
}

/**
 * 改声部(R5 Agent X): 1..8 整数声部; 非法/未变化返回原数组引用。
 * Set voice (1..8 integer); invalid or unchanged input returns the input array.
 */
export function setVoice(events: ScoreEventTS[], eventId: string, voice: number): ScoreEventTS[] {
  if (!Number.isInteger(voice) || voice < 1 || voice > 8) return events
  const hit = events.find((e) => e.event_id === eventId)
  if (!hit || hit.voice === voice) return events
  return events.map((e) => (e.event_id === eventId ? { ...e, voice } : e))
}

// ---- 会话(撤销/重做栈) ---------------------------------------------------------

/** 从已提交事件创建会话。/ Seed a session from committed events. */
export function createEditSession(events: ScoreEventTS[], beatsPerMeasure: number): EditSession {
  const baseline = cloneEvents(events)
  return { past: [], present: cloneEvents(baseline), future: [], baseline, beatsPerMeasure, lastSummary: '' }
}

/**
 * 应用一条编辑操作: present→past(封顶), future 清空, 返回新会话。
 * 无效果的操作(非法/无变化)返回原会话引用(React 可短路渲染)。
 * Applies one op; no-ops return the same session reference so React can bail out.
 */
export function applyEditOp(session: EditSession, op: ScoreEditOp, summary: string): EditSession {
  const events = session.present
  let next: ScoreEventTS[]
  switch (op.type) {
    case 'addNote':
      next = addNote(events, op, session.beatsPerMeasure)
      break
    case 'deleteNote':
      next = deleteNote(events, op.eventId)
      break
    case 'setPitch':
      next = setPitch(events, op.eventId, op.midi)
      break
    case 'setDuration':
      next = setDuration(events, op.eventId, op.durationBeats)
      break
    case 'setVoice':
      next = setVoice(events, op.eventId, op.voice)
      break
  }
  if (next === events) return session
  return {
    past: [...session.past.slice(-(HISTORY_CAP - 1)), cloneEvents(events)],
    present: next,
    future: [],
    baseline: session.baseline,
    beatsPerMeasure: session.beatsPerMeasure,
    lastSummary: summary,
  }
}

/**
 * 批量应用(R5 Agent X): 服务器编配(/api/arrange)返回的多音符修改折入**单步**
 * 撤销历史 — 一次 undo 回到编配前, 而不是每音符一步。任一子操作无效时按原样
 * 跳过(与单操作语义一致); 全部无效返回原会话引用。
 * Batch apply (R5 Agent X): folds a multi-note change (e.g. a server arrange
 * result) into ONE undo step. Ineffective sub-ops are skipped; a fully
 * ineffective batch returns the same session reference.
 */
export function applyEditOps(session: EditSession, ops: ScoreEditOp[], summary: string): EditSession {
  let events = session.present
  for (const op of ops) {
    switch (op.type) {
      case 'addNote':
        events = addNote(events, op, session.beatsPerMeasure)
        break
      case 'deleteNote':
        events = deleteNote(events, op.eventId)
        break
      case 'setPitch':
        events = setPitch(events, op.eventId, op.midi)
        break
      case 'setDuration':
        events = setDuration(events, op.eventId, op.durationBeats)
        break
      case 'setVoice':
        events = setVoice(events, op.eventId, op.voice)
        break
    }
  }
  if (events === session.present) return session
  return {
    past: [...session.past.slice(-(HISTORY_CAP - 1)), cloneEvents(session.present)],
    present: events,
    future: [],
    baseline: session.baseline,
    beatsPerMeasure: session.beatsPerMeasure,
    lastSummary: summary,
  }
}

/** 撤销: present→future, past 顶弹出为 present。/ Undo one step. */
export function undoEdit(session: EditSession): EditSession {
  if (!session.past.length) return session
  const previous = session.past[session.past.length - 1]
  return {
    past: session.past.slice(0, -1),
    present: cloneEvents(previous),
    future: [...session.future, cloneEvents(session.present)],
    baseline: session.baseline,
    beatsPerMeasure: session.beatsPerMeasure,
    lastSummary: session.lastSummary,
  }
}

/** 重做: future 顶弹出为 present。/ Redo one step. */
export function redoEdit(session: EditSession): EditSession {
  if (!session.future.length) return session
  const next = session.future[session.future.length - 1]
  return {
    past: [...session.past, cloneEvents(session.present)],
    present: cloneEvents(next),
    future: session.future.slice(0, -1),
    baseline: session.baseline,
    beatsPerMeasure: session.beatsPerMeasure,
    lastSummary: session.lastSummary,
  }
}

export function canUndo(session: EditSession | null): boolean {
  return !!session && session.past.length > 0
}

export function canRedo(session: EditSession | null): boolean {
  return !!session && session.future.length > 0
}

/** 逐字段相等(用于 dirty 判定与会话重同步)。/ Field-wise equality for dirty checks. */
export function eventsEqual(a: ScoreEventTS[], b: ScoreEventTS[]): boolean {
  if (a.length !== b.length) return false
  const key = (e: ScoreEventTS) =>
    [e.event_id, e.kind, e.measure, e.onset_beats, e.duration_beats, e.voice, e.midi, e.pitch_name].join('|')
  for (let i = 0; i < a.length; i += 1) {
    if (key(a[i]) !== key(b[i])) return false
  }
  return true
}

// ---- MusicIR ↔ 编辑态转换 -------------------------------------------------------

/** doc part-0 事件 → 编辑态(深拷贝)。/ Extract part-0 events from a doc. */
export function eventsFromDoc(doc: MusicIRDocTS): ScoreEventTS[] {
  return cloneEvents(doc.parts[0]?.events ?? [])
}

/** doc + 新 part-0 事件 → 新 doc(immutable, 追加 revision)。/ Immutable doc patch + revision entry. */
export function docWithEvents(doc: MusicIRDocTS, events: ScoreEventTS[], summary: string): MusicIRDocTS {
  const part = doc.parts[0]
  if (!part) return doc
  return {
    ...doc,
    parts: [{ ...part, events: cloneEvents(events) }],
    revisions: [...doc.revisions, { timestamp: new Date().toLocaleTimeString(), summary }],
  }
}

// ---- 草稿 → 后端覆盖层 NoteOp ---------------------------------------------------

/**
 * 计算草稿相对已提交态的 NoteOp 序列(供 PUT /score-studio/.../notes)。
 * 规则(与后端 _apply_ops 词汇一一对应):
 *  - before 有 / after 无 → delete
 *  - 仅音高变化 → set_pitch
 *  - 新增 → add(带 event_id/onset/duration)
 *  - onset 或时值变化 → delete + add(复用同 event_id; deletes 先发避免 409)
 * 顺序: deletes → set_pitch → adds(后端按序应用, 同 id 的 delete→add 配对成立)。
 *
 * Computes the backend overlay ops representing (before -> after). Duration or
 * onset changes on existing events are expressed as delete+add reusing the same
 * event_id (deletes are emitted first so the re-add cannot 409).
 */
export function diffToNoteOps(before: ScoreEventTS[], after: ScoreEventTS[]): ScoreOverlayNoteOp[] {
  const beforeById = new Map(before.map((e) => [e.event_id, e]))
  const afterById = new Map(after.map((e) => [e.event_id, e]))
  const deletes: ScoreOverlayNoteOp[] = []
  const pitches: ScoreOverlayNoteOp[] = []
  const adds: ScoreOverlayNoteOp[] = []

  for (const [id, ev] of afterById) {
    const old = beforeById.get(id)
    if (!old) {
      if (ev.kind !== 'note' || ev.midi === null) continue // 覆盖层 add 仅支持音符
      adds.push({
        op: 'add',
        event_id: id,
        pitch: ev.midi,
        onset_beats: ev.onset_beats,
        duration_beats: ev.duration_beats,
      })
      continue
    }
    const moved = old.onset_beats !== ev.onset_beats || old.duration_beats !== ev.duration_beats
    const repitched = old.midi !== ev.midi
    if (moved) {
      deletes.push({ op: 'delete', event_id: id })
      if (ev.kind === 'note' && ev.midi !== null) {
        adds.push({
          op: 'add',
          event_id: id,
          pitch: ev.midi,
          onset_beats: ev.onset_beats,
          duration_beats: ev.duration_beats,
        })
      }
    } else if (repitched && ev.midi !== null) {
      pitches.push({ op: 'set_pitch', event_id: id, pitch: ev.midi })
    }
  }
  for (const ev of before) {
    if (!afterById.has(ev.event_id)) deletes.push({ op: 'delete', event_id: ev.event_id })
  }
  return [...deletes, ...pitches, ...adds]
}
