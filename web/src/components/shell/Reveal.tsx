/**
 * Reveal — 品牌页滚动渐显(IntersectionObserver, DESIGN.md §7 显现规范)。
 * Reveal — brand-page scroll reveal via IntersectionObserver.
 *
 * 范围 (Scope): 一次性 fade+rise 8px; 尊重 prefers-reduced-motion(token 归零
 *   + CSS 兜底); 无 IO 时(测试环境)3s 后直接显形, 不吞内容。
 * Scope: one-shot fade + 8px rise; honors prefers-reduced-motion (token zeroing
 *   plus CSS fallback); without IntersectionObserver it reveals after 3s so
 *   content is never swallowed (headless/CI safety).
 */
import { useEffect, useRef, useState } from 'react'
import './shell.css'

export function Reveal({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement | null>(null)
  const [shown, setShown] = useState(false)

  useEffect(() => {
    const el = ref.current
    if (!el || shown) return
    if (typeof IntersectionObserver === 'undefined') {
      const t = window.setTimeout(() => setShown(true), 3000)
      return () => window.clearTimeout(t)
    }
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setShown(true)
            io.disconnect()
          }
        }
      },
      { threshold: 0.08 },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [shown])

  return (
    <div ref={ref} className={`vs-reveal ${shown ? 'vs-reveal-in' : ''} ${className}`}>
      {children}
    </div>
  )
}
