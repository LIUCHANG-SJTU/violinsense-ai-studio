import { useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { useI18n } from '../i18n'
import { useStudio } from '../lib/studioStore'

const STATIC_ENGINE_INVENTORY = [
  {
    name: 'Browser Web Audio YIN + Vibrato',
    role: 'Violin real-time pitch & vibrato analysis',
    tier: 'Browser Local',
    hardware: 'Any CPU (Zero Backend)',
    license: 'MIT / Internal',
  },
  {
    name: 'MusicIR + Guitar Viterbi DP + Causal Follower',
    role: 'Score I/O, fingering optimization, live score following',
    tier: 'Browser Local + Python CPU',
    hardware: 'CPU (< 5ms)',
    license: 'Apache-2.0 / MIT',
  },
  {
    name: 'Qwen2.5-Omni-7B-AWQ',
    role: 'Multimodal Audio+Text Music Coaching & Grounded Feedback',
    tier: 'Self-Hosted GPU Server',
    hardware: '1x GPU >= 16GB VRAM (A100 verified on SJTU)',
    license: 'Qwen / Apache-2.0',
  },
  {
    name: 'ACE-Step 1.5',
    role: 'Neural Music Generation & Arrangement Worker',
    tier: 'Self-Hosted GPU Server',
    hardware: '1x GPU >= 16GB VRAM (A100 verified on SJTU)',
    license: 'Apache-2.0',
  },
  {
    name: 'Basic Pitch / torchcrepe / Transkun',
    role: 'Neural Monophonic & Polyphonic Audio-to-MIDI Transcription',
    tier: 'Self-Hosted Optional',
    hardware: 'CPU or GPU',
    license: 'Apache-2.0 / MIT',
  },
]

export function ModelHub() {
  const { lang } = useI18n()
  const {
    runtimeMode,
    apiBaseUrl,
    updateApiBaseUrl,
    backendHealth,
    backendModels,
    probingBackend,
    refreshBackend,
  } = useStudio()
  const [urlDraft, setUrlDraft] = useState(apiBaseUrl)

  const modes = [
    {
      id: 'browser_local' as const,
      title: lang === 'zh' ? '模式 1：Browser Local Mode（默认）' : 'Mode 1: Browser Local Mode (Default)',
      desc:
        lang === 'zh'
          ? '零环境变量、零 API Key 启动。所有核心练琴、YIN 音准、Web MIDI、吉他指法、智能琴谱、考级自测与浏览器 WAV DSP 均本地运行。'
          : 'Zero env vars, zero API keys required. Full YIN tuner, Web MIDI, Guitar DP, Score Studio, ABRSM 150-pt math, and browser WAV DSP.',
      active: runtimeMode === 'browser_local',
    },
    {
      id: 'self_hosted' as const,
      title: lang === 'zh' ? '模式 2：Self-Hosted Backend Mode' : 'Mode 2: Self-Hosted Backend Mode',
      desc:
        lang === 'zh'
          ? '连接你自主部署的 FastAPI + PostgreSQL + 本地模型服务器（如 SJTU A100 节点的 Qwen2.5-Omni-7B-AWQ 与 ACE-Step 1.5）。'
          : 'Connects to your own FastAPI + PostgreSQL + local GPU server (e.g. Qwen2.5-Omni-7B-AWQ & ACE-Step 1.5).',
      active: runtimeMode === 'self_hosted',
    },
    {
      id: 'optional_cloud' as const,
      title: lang === 'zh' ? '模式 3：Optional Cloud Mode (BYOK)' : 'Mode 3: Optional Cloud Mode (BYOK)',
      desc:
        lang === 'zh'
          ? '仅在服务端 .env 配置可选第三方大模型密钥（前端绝不输入、绝不保存任何密钥）。未配置时安全降级。'
          : 'Optional third-party LLM keys configured strictly in server-side .env (never in browser or Git).',
      active: runtimeMode === 'optional_cloud',
    },
  ]

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="vs-eyebrow mb-1 block">
            {lang === 'zh' ? '工作站 · WORKSTATION' : 'WORKSTATION'}
          </span>
          <h1 className="text-[17px] font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? '运行模式与开源模型中心' : 'Runtime Modes & Self-Hosted Model Hub'}
          </h1>
          <p className="mt-1 text-xs text-on-surface-variant">
            {lang === 'zh'
              ? 'Local-first 架构：无需填写任何外部密钥即可运行，并诚实探测自托管后端与 GPU 模型健康状态'
              : 'Local-first architecture: zero mandatory keys to start, with honest live probing of your self-hosted backend and GPU models'}
          </p>
        </div>
        <CapabilityTag status={backendHealth ? 'tested' : 'implemented'} />
      </header>

      {/* 3 Runtime Modes: 分段选择语法 — 选中 = 抬起层 + 顶部 2px teal 线 */}
      <section className="vs-strip grid grid-cols-1 lg:grid-cols-3">
        {modes.map((m) => (
          <div key={m.id} className={`p-4 ${m.active ? 'shadow-[inset_0_2px_0_0_var(--vs-teal-strong)]' : ''}`}>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-semibold text-on-surface">{m.title}</h2>
              {m.active && (
                <span className="inline-flex items-center gap-1.5 rounded bg-primary-container/15 px-2 py-0.5 text-[10px] font-semibold text-primary">
                  <span className="vs-status-dot" />
                  {lang === 'zh' ? '当前运行' : 'ACTIVE'}
                </span>
              )}
            </div>
            <p className="mt-2 text-xs leading-relaxed text-silver-meta">{m.desc}</p>
          </div>
        ))}
      </section>

      {/* Self-Hosted Backend Connector */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? '连接自托管 FastAPI 后端（可选）' : 'Connect Self-Hosted FastAPI Backend (Optional)'}
          </span>
          <span className="tabular-metrics text-[10px] text-silver-meta">GET /api/v1/health · /api/v1/models</span>
        </div>
        <div className="p-5">
          <p className="text-xs text-silver-meta">
            {lang === 'zh'
              ? '留空即保持纯浏览器本地模式；填写你的本地或服务器地址（如 http://localhost:8000）即可实时探测 /api/v1/health 与 /api/v1/models。'
              : 'Leave empty to stay in Browser Local Mode; enter your FastAPI URL (e.g. http://localhost:8000) to probe /api/v1/health & /api/v1/models.'}
          </p>

          <div className="mt-3 flex flex-wrap gap-2">
            <input
              type="url"
              value={urlDraft}
              onChange={(e) => setUrlDraft(e.target.value)}
              placeholder="http://localhost:8000"
              aria-label={lang === 'zh' ? '后端地址' : 'Backend URL'}
              className="studio-input min-w-[240px] flex-1 rounded-lg px-3.5 py-2 text-xs"
            />
            <button
              type="button"
              disabled={probingBackend}
              onClick={() => void updateApiBaseUrl(urlDraft)}
              className="btn-primary text-xs"
            >
              <Icon name="link" className="text-[16px]" />
              <span>{probingBackend ? (lang === 'zh' ? '探测中…' : 'Probing…') : lang === 'zh' ? '保存并探测' : 'Save & Probe'}</span>
            </button>
            {apiBaseUrl && (
              <button
                type="button"
                onClick={() => {
                  setUrlDraft('')
                  void updateApiBaseUrl('')
                }}
                className="btn-secondary text-xs"
              >
                {lang === 'zh' ? '切回浏览器本地模式' : 'Switch to Local Mode'}
              </button>
            )}
            {apiBaseUrl && (
              <button type="button" onClick={() => void refreshBackend()} aria-label={lang === 'zh' ? '刷新后端状态' : 'Refresh backend'} className="btn-secondary text-xs">
                <Icon name="refresh" className="text-[16px]" />
              </button>
            )}
          </div>

          {/* 状态井: 青点 = 在线(Vercel ● Ready); 未连接如实描述, 不伪造健康 */}
          <div className="vs-well mt-4 p-3.5 text-xs">
            {backendHealth ? (
              <div className="flex flex-wrap items-center gap-4 text-primary">
                <span className="inline-flex items-center gap-2 font-semibold">
                  <span className="vs-status-dot" />
                  {lang === 'zh' ? '后端在线' : 'Backend Online'} · v{backendHealth.version}
                </span>
                <span className="text-silver-meta">
                  Engines: {backendHealth.engines.join(', ') || 'CPU'}
                </span>
              </div>
            ) : (
              <div className="text-silver-meta">
                {apiBaseUrl
                  ? lang === 'zh'
                    ? `未能连接 ${apiBaseUrl} — 已自动回退至浏览器本地模式，本地功能完全可用。`
                    : `Could not reach ${apiBaseUrl} — safely running in Browser Local Mode.`
                  : lang === 'zh'
                    ? '当前未配置远程后端（Browser Local Mode 正常运行中）。'
                    : 'No backend URL configured (Browser Local Mode active).'}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Honest Model & Engine Status Table */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? '引擎与模型资产状态清单' : 'Engine & Model Asset Inventory'}
          </span>
          <span className="tabular-metrics text-[10px] text-silver-meta">{STATIC_ENGINE_INVENTORY.length}</span>
        </div>
        <div className="overflow-x-auto p-5">
        <table className="w-full min-w-[660px] border-collapse text-left text-xs">
          <thead>
            <tr className="vs-eyebrow">
              <th className="border-b border-outline-variant/50 py-2 pr-3">Engine / Model</th>
              <th className="border-b border-outline-variant/50 py-2 pr-3">Role</th>
              <th className="border-b border-outline-variant/50 py-2 pr-3">Runtime Tier</th>
              <th className="border-b border-outline-variant/50 py-2 pr-3">Hardware</th>
              <th className="border-b border-outline-variant/50 py-2 pr-3">License</th>
              <th className="border-b border-outline-variant/50 py-2">Live Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-outline-variant/30">
            {STATIC_ENGINE_INVENTORY.map((item) => {
              const liveAdapter = backendModels?.adapters?.find((a) =>
                item.name.toLowerCase().includes(a.engine_id.toLowerCase()),
              )
              const liveProvider = backendModels?.providers?.find((p) =>
                item.name.toLowerCase().includes(p.id.split('_')[0].toLowerCase()),
              )
              const isReady =
                item.tier.startsWith('Browser Local') ||
                Boolean(liveAdapter?.available) ||
                liveProvider?.status === 'ready'
              const statusText = item.tier.startsWith('Browser Local')
                ? lang === 'zh'
                  ? '本地立即可用'
                  : 'Ready in Browser'
                : liveAdapter
                  ? liveAdapter.available
                    ? 'installed_ready'
                    : 'not_installed'
                  : liveProvider
                    ? liveProvider.status
                    : lang === 'zh'
                      ? '未连接后端 / 待服务端验证'
                      : 'Backend Not Connected'
              return (
                <tr key={item.name}>
                  <td className="py-3 pr-3 font-semibold text-on-surface">{item.name}</td>
                  <td className="py-3 pr-3 text-on-surface-variant">{item.role}</td>
                  <td className="py-3 pr-3 text-silver-meta">{item.tier}</td>
                  <td className="py-3 pr-3 text-silver-meta">{item.hardware}</td>
                  <td className="py-3 pr-3 text-silver-meta">{item.license}</td>
                  <td className="py-3">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded px-2 py-0.5 text-[10px] font-semibold ${
                        isReady
                          ? 'bg-primary-container/15 text-primary'
                          : 'bg-champagne/15 text-champagne-strong'
                      }`}
                    >
                      <span className={`vs-status-dot ${isReady ? '' : 'vs-status-dot-champagne'}`} />
                      {statusText}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        </div>
      </section>

      {/* Cross-OS Self-Hosting Quick Commands */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? '跨平台自托管启动参考 (Linux / macOS / Windows)' : 'Cross-OS Self-Hosting Quick Start'}
          </span>
        </div>
        <div className="grid grid-cols-1 gap-1 border-t border-outline-variant/30 md:grid-cols-2 md:divide-x md:divide-outline-variant/30">
          <div className="vs-well m-4 p-3.5 font-mono text-[11px] text-on-surface-variant">
            <div className="mb-1.5 font-sans text-xs font-semibold text-primary">
              Docker Compose (PostgreSQL + FastAPI + Web)
            </div>
            <div>cp .env.example .env</div>
            <div>docker compose up --build</div>
          </div>
          <div className="vs-well m-4 p-3.5 font-mono text-[11px] text-on-surface-variant">
            <div className="mb-1.5 font-sans text-xs font-semibold text-champagne-strong">
              Local Dev (Zero Env Required)
            </div>
            <div>npm install && npm run dev</div>
            <div>uvicorn backend.app.main:app --port 8000</div>
          </div>
        </div>
      </section>
    </div>
  )
}
