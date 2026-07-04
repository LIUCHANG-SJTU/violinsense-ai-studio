type PitchPoint = { time: number; cents: number }

type PitchCurveProps = {
  points: PitchPoint[]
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
 * equal-tempered target line. Reproduces the analysis-dashboard chart.
 */
export function PitchCurve({ points, centsRange = 50, playhead, className = '' }: PitchCurveProps) {
  const hasPoints = points.length > 0
  const tMax = hasPoints ? Math.max(...points.map((p) => p.time), 0.0001) : 1
  const tMin = hasPoints ? Math.min(...points.map((p) => p.time)) : 0
  const span = tMax - tMin || 1

  const clamp = (c: number) => Math.max(-centsRange, Math.min(centsRange, c))
  const xOf = (t: number) => ((t - tMin) / span) * W
  const yOf = (c: number) => H / 2 - (clamp(c) / centsRange) * (H / 2)

  const path = hasPoints
    ? points
        .map((p, i) => `${i === 0 ? 'M' : 'L'} ${xOf(p.time).toFixed(1)} ${yOf(p.cents).toFixed(1)}`)
        .join(' ')
    : ''

  return (
    <svg
      className={`h-full w-full ${className}`}
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="none"
    >
      {/* Grid */}
      <line x1="0" x2={W} y1={H * 0.16} y2={H * 0.16} stroke="#303031" strokeWidth="1" />
      <line x1="0" x2={W} y1={H / 2} y2={H / 2} stroke="#303031" strokeWidth="1" />
      <line x1="0" x2={W} y1={H * 0.84} y2={H * 0.84} stroke="#303031" strokeWidth="1" />

      {/* Target line (equal-tempered pitch) */}
      <line
        x1="0"
        x2={W}
        y1={H / 2}
        y2={H / 2}
        stroke="#A0A0A0"
        strokeWidth="1"
        strokeDasharray="4 4"
      />

      {/* Pitch contour */}
      {hasPoints && (
        <>
          <path d={path} fill="none" stroke="#00D4FF" strokeWidth="1.5" />
          {/* glow underlay */}
          <path d={path} fill="none" stroke="#00D4FF" strokeWidth="3" opacity="0.18" />
        </>
      )}

      {/* Playhead */}
      {typeof playhead === 'number' && (
        <line
          x1={playhead * W}
          x2={playhead * W}
          y1="0"
          y2={H}
          stroke="rgba(255,221,76,0.6)"
          strokeWidth="1"
        />
      )}
    </svg>
  )
}
