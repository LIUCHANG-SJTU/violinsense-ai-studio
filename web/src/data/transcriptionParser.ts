/**
 * 转谱任务响应解析(P0-1 修复, 零依赖纯函数 — 可独立编译与单元测试)。
 *
 * 当前后端直接返回扁平对象 {id, status, result, musicir};
 * 兼容历史包装结构 {job: {...}}; 两者都不是 → null。
 * 必需字段 id/status 校验通过才返回, 不做未校验强转。
 *
 * Transcription job response parser (P0-1 fix): dependency-free pure
 * function, compilable standalone for node:test runs. Accepts the current
 * flat shape and the legacy {job} wrapper; validates required fields.
 */
import type { TranscriptionJobView } from './types'

export function parseTranscriptionJobResponse(body: unknown): TranscriptionJobView | null {
  if (typeof body !== 'object' || body === null) return null
  const wrapper = body as { job?: unknown }
  const raw = typeof wrapper.job === 'object' && wrapper.job !== null
    ? wrapper.job
    : body
  const rec = raw as Record<string, unknown>
  if (typeof rec['id'] !== 'string' || rec['id'].length === 0) return null
  if (typeof rec['status'] !== 'string') return null
  const result = typeof rec['result'] === 'object' && rec['result'] !== null
    ? rec['result'] as Record<string, unknown>
    : undefined
  return {
    id: rec['id'],
    job_type: typeof rec['job_type'] === 'string' ? rec['job_type'] : 'transcription',
    status: rec['status'] as TranscriptionJobView['status'],
    error_message: typeof rec['error_message'] === 'string' ? rec['error_message'] : null,
    created_at: typeof rec['created_at'] === 'string' ? rec['created_at'] : undefined,
    updated_at: typeof rec['updated_at'] === 'string' ? rec['updated_at'] : undefined,
    result: result === undefined
      ? undefined
      : {
          n_notes: typeof result['n_notes'] === 'number' ? result['n_notes'] : null,
          engine: typeof result['engine'] === 'string' ? result['engine'] : null,
          model: typeof result['model'] === 'string' ? result['model'] : null,
          has_midi: result['has_midi'] === true,
          midi_url: typeof result['midi_url'] === 'string' ? result['midi_url'] : undefined,
        },
    musicir: rec['musicir'],
  }
}
