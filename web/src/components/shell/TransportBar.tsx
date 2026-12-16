/**
 * TransportBar — 统一走带条(播放/停止/等宽时间显示, DESIGN.md Phase III)。
 * TransportBar — unified transport bar (play/stop + mono clock).
 *
 * 范围 (Scope): 纯展示组件 — 时间由调用方传入(真实音频/视频 currentTime),
 *   本组件不拥有媒体元素、不做任何轮询; 时间格式固定 MM:SS.d, 无数据显示
 *   “--:--.-”占同宽(DESIGN.md §3.2 等宽数字四条硬规则)。
 * Scope: presentational only — time comes from the caller's real media
 *   element; fixed-width MM:SS.d formatting, em-dash placeholder when idle.
 */
import { Icon } from '../Icon'
import './shell.css'

/** 固定位数时钟: MM:SS.d; 非法输入显示占位(同宽, 不抖动)。 */
/** Fixed-width clock: MM:SS.d; placeholder keeps the width stable. */
export function formatClock(sec: number | null | undefined): string {
  if (sec === null || sec === undefined || !Number.isFinite(sec) || sec < 0) return '--:--.-'
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  const d = Math.floor((sec * 10) % 10)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}.${d}`
}

export interface TransportBarProps {
  playing: boolean
  canPlay: boolean
  onPlayPause: () => void
  onStop?: () => void
  /** 当前播放头秒数(调用方从真实媒体元素读取) / playhead seconds from the real media element */
  timeSec?: number | null
  /** 时长秒数; 缺省显示 “--:--.-” / duration seconds, placeholder when unknown */
  durationSec?: number | null
  label?: string
}

export function TransportBar({ playing, canPlay, onPlayPause, onStop, timeSec, durationSec, label }: TransportBarProps) {
  return (
    <div className="vs-transport" data-testid="transport-bar" aria-label={label ?? 'Transport'}>
      <button
        type="button"
        className="vs-transport-btn"
        onClick={onPlayPause}
        disabled={!canPlay}
        aria-label={playing ? 'Pause' : 'Play'}
        data-testid="transport-playpause"
      >
        <Icon name={playing ? 'pause' : 'play_arrow'} className="text-[18px]" />
      </button>
      {onStop && (
        <button
          type="button"
          className="vs-transport-btn"
          onClick={onStop}
          disabled={!canPlay}
          aria-label="Stop"
          data-testid="transport-stop"
        >
          <Icon name="stop" className="text-[18px]" />
        </button>
      )}
      <span className="vs-transport-clock" data-testid="transport-clock">
        {formatClock(timeSec)}
        <span className="vs-transport-clock-unit"> / </span>
        {formatClock(durationSec ?? null)}
      </span>
    </div>
  )
}
