type PitchPointLike = { time: number; cents: number | null }

type PitchCurveProps = {
  points: PitchPointLike[]
  /** Symmetric cents range mapped to the y-axis (±). */
  centsRange?: number
  /** Playhead position, 0..1. */
  playhead?: number
  className?: string
}

const W = 800
const H = 300

/**
 * SVG pitch contour: F0 deviation in cents vs. time, against a dashed
 * equal-tempered target line. Breaks path cleanly across unvoiced (null) frames.
 */
export function PitchCurve({ points, centsRange = 50, playhead, className = '' }: PitchCurveProps) {
  const hasPoints = points.length > 0
  const tMax = hasPoints ? Math.max(...points.map((p) => p.time), 0.0001) : 1
  const tMin = hasPoints ? Math.min(...points.map((p) => p.time)) : 0
  const span = tMax - tMin || 1

  const clamp = (c: number) => Math.max(-centsRange, Math.min(centsRange, c))
  const xOf = (t: number) => ((t - tMin) / span) * W
  const yOf = (c: number) => H / 2 - (clamp(c) / centsRange) * (H / 2)

  // Build segmented SVG path so unvoiced frames break cleanly instead of interpolating
  const segments: string[] = []
  let active = false
  for (const p of points) {
    if (p.cents === null || !Number.isFinite(p.cents)) {
      active = false
      continue
    }
    const cmd = active ? 'L' : 'M'
    segments.push(`${cmd} ${xOf(p.time).toFixed(1)} ${yOf(p.cents).toFixed(1)}`)
    active = true
  }
  const path = segments.join(' ')

  return (
    <svg
      className={`h-full w-full ${className}`}
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="none"
    >
      {/* Acceptable ±15 cents intonation band */}
      <rect
        x="0"
        y={yOf(15)}
        width={W}
        height={Math.max(1, yOf(-15) - yOf(15))}
        fill="rgba(0, 212, 255, 0.045)"
      />

      {/* Horizontal reference grid */}
      <line x1="0" x2={W} y1={H * 0.16} y2={H * 0.16} stroke="#2a2a2d" strokeWidth="1" />
      <line x1="0" x2={W} y1={H / 2} y2={H / 2} stroke="#38383c" strokeWidth="1" />
      <line x1="0" x2={W} y1={H * 0.84} y2={H * 0.84} stroke="#2a2a2d" strokeWidth="1" />

      {/* Target line (0 cents equal-tempered center) */}
      <line
        x1="0"
        x2={W}
        y1={H / 2}
        y2={H / 2}
        stroke="#8d99a0"
        strokeWidth="1"
        strokeDasharray="4 4"
      />

      {/* Pitch contour */}
      {path && (
        <>
          <path d={path} fill="none" stroke="#00D4FF" strokeWidth="1.75" />
          <path d={path} fill="none" stroke="#00D4FF" strokeWidth="3.5" opacity="0.16" />
        </>
      )}

      {/* Playhead */}
      {typeof playhead === 'number' && (
        <line
          x1={playhead * W}
          x2={playhead * W}
          y1="0"
          y2={H}
          stroke="rgba(255,221,76,0.75)"
          strokeWidth="1.25"
        />
      )}
    </svg>
  )
}
