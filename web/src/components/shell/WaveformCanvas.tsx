/**
 * WaveformCanvas — canvas 波形渲染(发丝网格 + 播放头, DESIGN.md Phase III)。
 * WaveformCanvas — canvas waveform with hairline grid + playhead.
 *
 * 范围 (Scope): 纯 canvas 绘制, 无第三方库; 峰值序列由调用方传入
 *   (真实解码/分析产物), 颜色在绘制时读取 --vs-* token(双主题自适应);
 *   playheadRatio ∈ [0,1] 由调用方从真实媒体元素 currentTime 换算。
 * Scope: canvas-only drawing; peak series come from the caller (real decoded
 *   audio); colors are read from the --vs-* tokens at draw time; the playhead
 *   ratio is computed by the caller from the real media element's clock.
 */
import { useEffect, useRef } from 'react'
import './shell.css'

export interface WaveformCanvasProps {
  /** 归一化峰值(0..1, 真实音频提取) / normalized peaks from real audio */
  peaks: number[]
  /** 播放头位置(0..1); null = 不画 / playhead ratio; null = hidden */
  playheadRatio?: number | null
  onSeekRatio?: (ratio: number) => void
  height?: number
  label?: string
}

function tokenColor(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}

export function WaveformCanvas({ peaks, playheadRatio = null, onSeekRatio, height = 64, label }: WaveformCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const draw = () => {
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      const dpr = window.devicePixelRatio || 1
      const w = canvas.clientWidth || 320
      const h = canvas.clientHeight || height
      const pw = Math.max(1, Math.round(w * dpr))
      const ph = Math.max(1, Math.round(h * dpr))
      if (canvas.width !== pw || canvas.height !== ph) {
        canvas.width = pw
        canvas.height = ph
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, w, h)

      // 发丝网格: 10 等分, 1px --vs-border 色(灰=结构, 去饱和后层级不变)
      // Hairline grid: 10 divisions at --vs-border (structure lives in grayscale)
      const gridColor = tokenColor('--vs-border', 'rgba(128,128,128,0.15)')
      ctx.strokeStyle = gridColor
      ctx.lineWidth = 1
      for (let i = 1; i < 10; i++) {
        const x = Math.round((i / 10) * w) + 0.5
        ctx.beginPath()
        ctx.moveTo(x, 0)
        ctx.lineTo(x, h)
        ctx.stroke()
      }

      const barColor = tokenColor('--vs-teal', '#84B7B5')
      const mid = h / 2
      const n = peaks.length
      if (n > 0) {
        const gap = 1
        const barW = Math.max(1, w / n - gap)
        for (let i = 0; i < n; i++) {
          const v = Math.max(0, Math.min(1, peaks[i]))
          const bh = Math.max(1, v * (h - 4))
          const x = i * (w / n)
          ctx.fillStyle = barColor
          ctx.fillRect(x + gap / 2, mid - bh / 2, barW, bh)
        }
      } else {
        // 空态: 井底中线一条发丝线, 不伪造波形。
        // Empty state: a single hairline mid-line — never a fabricated wave.
        ctx.strokeStyle = gridColor
        ctx.beginPath()
        ctx.moveTo(0, Math.round(mid) + 0.5)
        ctx.lineTo(w, Math.round(mid) + 0.5)
        ctx.stroke()
      }

      if (playheadRatio !== null && Number.isFinite(playheadRatio)) {
        const x = Math.round(Math.max(0, Math.min(1, playheadRatio)) * w) + 0.5
        ctx.strokeStyle = tokenColor('--vs-live', '#EAE5D9')
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(x, 0)
        ctx.lineTo(x, h)
        ctx.stroke()
      }
    }
    draw()
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(draw) : null
    if (ro && canvas.parentElement) ro.observe(canvas.parentElement)
    return () => ro?.disconnect()
  }, [peaks, playheadRatio, height])

  return (
    <canvas
      ref={canvasRef}
      className="vs-well w-full"
      style={{ height, display: 'block' }}
      data-testid="waveform-canvas"
      role="img"
      aria-label={label ?? 'Waveform'}
      onClick={
        onSeekRatio
          ? (e) => {
              const rect = e.currentTarget.getBoundingClientRect()
              if (rect.width > 0) onSeekRatio((e.clientX - rect.left) / rect.width)
            }
          : undefined
      }
    />
  )
}
