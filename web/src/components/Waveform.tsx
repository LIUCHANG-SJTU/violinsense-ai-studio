type WaveformProps = {
  /** Bar heights, each 0..100. */
  bars: number[]
  className?: string
  barClassName?: string
  colorClassName?: string
  gapClassName?: string
}

/** Pure-CSS bar waveform used in the gallery cards and players. */
export function Waveform({
  bars,
  className = '',
  barClassName = 'w-[3px]',
  colorClassName = 'bg-pitch-curve',
  gapClassName = 'gap-[2px]',
}: WaveformProps) {
  return (
    <div className={`flex h-full items-center justify-between ${gapClassName} ${className}`}>
      {bars.map((h, i) => (
        <div
          key={i}
          className={`${barClassName} ${colorClassName} rounded-full`}
          style={{ height: `${h}%`, opacity: 0.85 }}
        />
      ))}
    </div>
  )
}
