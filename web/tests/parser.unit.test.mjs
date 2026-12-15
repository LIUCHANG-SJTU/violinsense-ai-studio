/**
 * parseTranscriptionJobResponse 单元测试(node:test, 零依赖)。
 * 先经 tsc 编译 src/data/transcriptionParser.ts → 本目录 .compiled.mjs 再运行。
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseTranscriptionJobResponse } from '../.test-tmp/transcriptionParser.js'

const flat = {
  id: 'abc123',
  job_type: 'transcription',
  status: 'succeeded',
  result: { n_notes: 5, engine: 'basic_pitch', has_midi: true, midi_url: '/api/v1/transcription/abc123/midi' },
  musicir: { parts: [{ events: [] }] },
}

test('flat response parses (current backend contract)', () => {
  const v = parseTranscriptionJobResponse(flat)
  assert.equal(v.id, 'abc123')
  assert.equal(v.status, 'succeeded')
  assert.equal(v.result.has_midi, true)
  assert.ok(v.musicir)
})

test('legacy {job} wrapper parses', () => {
  const v = parseTranscriptionJobResponse({ job: flat })
  assert.equal(v.id, 'abc123')
  assert.equal(v.status, 'succeeded')
})

test('garbage input returns null', () => {
  assert.equal(parseTranscriptionJobResponse(null), null)
  assert.equal(parseTranscriptionJobResponse('x'), null)
  assert.equal(parseTranscriptionJobResponse({ nope: 1 }), null)
})

test('missing id or status returns null', () => {
  assert.equal(parseTranscriptionJobResponse({ status: 'queued' }), null)
  assert.equal(parseTranscriptionJobResponse({ id: 'x' }), null)
})


test('illegal status value returns null', () => {
  const bad = { ...flat, status: 'PENDING_FOREVER' }
  assert.equal(parseTranscriptionJobResponse(bad), null)
})

test('negative or fractional n_notes returns null', () => {
  assert.equal(parseTranscriptionJobResponse(
    { ...flat, result: { n_notes: -3 } }), null)
  assert.equal(parseTranscriptionJobResponse(
    { ...flat, result: { n_notes: 2.5 } }), null)
})

test('missing job_type returns null', () => {
  assert.equal(parseTranscriptionJobResponse({ id: 'x', status: 'queued' }), null)
})
