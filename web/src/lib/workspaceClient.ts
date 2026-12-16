/**
 * workspaceClient — Music Workspace 资产 API 客户端(V1.0 工作流 R)。
 *
 * EN: Thin, dependency-free fetch client for the self-hosted workspace API
 *     (backend/app/api/workspace.py, mounted at /api/v1/workspace). Every
 *     async call takes an explicit ``apiBase`` (resolved by the caller, the
 *     same rule as web/src/data/api.ts: localStorage override → VITE_API_BASE_URL
 *     → '' = browser-local mode) and returns a discriminated result instead of
 *     throwing, so UI code can branch on degradation explicitly.
 *
 *     Honest degradation contract (mirrors the server): 503 + machine-readable
 *     ``detail.reason`` ∈ {database_unavailable, database_unreachable} means the
 *     PostgreSQL tier is not usable — callers fall back to browser-local
 *     persistence (see workspaceLocalStore.ts) and label the data location in
 *     the UI. This client never fabricates a server response and never silently
 *     swallows a failure.
 *
 *     Client-side pre-flight validation mirrors the server 400 rules
 *     (title/tag/file_ref/meta size, workspace.py) for fail-fast UX; the server
 *     remains the authoritative gate.
 *
 * ZH: 自托管工作区 API(backend/app/api/workspace.py, 挂载于 /api/v1/workspace)
 *     的零依赖 fetch 客户端。所有异步调用显式传入 ``apiBase``(解析规则与
 *     web/src/data/api.ts 一致: localStorage 覆盖 → VITE_API_BASE_URL → '' =
 *     浏览器本地模式), 返回判别式结果对象而非抛异常, UI 可显式分支降级。
 *
 *     诚实降级契约(与后端镜像): 503 + 机读 ``detail.reason`` ∈
 *     {database_unavailable, database_unreachable} 表示 PostgreSQL 层不可用 —
 *     调用方回退浏览器本地持久化(见 workspaceLocalStore.ts)并在界面标注数据
 *     位置。本客户端绝不伪造服务端响应, 也绝不静默吞掉失败。
 *
 *     客户端预校验镜像服务端 400 规则(title/tag/file_ref/meta 尺寸,
 *     workspace.py)以提供即时反馈; 服务端仍是权威闸门。
 *
 * Reserved integration points / 预留接口:
 *   assetPayloadFromEnsembleSession() and assetPayloadFromPerformanceEntry()
 *   are pure builders reserved for the Ensemble / PerformancePractice pages —
 *   their data flow intentionally closes inside MusicWorkspace for v1 (no
 *   cross-page wiring yet); the builders define the payload contract now so
 *   wiring later is a one-line call, not a redesign.
 */

// ---------------------------------------------------------------------------
// Types — mirrors of workspace.py response models
// ---------------------------------------------------------------------------

/** 与迁移 0003→0005 CHECK 约束一致的资产类别 / Kind values (migrations 0003→0005 CHECK). */
export type WorkspaceAssetKind =
  | 'score'
  | 'recording'
  | 'generation'
  | 'analysis'
  | 'practice'
  | 'accompaniment'
  | 'motion'

export const WORKSPACE_ASSET_KINDS: readonly WorkspaceAssetKind[] = [
  'score',
  'recording',
  'generation',
  'analysis',
  'practice',
  'accompaniment',
  'motion',
]

/** GET /workspace/assets 单条资产(带标签数组)。 */
export interface WorkspaceAsset {
  id: string
  owner: string
  kind: WorkspaceAssetKind
  title: string
  meta: Record<string, unknown>
  file_ref: string | null
  deleted_at: string | null
  created_at: string | null
  updated_at: string | null
  /** R5: 产生资产的模块 slug(缺省 workspace; 开放集合, 服务端无 CHECK)。 */
  source_module: string
  /** R5: 版本链父指针(null = 根版本)。 */
  parent_asset_id: string | null
  /** R5: 项目归属(可选, 不透明标识符; null = 未归属)。 */
  project_id: string | null
  tags: string[]
}

export interface AssetListParams {
  owner?: string
  kind?: WorkspaceAssetKind | ''
  tag?: string
  /** R5: 统一搜索 — 服务端对标题+标签做不区分大小写子串匹配(已转义元字符)。 */
  q?: string
  /** R5: 按来源模块精确过滤。 */
  sourceModule?: string
  /** R5: 按项目归属精确过滤。 */
  projectId?: string
  includeDeleted?: boolean
  limit?: number
  offset?: number
}

/** GET /workspace/assets/{id}/versions 响应: 版本链溯源视图(含软删成员)。 */
export interface AssetVersionsResult {
  root_id: string | null
  /** 最新存活成员 id(链上全是软删时为 null)。 */
  latest_id: string | null
  /** 成员总数(含软删)。 */
  count: number
  /** 根→叶 breadth-first; 每项附 chain_depth(0 = 根)。 */
  items: (WorkspaceAsset & { chain_depth: number })[]
}

export interface AssetListResult {
  items: WorkspaceAsset[]
  total: number
  limit: number
  offset: number
}

/** DELETE /workspace/assets 响应: mode=soft 表示仍被引用, hard 表示已物理删除。 */
export interface DeleteAssetResult {
  id: string
  title: string
  kind: WorkspaceAssetKind
  deleted: boolean
  mode: 'soft' | 'hard'
  reason?: string
  deleted_at?: string | null
}

export interface AssetCreatePayload {
  owner?: string
  kind: WorkspaceAssetKind
  title: string
  meta?: Record<string, unknown>
  file_ref?: string | null
  tags?: string[]
  /** R5: 来源模块 slug(缺省 workspace; 服务端规范化为小写)。 */
  source_module?: string
  /** R5: 版本链父指针(UUID 字符串; 服务端校验存在/同类/未软删)。 */
  parent_asset_id?: string | null
  /** R5: 项目归属(可选, ≤128 字符)。 */
  project_id?: string | null
}

export interface AssetPatchPayload {
  title?: string
  meta?: Record<string, unknown>
  file_ref?: string | null
  tags?: string[]
  /** R5: 重挂/清除版本链父指针(显式 null = 脱链成根; 服务端拒绝成环)。 */
  parent_asset_id?: string | null
  /** R5: 设置/清除项目归属(显式 null = 清除)。 */
  project_id?: string | null
}

// ---------------------------------------------------------------------------
// Error extraction + degradation detection (pure, unit-tested)
// ---------------------------------------------------------------------------

/** 降级原因: PG 未配置(unavailable)或配置了但连不上(unreachable)。 */
export type DegradedReason = 'database_unavailable' | 'database_unreachable'

export interface WorkspaceApiErrorInfo {
  /** HTTP 状态码; 0 = 网络/CORS 层失败(fetch 抛异常), 无服务端应答。 */
  status: number
  /** 单行人读信息, 已从 FastAPI detail 结构中提取。 */
  message: string
  /** 机读原因, 仅 503 降级时存在。 */
  degradedReason?: DegradedReason
  /** true = 503 数据库层降级(调用方应切浏览器本地模式并如实标注)。 */
  degraded: boolean
}

export interface WorkspaceOk<T> {
  ok: true
  value: T
}
export interface WorkspaceErr {
  ok: false
  error: WorkspaceApiErrorInfo
}
/** 判别式结果: UI 用 ``res.ok`` 分支, 不用 try/catch 控制业务流。 */
export type WorkspaceResult<T> = WorkspaceOk<T> | WorkspaceErr

/**
 * 从 FastAPI 错误体中提取可读信息与降级标志。
 * Extract a readable message + degradation flag from a FastAPI error body.
 *
 * detail 形态(workspace.py 实际使用的三种): string | {reason, ...} | 422 数组。
 */
export function parseErrorDetail(status: number, bodyText: string | null): WorkspaceApiErrorInfo {
  let detail: unknown = null
  if (bodyText) {
    try {
      const parsed = JSON.parse(bodyText) as { detail?: unknown }
      detail = parsed?.detail ?? null
    } catch {
      // 非 JSON 响应体(代理错误页等) — 保留原文截断, 不猜测原因。
      // Non-JSON body (proxy error page etc.) — keep a truncated copy, no guessing.
      const text = bodyText.slice(0, 160).replace(/\s+/g, ' ').trim()
      return {
        status,
        message: text || `HTTP ${status}`,
        degraded: false,
      }
    }
  }
  return classifyErrorDetail(status, detail)
}

/** detail 已是结构化对象时的纯分类(无 JSON 解析, 便于单测)。 */
export function classifyErrorDetail(status: number, detail: unknown): WorkspaceApiErrorInfo {
  // 422 校验数组: FastAPI 返回 [{loc, msg, type}, ...] — 逐条拼接 msg。
  // 422 validation array: FastAPI returns [{loc, msg, type}, ...] — join msgs.
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => {
        const item = d as { msg?: unknown }
        return typeof item?.msg === 'string' ? item.msg : JSON.stringify(d)
      })
      .filter((m) => m.length > 0)
    return { status, message: msgs.join('; ') || `HTTP ${status}`, degraded: false }
  }
  if (detail !== null && typeof detail === 'object') {
    const obj = detail as Record<string, unknown>
    const reason = typeof obj.reason === 'string' ? obj.reason : undefined
    if (status === 503 && (reason === 'database_unavailable' || reason === 'database_unreachable')) {
      const base = typeof obj.message === 'string' && obj.message ? obj.message : reason
      // unreachable 时附异常类名(服务端只回类名, DSN 不出服务器)。
      // unreachable carries the exception class name only (DSN never leaves the server).
      const errClass = typeof obj.error === 'string' && obj.error ? ` (${obj.error})` : ''
      return {
        status,
        message: `${base}${errClass}`,
        degradedReason: reason as DegradedReason,
        degraded: true,
      }
    }
    const msg =
      (typeof obj.message === 'string' && obj.message) ||
      (typeof obj.detail === 'string' && obj.detail) ||
      (reason ? reason : JSON.stringify(obj))
    return { status, message: msg, degraded: false }
  }
  if (typeof detail === 'string' && detail) {
    return { status, message: detail, degraded: false }
  }
  return { status, message: `HTTP ${status}`, degraded: false }
}

/** 网络层失败(无应答)统一封装; 与 503 降级严格区分 — 不混淆两种不可用。 */
export function networkErrorInfo(): WorkspaceApiErrorInfo {
  return {
    status: 0,
    message: 'backend unreachable (network error / CORS / not configured)',
    degraded: false,
  }
}

// ---------------------------------------------------------------------------
// Query building (pure, unit-tested)
// ---------------------------------------------------------------------------

/**
 * 组装 GET /workspace/assets 查询串; 只输出非空参数, 数字参数做边界钳制
 * (镜像服务端 Query(ge/le) 约束, 避免一次注定 422 的请求)。
 * Build the list query string; empty params are omitted and numeric params
 * are clamped to the server's Query(ge/le) bounds to avoid a doomed 422.
 */
export function buildAssetListQuery(params: AssetListParams = {}): string {
  const q = new URLSearchParams()
  const owner = (params.owner ?? '').trim()
  if (owner) q.set('owner', owner)
  const kind = (params.kind ?? '').trim()
  if (kind) q.set('kind', kind)
  const tag = (params.tag ?? '').trim()
  if (tag) q.set('tag', tag)
  const search = (params.q ?? '').trim()
  if (search) q.set('q', search)
  const sourceModule = (params.sourceModule ?? '').trim()
  if (sourceModule) q.set('source_module', sourceModule)
  const projectId = (params.projectId ?? '').trim()
  if (projectId) q.set('project_id', projectId)
  if (params.includeDeleted) q.set('include_deleted', 'true')
  // 服务端约束: 1 ≤ limit ≤ 200, offset ≥ 0 / server bounds: 1 ≤ limit ≤ 200.
  const limit = Math.floor(params.limit ?? 50)
  q.set('limit', String(Math.min(200, Math.max(1, limit))))
  const offset = Math.floor(params.offset ?? 0)
  q.set('offset', String(Math.max(0, offset)))
  const s = q.toString()
  return s ? `?${s}` : ''
}

// ---------------------------------------------------------------------------
// Client-side pre-flight validation (mirror of workspace.py 400 rules)
// ---------------------------------------------------------------------------

/** 与 workspace.py 常量一致 / Mirrors workspace.py limits. */
export const WORKSPACE_LIMITS = {
  maxTitleLen: 300,
  maxTagLen: 64,
  maxTags: 32,
  maxOwnerLen: 128,
  maxFileRefLen: 512,
  maxSourceModuleLen: 64,
  maxProjectIdLen: 128,
  maxMetaBytes: 256 * 1024,
} as const

/** 服务端约定的来源模块 slug(文档化; 服务端为开放集合, 新模块免迁移)。 */
export const KNOWN_SOURCE_MODULES: readonly string[] = [
  'workspace',
  'score_studio',
  'academy',
  'maestro',
  'motion',
  'exam',
  'ensemble',
  'performance',
]

/**
 * 资产 → 编辑器 deep-link 的路由约定(每类资产一个默认去处)。
 * 目标页面读取 ?asset=<id> 的接线点由主代理协同会话落地 — 本函数只定义
 * URL 约定并保持纯函数可测。
 * Asset → editor deep-link route convention (one default destination per
 * kind). The target pages' ?asset=<id> read-points land via the coordinator;
 * this helper only fixes the URL convention and stays pure/testable.
 */
export const DEEP_LINK_ROUTES: Record<WorkspaceAssetKind, string> = {
  score: '/scores',
  recording: '/practice',
  analysis: '/performance',
  practice: '/exam',
  generation: '/studio-music',
  accompaniment: '/ensemble',
  motion: '/motion',
}

/** deep-link 路径(kind → /route?asset=<id>; id 经 encodeURIComponent)。 */
export function assetDeepLinkPath(kind: WorkspaceAssetKind, assetId: string): string {
  const route = DEEP_LINK_ROUTES[kind] ?? '/workspace'
  return `${route}?asset=${encodeURIComponent(assetId)}`
}

/** JSON 字节数(UTF-8), 与服务端 len(json.dumps(meta)) 对齐的保守口径。 */
export function estimateJsonBytes(value: unknown): number {
  const text = JSON.stringify(value ?? {}, ensureAsciiStable)
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(text).length
  // 极端环境兜底: UTF-8 中文 ≤ 3 字节, 保守按 3 倍估算(宁严勿松)。
  // Fallback: CJK chars are ≤ 3 bytes in UTF-8; estimate conservatively high.
  let bytes = 0
  for (const ch of text) bytes += ch.codePointAt(0)! > 0x7f ? 3 : 1
  return bytes
}

// JSON.stringify 的 replacer: undefined 字段剔除, 与服务端口径一致。
function ensureAsciiStable(_key: string, value: unknown): unknown {
  return value
}

export interface PayloadValidationIssue {
  field: string
  message: string
}

/**
 * 创建前预校验(服务端为权威; 此处只为即时反馈)。
 * Pre-flight validation before create/patch; the server stays authoritative.
 */
export function validateAssetPayload(payload: AssetCreatePayload): PayloadValidationIssue[] {
  const issues: PayloadValidationIssue[] = []
  const title = (payload.title ?? '').trim()
  if (!title) issues.push({ field: 'title', message: 'title must not be empty' })
  else if (title.length > WORKSPACE_LIMITS.maxTitleLen)
    issues.push({ field: 'title', message: `title longer than ${WORKSPACE_LIMITS.maxTitleLen} chars` })
  const owner = (payload.owner ?? 'local').trim()
  if (!owner || owner.length > WORKSPACE_LIMITS.maxOwnerLen)
    issues.push({ field: 'owner', message: `owner must be 1..${WORKSPACE_LIMITS.maxOwnerLen} chars` })
  if (!WORKSPACE_ASSET_KINDS.includes(payload.kind))
    issues.push({ field: 'kind', message: `kind must be one of ${WORKSPACE_ASSET_KINDS.join('|')}` })
  const tags = payload.tags ?? []
  if (tags.length > WORKSPACE_LIMITS.maxTags)
    issues.push({ field: 'tags', message: `more than ${WORKSPACE_LIMITS.maxTags} tags` })
  for (const raw of tags) {
    if (raw.trim().length > WORKSPACE_LIMITS.maxTagLen)
      issues.push({ field: 'tags', message: `tag longer than ${WORKSPACE_LIMITS.maxTagLen} chars: ${raw.slice(0, 16)}…` })
  }
  const metaBytes = estimateJsonBytes(payload.meta ?? {})
  if (metaBytes > WORKSPACE_LIMITS.maxMetaBytes)
    issues.push({
      field: 'meta',
      message: `meta exceeds ${WORKSPACE_LIMITS.maxMetaBytes} bytes of JSON (got ~${metaBytes})`,
    })
  const ref = payload.file_ref
  if (ref != null && ref.trim()) {
    const trimmed = ref.trim()
    if (trimmed.length > WORKSPACE_LIMITS.maxFileRefLen)
      issues.push({ field: 'file_ref', message: `file_ref longer than ${WORKSPACE_LIMITS.maxFileRefLen} chars` })
    if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed) || trimmed.startsWith('/') || trimmed.startsWith('\\'))
      issues.push({ field: 'file_ref', message: 'file_ref must be a path relative to the server data directory' })
    if (trimmed.split(/[/\\]/).includes('..'))
      issues.push({ field: 'file_ref', message: "file_ref must not contain '..' path segments" })
  }
  // R5 互通字段预校验(镜像服务端 400/长度约束; 服务端仍是权威闸门)。
  // R5 interop pre-flight checks (mirror of the server 400/length rules).
  const sourceModule = (payload.source_module ?? '').trim()
  if (sourceModule.length > WORKSPACE_LIMITS.maxSourceModuleLen)
    issues.push({
      field: 'source_module',
      message: `source_module longer than ${WORKSPACE_LIMITS.maxSourceModuleLen} chars`,
    })
  const projectId = (payload.project_id ?? '').trim()
  if (projectId.length > WORKSPACE_LIMITS.maxProjectIdLen)
    issues.push({
      field: 'project_id',
      message: `project_id longer than ${WORKSPACE_LIMITS.maxProjectIdLen} chars`,
    })
  const parentId = (payload.parent_asset_id ?? '').trim()
  if (parentId && !/^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/.test(parentId))
    issues.push({ field: 'parent_asset_id', message: `invalid parent_asset id: ${parentId.slice(0, 24)}…` })
  return issues
}

/** 规范化标签: 去空白、去空、去重、截断到上限(镜像 _validate_tags)。 */
export function normalizeTags(raw: string | string[] | undefined): string[] {
  const list = Array.isArray(raw) ? raw : (raw ?? '').split(/[,;，；]/)
  const out: string[] = []
  for (const item of list) {
    const tag = item.trim()
    if (!tag || out.includes(tag)) continue
    out.push(tag.length > WORKSPACE_LIMITS.maxTagLen ? tag.slice(0, WORKSPACE_LIMITS.maxTagLen) : tag)
    if (out.length >= WORKSPACE_LIMITS.maxTags) break
  }
  return out
}

// ---------------------------------------------------------------------------
// Async calls — every call takes an explicit apiBase; no module-level state
// ---------------------------------------------------------------------------

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>

function defaultFetch(): FetchLike {
  // node 18+/浏览器均内置 fetch; 缺失时抛出明确错误而非静默。
  // fetch is built-in in node 18+ and browsers; fail loudly when absent.
  if (typeof globalThis.fetch !== 'function') {
    throw new Error('global fetch unavailable in this runtime')
  }
  return (input, init) => globalThis.fetch(input, init)
}

function apiRoot(apiBase: string): string {
  return `${(apiBase ?? '').replace(/\/$/, '')}/api/v1/workspace`
}

/** 解析 2xx JSON 响应为 WorkspaceResult; 非 2xx 走错误提取。 */
async function readJson<T>(
  res: Response,
  fallbackFetchError: WorkspaceApiErrorInfo,
): Promise<WorkspaceResult<T>> {
  const bodyText = await res.text().catch(() => null)
  if (!res.ok) return { ok: false, error: parseErrorDetail(res.status, bodyText) }
  try {
    return { ok: true, value: JSON.parse(bodyText ?? '{}') as T }
  } catch {
    return { ok: false, error: { status: res.status, message: 'invalid JSON in 2xx response', degraded: false } }
  }
}

/** GET /workspace/assets — 分页列表(owner/kind 过滤 + tag 搜索)。 */
export async function listAssets(
  apiBase: string,
  params: AssetListParams = {},
  fetchImpl: FetchLike = defaultFetch(),
): Promise<WorkspaceResult<AssetListResult>> {
  let res: Response
  try {
    res = await fetchImpl(`${apiRoot(apiBase)}/assets${buildAssetListQuery(params)}`)
  } catch {
    return { ok: false, error: networkErrorInfo() }
  }
  return readJson<AssetListResult>(res, networkErrorInfo())
}

/** GET /workspace/assets/{id} — 单条(软删时服务端 410, 走错误分支)。 */
export async function getAsset(
  apiBase: string,
  assetId: string,
  fetchImpl: FetchLike = defaultFetch(),
): Promise<WorkspaceResult<WorkspaceAsset>> {
  let res: Response
  try {
    res = await fetchImpl(`${apiRoot(apiBase)}/assets/${encodeURIComponent(assetId)}`)
  } catch {
    return { ok: false, error: networkErrorInfo() }
  }
  return readJson<WorkspaceAsset>(res, networkErrorInfo())
}

/** GET /workspace/assets/{id}/versions — 版本链视图(根→叶, 含软删成员)。 */
export async function getAssetVersions(
  apiBase: string,
  assetId: string,
  fetchImpl: FetchLike = defaultFetch(),
): Promise<WorkspaceResult<AssetVersionsResult>> {
  let res: Response
  try {
    res = await fetchImpl(`${apiRoot(apiBase)}/assets/${encodeURIComponent(assetId)}/versions`)
  } catch {
    return { ok: false, error: networkErrorInfo() }
  }
  return readJson<AssetVersionsResult>(res, networkErrorInfo())
}

/** POST /workspace/assets — 创建(预校验失败时返回 400 语义, 不发请求)。 */
export async function createAsset(
  apiBase: string,
  payload: AssetCreatePayload,
  fetchImpl: FetchLike = defaultFetch(),
): Promise<WorkspaceResult<WorkspaceAsset>> {
  const issues = validateAssetPayload(payload)
  if (issues.length > 0) {
    return {
      ok: false,
      error: { status: 400, message: issues.map((i) => `${i.field}: ${i.message}`).join('; '), degraded: false },
    }
  }
  let res: Response
  try {
    res = await fetchImpl(`${apiRoot(apiBase)}/assets`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        owner: payload.owner ?? 'local',
        kind: payload.kind,
        title: payload.title.trim(),
        meta: payload.meta ?? {},
        file_ref: payload.file_ref ?? null,
        tags: normalizeTags(payload.tags),
        // R5 互通字段: source_module 规范化为小写 slug; 父指针/项目归属
        // 只在客户端真正给出时发送(与服务端"未提供 ≠ 显式 null"对齐)。
        // R5 interop: source_module normalized to a lowercase slug; the
        // parent pointer / project attribution are sent only when the caller
        // actually provided them ("absent" ≠ "explicit null" on the server).
        source_module: (payload.source_module ?? '').trim().toLowerCase() || 'workspace',
        ...(payload.parent_asset_id != null ? { parent_asset_id: payload.parent_asset_id.trim() || null } : {}),
        ...(payload.project_id != null ? { project_id: payload.project_id.trim() || null } : {}),
      }),
    })
  } catch {
    return { ok: false, error: networkErrorInfo() }
  }
  return readJson<WorkspaceAsset>(res, networkErrorInfo())
}

/** PATCH /workspace/assets/{id} — 部分更新(title/meta/tags; tags 提供即整体替换)。 */
export async function updateAsset(
  apiBase: string,
  assetId: string,
  patch: AssetPatchPayload,
  fetchImpl: FetchLike = defaultFetch(),
): Promise<WorkspaceResult<WorkspaceAsset>> {
  const issues = validateAssetPayload({
    kind: 'score',
    title: patch.title ?? 'x',
    meta: patch.meta ?? {},
    tags: patch.tags ?? [],
    file_ref: patch.file_ref ?? undefined,
  })
  if (issues.length > 0) {
    return {
      ok: false,
      error: { status: 400, message: issues.map((i) => `${i.field}: ${i.message}`).join('; '), degraded: false },
    }
  }
  let res: Response
  try {
    res = await fetchImpl(`${apiRoot(apiBase)}/assets/${encodeURIComponent(assetId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    })
  } catch {
    return { ok: false, error: networkErrorInfo() }
  }
  return readJson<WorkspaceAsset>(res, networkErrorInfo())
}

/** DELETE /workspace/assets/{id} — 引用保护下的软删/硬删由服务端裁定。 */
export async function deleteAsset(
  apiBase: string,
  assetId: string,
  fetchImpl: FetchLike = defaultFetch(),
): Promise<WorkspaceResult<DeleteAssetResult>> {
  let res: Response
  try {
    res = await fetchImpl(`${apiRoot(apiBase)}/assets/${encodeURIComponent(assetId)}`, { method: 'DELETE' })
  } catch {
    return { ok: false, error: networkErrorInfo() }
  }
  return readJson<DeleteAssetResult>(res, networkErrorInfo())
}

/**
 * 受控文件服务 URL(GET /workspace/assets/{id}/file)。
 * 仅当资产有 file_ref 时可用; file_ref=null 的资产(如经 /analysis 上传的录音,
 * 服务端不回传内部存储路径)下载不可用 — UI 必须如实禁用而非伪造。
 * Controlled file URL; only meaningful when the asset carries a file_ref.
 * Assets without one (e.g. recordings uploaded through /analysis, whose server
 * storage path is internal) cannot be downloaded — UI must disable honestly.
 */
export function assetFileUrl(apiBase: string, assetId: string): string {
  return `${apiRoot(apiBase)}/assets/${encodeURIComponent(assetId)}/file`
}

// ---------------------------------------------------------------------------
// Reserved builders — Ensemble / PerformancePractice 保存接口(v1 预留)
// ---------------------------------------------------------------------------

/** Ensemble 会话保存输入(从 AdaptiveEnsemblePanel 状态收窄的最小契约)。 */
export interface EnsembleSessionAssetInput {
  title: string
  mode: string
  stepsCount: number
  cursor: number
  metronomeOn: boolean
  accompanimentVol: number
  scoreAssetId?: string
  createdAt?: string
}

/**
 * 预留: Ensemble 会话 → kind="practice" 资产载荷。
 * RESERVED: build the asset payload an Ensemble save will POST (v1 closes the
 * data flow inside MusicWorkspace; wiring is a later one-line call).
 */
export function assetPayloadFromEnsembleSession(input: EnsembleSessionAssetInput): AssetCreatePayload {
  return {
    kind: 'practice',
    title: input.title.trim() || 'Ensemble session',
    tags: ['ensemble'],
    meta: {
      source: 'ensemble_session',
      mode: input.mode,
      steps_count: input.stepsCount,
      cursor: input.cursor,
      metronome_on: input.metronomeOn,
      accompaniment_vol: input.accompanimentVol,
      score_asset_id: input.scoreAssetId ?? null,
      created_at: input.createdAt ?? null,
    },
  }
}

/** PerformancePractice 历史条目输入(performanceLogic.PracticeHistoryEntry 形状)。 */
export interface PerformanceEntryAssetInput {
  title: string
  entry: {
    id: string
    timestamp: string
    pieceTitle: string
    notesAnalyzed: number
    meanAbsCenterCents: number | null
    meanRmsCents: number | null
    vibratoNotes: number
    glideNotes: number
    source: 'expression_api'
  }
}

/**
 * 预留: PerformancePractice 历史条目 → kind="practice" 资产载荷。
 * RESERVED: build the asset payload for saving a performance-practice history
 * entry (same reservation note as the ensemble builder).
 */
export function assetPayloadFromPerformanceEntry(input: PerformanceEntryAssetInput): AssetCreatePayload {
  return {
    kind: 'practice',
    title: input.title.trim() || input.entry.pieceTitle || 'Performance practice entry',
    tags: ['performance'],
    meta: {
      source: 'performance_practice',
      entry_id: input.entry.id,
      timestamp: input.entry.timestamp,
      piece_title: input.entry.pieceTitle,
      notes_analyzed: input.entry.notesAnalyzed,
      mean_abs_center_cents: input.entry.meanAbsCenterCents,
      mean_rms_cents: input.entry.meanRmsCents,
      vibrato_notes: input.entry.vibratoNotes,
      glide_notes: input.entry.glideNotes,
      provenance: input.entry.source,
    },
  }
}

// ---------------------------------------------------------------------------
// Score doc summarizer — 乐谱资产预览的 JSON 摘要(pure, unit-tested)
// ---------------------------------------------------------------------------

export interface ScoreDocSummary {
  byteSize: number
  topLevelKeys: string[]
  eventCount: number | null
  noteCount: number | null
  measureCount: number | null
  bpm: number | null
  key: string | null
}

/**
 * 乐谱 JSON 摘要: 尺寸 + 顶层键 + 常见字段计数(events/notes/measures/bpm/key)。
 * 未知结构只报尺寸与键名 — 绝不编造读数(AGENTS.md No Fabricated Data)。
 * Summarize a pasted score doc: size + top-level keys + well-known counts.
 * Unknown structure reports size and keys only — never invented numbers.
 */
export function summarizeScoreDoc(docText: string): ScoreDocSummary {
  const byteSize = estimateJsonBytes(docText.trim() ? docText : {})
  let parsed: unknown = null
  try {
    parsed = JSON.parse(docText)
  } catch {
    parsed = null
  }
  const empty: ScoreDocSummary = {
    byteSize,
    topLevelKeys: [],
    eventCount: null,
    noteCount: null,
    measureCount: null,
    bpm: null,
    key: null,
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) return empty
  const obj = parsed as Record<string, unknown>
  const countOf = (key: string): number | null =>
    Array.isArray(obj[key]) ? (obj[key] as unknown[]).length : null
  return {
    byteSize,
    topLevelKeys: Object.keys(obj),
    eventCount: countOf('events'),
    noteCount: countOf('notes'),
    measureCount: countOf('measures'),
    bpm: typeof obj['bpm'] === 'number' ? (obj['bpm'] as number) : null,
    key: typeof obj['key'] === 'string' ? (obj['key'] as string) : null,
  }
}
