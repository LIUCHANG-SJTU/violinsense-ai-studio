/**
 * scoreEditor 纯函数单元测试(node:test, 零依赖)。
 * 先经 esbuild(vite 自带依赖)打包 src/lib/scoreEditor.ts(含 audioEngine
 * 依赖图)→ .test-tmp/scoreEditor.bundle.js 再运行:
 *   npx esbuild src/lib/scoreEditor.ts --bundle --format=esm \
 *     --outfile=.test-tmp/scoreEditor.bundle.js --log-level=warning
 *   node --test tests/scoreEditor.unit.test.mjs
 * (不用 tsc --outDir: 其产物保留无扩展名的相对 import, node ESM 无法解析。
 *  本测试未接入 package.json test 命令 — 遵守本任务范围约束, 由集成方决定
 *  是否并入, 与 tests/parser.unit.test.mjs 同一模式。)
 *
 * Score editor pure-function unit tests (node:test, zero deps). Bundle first
 * with esbuild (shipped by vite) because tsc emit keeps extensionless relative
 * imports that node ESM cannot resolve. Not wired into the npm test script out
 * of scope discipline — left for the integrator to adopt.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  addNote,
  applyEditOp,
  canRedo,
  canUndo,
  createEditSession,
  deleteNote,
  diffToNoteOps,
  eventsEqual,
  redoEdit,
  setDuration,
  setPitch,
  undoEdit,
} from '../.test-tmp/scoreEditor.bundle.js'

const mk = (id, midi, onset, dur = 1, measure = 1) => ({
  event_id: id,
  kind: 'note',
  measure,
  onset_beats: onset,
  duration_beats: dur,
  voice: 1,
  midi,
  pitch_name: null,
})

test('addNote inserts at the specified onset and derives measure (no repack)', () => {
  const base = [mk('a', 60, 0), mk('b', 64, 1)]
  const next = addNote(base, { eventId: 'c', midi: 71, onsetBeats: 2.5, durationBeats: 0.5 }, 4)
  assert.equal(next.length, 3)
  assert.deepEqual(next.map((e) => e.event_id), ['a', 'b', 'c']) // onset 排序
  const c = next[2]
  assert.equal(c.onset_beats, 2.5)
  assert.equal(c.duration_beats, 0.5)
  assert.equal(c.measure, 1) // floor(2.5/4)+1
  assert.equal(c.midi, 71)
  assert.equal(c.pitch_name, 'B4')
  // 原数组不变(immutable)
  assert.equal(base.length, 2)
  // 指定 onset 插入不 repack 其它事件
  assert.equal(next[0].onset_beats, 0)
  assert.equal(next[1].onset_beats, 1)
})

test('addNote measure math across barlines and rest kind', () => {
  const rest = addNote([], { eventId: 'r', kind: 'rest', midi: 0, onsetBeats: 4.25, durationBeats: 1 }, 4)
  assert.equal(rest[0].measure, 2)
  assert.equal(rest[0].midi, null)
})

test('addNote rejects invalid input (returns same array ref)', () => {
  const base = [mk('a', 60, 0)]
  assert.equal(addNote(base, { midi: 60, onsetBeats: -1, durationBeats: 1 }, 4), base)
  assert.equal(addNote(base, { midi: 60, onsetBeats: 1, durationBeats: 0 }, 4), base)
  assert.equal(addNote(base, { midi: 128, onsetBeats: 1, durationBeats: 1 }, 4), base)
  assert.equal(addNote(base, { midi: 60.5, onsetBeats: 1, durationBeats: 1 }, 4), base)
  assert.equal(addNote(base, { eventId: 'a', midi: 60, onsetBeats: 1, durationBeats: 1 }, 4), base)
})

test('setPitch updates pitch_name and rejects rests / out-of-range / no-change', () => {
  const base = [mk('a', 60, 0), mk('r', null, 1)]
  base[1].kind = 'rest'
  base[1].midi = null
  const next = setPitch(base, 'a', 62)
  assert.equal(next[0].midi, 62)
  assert.equal(next[0].pitch_name, 'D4')
  assert.equal(setPitch(base, 'r', 62), base)
  assert.equal(setPitch(base, 'a', 128), base)
  assert.equal(setPitch(base, 'ghost', 62), base)
  assert.equal(setPitch(base, 'a', 60), base)
})

test('setDuration only touches the target event (absolute onset semantics)', () => {
  const base = [mk('a', 60, 0, 1), mk('b', 64, 1, 1)]
  const next = setDuration(base, 'a', 2.5)
  assert.equal(next[0].duration_beats, 2.5)
  assert.equal(next[1].onset_beats, 1) // 后续事件不 repack
  assert.equal(setDuration(base, 'a', -1), base)
})

test('deleteNote returns same ref for unknown id', () => {
  const base = [mk('a', 60, 0)]
  assert.equal(deleteNote(base, 'ghost'), base)
  assert.equal(deleteNote(base, 'a').length, 0)
})

test('session undo/redo with immutable snapshots', () => {
  let s = createEditSession([mk('a', 60, 0)], 4)
  assert.equal(canUndo(s), false)
  assert.equal(canRedo(s), false)

  s = applyEditOp(s, { type: 'setPitch', eventId: 'a', midi: 62 }, 'p1')
  s = applyEditOp(s, { type: 'addNote', eventId: 'b', midi: 64, onsetBeats: 1, durationBeats: 1 }, 'p2')
  assert.equal(s.present.length, 2)
  assert.equal(canUndo(s), true)
  assert.equal(canRedo(s), false)

  const two = s.present
  s = undoEdit(s)
  assert.equal(s.present.length, 1)
  assert.equal(s.present[0].midi, 62) // 回到 p1
  assert.equal(canRedo(s), true)

  s = redoEdit(s)
  assert.equal(s.present.length, 2)
  assert.equal(eventsEqual(s.present, two), true)

  s = undoEdit(s)
  s = undoEdit(s)
  assert.equal(s.present.length, 1)
  assert.equal(s.present[0].midi, 60) // 回到基线
  assert.equal(canUndo(s), false)
  assert.equal(undoEdit(s), s) // 到底后返回原引用
})

test('no-effect op does not push history', () => {
  let s = createEditSession([mk('a', 60, 0)], 4)
  const s2 = applyEditOp(s, { type: 'setPitch', eventId: 'a', midi: 60 }, 'noop')
  assert.equal(s2, s)
  const s3 = applyEditOp(s, { type: 'deleteNote', eventId: 'ghost' }, 'noop')
  assert.equal(s3, s)
})

test('diffToNoteOps: pitch-only / add / delete / duration change as delete+add', () => {
  const before = [mk('a', 60, 0, 1), mk('b', 64, 1, 1), mk('c', 67, 2, 1)]
  // a 仅改音高; b 时值变化 → delete+add(同 id 重加); c 纯删除; 新增 d
  const after = [mk('a', 62, 0, 1), mk('b', 64, 1, 2), mk('d', 72, 3, 1)]
  const ops = diffToNoteOps(before, after)
  // 顺序: deletes(b 重加对 + c 纯删) → set_pitch(a) → adds(b, d)
  assert.deepEqual(ops.map((o) => o.op), ['delete', 'delete', 'set_pitch', 'add', 'add'])
  const delIds = ops.filter((o) => o.op === 'delete').map((o) => o.event_id).sort()
  assert.deepEqual(delIds, ['b', 'c'])
  const pitch = ops.find((o) => o.op === 'set_pitch')
  assert.equal(pitch.event_id, 'a')
  assert.equal(pitch.pitch, 62)
  const addB = ops.filter((o) => o.op === 'add')[0]
  assert.equal(addB.event_id, 'b') // 时值变化复用同 id 重加
  assert.equal(addB.duration_beats, 2)
  const addD = ops.filter((o) => o.op === 'add')[1]
  assert.equal(addD.pitch, 72)
  assert.equal(addD.onset_beats, 3)
  // 空差异 → 空 ops
  assert.deepEqual(diffToNoteOps(before, before), [])
})

test('diffToNoteOps inverse chain restores the original set (undo commit model)', () => {
  const original = [mk('a', 60, 0, 1), mk('b', 64, 1, 1), mk('c', 67, 2, 1)]
  let s = createEditSession(original, 4)
  s = applyEditOp(s, { type: 'setPitch', eventId: 'a', midi: 62 }, 'p')
  s = applyEditOp(s, { type: 'deleteNote', eventId: 'c' }, 'd')
  s = applyEditOp(s, { type: 'addNote', eventId: 'x', midi: 72, onsetBeats: 3, durationBeats: 1 }, 'a')
  // undo 一步(撤掉最后的 add x)→ 剩余差异: delete c + set_pitch a(音高编辑仍在草稿)
  const s1 = undoEdit(s)
  assert.deepEqual(diffToNoteOps(original, s1.present).map((o) => o.op), ['delete', 'set_pitch'])
  // 全部 undo → 回到基线, diff 为空
  const s0 = undoEdit(undoEdit(s1))
  assert.deepEqual(diffToNoteOps(original, s0.present), [])
})
