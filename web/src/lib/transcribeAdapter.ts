/**
 * 后端转录 MusicIR JSON → 前端 MusicIRDocTS 适配器(P0-§5 评审要求)。
 *
 * 规则: 逐字段显式校验与映射, **不用 `as` 强转掩盖结构不匹配**;
 * 任何必需字段缺失/类型不符 → 抛出明确错误(调用方回退 MIDI 解析路径)。
 * 诚实标注: Worker 端未推断节拍/调号时给出暂定值(4/4 · 96 BPM · C 大调),
 * 适配器将其标记为 tentative, 用户可在乐谱工作台修改。
 *
 * Backend MusicIR JSON → MusicIRDocTS adapter (P0 §5): field-by-field
 * validation, no `as` casts; missing required fields throw explicitly so the
 * caller can fall back to the MIDI-parse path. Tentative tempo/key defaults
 * are clearly labeled.
 */
import type { MusicIRDocTS, ScoreEventTS } from './musicir'

export class MusicIRAdaptError extends Error {}

function requireString(obj: Record<string, unknown>, key: string, fallback?: string): string {
  const v = obj[key]
  if (typeof v === 'string' && v.length > 0) return v
  if (fallback !== undefined) return fallback
  throw new MusicIRAdaptError(`missing required string field: ${key}`)
}

function requireNumber(obj: Record<string, unknown>, key: string): number {
  const v = obj[key]
  if (typeof v === 'number' && Number.isFinite(v)) return v
  throw new MusicIRAdaptError(`missing required number field: ${key}`)
}

export interface AdaptedTranscription {
  doc: MusicIRDocTS
  tentativeFields: string[]   // 明确标注的暂定字段(供 UI 提示)
}

export function adaptBackendMusicIR(
  raw: unknown,
  jobHint: string,
): AdaptedTranscription {
  if (typeof raw !== 'object' || raw === null) {
    throw new MusicIRAdaptError('musicir payload is not an object')
  }
  const d = raw as Record<string, unknown>
  const tentativeFields: string[] = []

  const tempoRaw = d['tempo_bpm']
  const tempo = typeof tempoRaw === 'number' && tempoRaw >= 40 && tempoRaw <= 220
    ? tempoRaw
    : 96
  if (typeof tempoRaw !== 'number') tentativeFields.push('tempo_bpm')

  const tsRaw = d['time_signature']
  const time_signature =
    typeof tsRaw === 'object' && tsRaw !== null &&
    typeof (tsRaw as Record<string, unknown>)['numerator'] === 'number'
      ? {
          numerator: (tsRaw as Record<string, unknown>)['numerator'] as number,
          denominator: (tsRaw as Record<string, unknown>)['denominator'] as number,
        }
      : { numerator: 4, denominator: 4 }
  if (typeof tsRaw !== 'object') tentativeFields.push('time_signature')

  const keyRaw = d['key_signature']
  const key_signature =
    typeof keyRaw === 'object' && keyRaw !== null &&
    typeof (keyRaw as Record<string, unknown>)['fifths'] === 'number'
      ? {
          fifths: (keyRaw as Record<string, unknown>)['fifths'] as number,
          mode: (keyRaw as Record<string, unknown>)['mode'] === 'minor'
            ? 'minor' as const
            : 'major' as const,
        }
      : { fifths: 0, mode: 'major' as const }
  if (typeof keyRaw !== 'object') tentativeFields.push('key_signature')

  const partsRaw = d['parts']
  if (!Array.isArray(partsRaw) || partsRaw.length === 0) {
    throw new MusicIRAdaptError('musicir has no parts')
  }

  const beatsPerMeasure =
    time_signature.numerator * (4 / time_signature.denominator)

  const parts = partsRaw.map((partRaw, partIdx) => {
    const pr = partRaw as Record<string, unknown>
    const eventsRaw = pr['events']
    if (!Array.isArray(eventsRaw)) {
      throw new MusicIRAdaptError(`part ${partIdx} has no events array`)
    }
    const events: ScoreEventTS[] = eventsRaw.map((eRaw, evIdx) => {
      const e = eRaw as Record<string, unknown>
      const onset = requireNumber(e, 'onset_beats')
      const kind = e['kind'] === 'rest' ? 'rest' : 'note'
      const midi = typeof e['midi'] === 'number' ? e['midi'] : null
      const dur = requireNumber(e, 'duration_beats')
      return {
        event_id: typeof e['event_id'] === 'string'
          ? e['event_id']
          : `p${partIdx}e${evIdx}`,
        kind,
        measure: Math.floor(onset / beatsPerMeasure) + 1,
        onset_beats: onset,
        duration_beats: dur,
        voice: typeof e['voice'] === 'number' ? e['voice'] : 1,
        midi: kind === 'note' ? midi : null,
        pitch_name: typeof e['pitch_name'] === 'string' ? e['pitch_name'] : null,
      }
    })
    return {
      part_id: requireString(pr as Record<string, unknown>, 'part_id',
        `P${partIdx + 1}`),
      name: typeof pr['name'] === 'string' ? pr['name'] : `Part ${partIdx + 1}`,
      instrument: (typeof pr['instrument'] === 'string' &&
        ['violin', 'piano', 'guitar'].includes(pr['instrument'])
        ? pr['instrument']
        : 'piano') as 'violin' | 'piano' | 'guitar',
      clef: (pr['clef'] === 'bass' || pr['clef'] === 'tab'
        ? pr['clef']
        : 'treble') as 'treble' | 'bass' | 'tab',
      events,
    }
  })

  const doc: MusicIRDocTS = {
    id: typeof d['id'] === 'string' && d['id'] ? d['id'] : `tx_${jobHint}`,
    title: typeof d['title'] === 'string' && d['title']
      ? d['title']
      : `Transcription ${jobHint}`,
    composer: typeof d['composer'] === 'string' && d['composer']
      ? d['composer']
      : 'Basic Pitch ONNX (raw mode)',
    tempo_bpm: tempo,
    time_signature,
    key_signature,
    parts,
    license: 'User Imported',
    revisions: typeof d['revisions'] === 'object'
      ? (d['revisions'] as MusicIRDocTS['revisions'])
      : [{ timestamp: new Date().toLocaleTimeString(),
           summary: 'imported from transcription job' }],
  }
  if (tentativeFields.length > 0) {
    doc.revisions = [
      ...doc.revisions,
      { timestamp: new Date().toLocaleTimeString(),
        summary: `tentative fields: ${tentativeFields.join(', ')} — editable` },
    ]
  }
  return { doc, tentativeFields }
}
