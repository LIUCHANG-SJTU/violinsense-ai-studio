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
  if (typeof body !== 'object' || body === null || Array.isArray(body)) return null
  const wrapper = body as { job?: unknown }
  const raw = typeof wrapper.job === 'object' && wrapper.job !== null
    ? wrapper.job
    : body
  const rec = raw as Record<string, unknown>
  if (typeof rec['id'] !== 'string' || rec['id'].length === 0) return null
  // 状态必须属于合法枚举 — 任意字符串不得经 as 强转混入类型系统
  const VALID_STATUSES = ['queued', 'running', 'succeeded', 'failed',
                          'cancelled', 'dead_letter']
  if (typeof rec['status'] !== 'string'
      || !VALID_STATUSES.includes(rec['status'])) return null
  // job_type 必须为 transcription(转谱端点契约 — 队列其他类型走 /jobs)
  if (rec['job_type'] !== 'transcription') return null
  const result = typeof rec['result'] === 'object' && rec['result'] !== null
    ? rec['result'] as Record<string, unknown>
    : undefined
  // n_notes 若存在必须为非负整数(P0-3 评审要求)
  const nNotes = result?.['n_notes']
  if (nNotes !== undefined && nNotes !== null
      && (typeof nNotes !== 'number' || !Number.isInteger(nNotes) || nNotes < 0)) {
    return null
  }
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
          n_notes: typeof nNotes === 'number' ? nNotes : null,
          engine: typeof result['engine'] === 'string' ? result['engine'] : null,
          model: typeof result['model'] === 'string' ? result['model'] : null,
          has_midi: result['has_midi'] === true,
          midi_url: typeof result['midi_url'] === 'string' ? result['midi_url'] : undefined,
        },
    musicir: rec['musicir'],
  }
}
