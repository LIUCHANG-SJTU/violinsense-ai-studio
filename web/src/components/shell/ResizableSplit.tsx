/**
 * ResizableSplit — 轻量可调尺寸双栏(DAW 工作台, DESIGN.md Phase III)。
 * ResizableSplit — lightweight resizable two-pane split for DAW workspaces.
 *
 * 范围 (Scope): 纯 CSS/pointer 拖拽实现, 无第三方库; 拖柄键盘可达
 *   (role=separator + ←/→ 调宽); 百分比状态在组件内, 不写 localStorage。
 * Scope: pointer-drag only, no dependencies; the handle is a keyboard
 *   reachable separator (aria + arrow keys); percentage is local state.
 */
import { useCallback, useRef, useState } from 'react'
import './shell.css'

export interface ResizableSplitProps {
  left: React.ReactNode
  right: React.ReactNode
  /** 初始左栏宽度百分比 / initial left-pane width in percent */
  initialPct?: number
  minPct?: number
  maxPct?: number
  ariaLabel?: string
}

export function ResizableSplit({ left, right, initialPct = 32, minPct = 18, maxPct = 60, ariaLabel }: ResizableSplitProps) {
  const [pct, setPct] = useState(initialPct)
  const [dragging, setDragging] = useState(false)
  const rootRef = useRef<HTMLDivElement | null>(null)

  const clamp = useCallback(
    (v: number) => Math.max(minPct, Math.min(maxPct, v)),
    [minPct, maxPct],
  )

  const onPointerDown = useCallback(
    (ev: React.PointerEvent<HTMLButtonElement>) => {
      ev.preventDefault()
      const root = rootRef.current
      if (!root) return
      setDragging(true)
      ev.currentTarget.setPointerCapture(ev.pointerId)
      const move = (e: PointerEvent) => {
        const rect = root.getBoundingClientRect()
        if (rect.width <= 0) return
        setPct(clamp(((e.clientX - rect.left) / rect.width) * 100))
      }
      const up = () => {
        setDragging(false)
        window.removeEventListener('pointermove', move)
        window.removeEventListener('pointerup', up)
      }
      window.addEventListener('pointermove', move)
      window.addEventListener('pointerup', up)
    },
    [clamp],
  )

  return (
    <div className="vs-split" ref={rootRef} data-testid="resizable-split" aria-label={ariaLabel}>
      <div className="vs-split-pane basis-full" style={{ flex: `0 0 ${pct}%` }}>
        {left}
      </div>
      <button
        type="button"
        role="separator"
        aria-orientation="vertical"
        aria-valuenow={Math.round(pct)}
        aria-valuemin={minPct}
        aria-valuemax={maxPct}
        aria-label={ariaLabel ? `${ariaLabel} resize handle` : 'Resize panels'}
        data-testid="resizable-handle"
        className={`vs-split-handle ${dragging ? 'vs-split-handle-active' : ''}`}
        onPointerDown={onPointerDown}
        onDoubleClick={() => setPct(initialPct)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowLeft') {
            e.preventDefault()
            setPct((p) => clamp(p - 2))
          } else if (e.key === 'ArrowRight') {
            e.preventDefault()
            setPct((p) => clamp(p + 2))
          }
        }}
      />
      <div className="vs-split-pane flex-1">{right}</div>
    </div>
  )
}
