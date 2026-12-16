/**
 * ResizableSplit — 轻量可调尺寸双栏(DAW 工作台, DESIGN.md Phase III)。
 * ResizableSplit — lightweight resizable two-pane split for DAW workspaces.
 *
 * 范围 (Scope): 纯 CSS/pointer 拖拽实现, 无第三方库; 拖柄键盘可达
 *   (role=separator + ←/→ 调宽); 百分比状态在组件内, 不写 localStorage。
 * Scope: pointer-drag only, no dependencies; the handle is a keyboard
 *   reachable separator (aria + arrow keys); percentage is local state.
 *
 * 集成修正(主代理, R5): 页面传入的 responsive prop 此前未在 Props 类型
 * 声明(tsc TS2322, 作业 51477216 实证)且 <1280px 纵向堆叠未实现 — 现在
 * responsive=true 时窄视口(matchMedia)真实切换为纵向堆叠: 拖柄转横向、
 * 拖拽改 Y 轴、aria-orientation 同步更新。
 * Integration fix (main agent, R5): the `responsive` prop pages pass was
 * undeclared (TS2322, job 51477216) and the <1280px stacking was never
 * implemented — responsive=true now really stacks on narrow viewports via
 * matchMedia: horizontal handle, Y-axis drag, synced aria-orientation.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import './shell.css'

export interface ResizableSplitProps {
  left: React.ReactNode
  right: React.ReactNode
  /** 初始左栏宽度百分比 / initial left-pane width in percent */
  initialPct?: number
  minPct?: number
  maxPct?: number
  ariaLabel?: string
  /** true 时 <1280px 视口自动纵向堆叠 / auto-stack vertically below 1280px */
  responsive?: boolean
}

/** 纵向堆叠断点, 与 shell.css 的 vs-split-stacked 保持一致。
 *  Stacking breakpoint, kept in sync with .vs-split-stacked in shell.css. */
const STACK_MQ = '(max-width: 1279px)'

export function ResizableSplit({ left, right, initialPct = 32, minPct = 18, maxPct = 60, ariaLabel, responsive = false }: ResizableSplitProps) {
  const [pct, setPct] = useState(initialPct)
  const [dragging, setDragging] = useState(false)
  const [stacked, setStacked] = useState(
    () => responsive && typeof window !== 'undefined' && window.matchMedia(STACK_MQ).matches,
  )
  const rootRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!responsive || typeof window === 'undefined') return
    const mq = window.matchMedia(STACK_MQ)
    const sync = () => setStacked(mq.matches)
    sync()
    mq.addEventListener('change', sync)
    return () => mq.removeEventListener('change', sync)
  }, [responsive])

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
      // 堆叠模式拖拽沿 Y 轴换算(纵向布局左栏在上, 百分比即高度)。
      // In stacked mode the drag maps along the Y axis (top pane = pct).
      const move = (e: PointerEvent) => {
        const rect = root.getBoundingClientRect()
        if (rect.width <= 0 && rect.height <= 0) return
        if (stacked) {
          if (rect.height <= 0) return
          setPct(clamp(((e.clientY - rect.top) / rect.height) * 100))
        } else {
          if (rect.width <= 0) return
          setPct(clamp(((e.clientX - rect.left) / rect.width) * 100))
        }
      }
      const up = () => {
        setDragging(false)
        window.removeEventListener('pointermove', move)
        window.removeEventListener('pointerup', up)
      }
      window.addEventListener('pointermove', move)
      window.addEventListener('pointerup', up)
    },
    [clamp, stacked],
  )

  return (
    <div
      className={`vs-split ${responsive && stacked ? 'vs-split-stacked' : ''}`}
      ref={rootRef}
      data-testid="resizable-split"
      aria-label={ariaLabel}
    >
      <div
        className="vs-split-pane basis-full"
        style={stacked ? undefined : { flex: `0 0 ${pct}%` }}
      >
        {left}
      </div>
      <button
        type="button"
        role="separator"
        aria-orientation={stacked ? 'horizontal' : 'vertical'}
        aria-valuenow={Math.round(pct)}
        aria-valuemin={minPct}
        aria-valuemax={maxPct}
        aria-label={ariaLabel ? `${ariaLabel} resize handle` : 'Resize panels'}
        data-testid="resizable-handle"
        className={`vs-split-handle ${dragging ? 'vs-split-handle-active' : ''}`}
        onPointerDown={onPointerDown}
        onDoubleClick={() => setPct(initialPct)}
        onKeyDown={(e) => {
          const dec = stacked ? 'ArrowUp' : 'ArrowLeft'
          const inc = stacked ? 'ArrowDown' : 'ArrowRight'
          if (e.key === dec) {
            e.preventDefault()
            setPct((p) => clamp(p - 2))
          } else if (e.key === inc) {
            e.preventDefault()
            setPct((p) => clamp(p + 2))
          }
        }}
      />
      <div className="vs-split-pane flex-1">{right}</div>
    </div>
  )
}
