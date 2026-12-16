/**
 * useHotkeys — 工作站键盘快捷键 hook(DESIGN.md Phase III)。
 * useHotkeys — workstation keyboard shortcut hook.
 *
 * 范围 (Scope): 纯前端窗口级 keydown 监听; 打字目标(input/textarea/select、
 *   contentEditable、带 role=textbox 的元素)一律跳过, 不干扰表单与命令面板
 *   自身的输入; 组合键(Shift/Ctrl/Meta)按字面匹配。
 * Scope: window-level keydown listener only; typing targets are skipped so
 *   form inputs and the command palette's own field are never hijacked.
 */
import { useEffect, useRef } from 'react'

export interface HotkeySpec {
  key: string
  shift?: boolean
  ctrl?: boolean
  meta?: boolean
}

export function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || typeof el.tagName !== 'string') return false
  const tag = el.tagName.toUpperCase()
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (el.isContentEditable) return true
  return el.getAttribute?.('role') === 'textbox'
}

function matches(ev: KeyboardEvent, spec: HotkeySpec): boolean {
  if (ev.key !== spec.key) return false
  if (Boolean(spec.shift) !== ev.shiftKey) return false
  if (Boolean(spec.ctrl) !== ev.ctrlKey) return false
  if (Boolean(spec.meta) !== ev.metaKey) return false
  return true
}

/**
 * 注册一组快捷键。handlers 在渲染期通过 ref 读取, 不因回调变化重挂监听。
 * Handlers are read through a ref so the listener never re-subscribes.
 */
export function useHotkeys(specs: HotkeySpec[], handlers: Array<() => void>): void {
  const handlersRef = useRef(handlers)
  handlersRef.current = handlers
  const specsKey = JSON.stringify(specs)

  useEffect(() => {
    const parsed: HotkeySpec[] = JSON.parse(specsKey) as HotkeySpec[]
    function onKey(ev: KeyboardEvent): void {
      if (ev.defaultPrevented) return
      // 打字目标不劫持(空格在输入框里仍是普通字符)。
      // Typing targets keep their native space/keys.
      if (isTypingTarget(ev.target)) return
      for (let i = 0; i < parsed.length; i++) {
        if (matches(ev, parsed[i])) {
          ev.preventDefault()
          handlersRef.current[i]?.()
          return
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [specsKey])
}
