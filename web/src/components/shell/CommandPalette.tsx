/**
 * CommandPalette — 页内命令面板(Ctrl+K, 纯前端, DESIGN.md Phase III)。
 * CommandPalette — in-page command palette (Ctrl+K, pure frontend).
 *
 * 范围 (Scope): 只索引调用方传入的本页动作与路由跳转, 不做任何网络请求;
 *   键盘可达(↑/↓/Enter/Esc + aria dialog/listbox), 打开时锁焦点、关闭归还焦点。
 * Scope: indexes only the actions handed in by the page; no network calls;
 *   fully keyboard navigable with dialog/listbox semantics and focus restore.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../Icon'
import './shell.css'

export interface CommandItem {
  id: string
  label: string
  /** 右侧等宽提示(快捷键或分组名) / mono hint (shortcut or section name) */
  hint?: string
  run: () => void
}

export function CommandPalette({ commands, kbdHint = 'Ctrl K' }: { commands: CommandItem[]; kbdHint?: string }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const restoreRef = useRef<HTMLElement | null>(null)

  // Ctrl/Cmd+K 打开(面板自身监听, 不走 useHotkeys 的打字目标过滤 —
  // 但 Ctrl+K 在输入框内也应生效, 故单独挂监听)。
  // Ctrl/Cmd+K opens the palette; handled with its own listener because the
  // shortcut must work even while focus sits in an input.
  useEffect(() => {
    function onKey(ev: KeyboardEvent): void {
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') {
        ev.preventDefault()
        setOpen((v) => !v)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return commands
    return commands.filter((c) => `${c.label} ${c.hint ?? ''}`.toLowerCase().includes(q))
  }, [commands, query])

  // 打开: 记录触发焦点 → 锁定到输入框; 关闭: 归还焦点并清查询。
  // Open: stash focus target -> lock to the input; close: restore + reset.
  useEffect(() => {
    if (!open) return
    restoreRef.current = document.activeElement as HTMLElement | null
    setQuery('')
    setActive(0)
    const t = window.setTimeout(() => inputRef.current?.focus(), 0)
    function onKey(ev: KeyboardEvent): void {
      if (ev.key === 'Escape') {
        ev.preventDefault()
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.clearTimeout(t)
      window.removeEventListener('keydown', onKey)
      restoreRef.current?.focus?.()
    }
  }, [open])

  function runItem(item: CommandItem | undefined): void {
    if (!item) return
    setOpen(false)
    item.run()
  }

  if (!open) return null

  const safeActive = Math.min(active, Math.max(0, filtered.length - 1))

  return (
    <div
      className="vs-cmdk-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) setOpen(false)
      }}
    >
      <div
        className="vs-cmdk"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        data-testid="cmdk-dialog"
      >
        <input
          ref={inputRef}
          className="vs-cmdk-input"
          role="combobox"
          aria-expanded="true"
          aria-controls="vs-cmdk-listbox"
          aria-activedescendant={filtered.length > 0 ? `vs-cmdk-opt-${safeActive}` : undefined}
          placeholder="Type a command…"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setActive(0)
          }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') {
              e.preventDefault()
              setActive((i) => Math.min(i + 1, filtered.length - 1))
            } else if (e.key === 'ArrowUp') {
              e.preventDefault()
              setActive((i) => Math.max(i - 1, 0))
            } else if (e.key === 'Enter') {
              e.preventDefault()
              runItem(filtered[safeActive])
            }
          }}
        />
        <ul className="vs-cmdk-list" role="listbox" id="vs-cmdk-listbox">
          {filtered.length === 0 ? (
            <li className="vs-cmdk-empty" role="option" aria-selected="false" aria-disabled="true">
              No matching command
            </li>
          ) : (
            filtered.map((c, i) => (
              <li key={c.id} role="option" aria-selected={i === safeActive} id={`vs-cmdk-opt-${i}`}>
                <button
                  type="button"
                  className={`vs-cmdk-item ${i === safeActive ? 'vs-cmdk-item-active' : ''}`}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => runItem(c)}
                >
                  <span className="truncate">{c.label}</span>
                  {c.hint && <span className="vs-cmdk-item-hint">{c.hint}</span>}
                </button>
              </li>
            ))
          )}
        </ul>
        <div className="vs-cmdk-foot">
          <span>↑↓ navigate · Enter run · Esc close</span>
          <span className="inline-flex items-center gap-1">
            <Icon name="keyboard_command_key" className="text-[12px]" />
            {kbdHint}
          </span>
        </div>
      </div>
    </div>
  )
}
