import { useI18n } from '../i18n'
import type { CapabilityBadge } from '../data/types'

const STYLES: Record<CapabilityBadge, string> = {
  implemented: 'border-primary-container/35 bg-primary-container/10 text-primary',
  tested: 'border-emerald-400/35 bg-emerald-400/10 text-emerald-300',
  backend_required: 'border-amber-glow/45 bg-amber-glow/10 text-secondary',
  gpu_planned: 'border-white/20 bg-white/[0.04] text-on-surface-variant',
  demo_sample: 'border-tertiary/35 bg-tertiary/10 text-tertiary',
}

const LABELS: Record<CapabilityBadge, { en: string; zh: string }> = {
  implemented: { en: 'Live in Browser', zh: '浏览器实机运行' },
  tested: { en: 'Verified Engine', zh: '已验证引擎' },
  backend_required: { en: 'Backend Required', zh: '需连接本地后端' },
  // 诚实性契约(R6): 无 GPU 后端时能力标签不得写 Ready — 只能是 Planned/Unavailable。
  // Honesty contract (R6): with no GPU backend the tag must never read "Ready".
  gpu_planned: { en: 'GPU Unavailable (Planned)', zh: 'GPU 不可用(已规划)' },
  demo_sample: { en: 'Demo Sample', zh: '示例样本' },
}

export function CapabilityTag({ status }: { status: CapabilityBadge }) {
  const { lang } = useI18n()
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium tracking-wide ${STYLES[status]}`}
    >
      {LABELS[status][lang]}
    </span>
  )
}
