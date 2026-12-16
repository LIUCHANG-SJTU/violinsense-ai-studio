import { useState } from 'react'
import { useI18n } from '../i18n'
import { useStudio } from '../lib/studioStore'
import { Icon } from './Icon'

function fmtTime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return '0:00'
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${m}:${String(s).padStart(2, '0')}`
}

/**
 * Persistent bottom audio player shared across all ViolinSense pages.
 * Renders real seekable waveform progress, playback speed, loop, volume,
 * queue drawer, lyrics drawer, favorite, and real WAV/audio download.
 */
export function GlobalPlayerBar() {
  const { lang } = useI18n()
  const {
    currentTrack,
    tracks,
    isPlaying,
    currentTime,
    duration,
    volume,
    playbackRate,
    loopTrack,
    playTrack,
    togglePlay,
    seekTo,
    setVolume,
    setPlaybackRate,
    toggleLoop,
    nextTrack,
    prevTrack,
    toggleTrackFavorite,
  } = useStudio()

  const [drawer, setDrawer] = useState<'none' | 'queue' | 'lyrics'>('none')

  if (!currentTrack && tracks.length === 0) {
    return null
  }

  const active = currentTrack ?? tracks[0]
  const progress = duration > 0 ? Math.min(1, currentTime / duration) : 0

  const downloadActive = () => {
    if (!active?.audioBlob) return
    const url = URL.createObjectURL(active.audioBlob)
    const a = document.createElement('a')
    a.href = url
    const ext = active.mimeType.includes('wav') ? 'wav' : 'audio'
    a.download = `${active.title.replace(/[^a-zA-Z0-9_-]+/g, '_')}.${ext}`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="fixed inset-x-0 bottom-0 z-40 border-t border-outline-variant/45 bg-graphite-surface shadow-[var(--vs-shadow-overlay)]">
      {/* Popover Queue / Lyrics Drawer */}
      {drawer !== 'none' && (
        <div className="mx-auto max-w-[1280px] border-b border-outline-variant/45 px-4 py-3 text-xs">
          <div className="mb-2 flex items-center justify-between">
            <span className="font-semibold text-on-surface">
              {drawer === 'queue'
                ? lang === 'zh'
                  ? `播放队列 (${tracks.length})`
                  : `Playback Queue (${tracks.length})`
                : lang === 'zh'
                  ? `歌词与结构 · ${active.title}`
                  : `Lyrics & Structure · ${active.title}`}
            </span>
            <button
              type="button"
              onClick={() => setDrawer('none')}
              className="text-silver-meta hover:text-on-surface"
            >
              <Icon name="close" className="text-[16px]" />
            </button>
          </div>
          {drawer === 'queue' ? (
            <div className="max-h-40 space-y-1 overflow-y-auto">
              {tracks.map((tr) => (
                <button
                  key={tr.id}
                  type="button"
                  onClick={() => playTrack(tr)}
                  className={`flex w-full items-center justify-between rounded px-2.5 py-1.5 text-left transition-colors ${
                    tr.id === active.id
                      ? 'bg-primary-container/15 text-primary'
                      : 'text-on-surface-variant hover:bg-graphite-elevated/60'
                  }`}
                >
                  <span className="truncate font-medium">{tr.title}</span>
                  <span className="tabular-metrics text-[11px] text-silver-meta">
                    {tr.bpm} BPM · {fmtTime(tr.durationSec)}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap font-body-md text-xs leading-relaxed text-on-surface-variant">
              {active.lyrics?.trim() ||
                (lang === 'zh' ? '该作品为纯音乐，无歌词。' : 'Instrumental track — no lyrics attached.')}
            </pre>
          )}
        </div>
      )}

      <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-3 px-4 lg:px-6">
        {/* Track Info */}
        <div className="flex min-w-0 items-center gap-3 sm:w-64">
          <img
            src={active.coverUrl || '/images/studio_violin_editorial.jpg'}
            alt={active.title}
            className="h-10 w-10 shrink-0 rounded-md object-cover border border-outline-variant/45"
          />
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold text-on-surface">{active.title}</div>
            <div className="tabular-metrics truncate text-[11px] text-silver-meta">
              {active.musicKey} · {active.bpm} BPM
            </div>
          </div>
          <button
            type="button"
            onClick={() => void toggleTrackFavorite(active.id)}
            aria-label="Favorite"
            className={`shrink-0 transition-colors ${
              active.favorite ? 'text-secondary' : 'text-silver-meta hover:text-on-surface'
            }`}
          >
            <Icon name="favorite" fill={active.favorite} className="text-[18px]" />
          </button>
        </div>

        {/* Transport & Waveform Scrub */}
        <div className="flex flex-1 flex-col items-center gap-1 max-w-xl">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={prevTrack}
              aria-label="Previous"
              className="rounded p-1 text-silver-meta hover:text-on-surface"
            >
              <Icon name="skip_previous" className="text-[19px]" />
            </button>
            <button
              type="button"
              onClick={() => (currentTrack ? togglePlay() : playTrack(active))}
              aria-label={isPlaying ? 'Pause' : 'Play'}
              className="flex h-8 w-8 items-center justify-center rounded-full bg-primary-container text-on-primary-fixed hover:opacity-90"
            >
              <Icon name={isPlaying ? 'pause' : 'play_arrow'} fill className="text-[20px]" />
            </button>
            <button
              type="button"
              onClick={nextTrack}
              aria-label="Next"
              className="rounded p-1 text-silver-meta hover:text-on-surface"
            >
              <Icon name="skip_next" className="text-[19px]" />
            </button>
            <button
              type="button"
              onClick={toggleLoop}
              aria-label="Loop"
              className={`rounded p-1 ${loopTrack ? 'text-primary' : 'text-silver-meta hover:text-on-surface'}`}
            >
              <Icon name="repeat" className="text-[17px]" />
            </button>
          </div>

          <div className="flex w-full items-center gap-2">
            <span className="tabular-metrics w-9 text-right text-[10px] text-silver-meta">
              {fmtTime(currentTime)}
            </span>
            <button
              type="button"
              aria-label="Seek timeline"
              onClick={(e) => {
                const rect = e.currentTarget.getBoundingClientRect()
                const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
                seekTo(ratio * (duration || active.durationSec))
              }}
              className="flex h-5 flex-1 items-end gap-[2px] overflow-hidden rounded px-0.5"
            >
              {(active.waveform?.length ? active.waveform : new Array(40).fill(35)).map((h, i, arr) => (
                <span
                  key={i}
                  className="flex-1 rounded-t-sm transition-colors"
                  style={{
                    height: `${Math.max(18, h)}%`,
                    backgroundColor:
                      i / arr.length <= progress ? 'var(--vs-teal)' : 'var(--vs-border-strong)',
                  }}
                />
              ))}
            </button>
            <span className="tabular-metrics w-9 text-[10px] text-silver-meta">
              {fmtTime(duration || active.durationSec)}
            </span>
          </div>
        </div>

        {/* Speed, Volume, Drawers, Download */}
        <div className="hidden items-center gap-2 md:flex">
          <select
            value={playbackRate}
            onChange={(e) => setPlaybackRate(Number(e.target.value))}
            aria-label="Playback speed"
            className="tabular-metrics rounded border border-outline-variant/50 bg-transparent px-1.5 py-1 text-[11px] text-on-surface-variant"
          >
            <option value={0.5}>0.5×</option>
            <option value={0.75}>0.75×</option>
            <option value={1}>1.0×</option>
            <option value={1.25}>1.25×</option>
            <option value={1.5}>1.5×</option>
          </select>

          <div className="flex items-center gap-1">
            <Icon name="volume_up" className="text-[16px] text-silver-meta" />
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={volume}
              onChange={(e) => setVolume(Number(e.target.value))}
              className="w-16 accent-primary-container"
              aria-label="Volume"
            />
          </div>

          <button
            type="button"
            onClick={() => setDrawer((d) => (d === 'lyrics' ? 'none' : 'lyrics'))}
            className={`rounded p-1.5 ${drawer === 'lyrics' ? 'text-primary' : 'text-silver-meta hover:text-on-surface'}`}
            title={lang === 'zh' ? '歌词' : 'Lyrics'}
          >
            <Icon name="lyrics" className="text-[18px]" />
          </button>
          <button
            type="button"
            onClick={() => setDrawer((d) => (d === 'queue' ? 'none' : 'queue'))}
            className={`rounded p-1.5 ${drawer === 'queue' ? 'text-primary' : 'text-silver-meta hover:text-on-surface'}`}
            title={lang === 'zh' ? '播放队列' : 'Queue'}
          >
            <Icon name="queue_music" className="text-[18px]" />
          </button>
          <button
            type="button"
            onClick={downloadActive}
            disabled={!active.audioBlob}
            className="rounded p-1.5 text-silver-meta hover:text-on-surface disabled:opacity-30"
            title={lang === 'zh' ? '下载音频' : 'Download Audio'}
          >
            <Icon name="download" className="text-[18px]" />
          </button>
        </div>
      </div>
    </div>
  )
}
