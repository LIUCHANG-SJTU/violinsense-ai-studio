/**
 * MusicWorkspace — 资产库 UI(V1.0 工作流 R)。
 *
 * EN: Asset library page closing the Music Workspace persistence loop in the
 *     browser. Dual persistence tiers, HONESTLY labeled and never merged:
 *
 *       ┌──────────────┐   list/create/patch/delete    ┌──────────────────┐
 *       │ this page    │ ────────────────────────────▶ │ PostgreSQL tier  │
 *       │ MusicWork-   │   /api/v1/workspace (fetch)   │ backend/app/api/ │
 *       │ space.tsx    │                               │ workspace.py     │
 *       │              │                               └──────────────────┘
 *       │              │   503 database_unavailable / unreachable,
 *       │              │   no backend configured, or network error
 *       │              │ ────────────────────────────▶ ┌──────────────────┐
 *       │              │   localStorage meta + tags    │ Browser local    │
 *       │              │   IndexedDB recording blobs   │ (workspaceLocal  │
 *       └──────────────┘                               │  Store.ts)       │
 *                                                      └──────────────────┘
 *
 *     - The active tier is detected on load / refresh and shown in the status
 *       banner (data-testid="mw-storage-mode"); the banner names WHERE the data
 *       lives. Local-tier records survive tier switches untouched and are
 *       reported (count) while the server tier is active.
 *     - Analysis is a separate, independent endpoint: recording creation always
 *       tries POST /api/v1/analysis when a backend is configured and stores the
 *       result summary in asset.meta; when it is unavailable in local mode the
 *       recording is still saved (blob in IndexedDB) with meta.analyzed=false —
 *       never a fabricated analysis.
 *     - Known v1 limitations, stated in-page: no authentication yet (owner is
 *       a plain string, default "local"); recordings created through /analysis
 *       carry no server file_ref (the server storage path is internal), so the
 *       controlled file endpoint cannot serve them until a self-hoster
 *       registers a file_ref.
 *
 *     Route wiring note: this page is intentionally NOT registered in App.tsx
 *     (workflow scope discipline — same pattern as the workspace router mount
 *     note in backend/app/api/workspace.py). Integration is a one-line Route.
 *
 *     Reserved interfaces: assetPayloadFromEnsembleSession /
 *     assetPayloadFromPerformanceEntry (workspaceClient.ts) define the save
 *     contract for the Ensemble / PerformancePractice pages; their data flow
 *     deliberately closes inside THIS page for v1.
 *
 * ZH: 资产库页面, 在浏览器侧闭环 Music Workspace 持久化。双持久层, 如实标注、
 *     绝不合并:
 *       - PostgreSQL 层: /api/v1/workspace CRUD(见 backend/app/api/workspace.py);
 *       - 浏览器本地层: 503 database_unavailable / database_unreachable、未配置
 *         后端或网络失败时, meta+标签存 localStorage、录音音频存 IndexedDB
 *         (workspaceLocalStore.ts)。
 *     激活层在加载/刷新时探测, 由状态横幅(data-testid="mw-storage-mode")标注
 *     数据位置; 切层不动本地数据, 服务层激活时如实报告本地遗留条数。
 *     分析是独立端点: 配置了后端时创建录音总会尝试 POST /api/v1/analysis 并把
 *     摘要存入 asset.meta; 本地模式下分析不可用仍可保存(音频入 IndexedDB)并
 *     标注 meta.analyzed=false — 绝不伪造分析结果。
 *     v1 已知限制(页面内明示): 暂无认证(owner 是普通字符串, 默认 "local");
 *     经 /analysis 上传的录音没有服务端 file_ref(服务端存储路径不外露), 自托管
 *     者登记 file_ref 前受控文件端点无法为其提供下载。
 *     路由说明: 本页面刻意不注册进 App.tsx(工作流范围纪律, 与 workspace.py 的
 *     router 挂载说明同模式); 集成只需一行 Route。
 *     预留接口: assetPayloadFromEnsembleSession / assetPayloadFromPerformance
 *     Entry(workspaceClient.ts)定义 Ensemble / PerformancePractice 页的保存
 *     契约; 其数据流 v1 刻意闭环于本页。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import { Icon } from '../components/Icon'
import { CapabilityTag } from '../components/CapabilityTag'
import { getConfiguredApiBase, uploadAudioToBackend } from '../data/api'
import type { Analysis, RecordingType } from '../data/types'
import {
  assetFileUrl,
  createAsset,
  deleteAsset,
  estimateJsonBytes,
  listAssets,
  normalizeTags,
  summarizeScoreDoc,
  updateAsset,
  validateAssetPayload,
  WORKSPACE_ASSET_KINDS,
} from '../lib/workspaceClient'
import type {
  WorkspaceAsset,
  WorkspaceAssetKind,
} from '../lib/workspaceClient'
import {
  deleteLocalAsset,
  deleteLocalFile,
  filterLocalAssets,
  getLocalFile,
  loadLocalAssets,
  newLocalAssetId,
  putLocalFile,
  upsertLocalAsset,
} from '../lib/workspaceLocalStore'
import type { LocalWorkspaceAsset } from '../lib/workspaceLocalStore'

/** 分页大小(服务端 limit 上限 200, 本地切片同值, 观感一致)。 */
const PAGE_SIZE = 12
const SCORE_META_MAX_BYTES = 256 * 1024 // 与 workspace.py _MAX_META_BYTES 一致
const RECORDING_TYPES: RecordingType[] = ['single_note', 'open_string', 'scale', 'phrase']

// ---------------------------------------------------------------------------
// Shared view shape — server asset 与 local asset 渲染同构
// ---------------------------------------------------------------------------
type AssetView = Pick<
  WorkspaceAsset,
  'id' | 'owner' | 'kind' | 'title' | 'meta' | 'file_ref' | 'created_at' | 'updated_at' | 'tags'
>

const KIND_LABELS: Record<WorkspaceAssetKind, { zh: string; en: string }> = {
  score: { zh: '乐谱', en: 'Score' },
  recording: { zh: '录音', en: 'Recording' },
  generation: { zh: '生成', en: 'Generation' },
  analysis: { zh: '分析', en: 'Analysis' },
  practice: { zh: '练习记录', en: 'Practice' },
}

type StatusTone = 'ok' | 'err' | 'info'
interface StatusMessage {
  tone: StatusTone
  text: string
}

function fmtDateTime(iso: string | null, lang: 'zh' | 'en'): string {
  if (!iso) return lang === 'zh' ? '—' : '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function localToView(a: LocalWorkspaceAsset): AssetView {
  // deleted_at 恒为 null(软删是服务端引用保护概念), 渲染层直接丢弃该字段。
  // deleted_at is always null locally (soft-delete is a server-side concept).
  const { deleted_at: _deleted_at, ...rest } = a
  return rest
}

function statusClass(tone: StatusTone): string {
  switch (tone) {
    case 'ok':
      return 'text-emerald-400'
    case 'err':
      return 'text-error'
    default:
      return 'text-silver-meta'
  }
}

export function MusicWorkspace() {
  const { lang } = useI18n()
  const zh = lang === 'zh'

  // --- 存储层状态 / storage-tier state -------------------------------------
  const [mode, setMode] = useState<'checking' | 'server' | 'local'>('checking')
  const [modeNote, setModeNote] = useState<string>('')
  const [apiBase, setApiBase] = useState<string>('')
  const [localStashCount, setLocalStashCount] = useState<number>(0)

  // --- 列表状态 / list state -----------------------------------------------
  const [assets, setAssets] = useState<AssetView[]>([])
  const [total, setTotal] = useState<number>(0)
  const [page, setPage] = useState<number>(0)
  const [kindFilter, setKindFilter] = useState<WorkspaceAssetKind | ''>('')
  // tagQuery = 已生效的过滤词; searchDraft = 输入框草稿(回车/按钮才生效)。
  // tagQuery = applied filter; searchDraft = input draft (applied on Enter/button).
  const [tagQuery, setTagQuery] = useState<string>('')
  const [searchDraft, setSearchDraft] = useState<string>('')
  const [listLoading, setListLoading] = useState<boolean>(false)

  // --- 选中/编辑 / selection & edit ----------------------------------------
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState<string>('')
  const [editTags, setEditTags] = useState<string>('')
  const [savingEdit, setSavingEdit] = useState<boolean>(false)

  // --- 创建表单 / create forms ----------------------------------------------
  const [recFile, setRecFile] = useState<File | null>(null)
  const [recTitle, setRecTitle] = useState<string>('')
  const [recNote, setRecNote] = useState<string>('A4')
  const [recType, setRecType] = useState<RecordingType>('phrase')
  const [scoreText, setScoreText] = useState<string>('')
  const [scoreTitle, setScoreTitle] = useState<string>('')
  const [scoreTags, setScoreTags] = useState<string>('')
  const [creating, setCreating] = useState<'' | 'recording' | 'score'>('')
  const [status, setStatus] = useState<StatusMessage | null>(null)

  // --- 预览加载态 / preview loaders ------------------------------------------
  const [analysisPreview, setAnalysisPreview] = useState<Analysis | null>(null)
  const [analysisNote, setAnalysisNote] = useState<string>('')
  const [localAudioUrl, setLocalAudioUrl] = useState<string | null>(null)
  const audioUrlRef = useRef<string | null>(null)

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  // ---------------------------------------------------------------------------
  // Server list load (PG tier) — kind 过滤 + tag 精确搜索 + 分页
  // ---------------------------------------------------------------------------
  const loadServerList = useCallback(
    async (base: string, p: number, kind: WorkspaceAssetKind | '', tag: string): Promise<boolean> => {
      setListLoading(true)
      const res = await listAssets(base, {
        kind: kind || undefined,
        tag: tag.trim() || undefined,
        limit: PAGE_SIZE,
        offset: p * PAGE_SIZE,
      })
      setListLoading(false)
      if (!res.ok) {
        // 加载失败不静默 — 分页/过滤失败也必须有反馈。
        // A failed load is never silent — pagination/filter errors surface too.
        setStatus({ tone: 'err', text: `${zh ? '列表加载失败' : 'List load failed'}: ${res.error.message}` })
        return false
      }
      setAssets(res.value.items)
      setTotal(res.value.total)
      return true
    },
    [zh],
  )

  const loadLocalList = useCallback((kind: WorkspaceAssetKind | '', tag: string) => {
    const filtered = filterLocalAssets(loadLocalAssets(), { kind, tag })
    setAssets(filtered.map(localToView))
    setTotal(filtered.length)
  }, [])

  /**
   * 存储层探测 + 列表加载(挂载与“刷新”共用)。
   * Detect the active tier, then load the list from it. Server tier answers →
   * PG mode; anything else (503 degraded, unconfigured, network error) → the
   * browser-local tier, with the honest reason recorded for the banner.
   */
  const detectAndLoad = useCallback(
    async (p: number, kind: WorkspaceAssetKind | '', tag: string) => {
      const base = getConfiguredApiBase()
      setApiBase(base)
      setLocalStashCount(loadLocalAssets().length)
      if (!base) {
        setMode('local')
        setModeNote(
          zh
            ? '未配置后端地址 — 数据保存在浏览器本地(localStorage + IndexedDB)'
            : 'No backend configured — data stays in browser-local storage (localStorage + IndexedDB)',
        )
        loadLocalList(kind, tag)
        return
      }
      // 探测用 limit=1 的真实列表调用 — 不新增"探测专用"端点。
      // Probe with a real limit=1 list call — no probe-only endpoint invented.
      const probe = await listAssets(base, { limit: 1, offset: 0 })
      if (probe.ok) {
        setMode('server')
        setModeNote(
          zh
            ? `数据位置: PostgreSQL(自托管后端 ${base})`
            : `Data location: PostgreSQL (self-hosted backend ${base})`,
        )
        await loadServerList(base, p, kind, tag)
        return
      }
      setMode('local')
      const err = probe.error
      setModeNote(
        zh
          ? err.degraded
            ? `后端工作区持久化不可用(503 ${err.degradedReason}) — 降级为浏览器本地存储; ${err.message}`
            : `后端异常(HTTP ${err.status}) — 降级为浏览器本地存储; ${err.message}`
          : err.degraded
            ? `Backend workspace persistence unavailable (503 ${err.degradedReason}) — degraded to browser-local storage; ${err.message}`
            : `Backend error (HTTP ${err.status}) — degraded to browser-local storage; ${err.message}`,
      )
      loadLocalList(kind, tag)
    },
    [zh, loadLocalList, loadServerList],
  )

  useEffect(() => {
    // 挂载探测一次; 刷新走按钮 — 避免 lang 切换触发重复探测。
    // Probe once on mount; refresh is explicit — a lang toggle must not re-probe.
    void detectAndLoad(0, '', '')
    // detectAndLoad 依赖 zh — 语言切换不重新探测(空依赖数组为刻意选择)。
    // detectAndLoad depends on zh — a language switch must not re-probe.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 过滤条件变化 → 回第 0 页并按当前层重取。
  // Filter change → back to page 0 and reload from the ACTIVE tier.
  const applyFilters = useCallback(
    (kind: WorkspaceAssetKind | '', tag: string, p = 0) => {
      setKindFilter(kind)
      setTagQuery(tag)
      setPage(p)
      if (mode === 'server') void loadServerList(apiBase, p, kind, tag)
      else if (mode === 'local') loadLocalList(kind, tag)
    },
    [mode, apiBase, loadServerList, loadLocalList],
  )

  const gotoPage = useCallback(
    (p: number) => {
      const clamped = Math.min(Math.max(0, p), totalPages - 1)
      setPage(clamped)
      if (mode === 'server') void loadServerList(apiBase, clamped, kindFilter, tagQuery)
      else loadLocalList(kindFilter, tagQuery)
    },
    [mode, apiBase, kindFilter, tagQuery, totalPages, loadServerList, loadLocalList],
  )

  // 本地模式分页切片(服务端分页由 SQL 完成, 这里只切窗口)。
  // Local mode pages by slicing; the server pages in SQL.
  const visibleAssets = useMemo<AssetView[]>(() => {
    if (mode === 'server') return assets
    return assets.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)
  }, [mode, assets, page])

  const selected = useMemo(
    () => visibleAssets.find((a) => a.id === selectedId) ?? null,
    [visibleAssets, selectedId],
  )

  // 选中变化 → 预览加载(分析 JSON / 本地音频 URL)。
  // Selection changed → load preview (analysis JSON / local audio object URL).
  useEffect(() => {
    setAnalysisPreview(null)
    setAnalysisNote('')
    setLocalAudioUrl(null)
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current)
      audioUrlRef.current = null
    }
    if (!selected) return
    setEditTitle(selected.title)
    setEditTags(selected.tags.join(', '))
    const analysisId = typeof selected.meta['analysis_id'] === 'string' ? selected.meta['analysis_id'] : null
    if (analysisId && apiBase) {
      // 分析端点独立于工作区 PG 层 — 本地模式也可读回摘要(如实标注来源)。
      // The analysis endpoint is independent of the workspace PG tier — the
      // summary is readable in local mode too (source labeled honestly).
      let cancelled = false
      void (async () => {
        try {
          const res = await fetch(`${apiBase}/api/v1/analysis/${encodeURIComponent(analysisId)}`)
          if (cancelled) return
          if (!res.ok) {
            setAnalysisNote(zh ? `分析读回失败(HTTP ${res.status})` : `analysis read-back failed (HTTP ${res.status})`)
            return
          }
          setAnalysisPreview((await res.json()) as Analysis)
        } catch {
          if (!cancelled) setAnalysisNote(zh ? '分析读回失败(网络错误)' : 'analysis read-back failed (network error)')
        }
      })()
      return () => {
        cancelled = true
      }
    }
    if (mode === 'local' && selected.kind === 'recording') {
      void (async () => {
        const blob = await getLocalFile(selected.id)
        if (blob) {
          const url = URL.createObjectURL(blob)
          audioUrlRef.current = url
          setLocalAudioUrl(url)
        } else {
          setAnalysisNote(zh ? '本地音频文件缺失(IndexedDB 无记录)' : 'local audio missing (no IndexedDB record)')
        }
      })()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId])

  useEffect(() => {
    // 组件卸载时回收对象 URL / revoke the object URL on unmount.
    return () => {
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current)
    }
  }, [])

  // ---------------------------------------------------------------------------
  // 编辑(标题/标签) / edit title & tags — PATCH 或本地 upsert
  // ---------------------------------------------------------------------------
  async function saveEdit() {
    if (!selected) return
    const tags = normalizeTags(editTags)
    const title = editTitle.trim()
    if (!title) {
      setStatus({ tone: 'err', text: zh ? '标题不能为空' : 'Title must not be empty' })
      return
    }
    setSavingEdit(true)
    if (mode === 'server') {
      const res = await updateAsset(apiBase, selected.id, { title, tags })
      setSavingEdit(false)
      if (!res.ok) {
        setStatus({ tone: 'err', text: `${zh ? '更新失败' : 'Update failed'}: ${res.error.message}` })
        return
      }
      setStatus({ tone: 'ok', text: zh ? '已更新(PostgreSQL)' : 'Updated (PostgreSQL)' })
    } else {
      const all = loadLocalAssets()
      const target = all.find((a) => a.id === selected.id)
      if (!target) {
        setSavingEdit(false)
        setStatus({ tone: 'err', text: zh ? '本地记录不存在' : 'Local record not found' })
        return
      }
      const updated: LocalWorkspaceAsset = {
        ...target,
        title,
        tags,
        updated_at: new Date().toISOString(),
      }
      const ok = upsertLocalAsset(updated)
      setSavingEdit(false)
      if (!ok) {
        setStatus({ tone: 'err', text: zh ? 'localStorage 写入失败' : 'localStorage write failed' })
        return
      }
      loadLocalList(kindFilter, tagQuery)
      setStatus({ tone: 'ok', text: zh ? '已更新(浏览器本地)' : 'Updated (browser local)' })
    }
  }

  // ---------------------------------------------------------------------------
  // 删除(服务端软/硬删由引用保护裁定; 本地直接移除并清理音频) / delete
  // ---------------------------------------------------------------------------
  async function removeSelected() {
    if (!selected) return
    const ok = window.confirm(
      zh
        ? `确认删除「${selected.title}」? 服务端删除带引用保护(被引用时软删)。`
        : `Delete "${selected.title}"? Server deletion is reference-protected (soft-deletes when still referenced).`,
    )
    if (!ok) return
    if (mode === 'server') {
      const res = await deleteAsset(apiBase, selected.id)
      if (!res.ok) {
        setStatus({ tone: 'err', text: `${zh ? '删除失败' : 'Delete failed'}: ${res.error.message}` })
        return
      }
      setStatus({
        tone: 'ok',
        text:
          res.value.mode === 'soft'
            ? zh
              ? '已软删(仍被练习记录或其它资产引用, 可由自托管者恢复)'
              : 'Soft-deleted (still referenced by practice records or assets; recoverable by the self-hoster)'
            : zh
              ? '已硬删(无引用, 标签级联清除)'
              : 'Hard-deleted (unreferenced; tags cascaded away)',
      })
      setSelectedId(null)
      await loadServerList(apiBase, page, kindFilter, tagQuery)
    } else {
      deleteLocalAsset(selected.id)
      await deleteLocalFile(selected.id)
      setSelectedId(null)
      loadLocalList(kindFilter, tagQuery)
      setStatus({ tone: 'ok', text: zh ? '已从浏览器本地删除' : 'Deleted from browser-local storage' })
    }
  }

  // ---------------------------------------------------------------------------
  // 创建: 上传音频 → analyze → 存为 recording 资产 / create recording asset
  // ---------------------------------------------------------------------------
  async function createRecordingAsset() {
    if (!recFile) {
      setStatus({ tone: 'err', text: zh ? '请先选择音频文件' : 'Choose an audio file first' })
      return
    }
    setCreating('recording')
    setStatus({
      tone: 'info',
      text: zh
        ? apiBase
          ? '步骤 1/2: 上传音频到后端分析…'
          : '无后端 — 跳过分析, 直接保存到浏览器本地…'
        : apiBase
          ? 'Step 1/2: uploading audio for backend analysis…'
          : 'No backend — skipping analysis, saving to browser-local storage…',
    })
    // 分析与持久化解耦: 配置了后端就先试分析; 结果如实写入 meta。
    // Analysis and persistence are decoupled: try analysis when a backend is
    // configured; the outcome is recorded honestly in meta.
    let analyzed = false
    let analysisId: string | null = null
    let summary: Record<string, unknown> = {}
    let engine: string | null = null
    if (apiBase) {
      const accepted = await uploadAudioToBackend(
        { file: recFile, title: recTitle.trim() || recFile.name, targetNote: recNote.trim() || 'A4', recordingType: recType, a4Hz: 440 },
        apiBase,
      )
      if (accepted) {
        analyzed = true
        analysisId = accepted.analysis_id
        engine = accepted.analysis.engine
        summary = accepted.analysis.summary as unknown as Record<string, unknown>
        setStatus({
          tone: 'info',
          text: zh ? '步骤 2/2: 分析完成, 写入资产存储…' : 'Step 2/2: analysis done, persisting asset…',
        })
      }
    }
    const meta: Record<string, unknown> = {
      source: 'recording_upload',
      file_name: recFile.name,
      byte_size: recFile.size,
      target_note: recNote.trim() || 'A4',
      recording_type: recType,
      a4_hz: 440,
      analyzed,
      analysis_id: analysisId,
      engine,
      summary,
      // 诚实标注: file_ref 为空的原因 — /analysis 的服务端存储路径不外露。
      // Honest note why file_ref is null: /analysis storage paths are internal.
      file_ref_note: zh
        ? '音频原始文件由 /analysis 端点存于服务端内部目录, 不经本资产 file_ref 外露; 本地模式下音频存于浏览器 IndexedDB'
        : 'Raw audio is stored server-side by /analysis in an internal directory, not exposed via this asset file_ref; in local mode audio lives in browser IndexedDB',
    }

    if (mode === 'server') {
      if (!analyzed) {
        // 服务端模式存不下音频本体(工作区 API 无文件上传端点) — 不做"半条资产"。
        // Server mode cannot store the audio itself (no file-upload endpoint in
        // the workspace API) — never persist a hollow asset.
        setCreating('')
        setStatus({
          tone: 'err',
          text: zh
            ? '后端分析失败, 未保存(服务端模式无法寄存音频本体; 需先修好 /api/v1/analysis)'
            : 'Backend analysis failed; nothing saved (server mode cannot hold the raw audio; fix /api/v1/analysis first)',
        })
        return
      }
      const res = await createAsset(apiBase, {
        kind: 'recording',
        title: recTitle.trim() || recFile.name,
        tags: ['recording', recType],
        meta,
      })
      setCreating('')
      if (!res.ok) {
        setStatus({ tone: 'err', text: `${zh ? '保存失败' : 'Save failed'}: ${res.error.message}` })
        return
      }
      setStatus({ tone: 'ok', text: zh ? '已保存为 recording 资产(PostgreSQL)' : 'Saved as a recording asset (PostgreSQL)' })
      await loadServerList(apiBase, 0, kindFilter, tagQuery)
      setSelectedId(res.value.id)
    } else {
      const id = newLocalAssetId()
      const put = await putLocalFile(id, recFile)
      if (!put) {
        setCreating('')
        setStatus({
          tone: 'err',
          text: zh
            ? 'IndexedDB 写入失败, 未保存(音频无法落地; 不做只有元数据的录音记录)'
            : 'IndexedDB write failed; nothing saved (audio could not be stored; no meta-only recording record)',
        })
        return
      }
      const now = new Date().toISOString()
      const asset: LocalWorkspaceAsset = {
        id,
        owner: 'local',
        kind: 'recording',
        title: recTitle.trim() || recFile.name,
        meta,
        file_ref: null,
        deleted_at: null,
        created_at: now,
        updated_at: now,
        tags: ['recording', recType],
      }
      if (!upsertLocalAsset(asset)) {
        // 元数据写失败也要回滚音频, 避免孤儿 Blob。
        // Roll the audio back when the meta write fails — no orphan blobs.
        await deleteLocalFile(id)
        setCreating('')
        setStatus({ tone: 'err', text: zh ? 'localStorage 写入失败, 已回滚音频' : 'localStorage write failed; audio rolled back' })
        return
      }
      setCreating('')
      setStatus({
        tone: 'ok',
        text: analyzed
          ? zh
            ? '已保存到浏览器本地(分析摘要来自后端)'
            : 'Saved to browser-local storage (analysis summary from the backend)'
          : zh
            ? '已保存到浏览器本地(未分析: 分析端点不可用, meta.analyzed=false)'
            : 'Saved to browser-local storage (not analyzed: analysis endpoint unavailable, meta.analyzed=false)',
      })
      loadLocalList(kindFilter, tagQuery)
      setSelectedId(id)
    }
    setRecFile(null)
    setRecTitle('')
  }

  // ---------------------------------------------------------------------------
  // 创建: 粘贴 JSON → 存为 score 资产 / create score asset from pasted JSON
  // ---------------------------------------------------------------------------
  function createScoreAsset() {
    const text = scoreText.trim()
    if (!text) {
      setStatus({ tone: 'err', text: zh ? '请先粘贴乐谱 JSON' : 'Paste the score JSON first' })
      return
    }
    let doc: unknown
    try {
      doc = JSON.parse(text)
    } catch (e) {
      setStatus({ tone: 'err', text: `${zh ? 'JSON 解析失败' : 'JSON parse failed'}: ${(e as Error).message}` })
      return
    }
    const bytes = estimateJsonBytes(doc)
    if (bytes > SCORE_META_MAX_BYTES) {
      // 与服务端 _MAX_META_BYTES 同一上限 — 提前拒绝注定 400 的请求。
      // Same cap as the server's _MAX_META_BYTES — reject a doomed 400 early.
      setStatus({
        tone: 'err',
        text: zh
          ? `meta 超过 ${SCORE_META_MAX_BYTES} 字节上限(实际 ~${bytes}), 服务端会拒绝 400`
          : `meta exceeds the ${SCORE_META_MAX_BYTES}-byte cap (got ~${bytes}); the server would answer 400`,
      })
      return
    }
    const meta: Record<string, unknown> = {
      source: 'pasted_json',
      doc,
      doc_byte_size: bytes,
    }
    const tags = normalizeTags(scoreTags)
    const payload = {
      kind: 'score' as const,
      title: scoreTitle.trim() || (zh ? '未命名乐谱' : 'Untitled score'),
      meta,
      tags,
    }
    const issues = validateAssetPayload(payload)
    if (issues.length > 0) {
      setStatus({ tone: 'err', text: issues.map((i) => `${i.field}: ${i.message}`).join('; ') })
      return
    }
    setCreating('score')
    void (async () => {
      if (mode === 'server') {
        const res = await createAsset(apiBase, payload)
        setCreating('')
        if (!res.ok) {
          setStatus({ tone: 'err', text: `${zh ? '保存失败' : 'Save failed'}: ${res.error.message}` })
          return
        }
        setStatus({ tone: 'ok', text: zh ? '已保存为 score 资产(PostgreSQL)' : 'Saved as a score asset (PostgreSQL)' })
        await loadServerList(apiBase, 0, kindFilter, tagQuery)
        setSelectedId(res.value.id)
      } else {
        const id = newLocalAssetId()
        const now = new Date().toISOString()
        const asset: LocalWorkspaceAsset = {
          id,
          owner: 'local',
          kind: 'score',
          title: payload.title,
          meta,
          file_ref: null,
          deleted_at: null,
          created_at: now,
          updated_at: now,
          tags,
        }
        if (!upsertLocalAsset(asset)) {
          setCreating('')
          setStatus({ tone: 'err', text: zh ? 'localStorage 写入失败' : 'localStorage write failed' })
          return
        }
        setCreating('')
        setStatus({ tone: 'ok', text: zh ? '已保存到浏览器本地' : 'Saved to browser-local storage' })
        loadLocalList(kindFilter, tagQuery)
        setSelectedId(id)
      }
      setScoreText('')
      setScoreTitle('')
      setScoreTags('')
    })()
  }

  // ---------------------------------------------------------------------------
  // 导出 / export — 文件下载 + 元数据 JSON 导出
  // ---------------------------------------------------------------------------
  function triggerDownload(url: string, filename: string) {
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
  }

  function downloadSelected() {
    if (!selected) return
    if (selected.kind === 'score') {
      // 乐谱资产: doc 就是文件本体, 任何层都可客户端导出。
      // Score assets: the doc IS the artifact — exportable client-side in both tiers.
      const doc = selected.meta['doc']
      const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      triggerDownload(url, `${selected.title.replace(/[^\w.-]+/g, '_') || 'score'}.json`)
      URL.revokeObjectURL(url)
      setStatus({ tone: 'ok', text: zh ? '已导出乐谱 JSON' : 'Score JSON exported' })
      return
    }
    if (mode === 'server') {
      if (selected.file_ref) {
        // 受控文件服务: 403 越界 / 410 缺盘 / 409 无引用 由服务端裁定。
        // Controlled file service: 403/410/409 semantics enforced server-side.
        triggerDownload(assetFileUrl(apiBase, selected.id), selected.file_ref.split('/').pop() || 'asset')
        return
      }
      setStatus({
        tone: 'err',
        text: zh
          ? '该资产无 file_ref(经 /analysis 上传的录音路径为服务端内部信息), 下载不可用'
          : 'This asset has no file_ref (recordings uploaded via /analysis keep their server path internal); download unavailable',
      })
      return
    }
    if (selected.kind === 'recording' && localAudioUrl) {
      const name = typeof selected.meta['file_name'] === 'string' ? selected.meta['file_name'] : 'recording'
      triggerDownload(localAudioUrl, name)
      return
    }
    setStatus({ tone: 'err', text: zh ? '本地音频未加载, 下载不可用' : 'Local audio not loaded; download unavailable' })
  }

  function exportSelectedMeta() {
    if (!selected) return
    const blob = new Blob([JSON.stringify(selected, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    triggerDownload(url, `workspace-asset-${selected.id}.json`)
    URL.revokeObjectURL(url)
    setStatus({ tone: 'ok', text: zh ? '已导出资产元数据 JSON(含数据层来源)' : 'Asset metadata JSON exported (tier labeled inside)' })
  }

  // ---------------------------------------------------------------------------
  // 渲染 / render -------------------------------------------------------------
  // ---------------------------------------------------------------------------
  const kindBadge = (kind: WorkspaceAssetKind) => (
    <span className="inline-flex items-center rounded border border-white/20 bg-white/[0.04] px-2 py-0.5 text-[11px] text-silver-meta">
      {zh ? KIND_LABELS[kind].zh : KIND_LABELS[kind].en}
    </span>
  )

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-lg text-2xl text-on-surface sm:text-3xl">
            {zh ? '音乐工作区 (Music Workspace)' : 'Music Workspace'}
          </h1>
          <p className="mt-1 text-sm text-on-surface-variant">
            {zh
              ? '资产库闭环: 录音/乐谱资产保存 → 刷新重开 → 编辑 → 下载导出。双持久层如实标注: PostgreSQL(自托管)或浏览器本地(503 降级)。'
              : 'Asset library loop: save recordings/scores → reload → edit → download/export. Dual persistence tiers labeled honestly: PostgreSQL (self-hosted) or browser-local (503 degradation).'}
          </p>
        </div>
        <CapabilityTag status="backend_required" />
      </header>

      {/* 数据位置横幅 — 双层归属如实标注 / data-location banner — honest tier labeling */}
      <div className="vs-panel p-4" data-testid="mw-storage-mode">
        <div className="flex flex-wrap items-center gap-3">
          {mode === 'checking' && (
            <span className="text-sm text-silver-meta">{zh ? '正在检测存储层…' : 'Detecting storage tier…'}</span>
          )}
          {mode === 'server' && (
            <>
              <span className="inline-flex items-center gap-1 rounded border border-emerald-400/35 bg-emerald-400/10 px-2 py-0.5 text-xs font-medium text-emerald-300">
                <Icon name="database" className="text-[14px]" /> PostgreSQL
              </span>
              <span className="text-sm text-on-surface">{modeNote}</span>
            </>
          )}
          {mode === 'local' && (
            <>
              <span className="inline-flex items-center gap-1 rounded border border-amber-glow/45 bg-amber-glow/10 px-2 py-0.5 text-xs font-medium text-amber-glow">
                <Icon name="save" className="text-[14px]" /> {zh ? '浏览器本地' : 'Browser local'}
              </span>
              <span className="text-sm text-on-surface">{modeNote}</span>
            </>
          )}
          <button
            type="button"
            className="btn-secondary ml-auto"
            onClick={() => void detectAndLoad(page, kindFilter, tagQuery)}
            data-testid="mw-refresh"
          >
            <Icon name="refresh" className="text-[16px]" />
            {zh ? '刷新/重新检测' : 'Refresh / re-detect'}
          </button>
        </div>
        {/* 切层不丢数据: 服务层激活时如实报告本地遗留 / tier switch never drops data */}
        {mode === 'server' && localStashCount > 0 && (
          <p className="mt-2 text-xs text-silver-meta" data-testid="mw-local-stash">
            {zh
              ? `浏览器中仍有 ${localStashCount} 条本地降级期记录(未上传; 不会被合并进服务层)。`
              : `${localStashCount} local-tier record(s) remain in this browser (not uploaded; never merged into the server tier).`}
          </p>
        )}
        <p className="mt-2 text-xs text-silver-meta">
          {zh
            ? '预留接口: Ensemble/Performance 保存(assetPayloadFromEnsembleSession / assetPayloadFromPerformanceEntry)已定义, 数据流 v1 闭环于本页。'
            : 'Reserved interfaces: Ensemble/Performance saves (assetPayloadFromEnsembleSession / assetPayloadFromPerformanceEntry) are defined; their data flow closes inside this page for v1.'}
        </p>
      </div>

      {/* 列表控制条 / list controls */}
      <div className="vs-panel">
        <div className="vs-panel-head flex flex-wrap items-center gap-3 px-4 py-2">
          <span>{zh ? 'ASSET LIBRARY · 资产库' : 'ASSET LIBRARY'}</span>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <select
              className="studio-input w-auto"
              value={kindFilter}
              onChange={(e) => applyFilters(e.target.value as WorkspaceAssetKind | '', tagQuery)}
              data-testid="mw-filter-kind"
              aria-label={zh ? '按类别过滤' : 'Filter by kind'}
            >
              <option value="">{zh ? '全部类别' : 'All kinds'}</option>
              {WORKSPACE_ASSET_KINDS.map((k) => (
                <option key={k} value={k}>
                  {zh ? KIND_LABELS[k].zh : KIND_LABELS[k].en}
                </option>
              ))}
            </select>
            <input
              className="studio-input w-56"
              placeholder={
                mode === 'server'
                  ? zh
                    ? '标签搜索(服务端精确匹配, 回车生效)'
                    : 'Tag search (exact match on server; Enter applies)'
                  : zh
                    ? '标签搜索(本地包含匹配, 回车生效)'
                    : 'Tag search (local substring match; Enter applies)'
              }
              value={searchDraft}
              onChange={(e) => setSearchDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') applyFilters(kindFilter, searchDraft)
              }}
              data-testid="mw-search"
              aria-label={zh ? '按标签搜索' : 'Search by tag'}
            />
            <button
              type="button"
              className="btn-secondary px-2 py-1"
              onClick={() => applyFilters(kindFilter, searchDraft)}
              data-testid="mw-search-apply"
              aria-label={zh ? '应用标签搜索' : 'Apply tag search'}
            >
              <Icon name="search" className="text-[16px]" />
            </button>
            <span className="tabular-metrics text-xs text-silver-meta" data-testid="mw-page-info">
              {listLoading
                ? '…'
                : `${total === 0 ? 0 : page * PAGE_SIZE + 1}–${Math.min(total, (page + 1) * PAGE_SIZE)} / ${total}`}
            </span>
            <button
              type="button"
              className="btn-secondary px-2 py-1"
              onClick={() => gotoPage(page - 1)}
              disabled={page === 0 || listLoading}
              data-testid="mw-page-prev"
              aria-label={zh ? '上一页' : 'Previous page'}
            >
              <Icon name="chevron_left" className="text-[16px]" />
            </button>
            <button
              type="button"
              className="btn-secondary px-2 py-1"
              onClick={() => gotoPage(page + 1)}
              disabled={page >= totalPages - 1 || listLoading}
              data-testid="mw-page-next"
              aria-label={zh ? '下一页' : 'Next page'}
            >
              <Icon name="chevron_right" className="text-[16px]" />
            </button>
          </div>
        </div>
        <div className="px-4 py-3">
          {visibleAssets.length === 0 ? (
            <p className="text-sm text-silver-meta" data-testid="mw-empty">
              {listLoading
                ? zh
                  ? '加载中…'
                  : 'Loading…'
                : zh
                  ? '暂无资产 — 用下方表单创建第一条录音或乐谱资产。'
                  : 'No assets yet — create the first recording or score asset with the forms below.'}
            </p>
          ) : (
            <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" data-testid="mw-list">
              {visibleAssets.map((a) => (
                <li key={a.id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(a.id)}
                    className={`w-full rounded-lg border p-3 text-left transition-colors ${
                      selectedId === a.id
                        ? 'border-[var(--vs-teal)] bg-[var(--vs-surface-inset)]'
                        : 'border-[var(--vs-border)] hover:border-[var(--vs-border-strong)]'
                    }`}
                    data-testid="mw-card"
                  >
                    <div className="flex items-center gap-2">
                      {kindBadge(a.kind)}
                      <span className="tabular-metrics ml-auto text-[11px] text-silver-meta">
                        {fmtDateTime(a.created_at, lang)}
                      </span>
                    </div>
                    <p className="mt-1 truncate text-sm font-medium text-on-surface">{a.title}</p>
                    <div className="mt-2 flex flex-wrap gap-1">
                      {a.tags.length === 0 ? (
                        <span className="text-[11px] text-silver-meta">—</span>
                      ) : (
                        a.tags.map((t) => (
                          <span key={t} className="rounded bg-[var(--vs-surface-inset)] px-1.5 py-0.5 text-[11px] text-silver-meta">
                            #{t}
                          </span>
                        ))
                      )}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* 预览/编辑/下载/删除 / preview, edit, download, delete */}
      {selected && (
        <div className="vs-panel" data-testid="mw-preview">
          <div className="vs-panel-head flex items-center px-4 py-2">
            <span>{zh ? 'ASSET PREVIEW · 资产预览' : 'ASSET PREVIEW'}</span>
            <span className="tabular-metrics ml-auto text-[11px] text-silver-meta">{selected.id}</span>
          </div>
          <div className="space-y-4 px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              {kindBadge(selected.kind)}
              <span className="text-xs text-silver-meta">
                {zh ? '创建于' : 'Created'} {fmtDateTime(selected.created_at, lang)} · {zh ? '更新于' : 'Updated'}{' '}
                {fmtDateTime(selected.updated_at, lang)} · owner={selected.owner}
              </span>
            </div>

            {/* 录音预览: 服务端受控文件 或 本地 IndexedDB Blob / recording preview */}
            {selected.kind === 'recording' && (mode === 'server' ? !!selected.file_ref : !!localAudioUrl) && (
              <audio controls src={mode === 'server' ? assetFileUrl(apiBase, selected.id) : (localAudioUrl ?? undefined)} data-testid="mw-audio" />
            )}
            {selected.kind === 'recording' && mode === 'server' && !selected.file_ref && (
              <p className="text-xs text-amber-glow" data-testid="mw-no-file-ref">
                {zh
                  ? '该录音无 file_ref — 原始音频在 /analysis 的服务端内部存储中, 不经受控文件端点外露; 自托管者登记 file_ref 后可下载。'
                  : 'This recording has no file_ref — the raw audio sits in /analysis internal server storage, not served via the controlled file endpoint; downloadable once a self-hoster registers a file_ref.'}
              </p>
            )}

            {/* 分析摘要(来自独立 /analysis 端点, 来源如实) / analysis summary */}
            {analysisPreview && (
              <div className="vs-well p-3">
                <p className="vs-eyebrow">{zh ? 'ANALYSIS · 服务端分析摘要' : 'ANALYSIS · SERVER ANALYSIS SUMMARY'}</p>
                <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div>
                    <p className="text-[11px] text-silver-meta">{zh ? '均值音高' : 'mean F0'}</p>
                    <p className="tabular-metrics text-sm text-on-surface">
                      {analysisPreview.summary.mean_f0_hz != null ? `${analysisPreview.summary.mean_f0_hz.toFixed(1)} Hz` : '—'}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] text-silver-meta">{zh ? '均值音分误差' : 'mean cents error'}</p>
                    <p className="tabular-metrics text-sm text-on-surface">
                      {analysisPreview.summary.mean_cents_error != null ? `${analysisPreview.summary.mean_cents_error.toFixed(1)} ¢` : '—'}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] text-silver-meta">{zh ? '有声帧占比' : 'voiced ratio'}</p>
                    <p className="tabular-metrics text-sm text-on-surface">
                      {(analysisPreview.summary.voiced_ratio * 100).toFixed(1)}%
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] text-silver-meta">engine</p>
                    <p className="text-sm text-on-surface">{analysisPreview.engine}</p>
                  </div>
                </div>
              </div>
            )}
            {analysisNote && <p className="text-xs text-silver-meta">{analysisNote}</p>}

            {/* 乐谱预览: JSON 摘要 / score preview: JSON summary */}
            {selected.kind === 'score' && (() => {
              const docText = JSON.stringify(selected.meta['doc'] ?? {})
              const s = summarizeScoreDoc(docText)
              const raw = docText.length > 1600 ? `${docText.slice(0, 1600)}…` : docText
              return (
                <div className="vs-well p-3" data-testid="mw-score-summary">
                  <p className="vs-eyebrow">{zh ? 'SCORE · JSON 摘要' : 'SCORE · JSON SUMMARY'}</p>
                  <div className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-xs text-silver-meta">
                    <span className="tabular-metrics">{zh ? '体积' : 'size'} {s.byteSize} B</span>
                    {s.eventCount != null && <span className="tabular-metrics">events {s.eventCount}</span>}
                    {s.noteCount != null && <span className="tabular-metrics">notes {s.noteCount}</span>}
                    {s.measureCount != null && <span className="tabular-metrics">measures {s.measureCount}</span>}
                    {s.bpm != null && <span className="tabular-metrics">bpm {s.bpm}</span>}
                    {s.key != null && <span>key {s.key}</span>}
                    <span>keys: {s.topLevelKeys.join(', ') || '—'}</span>
                  </div>
                  <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-all text-[11px] text-silver-meta">
                    {raw}
                  </pre>
                </div>
              )
            })()}

            {/* 编辑: 标题 + 标签 / edit title + tags */}
            <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
              <label className="block text-xs text-silver-meta">
                {zh ? '标题' : 'Title'}
                <input
                  className="studio-input mt-1 w-full"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  data-testid="mw-edit-title"
                />
              </label>
              <label className="block text-xs text-silver-meta">
                {zh ? '标签(逗号分隔, 整体替换)' : 'Tags (comma-separated, replace-all)'}
                <input
                  className="studio-input mt-1 w-full"
                  value={editTags}
                  onChange={(e) => setEditTags(e.target.value)}
                  data-testid="mw-edit-tags"
                />
              </label>
              <button type="button" className="btn-secondary" onClick={() => void saveEdit()} disabled={savingEdit} data-testid="mw-edit-save">
                {savingEdit ? '…' : zh ? '保存修改' : 'Save changes'}
              </button>
            </div>

            {/* 下载/导出/删除 / download, export, delete */}
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className="btn-primary" onClick={downloadSelected} data-testid="mw-download">
                <Icon name="download" className="text-[16px]" />
                {selected.kind === 'score' ? (zh ? '导出乐谱 JSON' : 'Export score JSON') : zh ? '下载文件' : 'Download file'}
              </button>
              <button type="button" className="btn-secondary" onClick={exportSelectedMeta} data-testid="mw-export-meta">
                {zh ? '导出元数据 JSON' : 'Export metadata JSON'}
              </button>
              <button type="button" className="btn-secondary border-error/40 text-error hover:border-error" onClick={() => void removeSelected()} data-testid="mw-delete">
                <Icon name="delete" className="text-[16px]" />
                {zh ? '删除' : 'Delete'}
              </button>
              <span className="text-xs text-silver-meta">
                {zh
                  ? '服务端删除带引用保护: 被引用资产软删(410), 无引用资产硬删。'
                  : 'Server deletion is reference-protected: referenced assets soft-delete (410), unreferenced ones hard-delete.'}
              </span>
            </div>
          </div>
        </div>
      )}

      {/* 创建区 / create forms */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="vs-panel">
          <div className="vs-panel-head px-4 py-2">
            <span>{zh ? 'NEW RECORDING · 上传音频 → 分析 → 存为资产' : 'NEW RECORDING · upload → analyze → save'}</span>
          </div>
          <div className="space-y-3 px-4 py-3">
            <label className="block text-xs text-silver-meta">
              {zh ? '音频文件' : 'Audio file'}
              <input
                type="file"
                accept="audio/*"
                className="studio-input mt-1 w-full file:mr-3 file:rounded file:border-0 file:bg-[var(--vs-surface-inset)] file:px-2 file:py-1 file:text-silver-meta"
                onChange={(e) => setRecFile(e.target.files?.[0] ?? null)}
                data-testid="mw-upload-input"
              />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-xs text-silver-meta">
                {zh ? '标题(默认文件名)' : 'Title (defaults to filename)'}
                <input className="studio-input mt-1 w-full" value={recTitle} onChange={(e) => setRecTitle(e.target.value)} data-testid="mw-rec-title" />
              </label>
              <label className="block text-xs text-silver-meta">
                {zh ? '目标音(如 A4)' : 'Target note (e.g. A4)'}
                <input className="studio-input mt-1 w-full" value={recNote} onChange={(e) => setRecNote(e.target.value)} />
              </label>
              <label className="block text-xs text-silver-meta">
                {zh ? '录音类型' : 'Recording type'}
                <select className="studio-input mt-1 w-full" value={recType} onChange={(e) => setRecType(e.target.value as RecordingType)}>
                  {RECORDING_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex items-end">
                <button type="button" className="btn-primary w-full" onClick={() => void createRecordingAsset()} disabled={creating !== ''} data-testid="mw-create-recording">
                  {creating === 'recording' ? '…' : zh ? '分析并保存' : 'Analyze & save'}
                </button>
              </div>
            </div>
            <p className="text-xs text-silver-meta">
              {zh
                ? '双模式如实区分: 有后端先 /api/v1/analysis(摘要入 meta); 本地模式音频存 IndexedDB, 分析不可用则 meta.analyzed=false。'
                : 'Dual modes labeled honestly: with a backend, /api/v1/analysis runs first (summary into meta); in local mode audio goes to IndexedDB and meta.analyzed=false when analysis is unavailable.'}
            </p>
          </div>
        </div>

        <div className="vs-panel">
          <div className="vs-panel-head px-4 py-2">
            <span>{zh ? 'NEW SCORE · 粘贴 JSON → 存为资产' : 'NEW SCORE · paste JSON → save'}</span>
          </div>
          <div className="space-y-3 px-4 py-3">
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-xs text-silver-meta">
                {zh ? '标题' : 'Title'}
                <input className="studio-input mt-1 w-full" value={scoreTitle} onChange={(e) => setScoreTitle(e.target.value)} data-testid="mw-score-title" />
              </label>
              <label className="block text-xs text-silver-meta">
                {zh ? '标签(逗号分隔)' : 'Tags (comma-separated)'}
                <input className="studio-input mt-1 w-full" value={scoreTags} onChange={(e) => setScoreTags(e.target.value)} data-testid="mw-score-tags" />
              </label>
            </div>
            <label className="block text-xs text-silver-meta">
              {zh ? `乐谱 JSON(≤ ${SCORE_META_MAX_BYTES / 1024} KB, 与服务端 meta 上限一致)` : `Score JSON (≤ ${SCORE_META_MAX_BYTES / 1024} KB, same cap as the server meta limit)`}
              <textarea
                className="studio-input mt-1 h-32 w-full font-mono text-xs"
                placeholder='{"events": [...], "bpm": 96, ...}'
                value={scoreText}
                onChange={(e) => setScoreText(e.target.value)}
                data-testid="mw-score-json"
              />
            </label>
            <button type="button" className="btn-primary w-full" onClick={createScoreAsset} disabled={creating !== ''} data-testid="mw-create-score">
              {creating === 'score' ? '…' : zh ? '保存为 score 资产' : 'Save as score asset'}
            </button>
          </div>
        </div>
      </div>

      {/* 操作结果条 / operation status */}
      {status && (
        <div className="vs-panel px-4 py-2" data-testid="mw-create-status">
          <p className={`text-sm ${statusClass(status.tone)}`}>
            <Icon
              name={status.tone === 'ok' ? 'check_circle' : status.tone === 'err' ? 'error' : 'info'}
              className="mr-1 inline align-[-2px] text-[16px]"
            />
            {status.text}
          </p>
        </div>
      )}
    </div>
  )
}
