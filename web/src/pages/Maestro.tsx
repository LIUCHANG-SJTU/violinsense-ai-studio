import { useState } from 'react'
import { Link } from 'react-router-dom'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { requestBackendMaestro } from '../data/api'
import { useI18n } from '../i18n'
import { useStudio, type PracticeEvidenceSnapshot } from '../lib/studioStore'

interface ChatTurn {
  id: string
  role: 'user' | 'assistant'
  text: string
  provider?: string
  timestamp: string
}

function buildLocalGroundedReply(
  question: string,
  ev: PracticeEvidenceSnapshot | null,
  lang: 'en' | 'zh',
): string {
  const q = question.toLowerCase()
  if (ev) {
    const cents = ev.mean_cents_error
    const absCents = cents !== null ? Math.abs(cents) : null
    const dirEn = cents === null ? 'unmeasured' : cents > 0 ? 'sharp' : 'flat'
    const dirZh = cents === null ? '未测得' : cents > 0 ? '偏高' : '偏低'
    const vibTextEn =
      ev.vibrato_rate_hz && ev.vibrato_extent_cents
        ? `Measured vibrato: ${ev.vibrato_rate_hz} Hz (±${ev.vibrato_extent_cents} cents).`
        : 'No sustained periodic vibrato detected in this take.'
    const vibTextZh =
      ev.vibrato_rate_hz && ev.vibrato_extent_cents
        ? `检测到揉弦：${ev.vibrato_rate_hz} Hz（幅度 ±${ev.vibrato_extent_cents} 音分）。`
        : '本次录音未检测到持续周期性揉弦。'

    if (lang === 'zh') {
      const drill =
        absCents === null
          ? '请先检查麦克风拾音距离，确保单乐器主音清晰。'
          : absCents <= 8
            ? '音准中心已控制在 ±8 音分以内。下一步建议结合节拍器做 60→84 BPM 渐速连弓换把练习，并保持音头松弛。'
            : absCents <= 18
              ? `当前相对目标音 ${ev.target_note} 略微${dirZh}（${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} 音分）。建议开启 ${ev.target_note} 或邻近空弦持续音，用 4 拍慢长弓听辨拍频消除后再加速。`
              : `当前偏差较大（${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} 音分，${dirZh}）。请先重新核对 A4 基准定弦与左手第 1 指框架，放慢至 60 BPM 分弓逐音校对。`

      return `【本地声学证据处方 · ${ev.source_label}】\n• 目标音：${ev.target_note} | 平均偏差：${cents !== null ? `${cents > 0 ? '+' : ''}${cents.toFixed(1)} 音分` : '—'} | 有效发声占比：${ev.voiced_ratio !== null ? `${Math.round(ev.voiced_ratio * 100)}%` : '—'}\n• ${vibTextZh}\n• 针对性练习建议：${drill}`
    }

    const drillEn =
      absCents === null
        ? 'Check mic proximity and isolate a clear single-instrument phrase.'
        : absCents <= 8
          ? 'Pitch center is locked within ±8 cents. Progress to slurred shifts from 60→84 BPM while preserving bow contact point.'
          : absCents <= 18
            ? `Pitch sits slightly ${dirEn} (${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} cents) against ${ev.target_note}. Play 4-beat slow bows against an open-string drone until beating disappears.`
            : `Intonation drifts noticeably ${dirEn} (${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} cents). Verify open-string tuning and anchor the 1st-finger hand frame with detached slow bows at 60 BPM.`

    return `[Local Evidence-Grounded Plan · ${ev.source_label}]\n• Target: ${ev.target_note} | Mean Error: ${cents !== null ? `${cents > 0 ? '+' : ''}${cents.toFixed(1)} c` : '—'} | Voiced: ${ev.voiced_ratio !== null ? `${Math.round(ev.voiced_ratio * 100)}%` : '—'}\n• ${vibTextEn}\n• Actionable Drill: ${drillEn}`
  }

  // No acoustic evidence loaded yet — answer theory / exam / practice workflow honestly
  if (q.includes('abrsm') || q.includes('exam') || q.includes('考级')) {
    return lang === 'zh'
      ? '【考级备考建议（尚未关联实测录音）】ABRSM 总分为 150 分（3 首乐曲各 30 + 音阶琶音 21 + 视奏 21 + 听力 18）。建议先在「练琴」录制一条音阶，再前往「考级」使用精确 150 分自测表评估薄弱项。'
      : '[Exam Guidance — No Acoustic Take Attached] ABRSM totals 150 marks (30+30+30+21+21+18). Record a scale in Practice first so we can ground your intonation and scales feedback.'
  }
  return lang === 'zh'
    ? '当前尚未关联实测声学证据，因此我不会编造你的音准或揉弦数值。请先前往「练琴」录制一段真实音频、或在「音频分析」上传本地 WAV，随后点击「发送至 AI 证据导师」即可生成精确诊断。你也可以在「模型中心」接入自托管 Qwen2.5-Omni 后端获得开放式多模态问答。'
    : 'No acoustic evidence take is attached yet, so I will not fabricate intonation or vibrato metrics. Record a take in Practice or upload audio in Analysis first — or connect your self-hosted Qwen2.5-Omni backend in Model Hub for open-ended multimodal coaching.'
}

export function Maestro() {
  const { lang } = useI18n()
  const { latestEvidence, setLatestEvidence, practiceRecords, backendHealth } = useStudio()

  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [turns, setTurns] = useState<ChatTurn[]>([])

  const quickPrompts =
    lang === 'zh'
      ? [
          '根据我最近的实测数据，制定 15 分钟针对性练琴计划',
          '我的揉弦和音准中心应该先练哪一项？',
          'ABRSM 考级音阶与视奏怎么高效备考？',
          '如何把小提琴旋律改编成吉他指板谱？',
        ]
      : [
          'Build a 15-minute targeted practice plan from my latest take',
          'Should I prioritize pitch center or vibrato stability first?',
          'How should I structure ABRSM scales and sight-reading prep?',
          'How do I arrange a violin melody cleanly for guitar TAB?',
        ]

  async function handleSend(textOverride?: string) {
    const msg = (textOverride ?? input).trim()
    if (!msg || sending) return
    setInput('')
    const userTurn: ChatTurn = {
      id: `u_${Date.now()}`,
      role: 'user',
      text: msg,
      timestamp: new Date().toLocaleTimeString(),
    }
    setTurns((prev) => [...prev, userTurn])
    setSending(true)

    try {
      if (backendHealth) {
        const res = await requestBackendMaestro({
          question: msg,
          instrument: latestEvidence?.instrument ?? 'violin',
          language: lang,
          preferred_provider: 'auto',
          evidence: latestEvidence
            ? {
                instrument: latestEvidence.instrument,
                target_note: latestEvidence.target_note,
                mean_cents_error: latestEvidence.mean_cents_error,
                std_cents_error: latestEvidence.std_cents_error,
                voiced_ratio: latestEvidence.voiced_ratio,
                vibrato_rate_hz: latestEvidence.vibrato_rate_hz,
                vibrato_extent_cents: latestEvidence.vibrato_extent_cents,
                source_label: latestEvidence.source_label,
              }
            : {},
        })
        if (res) {
          setTurns((prev) => [
            ...prev,
            {
              id: `a_${Date.now()}`,
              role: 'assistant',
              text: lang === 'zh' ? res.reply.zh : res.reply.en,
              provider: res.provider_used,
              timestamp: new Date().toLocaleTimeString(),
            },
          ])
        } else {
          const localReply = buildLocalGroundedReply(msg, latestEvidence, lang)
          setTurns((prev) => [
            ...prev,
            {
              id: `a_${Date.now()}`,
              role: 'assistant',
              text: localReply,
              provider: 'browser_local_grounded_coach',
              timestamp: new Date().toLocaleTimeString(),
            },
          ])
        }
      } else {
        const localReply = buildLocalGroundedReply(msg, latestEvidence, lang)
        setTurns((prev) => [
          ...prev,
          {
            id: `a_${Date.now()}`,
            role: 'assistant',
            text: localReply,
            provider: 'browser_local_grounded_coach',
            timestamp: new Date().toLocaleTimeString(),
          },
        ])
      }
    } catch {
      const fallback = buildLocalGroundedReply(msg, latestEvidence, lang)
      setTurns((prev) => [
        ...prev,
        {
          id: `a_${Date.now()}`,
          role: 'assistant',
          text: fallback,
          provider: 'browser_local_fallback',
          timestamp: new Date().toLocaleTimeString(),
        },
      ])
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-lg text-2xl text-on-surface sm:text-3xl">
            {lang === 'zh' ? 'AI 声学证据音乐导师' : 'AI Evidence-Grounded Music Maestro'}
          </h1>
          <p className="mt-1 text-sm text-on-surface-variant">
            {lang === 'zh'
              ? '严格依据真实声学测量或你的练琴历史给出处方，不编造未测数据；连接自托管 Qwen2.5-Omni 后自动升级为多模态深度对话'
              : 'Strictly grounded in your measured acoustic evidence — zero fabricated metrics. Automatically upgrades to self-hosted Qwen2.5-Omni when connected'}
          </p>
        </div>
        <CapabilityTag status={backendHealth ? 'tested' : 'implemented'} />
      </header>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Evidence Panel */}
        <aside className="space-y-4 lg:col-span-4">
          <div className="studio-surface rounded-xl p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-on-surface">
                {lang === 'zh' ? '当前绑定声学证据' : 'Attached Acoustic Evidence'}
              </h2>
              {latestEvidence && (
                <button
                  type="button"
                  onClick={() => setLatestEvidence(null)}
                  className="text-[11px] text-silver-meta hover:text-error"
                >
                  {lang === 'zh' ? '解绑' : 'Detach'}
                </button>
              )}
            </div>

            {!latestEvidence ? (
              <div className="studio-inset mt-3 rounded-lg p-4 text-xs text-silver-meta">
                <p>
                  {lang === 'zh'
                    ? '当前尚未加载任何实测录音数据（为保证科学真实，系统启动时不预填虚假测试结果）。'
                    : 'No real performance take attached yet (zero fake metrics pre-loaded).'}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Link to="/practice" className="btn-primary py-1.5 text-xs">
                    {lang === 'zh' ? '去录制实测' : 'Record Take'}
                  </Link>
                  <Link to="/gallery" className="btn-secondary py-1.5 text-xs">
                    {lang === 'zh' ? '选参考样本' : 'Load Sample'}
                  </Link>
                </div>
              </div>
            ) : (
              <div className="studio-inset mt-3 space-y-2 rounded-lg p-3.5 text-xs">
                <div className="font-semibold text-on-surface">{latestEvidence.source_label}</div>
                <div className="grid grid-cols-2 gap-2 pt-1">
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '目标音' : 'Target'}</div>
                    <div className="tabular-metrics font-semibold text-primary">{latestEvidence.target_note}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '平均偏差' : 'Mean Error'}</div>
                    <div className="tabular-metrics font-semibold text-amber-glow">
                      {latestEvidence.mean_cents_error !== null
                        ? `${latestEvidence.mean_cents_error > 0 ? '+' : ''}${latestEvidence.mean_cents_error.toFixed(1)} c`
                        : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '发声占比' : 'Voiced'}</div>
                    <div className="tabular-metrics font-semibold text-on-surface">
                      {latestEvidence.voiced_ratio !== null
                        ? `${Math.round(latestEvidence.voiced_ratio * 100)}%`
                        : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '揉弦' : 'Vibrato'}</div>
                    <div className="tabular-metrics font-semibold text-on-surface">
                      {latestEvidence.vibrato_rate_hz ? `${latestEvidence.vibrato_rate_hz} Hz` : '—'}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Real Practice History Switcher */}
          <div className="studio-surface rounded-xl p-5">
            <h3 className="text-sm font-semibold text-on-surface">
              {lang === 'zh' ? '从本地历史记录切换证据' : 'Attach from Practice History'}
            </h3>
            {practiceRecords.length === 0 ? (
              <p className="mt-2 text-xs text-silver-meta">
                {lang === 'zh' ? '暂无已保存的练琴历史记录。' : 'No saved practice records yet.'}
              </p>
            ) : (
              <div className="mt-2.5 space-y-1.5">
                {practiceRecords.slice(0, 5).map((rec) => (
                  <button
                    key={rec.id}
                    type="button"
                    onClick={() =>
                      setLatestEvidence({
                        instrument: rec.instrument,
                        target_note: rec.targetNote,
                        mean_cents_error: rec.meanCentsError,
                        std_cents_error: null,
                        voiced_ratio: rec.voicedRatio,
                        vibrato_rate_hz: null,
                        vibrato_extent_cents: null,
                        source_label: rec.title,
                        recorded_at: rec.createdAt,
                      })
                    }
                    className="studio-inset flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs hover:border-primary-container/60"
                  >
                    <span className="truncate font-medium text-on-surface">{rec.title}</span>
                    <span className="tabular-metrics shrink-0 text-primary">{rec.targetNote}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </aside>

        {/* Right Conversation Workspace */}
        <section className="studio-surface flex min-h-[480px] flex-col rounded-xl p-5 lg:col-span-8">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-outline-variant/40 pb-3">
            <div className="text-xs text-silver-meta">
              {backendHealth
                ? lang === 'zh'
                  ? '推理引擎：自托管后端 ModelGateway (Qwen2.5-Omni / BYOK)'
                  : 'Engine: Self-Hosted ModelGateway (Qwen2.5-Omni / BYOK)'
                : lang === 'zh'
                  ? '推理引擎：浏览器本地声学规则导师（未连接远程大模型）'
                  : 'Engine: Browser Local Grounded Coach (No remote LLM connected)'}
            </div>
            {turns.length > 0 && (
              <button
                type="button"
                onClick={() => setTurns([])}
                className="text-xs text-silver-meta hover:text-on-surface"
              >
                {lang === 'zh' ? '清空对话' : 'Clear Chat'}
              </button>
            )}
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto py-2">
            {turns.length === 0 ? (
              <div className="py-8 text-center">
                <Icon name="psychology" className="mx-auto text-[34px] text-primary" />
                <p className="mt-2 text-sm font-medium text-on-surface">
                  {lang === 'zh' ? '随时提问演奏、音准、乐理或考级问题' : 'Ask about intonation, vibrato, theory, or exam prep'}
                </p>
                <div className="mt-4 flex flex-wrap justify-center gap-2">
                  {quickPrompts.map((qp) => (
                    <button
                      key={qp}
                      type="button"
                      onClick={() => void handleSend(qp)}
                      className="rounded-lg border border-outline-variant/60 bg-graphite-surface px-3 py-2 text-xs text-on-surface transition-colors hover:border-primary-container"
                    >
                      {qp}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              turns.map((turn) => (
                <div
                  key={turn.id}
                  className={`flex ${turn.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[85%] whitespace-pre-line rounded-xl px-4 py-3 text-xs leading-relaxed ${
                      turn.role === 'user'
                        ? 'bg-primary-container text-on-primary-fixed'
                        : 'studio-inset text-on-surface'
                    }`}
                  >
                    <div>{turn.text}</div>
                    <div className="mt-1.5 text-[10px] opacity-70">
                      {turn.timestamp}
                      {turn.provider ? ` · ${turn.provider}` : ''}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault()
              void handleSend()
            }}
            className="mt-3 flex gap-2 border-t border-outline-variant/40 pt-3"
          >
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                lang === 'zh'
                  ? '输入演奏问题、乐理分析或考级策略…'
                  : 'Ask about technique, intonation, harmony, or exam prep…'
              }
              className="studio-input flex-1 rounded-lg px-3.5 py-2.5 text-xs"
            />
            <button type="submit" disabled={sending || !input.trim()} className="btn-primary px-4 text-xs disabled:opacity-45">
              <Icon name="send" className="text-[16px]" />
              <span>{lang === 'zh' ? '发送' : 'Send'}</span>
            </button>
          </form>
        </section>
      </div>
    </div>
  )
}
