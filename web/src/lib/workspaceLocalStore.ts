/**
 * workspaceLocalStore — Music Workspace 浏览器本地持久层(V1.0 工作流 R)。
 *
 * EN: Browser-local persistence tier for the Music Workspace page, used ONLY
 *     when the PostgreSQL-backed workspace API is unavailable (no backend
 *     configured, or 503 database_unavailable / database_unreachable). This is
 *     the honest-degradation counterpart of the server tier — the two modes
 *     are never merged or silently swapped; the UI labels which tier holds the
 *     data (AGENTS.md: Browser Local Mode uses browser storage; no fabricated
 *     server responses).
 *
 *     Two storages, matching the data shapes:
 *       - localStorage `violinsense_workspace_local_v1`: asset records
 *         (title/kind/meta/tags/dates) as a JSON array — same field names as
 *         the server asset view so the UI renders both modes identically;
 *       - IndexedDB `violinsense_workspace_db` / store `files`: recording
 *         audio Blobs keyed by asset id (localStorage cannot hold blobs).
 *
 *     All readers tolerate corrupt/missing state by starting empty (same
 *     discipline as PerformancePractice.loadHistory) and never throw for
 *     storage-availability issues.
 *
 * ZH: Music Workspace 页面的浏览器本地持久层, 仅在工作区 API 不可用时使用
 *     (未配置后端, 或 503 database_unavailable / database_unreachable)。这是
 *     服务端层的诚实降级对应物 — 两种模式绝不合并或静默互换; UI 明确标注数据
 *     存在哪一层(AGENTS.md: 浏览器本地模式用浏览器存储; 不伪造服务端响应)。
 *
 *     两种存储, 对应两种数据形态:
 *       - localStorage `violinsense_workspace_local_v1`: 资产记录
 *         (title/kind/meta/tags/日期) JSON 数组 — 字段名与服务端资产视图一致,
 *         UI 两种模式共用一套渲染;
 *       - IndexedDB `violinsense_workspace_db` / store `files`: 录音音频 Blob,
 *         以资产 id 为键(localStorage 存不了 Blob)。
 *
 *     读取端遇到损坏/缺失状态一律从空开始(与 PerformancePractice.loadHistory
 *     同纪律), 存储可用性问题绝不抛异常。
 */

import type { WorkspaceAsset, WorkspaceAssetKind } from './workspaceClient'

const ASSET_LIST_KEY = 'violinsense_workspace_local_v1'
const DB_NAME = 'violinsense_workspace_db'
const DB_VERSION = 1
const FILE_STORE = 'files'

/** 本地资产视图: 与服务端字段名对齐, id 为浏览器内 UUID, 无 owner 服务端语义。 */
export type LocalWorkspaceAsset = Omit<
  WorkspaceAsset,
  'owner' | 'deleted_at' | 'source_module' | 'parent_asset_id' | 'project_id'
> & {
  owner: string
  /** 本地模式恒为 null(软删是服务端引用保护概念); 保留字段名以共用渲染。 */
  deleted_at: null
  /**
   * R5 互通字段在旧本地记录上可能缺失(undefined) — 渲染/过滤必须容错;
   * 新记录由创建方写入(与服务端缺省/规范化语义一致)。
   * R5 interop fields may be missing (undefined) on records written before
   * R5 — rendering/filtering must tolerate that; new records carry them
   * (same default/normalization semantics as the server).
   */
  source_module?: string
  parent_asset_id?: string | null
  project_id?: string | null
}

// ---------------------------------------------------------------------------
// localStorage asset records (meta/tags/title — no blobs)
// ---------------------------------------------------------------------------

/** Minimal Storage seam so node unit tests can inject an in-memory backend. */
export type StorageLike = {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

function defaultStorage(): StorageLike | null {
  // SSR/隐私模式兜底: 无 window.localStorage 时返回 null → 读写全变 no-op。
  // SSR/private-mode fallback: without window.localStorage everything is a no-op.
  try {
    if (typeof window !== 'undefined' && window.localStorage) return window.localStorage
  } catch {
    /* inaccessible storage */
  }
  return null
}

function isValidLocalAsset(value: unknown): value is LocalWorkspaceAsset {
  if (value === null || typeof value !== 'object') return false
  const a = value as Record<string, unknown>
  return (
    typeof a['id'] === 'string' &&
    typeof a['title'] === 'string' &&
    typeof a['kind'] === 'string' &&
    (a['meta'] === null || typeof a['meta'] === 'object')
  )
}

/** 读取全部本地资产; 缺失/损坏 → 空数组(绝不抛异常)。 */
export function loadLocalAssets(storage: StorageLike | null = defaultStorage()): LocalWorkspaceAsset[] {
  if (!storage) return []
  try {
    const raw = storage.getItem(ASSET_LIST_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    // 逐条 schema 校验: 单条损坏不影响其余资产。
    // Per-item schema check: one corrupt record cannot take the rest down.
    return parsed.filter(isValidLocalAsset) as LocalWorkspaceAsset[]
  } catch {
    // localStorage 不可用(隐私模式/损坏 JSON) — 从空开始。
    // Storage unavailable (private mode / corrupt JSON) — start empty.
    return []
  }
}

/** 写回全部本地资产; 写失败返回 false(调用方据此提示, 不静默)。 */
export function saveLocalAssets(
  assets: LocalWorkspaceAsset[],
  storage: StorageLike | null = defaultStorage(),
): boolean {
  if (!storage) return false
  try {
    storage.setItem(ASSET_LIST_KEY, JSON.stringify(assets))
    return true
  } catch {
    // 配额溢出/禁用写入 — 如实报告失败。
    // Quota exceeded / disabled writes — report failure honestly.
    return false
  }
}

/** 浏览器内资产 id(crypto.randomUUID, 不可用时降级为时间+随机串)。 */
export function newLocalAssetId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID()
    }
  } catch {
    /* fall through */
  }
  return `local-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

/** 插入或更新一条本地资产(id 相等即替换), 返回写回是否成功。 */
export function upsertLocalAsset(
  asset: LocalWorkspaceAsset,
  storage: StorageLike | null = defaultStorage(),
): boolean {
  const assets = loadLocalAssets(storage)
  const idx = assets.findIndex((a) => a.id === asset.id)
  const next =
    idx >= 0
      ? assets.map((a, i) => (i === idx ? asset : a))
      : [asset, ...assets] // 新资产置顶, 与服务端 created_at DESC 排序观感一致。
  return saveLocalAssets(next, storage)
}

/** 删除本地资产; 返回是否存在过且已删除。 */
export function deleteLocalAsset(
  assetId: string,
  storage: StorageLike | null = defaultStorage(),
): boolean {
  const assets = loadLocalAssets(storage)
  const next = assets.filter((a) => a.id !== assetId)
  if (next.length === assets.length) return false
  return saveLocalAssets(next, storage)
}

/** 本地模式过滤/排序(kind + tag 包含 + 关键词 + 来源模块/项目精确),
 * 与服务端查询语义对齐。 */
export function filterLocalAssets(
  assets: LocalWorkspaceAsset[],
  opts: {
    kind?: WorkspaceAssetKind | ''
    tag?: string
    query?: string
    sourceModule?: string
    projectId?: string
  } = {},
): LocalWorkspaceAsset[] {
  const kind = (opts.kind ?? '').trim()
  const tag = (opts.tag ?? '').trim().toLowerCase()
  const query = (opts.query ?? '').trim().toLowerCase()
  // 来源模块/项目与服务端一致做精确匹配; 旧记录缺字段时视为不匹配。
  // Source module / project match exactly like the server; records from
  // before R5 lack the field and simply do not match.
  const sourceModule = (opts.sourceModule ?? '').trim()
  const projectId = (opts.projectId ?? '').trim()
  return assets
    .filter((a) => (kind ? a.kind === kind : true))
    .filter((a) => (tag ? a.tags.some((t) => t.toLowerCase().includes(tag)) : true))
    .filter((a) =>
      query
        ? a.title.toLowerCase().includes(query) ||
          a.tags.some((t) => t.toLowerCase().includes(query))
        : true,
    )
    .filter((a) => (sourceModule ? (a.source_module ?? '') === sourceModule : true))
    .filter((a) => (projectId ? (a.project_id ?? '') === projectId : true))
    // created_at DESC, id DESC — 服务端 list_assets 的排序镜像。
    .sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? '') || b.id.localeCompare(a.id))
}

// ---------------------------------------------------------------------------
// 本地版本链(R5, 与服务端 /versions 语义对齐) / local version chain (R5)
// ---------------------------------------------------------------------------

/** 与 workspaceClient.AssetVersionsResult 同构, 便于 UI 双模式共用渲染。 */
export interface LocalVersionChain {
  root_id: string | null
  /** 本地无软删概念 — latest 即链上最后一个成员。 */
  latest_id: string | null
  count: number
  items: (LocalWorkspaceAsset & { chain_depth: number })[]
}

/**
 * 本地版本链: 从任一成员出发, 先沿 parent_asset_id 向上找根, 再从根向下
 * breadth-first 收集全部分支成员; 排序 (chain_depth, created_at, id) 与
 * 服务端 ORDER BY 对齐。深度上限 64 防御脏数据成环(服务端同款防御)。
 * Local version chain: walk up to the root via parent_asset_id, then BFS
 * down from the root collecting every branch member; ordering
 * (chain_depth, created_at, id) mirrors the server's ORDER BY. Depth is
 * capped at 64 to defend against corrupted cyclic data (same as server).
 */
export function localVersionChain(
  assets: LocalWorkspaceAsset[],
  assetId: string,
  maxDepth = 64,
): LocalVersionChain {
  const byId = new Map(assets.map((a) => [a.id, a]))
  if (!byId.has(assetId)) {
    return { root_id: null, latest_id: null, count: 0, items: [] }
  }
  // 向上找根(环防御: seen 集合 + 深度上限)。
  // Walk up to the root (cycle guard: seen set + depth cap).
  let rootId = assetId
  const seen = new Set<string>([rootId])
  for (let depth = 0; depth < maxDepth; depth += 1) {
    const parent = byId.get(rootId)?.parent_asset_id ?? null
    if (!parent || seen.has(parent) || !byId.has(parent)) break
    seen.add(parent)
    rootId = parent
  }
  // 从根向下 BFS; 每层内按 (created_at, id) 排序, 与服务端同层排序一致。
  // BFS down from the root; within a depth level sort by (created_at, id),
  // matching the server's same-level ordering.
  const items: (LocalWorkspaceAsset & { chain_depth: number })[] = []
  const visited = new Set<string>()
  let frontier = [rootId]
  for (let depth = 0; depth <= maxDepth && frontier.length > 0; depth += 1) {
    const level: LocalWorkspaceAsset[] = []
    const next: string[] = []
    for (const id of frontier) {
      if (visited.has(id)) continue
      visited.add(id)
      const asset = byId.get(id)
      if (!asset) continue
      level.push(asset)
      for (const a of assets) {
        if (a.parent_asset_id === id && !visited.has(a.id)) next.push(a.id)
      }
    }
    level.sort(
      (a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || a.id.localeCompare(b.id),
    )
    for (const asset of level) items.push({ ...asset, chain_depth: depth })
    frontier = next
  }
  return {
    root_id: items[0]?.id ?? null,
    latest_id: items[items.length - 1]?.id ?? null,
    count: items.length,
    items,
  }
}

// ---------------------------------------------------------------------------
// IndexedDB blob store (recording audio) — 录音音频 Blob
// ---------------------------------------------------------------------------

function openDb(): Promise<IDBDatabase | null> {
  if (typeof window === 'undefined' || !('indexedDB' in window)) return Promise.resolve(null)
  return new Promise((resolve) => {
    try {
      const req = window.indexedDB.open(DB_NAME, DB_VERSION)
      req.onupgradeneeded = () => {
        const db = req.result
        if (!db.objectStoreNames.contains(FILE_STORE)) db.createObjectStore(FILE_STORE)
      }
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => resolve(null)
      req.onblocked = () => resolve(null)
    } catch {
      resolve(null)
    }
  })
}

/** 写入录音音频 Blob; IndexedDB 不可用/写失败 → false(UI 如实提示)。 */
export async function putLocalFile(assetId: string, blob: Blob): Promise<boolean> {
  const db = await openDb()
  if (!db) return false
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(FILE_STORE, 'readwrite')
      tx.objectStore(FILE_STORE).put(blob, assetId)
      tx.oncomplete = () => resolve(true)
      tx.onerror = () => resolve(false)
      tx.onabort = () => resolve(false)
    } catch {
      resolve(false)
    }
  })
}

/** 读取录音音频 Blob; 不存在/不可用 → null。 */
export async function getLocalFile(assetId: string): Promise<Blob | null> {
  const db = await openDb()
  if (!db) return null
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(FILE_STORE, 'readonly')
      const req = tx.objectStore(FILE_STORE).get(assetId)
      req.onsuccess = () => resolve((req.result as Blob | undefined) ?? null)
      req.onerror = () => resolve(null)
    } catch {
      resolve(null)
    }
  })
}

/** 删除录音音频 Blob; 用于本地删除资产的清理(结果不影响删除语义)。 */
export async function deleteLocalFile(assetId: string): Promise<void> {
  const db = await openDb()
  if (!db) return
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(FILE_STORE, 'readwrite')
      tx.objectStore(FILE_STORE).delete(assetId)
      tx.oncomplete = () => resolve()
      tx.onerror = () => resolve()
      tx.onabort = () => resolve()
    } catch {
      resolve()
    }
  })
}
