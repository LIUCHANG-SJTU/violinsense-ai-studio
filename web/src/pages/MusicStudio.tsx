/**
 * MusicStudio page (V1.0 Workflow K — AI Music Studio, ACE-Step GPU pipeline).
 * Scope: NEW file only. App.tsx routing is mounted by the main agent; this
 * module does NOT touch App.tsx / main.py / regression scripts.
 *
 * EN: Honest frontend for self-hosted ACE-Step 1.5 music generation:
 *   - form (prompt/lyrics/style/bpm/duration/with_vocals) submits
 *     POST /api/v1/musicgen/generate (contract mirrored from the backend
 *     MusicGenerationRequest model — no extra fields invented here);
 *   - job status polling reuses the EXISTING jobs API (GET /api/v1/jobs/{id},
 *     POST /api/v1/jobs/{id}/cancel); audio_url is fetched from
 *     GET /api/v1/musicgen/jobs/{id} only after status=succeeded;
 *   - capability banner renders the backend's honest three-state probe
 *     (available / pending / unavailable) — the GPU job on the SJTU cluster may
 *     still be PENDING, so jobs queue or honest-fail ("ACE-Step GPU 未就绪");
 *   - waveform area is an explicit PLACEHOLDER until a real audio_url exists
 *     (playback only then, via <audio>); no procedural WAV is ever passed off
 *     as ACE-Step output (repo rule: no fabricated GPU output);
 *   - submission history persists to localStorage (last 20) and can be
 *     reconciled with the server job list (GET /api/v1/jobs filtered to
 *     job_type === 'musicgen' client-side).
 *
 * ZH: 面向自托管 ACE-Step 1.5 生成的诚实前端(V1.0 工作流 K)。范围: 仅新增
 *     本文件, App.tsx 路由由主代理统一挂载; 不修改 App.tsx/main.py/回归脚本。
 *   - 表单(prompt/歌词/风格/速度/时长/人声)提交 POST /api/v1/musicgen/generate
 *     (契约与后端 MusicGenerationRequest 镜像, 不杜撰字段);
 *   - 任务状态轮询沿用现有 jobs API(GET /api/v1/jobs/{id}、取消 POST
 *     /api/v1/jobs/{id}/cancel); audio_url 仅在 succeeded 后经
 *     GET /api/v1/musicgen/jobs/{id} 获取;
 *   - 能力横幅如实渲染后端三态探测(available/pending/unavailable) — SJTU
 *     GPU 作业可能仍在 PENDING, 任务会诚实排队或被 Worker 标记失败
 *     ("ACE-Step GPU 未就绪");
 *   - 波形区在真实 audio_url 出现前只是明确标注的"占位", 可播放仅限真实音频
 *     (<audio>); 绝不用程序合成 WAV 冒充 ACE-Step 输出(仓库规则: 禁伪造);
 *   - 提交历史存 localStorage(最近 20 条), 可与服务端任务列表对账
 *     (GET /api/v1/jobs 前端过滤 job_type === 'musicgen')。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../components/Icon'
import { CommandPalette, type CommandItem } from '../components/shell/CommandPalette'
import { getConfiguredApiBase } from '../data/api'
import { useI18n } from '../i18n'

const HISTORY_KEY = 'violinsense_music_studio_v1'
const HISTORY_LIMIT = 20
const POLL_INTERVAL_MS = 3000

type CapabilityState = 'available' | 'pending' | 'unavailable'

/** GET /api/v1/musicgen/capability 响应(镜像 backend AceCapability.to_dict)。 */
interface CapabilityInfo {
  capability: CapabilityState
  configured: boolean
  weights_present: boolean
  checkpoint_files: number
  gpu_ready: boolean
  interpreter_ready: boolean
  detail: string
  missing: string[]
  checked_at: string
}

/** POST /api/v1/musicgen/generate 响应(MusicGenerationAccepted 镜像)。 */
interface GenerateAccepted {
  job_id: string
  status: string
  audio_url: string | null
  error: string | null
  honest_notice: string
  capability: string
}

/** 现有 jobs API 公开视图(GET /api/v1/jobs* 返回的 job 对象)。 */
interface ExistingJobView {
  id: string
  job_type: string
  status: string
  error_message: string | null
  created_at: string
  updated_at: string
}

/** musicgen 专属公开视图(GET /api/v1/musicgen/jobs/{id})。 */
interface MusicgenJobView extends ExistingJobView {
  result: {
    engine: string | null
    model: string | null
    duration_sec: number | null
    sample_rate: number | null
    sha256_audio: string | null
    has_audio: boolean
    audio_url: string | null
  }
}

/** 本页跟踪的任务(服务端状态 + 本地提示文案)。 */
interface TrackedJob {
  id: string
  prompt: string
  status: string
  error_message: string | null
  created_at: string
  audio_url: string | null
}

/** localStorage 提交历史条目(只存用户真实提交, 不造假记录)。 */
interface HistoryEntry {
  job_id: string
  prompt: string
  style: string
  bpm: number
  duration_sec: number
  with_vocals: boolean
  submitted_at: string
}

function loadHistory(): HistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(HISTORY_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as HistoryEntry[]
    if (!Array.isArray(parsed)) return []
    return parsed.slice(0, HISTORY_LIMIT)
  } catch {
    // localStorage 不可用(隐私模式/损坏 JSON) — 从空开始, 不伪造历史。
    // localStorage unavailable (private mode / corrupt JSON) — start empty.
    return []
  }
}

function persistHistory(entries: HistoryEntry[]): void {
  try {
    window.localStorage.setItem(
      HISTORY_KEY,
      JSON.stringify(entries.slice(0, HISTORY_LIMIT)),
    )
  } catch {
    // 写入失败不致命; 本次会话的提交仍在任务列表展示。
    // Write failure is non-fatal; this session's submissions still render.
  }
}

/** POST /generate; 失败返回 null(由调用方展示诚实错误, 不伪造任务)。 */
async function submitMusicgen(
  apiBase: string,
  body: Record<string, unknown>,
): Promise<GenerateAccepted | null> {
  try {
    const res = await fetch(`${apiBase}/api/v1/musicgen/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    if (!res.ok) return null
    return (await res.json()) as GenerateAccepted
  } catch {
    return null
  }
}

/** 现有 jobs API: 单任务状态(沿用, 不另起生命周期)。 */
async function fetchExistingJob(
  apiBase: string,
  jobId: string,
): Promise<ExistingJobView | null> {
  try {
    const res = await fetch(`${apiBase}/api/v1/jobs/${jobId}`)
    if (!res.ok) return null
    const body = (await res.json()) as { job?: ExistingJobView }
    return body.job ?? null
  } catch {
    return null
  }
}

/** musicgen 专属视图: succeeded 后取 audio_url。 */
async function fetchMusicgenJob(
  apiBase: string,
  jobId: string,
): Promise<MusicgenJobView | null> {
  try {
    const res = await fetch(`${apiBase}/api/v1/musicgen/jobs/${jobId}`)
    if (!res.ok) return null
    return (await res.json()) as MusicgenJobView
  } catch {
    return null
  }
}

/** 能力探测(三态)。 */
async function fetchCapability(
  apiBase: string,
): Promise<CapabilityInfo | null> {
  try {
    const res = await fetch(`${apiBase}/api/v1/musicgen/capability`)
    if (!res.ok) return null
    return (await res.json()) as CapabilityInfo
  } catch {
    return null
  }
}

/** 服务端任务列表(前端过滤 musicgen) — 历史对账用。 */
async function fetchRecentMusicgenJobs(
  apiBase: string,
): Promise<ExistingJobView[]> {
  try {
    const res = await fetch(`${apiBase}/api/v1/jobs?limit=50`)
    if (!res.ok) return []
    const body = (await res.json()) as { jobs?: ExistingJobView[] }
    return (body.jobs ?? []).filter((j) => j.job_type === 'musicgen')
  } catch {
    return []
  }
}

function isPendingStatus(status: string): boolean {
  return status === 'queued' || status === 'running'
}

// 状态徽章全部走 --vs-* token(DESIGN.md §2.5: 状态色只出现在 ≤14pt 点与徽章上)。
// Status chips use --vs-* tokens only (semantic color lives on small badges).
const STATUS_STYLES: Record<string, string> = {
  queued: 'bg-graphite-elevated text-silver-meta',
  running: 'bg-champagne/15 text-champagne-strong',
  succeeded: 'bg-primary-container/15 text-primary',
  failed: 'bg-error/10 text-error',
  cancelled: 'bg-graphite-elevated text-silver-meta',
  dead_letter: 'bg-error/10 text-error',
}

export function MusicStudio() {
  const { lang } = useI18n()
  const apiBase = getConfiguredApiBase()

  // ---- 表单状态(镜像后端契约; bpm/时长用字符串输入, 提交时解析钳制) ----
  const [prompt, setPrompt] = useState('')
  const [lyrics, setLyrics] = useState('')
  const [style, setStyle] = useState('')
  const [bpmDraft, setBpmDraft] = useState('92')
  const [durationDraft, setDurationDraft] = useState('30')
  const [withVocals, setWithVocals] = useState(false)

  const [capabilityInfo, setCapabilityInfo] = useState<CapabilityInfo | null>(null)
  const [probing, setProbing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState('')
  const [lastNotice, setLastNotice] = useState('')

  const [jobs, setJobs] = useState<TrackedJob[]>([])
  const [history, setHistory] = useState<HistoryEntry[]>(() => loadHistory())

  const jobsRef = useRef<TrackedJob[]>([])
  useEffect(() => {
    jobsRef.current = jobs
  }, [jobs])

  const parsedBpm = useMemo(() => {
    const n = Number(bpmDraft)
    return Number.isFinite(n) ? Math.max(40, Math.min(220, Math.round(n))) : null
  }, [bpmDraft])

  const parsedDuration = useMemo(() => {
    const n = Number(durationDraft)
    return Number.isFinite(n) ? Math.max(5, Math.min(240, Math.round(n))) : null
  }, [durationDraft])

  const promptReady = prompt.trim().length >= 2
  const canSubmit = !!apiBase && !submitting && promptReady

  // ---- 能力探测: 挂载 + 手动刷新(三态如实, 不在前端猜测 GPU 状态) ----
  const refreshCapability = useCallback(async () => {
    const base = getConfiguredApiBase()
    if (!base) {
      setCapabilityInfo(null)
      return
    }
    setProbing(true)
    const info = await fetchCapability(base)
    setCapabilityInfo(info)
    setProbing(false)
  }, [])

  useEffect(() => {
    void refreshCapability()
  }, [refreshCapability, apiBase])

  // ---- 服务端任务对账(GET /api/v1/jobs 过滤 musicgen) ----
  const refreshJobsFromApi = useCallback(async () => {
    const base = getConfiguredApiBase()
    if (!base) return
    const serverJobs = await fetchRecentMusicgenJobs(base)
    setJobs((prev) => {
      const byId = new Map(prev.map((j) => [j.id, j]))
      for (const sj of serverJobs) {
        const known = byId.get(sj.id)
        byId.set(sj.id, {
          id: sj.id,
          prompt: known?.prompt ?? '',
          status: sj.status,
          error_message: sj.error_message,
          created_at: sj.created_at,
          audio_url: known?.audio_url ?? null,
        })
      }
      return [...byId.values()].sort((a, b) =>
        a.created_at < b.created_at ? 1 : -1,
      )
    })
  }, [])

  useEffect(() => {
    void refreshJobsFromApi()
  }, [refreshJobsFromApi, apiBase])

  // ---- 状态轮询: 仅轮询 active 任务, 沿用现有 jobs API ----
  const pollActiveJobs = useCallback(async () => {
    const base = getConfiguredApiBase()
    if (!base) return
    const active = jobsRef.current.filter((j) => isPendingStatus(j.status))
    if (!active.length) return
    const results = await Promise.all(
      active.map(async (j) => {
        const view = await fetchExistingJob(base, j.id)
        if (!view) return null
        let audioUrl: string | null = j.audio_url
        if (view.status === 'succeeded') {
          // succeeded 后才取 audio_url — 真实产物落盘之前绝不给播放地址
          const mg = await fetchMusicgenJob(base, j.id)
          audioUrl = mg?.result.audio_url ?? null
        }
        return {
          id: j.id,
          status: view.status,
          error_message: view.error_message,
          audio_url: audioUrl,
        }
      }),
    )
    setJobs((prev) =>
      prev.map((j) => {
        const u = results.find((r) => r !== null && r.id === j.id)
        return u
          ? { ...j, status: u.status, error_message: u.error_message, audio_url: u.audio_url }
          : j
      }),
    )
  }, [])

  const activeCount = jobs.filter((j) => isPendingStatus(j.status)).length

  useEffect(() => {
    if (!apiBase || activeCount === 0) return
    const timer = window.setInterval(() => {
      void pollActiveJobs()
    }, POLL_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [apiBase, activeCount, pollActiveJobs])

  // ---- 提交(真实后端调用; 失败显式报错, 不伪造任务) ----
  const handleSubmit = useCallback(async () => {
    const base = getConfiguredApiBase()
    setFormError('')
    if (!base) {
      setFormError(
        lang === 'zh'
          ? '未连接自托管后端 — 请先在「模型中心」配置后端地址。'
          : 'No self-hosted backend connected — configure your backend URL in Model Hub first.',
      )
      return
    }
    if (!promptReady || parsedBpm === null || parsedDuration === null) {
      setFormError(
        lang === 'zh' ? '表单未填写完整或数值越界。' : 'Form incomplete or out of range.',
      )
      return
    }
    setSubmitting(true)
    const accepted = await submitMusicgen(base, {
      prompt: prompt.trim(),
      lyrics: lyrics.trim(),
      style: style.trim(),
      bpm: parsedBpm,
      duration_sec: parsedDuration,
      with_vocals: withVocals,
    })
    setSubmitting(false)
    if (!accepted) {
      setFormError(
        lang === 'zh'
          ? '提交失败(后端不可达或请求被拒绝) — 未创建任何任务。'
          : 'Submit failed (backend unreachable or request rejected) — no job was created.',
      )
      return
    }
    setLastNotice(accepted.honest_notice)
    const entry: HistoryEntry = {
      job_id: accepted.job_id,
      prompt: prompt.trim(),
      style: style.trim(),
      bpm: parsedBpm,
      duration_sec: parsedDuration,
      with_vocals: withVocals,
      submitted_at: new Date().toISOString(),
    }
    const nextHistory = [entry, ...history].slice(0, HISTORY_LIMIT)
    setHistory(nextHistory)
    persistHistory(nextHistory)
    setJobs((prev) => [
      {
        id: accepted.job_id,
        prompt: prompt.trim(),
        status: accepted.status,
        error_message: null,
        created_at: entry.submitted_at,
        audio_url: null,
      },
      ...prev,
    ])
  }, [history, lang, lyrics, parsedBpm, parsedDuration, prompt, promptReady, style, withVocals])

  // ---- 取消(沿用现有 jobs API cancel 端点) ----
  const handleCancel = useCallback(
    async (jobId: string) => {
      const base = getConfiguredApiBase()
      if (!base) return
      try {
        await fetch(`${base}/api/v1/jobs/${jobId}/cancel`, { method: 'POST' })
      } catch {
        // 取消失败不静默 — 由下一次轮询展示真实状态。
        // Cancel failure is surfaced by the next poll showing the real state.
      }
      const view = await fetchExistingJob(base, jobId)
      if (!view) return
      setJobs((prev) =>
        prev.map((j) =>
          j.id === jobId
            ? { ...j, status: view.status, error_message: view.error_message }
            : j,
        ),
      )
    },
    [],
  )

  const handleClearHistory = useCallback(() => {
    setHistory([])
    persistHistory([])
  }, [])

  // ---- 横幅: 能力三态如实呈现(GPU pending 显式横幅); 色彩走 token, 灰=未知/青=就绪/金=pending/红=未配置 ----
  const banner = useMemo(() => {
    if (!apiBase) {
      return {
        testid: 'ms-banner-local',
        cls: 'border-outline-variant/60 bg-graphite-elevated text-on-surface-variant',
        dot: 'vs-status-dot',
        icon: 'info',
        title: lang === 'zh' ? '浏览器本地模式' : 'Browser Local Mode',
        body:
          lang === 'zh'
            ? '音乐生成需要自托管 FastAPI + ACE-Step GPU Worker。请先在「模型中心」配置后端地址; 本页不会用程序合成 WAV 冒充生成结果。'
            : 'Music generation requires your self-hosted FastAPI + ACE-Step GPU worker. Configure the backend URL in Model Hub first. This page never passes procedural WAV off as generated output.',
      }
    }
    if (!capabilityInfo) {
      return {
        testid: 'ms-banner-unknown',
        cls: 'border-outline-variant/60 bg-graphite-elevated text-on-surface-variant',
        dot: 'vs-status-dot',
        icon: 'help',
        title: lang === 'zh' ? '后端能力未知' : 'Backend capability unknown',
        body:
          lang === 'zh'
            ? '尚未取得 /musicgen/capability 探测结果(后端不可达或未部署 musicgen 路由)。'
            : 'No /musicgen/capability probe result yet (backend unreachable or router not deployed).',
      }
    }
    if (capabilityInfo.capability === 'available') {
      return {
        testid: 'ms-banner-available',
        cls: 'border-primary/40 bg-primary/10 text-primary',
        dot: 'vs-status-dot',
        icon: 'check_circle',
        title: lang === 'zh' ? 'ACE-Step GPU 就绪' : 'ACE-Step GPU ready',
        body: capabilityInfo.detail,
      }
    }
    if (capabilityInfo.capability === 'pending') {
      return {
        testid: 'ms-banner-pending',
        cls: 'border-champagne/45 bg-champagne/10 text-champagne-strong',
        dot: 'vs-status-dot-champagne',
        icon: 'hourglass_top',
        title:
          lang === 'zh'
            ? 'ACE-Step GPU 未就绪(pending)'
            : 'ACE-Step GPU not ready (pending)',
        body:
          lang === 'zh'
            ? `${capabilityInfo.detail} 缺少: ${capabilityInfo.missing.join(', ') || 'n/a'}。现在提交的任务会诚实排队, GPU Worker 就绪前会被如实标记失败("ACE-Step GPU 未就绪") — 本页绝不伪造音频。`
            : `${capabilityInfo.detail} Missing: ${capabilityInfo.missing.join(', ') || 'n/a'}. Jobs submitted now queue honestly and are honestly failed ("ACE-Step GPU not ready") until the GPU worker is up — no fabricated audio on this page.`,
      }
    }
    return {
      testid: 'ms-banner-unavailable',
      cls: 'border-error/40 bg-error/10 text-error',
      dot: 'vs-status-dot-danger',
      icon: 'warning',
      title:
        lang === 'zh'
          ? 'ACE-Step 未配置(unavailable)'
          : 'ACE-Step not configured (unavailable)',
      body:
        lang === 'zh'
          ? `${capabilityInfo.detail} 配置 VIOLINSENSE_ACE_STEP_PATH(权重目录)并在 GPU 主机启动 musicgen_worker 后才会真正生成。`
          : `${capabilityInfo.detail} Set VIOLINSENSE_ACE_STEP_PATH (weights dir) and run musicgen_worker on a GPU host to enable real generation.`,
    }
  }, [apiBase, capabilityInfo, lang])

  const statusLabel = useCallback(
    (status: string) => {
      const zh: Record<string, string> = {
        queued: '排队中',
        running: '生成中',
        succeeded: '已完成',
        failed: '已失败',
        cancelled: '已取消',
        dead_letter: '死信',
      }
      const en: Record<string, string> = {
        queued: 'Queued',
        running: 'Generating',
        succeeded: 'Succeeded',
        failed: 'Failed',
        cancelled: 'Cancelled',
        dead_letter: 'Dead letter',
      }
      return (lang === 'zh' ? zh[status] : en[status]) ?? status
    },
    [lang],
  )

  // ---- Ctrl+K 命令面板: 本页真实动作 ----
  const commands: CommandItem[] = [
    { id: 'refresh-capability', label: lang === 'zh' ? '重新探测 GPU 能力' : 'Re-probe GPU capability', run: () => void refreshCapability() },
    { id: 'reconcile-jobs', label: lang === 'zh' ? '从服务端对账任务列表' : 'Reconcile jobs from API', run: () => void refreshJobsFromApi() },
    { id: 'focus-prompt', label: lang === 'zh' ? '聚焦提示词输入' : 'Focus prompt field', run: () => document.getElementById('ms-prompt-field')?.focus() },
    {
      id: 'clear-history',
      label: lang === 'zh' ? '清空本地提交历史' : 'Clear local submission history',
      run: handleClearHistory,
    },
  ]

  return (
    <div className="space-y-4" data-testid="ms-page">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="vs-eyebrow mb-1 block">
            {lang === 'zh' ? '工作站 · WORKSTATION' : 'WORKSTATION'}
          </span>
          <h1 className="text-[17px] font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? 'AI 音乐工作室' : 'AI Music Studio'}
          </h1>
          <p className="mt-1 text-xs text-on-surface-variant">
            {lang === 'zh'
              ? '提示词 → 自托管 ACE-Step 1.5 GPU 队列; 全程诚实状态, 绝不伪造生成音频'
              : 'Prompt → self-hosted ACE-Step 1.5 GPU queue; honest states throughout, never fabricated audio'}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refreshCapability()}
          disabled={probing}
          data-testid="ms-refresh-capability"
          className="btn-secondary text-xs"
        >
          <Icon name="refresh" className="text-[16px]" />
          <span>{probing ? (lang === 'zh' ? '探测中…' : 'Probing…') : lang === 'zh' ? '重新探测 GPU 能力' : 'Re-probe capability'}</span>
        </button>
      </header>

      {/* GPU pending / unavailable 显式横幅 — 状态点语法 + token 色 */}
      <section
        data-testid={banner.testid}
        className={`rounded-xl border p-4 text-xs ${banner.cls}`}
      >
        <div className="flex items-center gap-2 font-semibold">
          <span className={`vs-status-dot ${banner.dot}`} />
          <Icon name={banner.icon} className="text-[16px]" />
          <span>{banner.title}</span>
        </div>
        <p className="mt-1.5 leading-relaxed opacity-90">{banner.body}</p>
        {capabilityInfo && (
          <p className="tabular-metrics mt-1.5 text-[11px] opacity-70">
            probe@{capabilityInfo.checked_at} · weights={String(capabilityInfo.weights_present)} ·
            cuda={String(capabilityInfo.gpu_ready)} · interpreter={String(capabilityInfo.interpreter_ready)}
          </p>
        )}
      </section>

      {/* 生成表单 */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? '生成请求' : 'Generation request'}</span>
          <span className="tabular-metrics text-[10px] text-silver-meta">POST /api/v1/musicgen/generate</span>
        </div>
        <div className="space-y-3 p-4">
          <div>
            <label className="text-xs text-silver-meta" htmlFor="ms-prompt-field">
              {lang === 'zh' ? '提示词 Prompt(必填, 2–2000 字符)' : 'Prompt (required, 2–2000 chars)'}
            </label>
            <textarea
              id="ms-prompt-field"
              data-testid="ms-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              maxLength={2000}
              rows={3}
              placeholder={
                lang === 'zh'
                  ? '例如: 温暖的弦乐四重奏, 电影感, 中速'
                  : 'e.g. warm string quartet, cinematic, mid-tempo'
              }
              className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div>
              <label className="text-xs text-silver-meta" htmlFor="ms-style-field">
                {lang === 'zh' ? '风格 Style(可选)' : 'Style (optional)'}
              </label>
              <input
                id="ms-style-field"
                data-testid="ms-style"
                value={style}
                onChange={(e) => setStyle(e.target.value)}
                maxLength={120}
                placeholder="Chamber Classical / Lo-Fi Study"
                className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="text-xs text-silver-meta" htmlFor="ms-bpm-field">
                {lang === 'zh' ? '速度 BPM(40–220)' : 'BPM (40–220)'}
              </label>
              <input
                id="ms-bpm-field"
                data-testid="ms-bpm"
                type="number"
                min={40}
                max={220}
                value={bpmDraft}
                onChange={(e) => setBpmDraft(e.target.value)}
                className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
          </div>
          <div>
            <label className="text-xs text-silver-meta" htmlFor="ms-lyrics-field">
              {lang === 'zh' ? '歌词 Lyrics(可选, with_vocals 时使用)' : 'Lyrics (optional, used with vocals)'}
            </label>
            <textarea
              id="ms-lyrics-field"
              data-testid="ms-lyrics"
              value={lyrics}
              onChange={(e) => setLyrics(e.target.value)}
              maxLength={4000}
              rows={2}
              className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>
          <div className="flex flex-wrap items-end gap-4">
            <div>
              <label className="text-xs text-silver-meta" htmlFor="ms-duration-field">
                {lang === 'zh' ? '时长(秒, 5–240)' : 'Duration (sec, 5–240)'}
              </label>
              <input
                id="ms-duration-field"
                data-testid="ms-duration"
                type="number"
                min={5}
                max={240}
                value={durationDraft}
                onChange={(e) => setDurationDraft(e.target.value)}
                className="studio-input mt-1 w-32 rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <label className="flex items-center gap-2 pb-2 text-xs text-on-surface-variant">
              <input
                data-testid="ms-with-vocals"
                type="checkbox"
                checked={withVocals}
                onChange={(e) => setWithVocals(e.target.checked)}
              />
              <span>{lang === 'zh' ? '包含人声 (with_vocals)' : 'With vocals'}</span>
            </label>
            <button
              type="button"
              onClick={() => void handleSubmit()}
              disabled={!canSubmit}
              data-testid="ms-submit"
              className="btn-primary ml-auto text-xs"
            >
              <Icon name="graphic_eq" className="text-[16px]" />
              <span>
                {submitting
                  ? lang === 'zh'
                    ? '提交中…'
                    : 'Submitting…'
                  : lang === 'zh'
                    ? '提交到 ACE-Step GPU 队列'
                    : 'Submit to ACE-Step GPU queue'}
              </span>
            </button>
          </div>
          {(parsedBpm === null || parsedDuration === null) && (
            <p className="text-[11px] text-secondary" data-testid="ms-range-hint">
              {lang === 'zh'
                ? 'BPM 需在 40–220, 时长需在 5–240 秒。'
                : 'BPM must be 40–220 and duration 5–240 seconds.'}
            </p>
          )}
          {formError && (
            <p className="text-[11px] text-error" data-testid="ms-form-error">
              {formError}
            </p>
          )}
          {lastNotice && (
            <p className="studio-inset rounded-lg p-2.5 text-[11px] text-silver-meta" data-testid="ms-last-notice">
              {lastNotice}
            </p>
          )}
        </div>
      </section>

      {/* 任务列表 + 波形占位/真实音频 */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? '生成任务' : 'Generation jobs'}
            {activeCount > 0 && (
              <span className="ml-2 text-[11px] normal-case tracking-normal text-silver-meta">
                {lang === 'zh'
                  ? `轮询中(${activeCount} 个活动任务, 每 ${POLL_INTERVAL_MS / 1000}s)`
                  : `polling (${activeCount} active, every ${POLL_INTERVAL_MS / 1000}s)`}
              </span>
            )}
          </span>
          <button
            type="button"
            onClick={() => void refreshJobsFromApi()}
            data-testid="ms-refresh-jobs"
            className="btn-secondary px-2 py-1 text-[10px]"
          >
            <Icon name="sync" className="text-[14px]" />
            <span>{lang === 'zh' ? '从服务端对账' : 'Reconcile from API'}</span>
          </button>
        </div>
        <div className="p-4">
        {jobs.length === 0 ? (
          <p className="text-xs text-silver-meta" data-testid="ms-job-empty">
            {lang === 'zh'
              ? '暂无任务 — 本页不预置任何虚构任务记录。'
              : 'No jobs yet — this page never seeds fabricated job records.'}
          </p>
        ) : (
          <ul className="space-y-3" data-testid="ms-job-list">
            {jobs.map((j) => (
              <li
                key={j.id}
                data-testid="ms-job-item"
                className="vs-well p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-xs text-on-surface">
                      {j.prompt || (lang === 'zh' ? '(未记录提示词 — 由服务端对账得到)' : '(prompt not recorded — reconciled from server)')}
                    </p>
                    <p className="mt-0.5 font-mono text-[10px] text-silver-meta">{j.id}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      data-testid="ms-job-status"
                      className={`rounded px-2 py-0.5 text-[10px] font-semibold ${STATUS_STYLES[j.status] ?? 'bg-graphite-elevated text-silver-meta'}`}
                    >
                      {statusLabel(j.status)}
                    </span>
                    {isPendingStatus(j.status) && (
                      <button
                        type="button"
                        onClick={() => void handleCancel(j.id)}
                        data-testid="ms-job-cancel"
                        className="btn-secondary px-2 py-1 text-[10px]"
                      >
                        {lang === 'zh' ? '取消' : 'Cancel'}
                      </button>
                    )}
                  </div>
                </div>
                {j.error_message && (
                  <p className="mt-2 text-[11px] text-error" data-testid="ms-job-error">
                    {j.error_message}
                  </p>
                )}
                {j.audio_url ? (
                  <div className="mt-2.5" data-testid="ms-audio-block">
                    {/* 真实音频已落盘 — 仅此时才提供播放 */}
                    {/* Real audio on disk — playback offered only in this case */}
                    <audio
                      controls
                      preload="none"
                      data-testid="ms-audio-player"
                      src={`${apiBase}${j.audio_url}`}
                      className="w-full"
                    />
                    <p className="mt-1 text-[10px] text-silver-meta">
                      {lang === 'zh' ? '真实 ACE-Step 生成音频' : 'Real ACE-Step generated audio'}
                    </p>
                  </div>
                ) : (
                  <div
                    data-testid="ms-waveform-placeholder"
                    className="mt-2.5 flex items-center justify-center rounded-lg border border-dashed border-outline-variant px-4 py-6"
                  >
                    <p className="text-[11px] text-silver-meta">
                      {lang === 'zh'
                        ? '波形占位 — 真实音频由 GPU Worker 落盘后此处才可播放; 不用合成 WAV 填充'
                        : 'Waveform placeholder — playable here only after the GPU worker writes the real audio; no synthetic WAV filler'}
                    </p>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        </div>
      </section>

      {/* 提交历史(localStorage + API 对账)— 发丝线行 */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? '提交历史(本地, 最近 20 条)' : 'Submission history (local, last 20)'}
          </span>
          {history.length > 0 && (
            <button
              type="button"
              onClick={handleClearHistory}
              data-testid="ms-clear-history"
              className="btn-secondary px-2 py-1 text-[10px]"
            >
              {lang === 'zh' ? '清空本地历史' : 'Clear local history'}
            </button>
          )}
        </div>
        <div className="p-4">
        {history.length === 0 ? (
          <p className="text-xs text-silver-meta" data-testid="ms-history-empty">
            {lang === 'zh' ? '暂无本地提交记录。' : 'No local submissions yet.'}
          </p>
        ) : (
          <ul data-testid="ms-history">
            {history.map((h) => {
              const tracked = jobs.find((j) => j.id === h.job_id)
              return (
                <li key={h.job_id} data-testid="ms-history-item" className="vs-hairline-row flex-wrap gap-2 text-[11px]">
                  <span className="min-w-0 truncate text-on-surface-variant">
                    {h.prompt}
                    {h.style && ` · ${h.style}`}
                    {` · ${h.bpm}bpm · ${h.duration_sec}s${h.with_vocals ? (lang === 'zh' ? ' · 人声' : ' · vocals') : ''}`}
                  </span>
                  <span className="flex shrink-0 items-center gap-2 text-silver-meta">
                    <span className="tabular-metrics">{h.submitted_at.slice(0, 19).replace('T', ' ')}</span>
                    {tracked ? (
                      <span className={`rounded px-1.5 py-0.5 text-[10px] ${STATUS_STYLES[tracked.status] ?? 'bg-graphite-elevated'}`}>
                        {statusLabel(tracked.status)}
                      </span>
                    ) : (
                      <span className="text-[10px] opacity-70">
                        {lang === 'zh' ? '本地记录' : 'local record'}
                      </span>
                    )}
                  </span>
                </li>
              )
            })}
          </ul>
        )}
        </div>
      </section>

      <CommandPalette commands={commands} kbdHint="Ctrl K" />
    </div>
  )
}
