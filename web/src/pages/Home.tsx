/**
 * web/src/pages/Home.tsx — 品牌首页 (场景 A: 品牌官网语域)
 * web/src/pages/Home.tsx — brand homepage (Scenario A: brand register)
 *
 * 范围 (Scope): V1.0 设计语言示范页 — 编辑式排版 + 乐器视觉占位 + 清晰的工作站/开源入口。
 *   视觉重写: 衬线双色标题、香槟金眉标、发丝线结构、等宽数值、(01) 编号索引。
 *   逻辑零改动: 保留全部既有数据接线(useStudio/modeBadge/quickActions/suggestion)与诚实例数。
 * Scope: V1.0 design-language demo page. Visual rewrite only; all existing data
 *   wiring and honest counters preserved unchanged (no fabricated numbers).
 * 规范: web/design/DESIGN.md §2.3(金配额)/§3.3(字阶)/§6(双场景)。
 * Spec: web/design/DESIGN.md.
 */
import { Link } from 'react-router-dom'
import { Icon } from '../components/Icon'
import { useI18n } from '../i18n'
import { BUILTIN_SCORES } from '../lib/musicir'
import { useStudio } from '../lib/studioStore'

export function Home() {
  const { lang } = useI18n()
  const {
    runtimeMode,
    tracks,
    practiceRecords,
    savedScores,
    examAttempts,
    latestEvidence,
    playTrack,
    setActiveScore,
  } = useStudio()

  // 运行模式状态点 — Vercel ● Ready 语法, 诚实标注当前模式
  // Runtime mode status dot — honest, per DESIGN.md §2.5
  const modeBadge =
    runtimeMode === 'browser_local'
      ? {
          label: lang === 'zh' ? '浏览器本地模式 · 零配置即用' : 'Browser Local Mode · Zero-Config',
          dot: 'vs-status-dot',
        }
      : runtimeMode === 'self_hosted'
        ? {
            label: lang === 'zh' ? '自托管后端已连接' : 'Self-Hosted Backend Connected',
            dot: 'vs-status-dot',
          }
        : {
            label: lang === 'zh' ? '自托管 + 可选云端模式' : 'Self-Hosted + Optional Cloud',
            dot: 'vs-status-dot-champagne',
          }

  // 工作站索引条目 — 与原版相同的四个入口, 编号索引语法 (TE (01) 简化)
  // Workstation index entries — same four targets, numbered-index grammar
  const quickActions = [
    {
      to: '/practice',
      index: '01',
      icon: 'mic',
      title: lang === 'zh' ? '开始练琴与录制' : 'Record & Practice',
      desc:
        lang === 'zh'
          ? '小提琴 YIN 音准/揉弦、钢琴 Web MIDI、吉他指法与和弦'
          : 'Violin YIN pitch & vibrato, Piano Web MIDI, Guitar DP & chords',
    },
    {
      to: '/upload',
      index: '02',
      icon: 'upload_file',
      title: lang === 'zh' ? '导入音频深度分析' : 'Analyze Audio File',
      desc:
        lang === 'zh'
          ? '本地解码 WAV/MP3，生成音分曲线并自动存入曲库'
          : 'Decode WAV/MP3 locally, inspect cents curve & save to library',
    },
    {
      to: '/studio',
      index: '03',
      icon: 'graphic_eq',
      title: lang === 'zh' ? 'AI 音乐创作工作站' : 'AI Music DAW Studio',
      desc:
        lang === 'zh'
          ? '三栏编曲、曲式结构、WAV/LRC/SRT/WebM 导出与 ACE-Step 队列'
          : '3-column DAW, song structure, WAV/LRC/SRT/WebM export & ACE-Step',
    },
    {
      to: '/scores',
      index: '04',
      icon: 'music_note',
      title: lang === 'zh' ? '智能琴谱与跨乐器改编' : 'Smart Score Studio',
      desc:
        lang === 'zh'
          ? '交互式改谱、撤销/重做、MusicXML/MIDI 双向读写与修复'
          : 'Interactive editing, Undo/Redo, MusicXML/MIDI I/O & restoration',
    },
  ]

  const latestExam = examAttempts[0] ?? null
  const recentTracks = tracks.slice(0, 4)
  const recentPractice = practiceRecords.slice(0, 4)

  // 诚实的今日建议 — 完全沿用原文案与数据接线, 不编造任何记录
  // Grounded suggestion — same copy and data wiring as before, zero fabrication
  const suggestion = latestEvidence
    ? lang === 'zh'
      ? `基于你最近的实测记录（${latestEvidence.source_label} · 目标音 ${latestEvidence.target_note} · 平均偏差 ${latestEvidence.mean_cents_error !== null ? `${latestEvidence.mean_cents_error > 0 ? '+' : ''}${latestEvidence.mean_cents_error.toFixed(1)}c` : '—'}）：建议先用空弦持续音做 5 分钟慢速长弓校准，再进入 AI 导师获取针对性练习处方。`
      : `Grounded in your latest take (${latestEvidence.source_label} · target ${latestEvidence.target_note} · mean ${latestEvidence.mean_cents_error !== null ? `${latestEvidence.mean_cents_error > 0 ? '+' : ''}${latestEvidence.mean_cents_error.toFixed(1)}c` : '—'}): start with 5 minutes of slow open-string drone calibration, then review targeted drills in AI Maestro.`
    : lang === 'zh'
      ? '尚未记录本地练习数据。推荐今日起步：打开「练琴」录制一段 6 秒空弦或 A 大调音阶，系统将在浏览器本地完成音准与揉弦测量，不会伪造任何历史记录。'
      : 'No practice data recorded yet. Suggested start: open Practice and record a 6-second open string or A major scale — measured locally in your browser with zero fabricated history.'

  // 真实本地状态证据条 — 四格等分共享 1px 竖缝, 不做成四张卡片 (Blackmagic 四联读数)
  // Evidence strip — four cells sharing 1px seams, never four separate cards
  const evidenceCells = [
    {
      to: '/studio',
      icon: 'library_music',
      label: lang === 'zh' ? '本地曲库音轨' : 'Library Tracks',
      value: `${tracks.length}`,
      note:
        tracks.length === 0
          ? lang === 'zh'
            ? '录制或合成后自动保存'
            : 'Saved via IndexedDB'
          : lang === 'zh'
            ? '可由底部播放器全局播放'
            : 'Ready in Global Player',
    },
    {
      to: '/practice',
      icon: 'insights',
      label: lang === 'zh' ? '实测练琴记录' : 'Practice Takes',
      value: `${practiceRecords.length}`,
      note:
        practiceRecords.length === 0
          ? lang === 'zh'
            ? '暂无虚假模拟记录'
            : 'Zero fabricated history'
          : lang === 'zh'
            ? `最近：${practiceRecords[0].targetNote}`
            : `Latest: ${practiceRecords[0].targetNote}`,
    },
    {
      to: '/scores',
      icon: 'description',
      label: lang === 'zh' ? '我的琴谱库' : 'My Scores',
      value: `${savedScores.length + BUILTIN_SCORES.length}`,
      note:
        lang === 'zh'
          ? `${BUILTIN_SCORES.length} 内置 + ${savedScores.length} 已保存`
          : `${BUILTIN_SCORES.length} built-in + ${savedScores.length} saved`,
    },
    {
      to: '/exams',
      icon: 'school',
      label: lang === 'zh' ? '考级自测进度' : 'Exam Self-Check',
      value: latestExam ? `${latestExam.scoredPoints}/150` : '— / 150',
      note: latestExam
        ? `Grade ${latestExam.grade} · ${latestExam.band}`
        : lang === 'zh'
          ? '尚未提交考级模拟'
          : 'No attempt recorded yet',
    },
  ]

  return (
    <div className="space-y-10">
      {/* ============ 扉页 Hero: 编辑式排版 + 乐器视觉 ============ */}
      {/* ============ Editorial hero: serif two-tone + instrument visual ============ */}
      <section className="overflow-hidden rounded-2xl studio-surface">
        <div className="grid grid-cols-1 lg:grid-cols-12">
          <div className="flex flex-col justify-between p-6 sm:p-10 lg:col-span-7">
            <div>
              <div className="flex flex-wrap items-center gap-3">
                <span className="vs-eyebrow vs-eyebrow-champagne">
                  {lang === 'zh' ? 'ViolinSense · 精密与艺术' : 'ViolinSense · Precision & Artistry'}
                </span>
                <span className="inline-flex items-center gap-2 text-xs text-silver-meta">
                  <span className={modeBadge.dot} />
                  <span>{modeBadge.label}</span>
                </span>
              </div>

              {/* 双色衬线标题: 前半句 ink / 后半句 muted (Apple/ElevenLabs 手法) */}
              {/* Two-tone serif headline: leading clause ink, trailing clause muted */}
              <h1
                className="vs-editorial-title mt-5 text-4xl leading-[1.12] text-on-surface sm:text-5xl"
                data-testid="landing-hero"
              >
                {lang === 'zh' ? (
                  <>
                    精密声学测量，
                    <span className="text-silver-meta">艺术的琴声。</span>
                  </>
                ) : (
                  <>
                    Precision acoustics,
                    <span className="text-silver-meta"> artistic tone.</span>
                  </>
                )}
              </h1>

              <p className="mt-5 max-w-xl text-[15px] leading-relaxed text-on-surface-variant">
                {lang === 'zh'
                  ? '集小提琴声学分析、钢琴 MIDI 伴练、吉他维特比指法、MusicIR 智能制谱、实时跟谱合奏、考级严谨自测与本地 AI 创作于一体。无需 API Key 即可完整运行浏览器本地模式，并无缝对接自托管 FastAPI 与 GPU 模型服务器。'
                  : 'Precision violin acoustics, Piano Web MIDI, Guitar Viterbi DP fingering, MusicIR score studio, causal live accompaniment, exact 150-point ABRSM self-checks, and local DAW production. Runs zero-config in your browser and scales seamlessly to self-hosted FastAPI + GPU servers.'}
              </p>
            </div>

            <div className="mt-8 flex flex-wrap gap-3" data-testid="landing-hero-cta">
              <Link to="/practice" className="btn-primary" data-testid="landing-cta-workstation">
                <Icon name="graphic_eq" className="text-[18px]" />
                <span>{lang === 'zh' ? '进入工作站' : 'Open Workstation'}</span>
              </Link>
              <Link to="/story" className="btn-secondary">
                <Icon name="menu_book" className="text-[18px]" />
                <span>{lang === 'zh' ? '开源仓库与架构 →' : 'Open Source & Architecture →'}</span>
              </Link>
              <Link to="/gallery" className="btn-secondary">
                <Icon name="photo_library" className="text-[18px]" />
                <span>{lang === 'zh' ? '参考样本' : 'Reference Samples'}</span>
              </Link>
            </div>
          </div>

          {/* 乐器视觉占位: 对象置于素色基座, 铭牌在图下方而非压在图上 (B&O) */}
          {/* Instrument visual: object on a plain pedestal, caption plate below the image */}
          <div className="border-t border-outline-variant/40 lg:col-span-5 lg:border-l lg:border-t-0">
            <figure className="flex h-full flex-col">
              <div className="relative min-h-[240px] flex-1 bg-graphite-surface lg:min-h-[320px]">
                <img
                  src="/images/studio_violin_editorial.jpg"
                  alt="ViolinSense AI Studio Classical Acoustic Violin"
                  className="h-full w-full object-cover object-center"
                />
              </div>
              <figcaption className="flex items-center justify-between gap-3 border-t border-outline-variant/40 px-4 py-3">
                <div>
                  <div className="vs-eyebrow vs-eyebrow-champagne">
                    {lang === 'zh' ? '本地优先 · 科学真实' : 'LOCAL-FIRST · SCIENTIFIC'}
                  </div>
                  <div className="mt-1 text-[13px] font-medium text-on-surface">
                    {lang === 'zh' ? '真实声学证据驱动' : 'Grounded Acoustic Evidence'}
                  </div>
                </div>
                <Icon name="arrow_outward" className="text-[18px] text-silver-meta" />
              </figcaption>
            </figure>
          </div>
        </div>
      </section>

      {/* ============ 真实本地状态证据条 (零编造数字) ============ */}
      {/* ============ Real local-state evidence strip (zero fake numbers) ============ */}
      <section className="vs-strip grid grid-cols-2 sm:grid-cols-4">
        {evidenceCells.map((cell) => (
          <Link
            key={cell.label}
            to={cell.to}
            className="group px-4 py-4 transition-colors duration-150 hover:bg-graphite-elevated"
          >
            <div className="vs-eyebrow">{cell.label}</div>
            <div className="tabular-metrics mt-2 text-2xl font-medium text-on-surface">{cell.value}</div>
            <div className="mt-1 text-[11px] text-silver-meta">{cell.note}</div>
          </Link>
        ))}
      </section>

      {/* ============ 今日练习建议 (基于真实本地状态) ============ */}
      {/* ============ Today's grounded practice guidance ============ */}
      <section className="vs-panel border-l-2 border-l-champagne p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-3xl">
            <h2 className="vs-eyebrow vs-eyebrow-champagne">
              {lang === 'zh' ? '今日练习建议 · 基于真实本地状态' : "Today's Practice Guidance · Grounded"}
            </h2>
            <p className="mt-2 text-[13px] leading-relaxed text-on-surface-variant">{suggestion}</p>
          </div>
          <Link to="/maestro" className="btn-secondary shrink-0 text-xs">
            <Icon name="psychology" className="text-[16px]" />
            <span>{lang === 'zh' ? '打开 AI 音乐导师' : 'Open AI Maestro'}</span>
          </Link>
        </div>
      </section>

      {/* ============ 工作站索引: 发丝线行, 不做卡片网格 ============ */}
      {/* ============ Workstation index: hairline rows, no card grid ============ */}
      <section>
        <div className="mb-2 flex items-baseline justify-between">
          <h2 className="text-[17px] font-semibold text-on-surface">
            {lang === 'zh' ? '工作台入口' : 'Workstation Index'}
          </h2>
          <span className="text-xs text-silver-meta">
            {lang === 'zh' ? '全流程浏览器端可执行 · 无需登录' : 'Zero-login local execution'}
          </span>
        </div>
        <div className="grid grid-cols-1 gap-x-10 lg:grid-cols-2">
          {quickActions.map((act) => (
            <Link
              key={act.to}
              to={act.to}
              className="group flex items-start gap-4 border-t border-outline-variant/40 py-4 transition-colors duration-150 hover:bg-graphite-surface/40"
            >
              <span className="tabular-metrics pt-1 text-[11px] text-silver-meta">({act.index})</span>
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-graphite-surface text-primary">
                <Icon name={act.icon} className="text-[20px]" />
              </div>
              <div className="min-w-0 flex-1">
                <h3 className="text-[15px] font-semibold text-on-surface transition-colors duration-150 group-hover:text-primary">
                  {act.title}
                </h3>
                <p className="mt-0.5 text-xs leading-relaxed text-silver-meta">{act.desc}</p>
              </div>
              <Icon
                name="arrow_forward"
                className="mt-2 shrink-0 text-[16px] text-silver-meta transition-colors duration-150 group-hover:text-primary"
              />
            </Link>
          ))}
        </div>
      </section>

      {/* ============ 最近活动: 双列发丝线行 ============ */}
      {/* ============ Recent activity: two hairline-row columns ============ */}
      <section className="grid grid-cols-1 gap-x-10 gap-y-6 lg:grid-cols-2">
        {/* 最近创作与录音 */}
        {/* Recent audio library */}
        <div>
          <div className="mb-1 flex items-center justify-between border-t-2 border-outline-variant pt-3">
            <h2 className="text-[13px] font-semibold uppercase tracking-wide text-on-surface-variant">
              {lang === 'zh' ? '最近创作与录音' : 'Recent Tracks & Recordings'}
            </h2>
            <Link to="/studio" className="text-xs font-medium text-primary hover:underline">
              {lang === 'zh' ? '管理曲库 →' : 'Open Library →'}
            </Link>
          </div>
          {recentTracks.length === 0 ? (
            <div className="py-5">
              <p className="text-xs leading-relaxed text-silver-meta">
                {lang === 'zh'
                  ? '暂无保存的音轨。可在「练琴」录制真实音频，或在「创作」生成可下载的程序化 WAV 伴奏。'
                  : 'No tracks saved yet. Record in Practice or synthesize a procedural WAV backing track in AI Music Studio.'}
              </p>
              <div className="mt-3 flex gap-2">
                <Link to="/practice" className="btn-secondary text-xs">
                  {lang === 'zh' ? '去录音' : 'Record Take'}
                </Link>
                <Link to="/studio" className="btn-primary text-xs">
                  {lang === 'zh' ? '去创作' : 'Create Track'}
                </Link>
              </div>
            </div>
          ) : (
            <div>
              {recentTracks.map((tr) => (
                <div key={tr.id} className="vs-hairline-row">
                  <div className="min-w-0">
                    <div className="truncate text-[13px] font-semibold text-on-surface">{tr.title}</div>
                    <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                      {tr.sourceType === 'browser_procedural'
                        ? lang === 'zh'
                          ? '浏览器程序化合成'
                          : 'Browser Synth'
                        : tr.sourceType === 'recorded_take'
                          ? lang === 'zh'
                            ? '实测录音'
                            : 'Practice Recording'
                          : tr.folder}{' '}
                      · {tr.durationSec.toFixed(1)}s · {tr.bpm} BPM
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => playTrack(tr)}
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary-container text-on-primary-fixed transition-colors duration-150 hover:opacity-90"
                    title={lang === 'zh' ? '播放' : 'Play'}
                    data-testid="landing-track-play"
                  >
                    <Icon name="play_arrow" fill className="text-[18px]" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* 最近练琴记录与内置琴谱 */}
        {/* Recent practice & ready scores */}
        <div>
          <div className="mb-1 flex items-center justify-between border-t-2 border-outline-variant pt-3">
            <h2 className="text-[13px] font-semibold uppercase tracking-wide text-on-surface-variant">
              {lang === 'zh' ? '最近练琴与内置琴谱' : 'Recent Practice & Ready Scores'}
            </h2>
            <Link to="/scores" className="text-xs font-medium text-primary hover:underline">
              {lang === 'zh' ? '打开琴谱工坊 →' : 'Score Studio →'}
            </Link>
          </div>
          {recentPractice.length > 0 ? (
            <div>
              {recentPractice.map((rec) => (
                <Link
                  key={rec.id}
                  to={rec.analysisId ? `/analysis/${rec.analysisId}` : '/practice'}
                  className="vs-hairline-row transition-colors duration-150 hover:bg-graphite-surface/40"
                >
                  <div className="min-w-0">
                    <div className="truncate text-[13px] font-semibold text-on-surface">{rec.title}</div>
                    <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                      {rec.targetNote} ·{' '}
                      {rec.meanCentsError !== null
                        ? `${rec.meanCentsError > 0 ? '+' : ''}${rec.meanCentsError.toFixed(1)} c`
                        : '—'}{' '}
                      · {Math.round(rec.voicedRatio * 100)}% voiced
                    </div>
                  </div>
                  <Icon name="chevron_right" className="shrink-0 text-[18px] text-silver-meta" />
                </Link>
              ))}
            </div>
          ) : (
            <div>
              {BUILTIN_SCORES.slice(0, 3).map((sc) => (
                <Link
                  key={sc.id}
                  to="/scores"
                  onClick={() => setActiveScore(sc)}
                  className="vs-hairline-row transition-colors duration-150 hover:bg-graphite-surface/40"
                >
                  <div className="min-w-0">
                    <div className="truncate text-[13px] font-semibold text-on-surface">{sc.title}</div>
                    <div className="mt-0.5 text-[11px] text-silver-meta">
                      {sc.composer} · {sc.tempo_bpm} BPM · {sc.parts[0]?.events.length ?? 0} events
                    </div>
                  </div>
                  <span className="tabular-metrics shrink-0 text-[10px] uppercase tracking-wide text-silver-meta">
                    {sc.license}
                  </span>
                </Link>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
