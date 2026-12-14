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

  const modeBadge =
    runtimeMode === 'browser_local'
      ? {
          label: lang === 'zh' ? '浏览器本地模式 · 零配置即用' : 'Browser Local Mode · Zero-Config',
          dot: 'bg-primary-container',
        }
      : runtimeMode === 'self_hosted'
        ? {
            label: lang === 'zh' ? '自托管后端已连接' : 'Self-Hosted Backend Connected',
            dot: 'bg-emerald-400',
          }
        : {
            label: lang === 'zh' ? '自托管 + 可选云端模式' : 'Self-Hosted + Optional Cloud',
            dot: 'bg-amber-glow',
          }

  const quickActions = [
    {
      to: '/practice',
      icon: 'mic',
      title: lang === 'zh' ? '开始练琴与录制' : 'Record & Practice',
      desc:
        lang === 'zh'
          ? '小提琴 YIN 音准/揉弦、钢琴 Web MIDI、吉他指法与和弦'
          : 'Violin YIN pitch & vibrato, Piano Web MIDI, Guitar DP & chords',
      accent: 'text-primary',
    },
    {
      to: '/upload',
      icon: 'upload_file',
      title: lang === 'zh' ? '导入音频深度分析' : 'Analyze Audio File',
      desc:
        lang === 'zh'
          ? '本地解码 WAV/MP3，生成音分曲线并自动存入曲库'
          : 'Decode WAV/MP3 locally, inspect cents curve & save to library',
      accent: 'text-amber-glow',
    },
    {
      to: '/studio',
      icon: 'graphic_eq',
      title: lang === 'zh' ? 'AI 音乐创作工作站' : 'AI Music DAW Studio',
      desc:
        lang === 'zh'
          ? '三栏编曲、曲式结构、WAV/LRC/SRT/WebM 导出与 ACE-Step 队列'
          : '3-column DAW, song structure, WAV/LRC/SRT/WebM export & ACE-Step',
      accent: 'text-primary',
    },
    {
      to: '/scores',
      icon: 'music_note',
      title: lang === 'zh' ? '智能琴谱与跨乐器改编' : 'Smart Score Studio',
      desc:
        lang === 'zh'
          ? '交互式改谱、撤销/重做、MusicXML/MIDI 双向读写与修复'
          : 'Interactive editing, Undo/Redo, MusicXML/MIDI I/O & restoration',
      accent: 'text-amber-glow',
    },
  ]

  const latestExam = examAttempts[0] ?? null
  const recentTracks = tracks.slice(0, 4)
  const recentPractice = practiceRecords.slice(0, 4)

  const suggestion = latestEvidence
    ? lang === 'zh'
      ? `基于你最近的实测记录（${latestEvidence.source_label} · 目标音 ${latestEvidence.target_note} · 平均偏差 ${latestEvidence.mean_cents_error !== null ? `${latestEvidence.mean_cents_error > 0 ? '+' : ''}${latestEvidence.mean_cents_error.toFixed(1)}c` : '—'}）：建议先用空弦持续音做 5 分钟慢速长弓校准，再进入 AI 导师获取针对性练习处方。`
      : `Grounded in your latest take (${latestEvidence.source_label} · target ${latestEvidence.target_note} · mean ${latestEvidence.mean_cents_error !== null ? `${latestEvidence.mean_cents_error > 0 ? '+' : ''}${latestEvidence.mean_cents_error.toFixed(1)}c` : '—'}): start with 5 minutes of slow open-string drone calibration, then review targeted drills in AI Maestro.`
    : lang === 'zh'
      ? '尚未记录本地练习数据。推荐今日起步：打开「练琴」录制一段 6 秒空弦或 A 大调音阶，系统将在浏览器本地完成音准与揉弦测量，不会伪造任何历史记录。'
      : 'No practice data recorded yet. Suggested start: open Practice and record a 6-second open string or A major scale — measured locally in your browser with zero fabricated history.'

  return (
    <div className="space-y-8">
      {/* Editorial Flagship Hero */}
      <section className="studio-surface relative overflow-hidden rounded-2xl">
        <div className="grid grid-cols-1 lg:grid-cols-12">
          <div className="flex flex-col justify-between p-6 sm:p-8 lg:col-span-7">
            <div>
              <div className="mb-4 inline-flex items-center gap-2 rounded-md border border-outline-variant/50 bg-graphite-surface px-3 py-1 text-xs font-medium text-on-surface-variant">
                <span className={`h-2 w-2 rounded-full ${modeBadge.dot}`} />
                <span>{modeBadge.label}</span>
              </div>

              <h1 className="font-headline-lg text-3xl leading-[1.12] text-on-surface sm:text-4xl xl:text-[42px]">
                {lang === 'zh'
                  ? '专业级开源音乐智能工作站'
                  : 'Professional Open-Source Music Intelligence Studio'}
              </h1>

              <p className="mt-4 max-w-2xl text-sm leading-relaxed text-on-surface-variant sm:text-base">
                {lang === 'zh'
                  ? '集小提琴声学分析、钢琴 MIDI 伴练、吉他维特比指法、MusicIR 智能制谱、实时跟谱合奏、考级严谨自测与本地 AI 创作于一体。无需 API Key 即可完整运行浏览器本地模式，并无缝对接自托管 FastAPI 与 GPU 模型服务器。'
                  : 'Precision violin acoustics, Piano Web MIDI, Guitar Viterbi DP fingering, MusicIR score studio, causal live accompaniment, exact 150-point ABRSM self-checks, and local DAW production. Runs zero-config in your browser and scales seamlessly to self-hosted FastAPI + GPU servers.'}
              </p>
            </div>

            <div className="mt-6 flex flex-wrap gap-3">
              <Link to="/practice" className="btn-primary">
                <Icon name="graphic_eq" className="text-[18px]" />
                <span>{lang === 'zh' ? '进入练琴室' : 'Open Practice Room'}</span>
              </Link>
              <Link to="/studio" className="btn-amber">
                <Icon name="auto_awesome" className="text-[18px]" />
                <span>{lang === 'zh' ? 'AI 音乐创作' : 'Open Music DAW'}</span>
              </Link>
              <Link to="/models" className="btn-secondary">
                <Icon name="dns" className="text-[18px]" />
                <span>{lang === 'zh' ? '运行模式与模型中心' : 'Runtime & Model Hub'}</span>
              </Link>
            </div>
          </div>

          {/* Editorial Artwork */}
          <div className="relative min-h-[240px] border-t border-outline-variant/40 lg:col-span-5 lg:min-h-[340px] lg:border-l lg:border-t-0">
            <img
              src="/images/studio_violin_editorial.jpg"
              alt="ViolinSense AI Studio Classical Acoustic Violin"
              className="h-full w-full object-cover object-center"
            />
            <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/75 via-black/20 to-transparent" />
            <div className="absolute bottom-4 left-4 right-4 flex items-end justify-between gap-3 text-white">
              <div>
                <div className="text-[11px] font-medium uppercase tracking-widest text-amber-200/90">
                  {lang === 'zh' ? '本地优先 · 科学真实' : 'LOCAL-FIRST · SCIENTIFIC'}
                </div>
                <div className="font-headline-lg text-lg">
                  {lang === 'zh' ? '真实声学证据驱动' : 'Grounded Acoustic Evidence'}
                </div>
              </div>
              <Link
                to="/gallery"
                className="rounded-lg border border-white/25 bg-black/50 px-3 py-1.5 text-xs font-medium text-white backdrop-blur-sm transition-colors hover:bg-black/75"
              >
                {lang === 'zh' ? '查看参考样本 →' : 'Reference Samples →'}
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Real Studio Workspace Metrics (Zero Fake Numbers) */}
      <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Link to="/studio" className="studio-surface rounded-xl p-4 transition-colors hover:border-primary-container/50">
          <div className="flex items-center justify-between text-silver-meta">
            <span className="text-xs font-medium">{lang === 'zh' ? '本地曲库音轨' : 'Library Tracks'}</span>
            <Icon name="library_music" className="text-[18px] text-primary" />
          </div>
          <div className="tabular-metrics mt-2 text-2xl font-semibold text-on-surface">{tracks.length}</div>
          <div className="mt-1 text-[11px] text-silver-meta">
            {tracks.length === 0
              ? lang === 'zh'
                ? '录制或合成后自动保存'
                : 'Saved via IndexedDB'
              : lang === 'zh'
                ? '可由底部播放器全局播放'
                : 'Ready in Global Player'}
          </div>
        </Link>

        <Link to="/practice" className="studio-surface rounded-xl p-4 transition-colors hover:border-primary-container/50">
          <div className="flex items-center justify-between text-silver-meta">
            <span className="text-xs font-medium">{lang === 'zh' ? '实测练琴记录' : 'Practice Takes'}</span>
            <Icon name="insights" className="text-[18px] text-amber-glow" />
          </div>
          <div className="tabular-metrics mt-2 text-2xl font-semibold text-on-surface">{practiceRecords.length}</div>
          <div className="mt-1 text-[11px] text-silver-meta">
            {practiceRecords.length === 0
              ? lang === 'zh'
                ? '暂无虚假模拟记录'
                : 'Zero fabricated history'
              : lang === 'zh'
                ? `最近：${practiceRecords[0].targetNote}`
                : `Latest: ${practiceRecords[0].targetNote}`}
          </div>
        </Link>

        <Link to="/scores" className="studio-surface rounded-xl p-4 transition-colors hover:border-primary-container/50">
          <div className="flex items-center justify-between text-silver-meta">
            <span className="text-xs font-medium">{lang === 'zh' ? '我的琴谱库' : 'My Scores'}</span>
            <Icon name="description" className="text-[18px] text-primary" />
          </div>
          <div className="tabular-metrics mt-2 text-2xl font-semibold text-on-surface">
            {savedScores.length + BUILTIN_SCORES.length}
          </div>
          <div className="mt-1 text-[11px] text-silver-meta">
            {lang === 'zh'
              ? `${BUILTIN_SCORES.length} 内置 + ${savedScores.length} 已保存`
              : `${BUILTIN_SCORES.length} built-in + ${savedScores.length} saved`}
          </div>
        </Link>

        <Link to="/exams" className="studio-surface rounded-xl p-4 transition-colors hover:border-primary-container/50">
          <div className="flex items-center justify-between text-silver-meta">
            <span className="text-xs font-medium">{lang === 'zh' ? '考级自测进度' : 'Exam Self-Check'}</span>
            <Icon name="school" className="text-[18px] text-amber-glow" />
          </div>
          <div className="tabular-metrics mt-2 text-2xl font-semibold text-on-surface">
            {latestExam ? `${latestExam.scoredPoints}/${latestExam.possiblePoints}` : '— / 150'}
          </div>
          <div className="mt-1 text-[11px] text-silver-meta">
            {latestExam
              ? `Grade ${latestExam.grade} · ${latestExam.band}`
              : lang === 'zh'
                ? '尚未提交考级模拟'
                : 'No attempt recorded yet'}
          </div>
        </Link>
      </section>

      {/* Grounded Today's Practice Recommendation */}
      <section className="studio-surface rounded-xl border-l-4 border-l-amber-glow p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-amber-glow/15 text-amber-glow">
              <Icon name="tips_and_updates" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-on-surface">
                {lang === 'zh' ? '今日练习建议（基于真实本地状态）' : "Today's Practice Guidance (Grounded)"}
              </h2>
              <p className="mt-1 text-xs leading-relaxed text-on-surface-variant">{suggestion}</p>
            </div>
          </div>
          <Link to="/maestro" className="btn-secondary shrink-0 text-xs">
            <Icon name="psychology" className="text-[16px]" />
            <span>{lang === 'zh' ? '打开 AI 音乐导师' : 'Open AI Maestro'}</span>
          </Link>
        </div>
      </section>

      {/* Quick Studio Actions */}
      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-on-surface">
            {lang === 'zh' ? '快速入口' : 'Quick Studio Launch'}
          </h2>
          <span className="text-xs text-silver-meta">
            {lang === 'zh' ? '全流程浏览器端可执行 · 无需登录' : 'Zero-login local execution'}
          </span>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {quickActions.map((act) => (
            <Link
              key={act.to}
              to={act.to}
              className="studio-surface group flex flex-col justify-between rounded-xl p-4 transition-all hover:border-primary-container/50 hover:shadow-card"
            >
              <div>
                <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-lg bg-graphite-surface">
                  <Icon name={act.icon} className={`text-[22px] ${act.accent}`} />
                </div>
                <h3 className="text-sm font-semibold text-on-surface group-hover:text-primary">
                  {act.title}
                </h3>
                <p className="mt-1 text-xs leading-relaxed text-silver-meta">{act.desc}</p>
              </div>
              <div className="mt-4 flex items-center gap-1 text-xs font-medium text-primary">
                <span>{lang === 'zh' ? '立即打开' : 'Launch'}</span>
                <Icon name="arrow_forward" className="text-[14px]" />
              </div>
            </Link>
          ))}
        </div>
      </section>

      {/* Two-column Real Activity Panels: Recent Tracks & Recent Practice / Scores */}
      <section className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* Recent Audio Library */}
        <div className="studio-surface rounded-xl p-5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-on-surface">
              {lang === 'zh' ? '最近创作与录音' : 'Recent Tracks & Recordings'}
            </h2>
            <Link to="/studio" className="text-xs font-medium text-primary hover:underline">
              {lang === 'zh' ? '管理曲库 →' : 'Open Library →'}
            </Link>
          </div>
          {recentTracks.length === 0 ? (
            <div className="studio-inset rounded-lg p-6 text-center">
              <Icon name="library_music" className="mx-auto text-[28px] text-silver-meta/60" />
              <p className="mt-2 text-xs text-silver-meta">
                {lang === 'zh'
                  ? '暂无保存的音轨。可在「练琴」录制真实音频，或在「创作」生成可下载的程序化 WAV 伴奏。'
                  : 'No tracks saved yet. Record in Practice or synthesize a procedural WAV backing track in AI Music Studio.'}
              </p>
              <div className="mt-3 flex justify-center gap-2">
                <Link to="/practice" className="btn-secondary text-xs">
                  {lang === 'zh' ? '去录音' : 'Record Take'}
                </Link>
                <Link to="/studio" className="btn-primary text-xs">
                  {lang === 'zh' ? '去创作' : 'Create Track'}
                </Link>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              {recentTracks.map((tr) => (
                <div
                  key={tr.id}
                  className="studio-inset flex items-center justify-between gap-3 rounded-lg px-3 py-2.5"
                >
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold text-on-surface">{tr.title}</div>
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
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary-container text-on-primary-fixed hover:bg-primary"
                    title={lang === 'zh' ? '播放' : 'Play'}
                  >
                    <Icon name="play_arrow" fill className="text-[18px]" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Recent Practice & Quick Scores */}
        <div className="studio-surface rounded-xl p-5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-on-surface">
              {lang === 'zh' ? '最近练琴记录与内置琴谱' : 'Recent Practice & Ready Scores'}
            </h2>
            <Link to="/scores" className="text-xs font-medium text-primary hover:underline">
              {lang === 'zh' ? '打开琴谱工坊 →' : 'Score Studio →'}
            </Link>
          </div>
          {recentPractice.length > 0 ? (
            <div className="space-y-2">
              {recentPractice.map((rec) => (
                <Link
                  key={rec.id}
                  to={rec.analysisId ? `/analysis/${rec.analysisId}` : '/practice'}
                  className="studio-inset flex items-center justify-between gap-3 rounded-lg px-3 py-2.5 transition-colors hover:border-primary-container/50"
                >
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold text-on-surface">{rec.title}</div>
                    <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                      {rec.targetNote} ·{' '}
                      {rec.meanCentsError !== null
                        ? `${rec.meanCentsError > 0 ? '+' : ''}${rec.meanCentsError.toFixed(1)} c`
                        : '—'}{' '}
                      · {Math.round(rec.voicedRatio * 100)}% voiced
                    </div>
                  </div>
                  <Icon name="chevron_right" className="text-[18px] text-silver-meta" />
                </Link>
              ))}
            </div>
          ) : (
            <div className="space-y-2">
              {BUILTIN_SCORES.slice(0, 3).map((sc) => (
                <Link
                  key={sc.id}
                  to="/scores"
                  onClick={() => setActiveScore(sc)}
                  className="studio-inset flex items-center justify-between gap-3 rounded-lg px-3 py-2.5 transition-colors hover:border-primary-container/50"
                >
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold text-on-surface">{sc.title}</div>
                    <div className="mt-0.5 text-[11px] text-silver-meta">
                      {sc.composer} · {sc.tempo_bpm} BPM · {sc.parts[0]?.events.length ?? 0} events
                    </div>
                  </div>
                  <span className="shrink-0 rounded bg-graphite-surface px-2 py-0.5 text-[10px] font-medium text-primary">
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
